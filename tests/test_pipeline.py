import os
import pickle
from dataclasses import replace

import pytest
from PIL import Image, ImageChops, ImageStat

from pillowcase.config import load_settings
from pillowcase.pipeline import Result, execute
from pillowcase.planner import build_plan
from pillowcase.profiles import Profile


def plan_one(src_dir, out_dir, profiles=(), **kw):
    settings = load_settings({}, overrides={"input": src_dir,
                                            "output": out_dir, **kw})
    return build_plan(settings, list(profiles)).items[0]


def detailed_jpeg(path, size=(600, 450)):
    """A fine checkerboard: detail that cannot survive a downscale/upscale
    round trip.

    A 4px cell aliases to flat grey when the decode is reduced, so a lost
    decode resolution shows up as a large RMS difference, where the flat-colour
    fixtures used elsewhere would show none. The cell is DCT-grid aligned and
    the amplitude is inside the JPEG gamut, so a same-quality re-encode of the
    full-size image is loss-free and the measurement has no floor to subtract.
    """
    img = Image.new("RGB", size)
    px = img.load()
    for y in range(size[1]):
        for x in range(size[0]):
            v = 235 if ((x // 4 + y // 4) % 2) else 20
            px[x, y] = (v, v, v)
    img.save(path, quality=95)
    return path


def rms_against(source: Image.Image, produced: Image.Image) -> list[float]:
    diff = ImageChops.difference(source.convert("RGB"), produced.convert("RGB"))
    return ImageStat.Stat(diff).rms


def test_writes_the_planned_output(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    result = execute(plan_one(src, out))
    assert result.error is None
    assert len(result.written) == 1
    assert result.written[0].exists()


def test_exif_orientation_is_applied(tree):
    """orientation=6 on a 200x100 source must produce a 100x200 output."""
    src, out = tree
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (200, 100), "blue").save(src / "rot.jpg", exif=exif)
    result = execute(plan_one(src, out, strip_metadata=True))
    assert Image.open(result.written[0]).size == (100, 200)


def test_alpha_flattens_onto_white_not_black(tree):
    src, out = tree
    Image.new("RGBA", (50, 50), (255, 0, 0, 0)).save(src / "t.png")
    item = plan_one(src, out, profiles=[Profile(match="*", formats=["jpg"])])
    result = execute(item)
    pixel = Image.open(result.written[0]).convert("RGB").getpixel((25, 25))
    assert pixel == pytest.approx((255, 255, 255), abs=4)


def test_palette_with_transparency_flattens_onto_white(tree):
    src, out = tree
    img = Image.new("P", (50, 50))
    img.info["transparency"] = 0
    img.save(src / "t.png")
    item = plan_one(src, out, profiles=[Profile(match="*", formats=["jpg"])])
    result = execute(item)
    assert result.error is None


def test_animated_source_warns_about_lost_frames(tree):
    src, out = tree
    frames = [Image.new("RGB", (40, 40), c) for c in ("red", "blue", "green")]
    frames[0].save(src / "anim.gif", save_all=True, append_images=frames[1:])
    result = execute(plan_one(src, out))
    assert any("frame" in w for w in result.warnings)


def test_static_source_does_not_warn(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    assert execute(plan_one(src, out)).warnings == []


def test_source_info_is_not_mutated(tree):
    """frame.info = {} used to wipe metadata for later loop iterations."""
    src, out = tree
    exif = Image.Exif()
    exif[271] = "TestCamera"
    Image.new("RGB", (1200, 900), "red").save(src / "a.jpg", exif=exif)
    item = plan_one(src, out, strip_metadata=True,
                    profiles=[Profile(match="*", widths=["original", 400],
                                      filename="{stem}-{width}.{ext}")])
    result = execute(item)
    assert len(result.written) == 2
    for path in result.written:
        assert not Image.open(path).getexif().get(271)


def test_metadata_preserved_when_not_stripping(tree):
    src, out = tree
    exif = Image.Exif()
    exif[271] = "TestCamera"
    Image.new("RGB", (1200, 900), "red").save(src / "a.jpg", exif=exif)
    result = execute(plan_one(src, out, strip_metadata=False))
    assert Image.open(result.written[0]).getexif().get(271) == "TestCamera"


def test_metadata_preserved_across_multiple_outputs(tree):
    """The info-mutation bug only showed up on the second and later outputs."""
    src, out = tree
    exif = Image.Exif()
    exif[271] = "TestCamera"
    Image.new("RGB", (1200, 900), "red").save(src / "a.jpg", exif=exif)
    item = plan_one(src, out, strip_metadata=False,
                    profiles=[Profile(match="*", widths=["original", 400],
                                      filename="{stem}-{width}.{ext}")])
    result = execute(item)
    assert len(result.written) == 2
    for path in result.written:
        assert Image.open(path).getexif().get(271) == "TestCamera"


def test_undecodable_returns_unsupported_not_error(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    item = plan_one(src, out)
    (src / "a.jpg").write_text("corrupted after planning")
    result = execute(item)
    assert result.unsupported is not None
    assert result.error is None


def test_decompression_bomb_is_unsupported(tree, make_image):
    """execute() keeps its own bomb guard: the plan phase now rejects an
    oversized file first, so the limit is lowered on the WorkItem directly to
    reach the worker-side check."""
    src, out = tree
    make_image(src / "a.jpg", size=(1200, 900))
    item = replace(plan_one(src, out), max_pixels=100)
    result = execute(item)
    assert result.unsupported is not None
    assert "pixel" in result.unsupported.lower()


def test_passthrough_copies_bytes_exactly(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    result = execute(plan_one(src, out, reencode=False))
    assert result.written[0].read_bytes() == (src / "a.jpg").read_bytes()


def test_result_is_picklable(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    result = execute(plan_one(src, out))
    assert pickle.loads(pickle.dumps(result)) == result


def test_native_output_is_not_upscaled_from_a_smaller_first_output(tree):
    """Regression: draft() was scaled to item.outputs[0].

    ``outputs`` is in user-listed width order, so ``widths: [200, "original"]``
    (the README's own worked example, small width first) permanently reduced
    the decode to the small target and upscaled every larger output from it.
    Dimensions and byte counts stayed plausible; only the pixels were wrong,
    so this asserts fidelity against the source.
    """
    src, out = tree
    detailed_jpeg(src / "photo.jpg")
    item = plan_one(src, out, quality=95,
                    profiles=[Profile(match="*", widths=[200, "original"])])
    result = execute(item)
    assert result.error is None

    native = next(p for p in result.written if p.name == "photo.jpg")
    source = Image.open(src / "photo.jpg")
    produced = Image.open(native)
    assert produced.size == source.size
    rms = rms_against(source, produced)
    assert max(rms) < 15, f"native-size output is a blurred upscale (RMS {rms})"


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_unwritable_output_directory_is_an_error_not_a_skip(tree, make_image):
    """Regression: mkdir() sat outside the per-output try in _write_all.

    Its OSError reached execute()'s `except OSError` and was classified
    unsupported - warn and skip, exit 0 - so a Docker build stage COPYied an
    empty directory and the user was told the source could not be decoded.
    The spec's rule is: couldn't read it = skip, read it but couldn't write it
    = failure. Only a nested source reaches this; at the input root the mkdir
    is a no-op on the existing output dir and the failure surfaces at save().
    """
    src, out = tree
    make_image(src / "sub" / "photo.jpg")
    item = plan_one(src, out)
    out.chmod(0o555)
    try:
        result = execute(item)
    finally:
        out.chmod(0o755)

    assert result.unsupported is None
    assert result.error is not None
    assert "cannot decode" not in result.error
    assert "sub" in result.error
    assert result.written == []


@pytest.mark.parametrize("mode,ext", [("I;16", "png"), ("I", "tiff"),
                                      ("F", "tiff")])
def test_high_bit_depth_sources_still_convert_to_jpeg(tree, mode, ext):
    """Regression against main: the catch-all convert("RGB") save fallback was
    dropped in the rewrite.

    These modes have no JPEG encoder, so `cannot write mode I;16 as JPEG`
    became result.error and, with the default continue_on_error=false, failed
    the whole build - for input main converted successfully. .tif/.tiff are in
    main's own extension set, so this was a regression on working input.
    """
    src, out = tree
    Image.new(mode, (40, 30)).save(src / f"a.{ext}")
    item = plan_one(src, out, profiles=[Profile(match="*", formats=["jpg"])])
    result = execute(item)
    assert result.unsupported is None
    assert result.error is None
    assert len(result.written) == 1
    assert Image.open(result.written[0]).mode == "RGB"


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_the_rgb_retry_does_not_swallow_a_real_write_failure(tree, make_image):
    """The fallback retries once; a second failure must still be an error."""
    src, out = tree
    make_image(src / "a.jpg")
    item = plan_one(src, out)
    out.chmod(0o555)  # dest_dir already exists, so the failure lands on save()
    try:
        result = execute(item)
    finally:
        out.chmod(0o755)

    assert result.error is not None
    assert "cannot write" in result.error
    assert result.written == []


def test_premultiplied_alpha_flattens_onto_white(tree):
    """RGBa (premultiplied) mode must also flatten onto white."""
    src, out = tree
    # PNG can't save RGBa, so save as RGBA then convert after opening
    Image.new("RGBA", (50, 50), (255, 0, 0, 0)).save(src / "t.png")
    # We need to test the execute path with RGBa, but can't construct it
    # directly on disk. Instead, patch Image.open to return RGBa after load.
    from unittest.mock import patch
    original_open = Image.open

    def open_as_rgba(*args, **kwargs):
        img = original_open(*args, **kwargs)
        # Convert to RGBa before returning from context manager
        if img.mode == "RGBA":
            img = img.convert("RGBa")
        return img

    with patch("pillowcase.pipeline.Image.open", open_as_rgba):
        item = plan_one(src, out, profiles=[Profile(match="*", formats=["jpg"])])
        result = execute(item)

    assert result.error is None
    pixel = Image.open(result.written[0]).convert("RGB").getpixel((25, 25))
    assert pixel == pytest.approx((255, 255, 255), abs=4)
