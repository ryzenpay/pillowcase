import warnings

import pytest
from PIL import Image

from pillowcase.config import DEFAULT_MAX_PIXELS, load_settings
from pillowcase.errors import ConfigError
from pillowcase.planner import build_plan
from pillowcase.profiles import Profile


def settings_for(src, out, **kw):
    return load_settings({}, overrides={"input": src, "output": out, **kw})


def test_ignores_non_assets(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    (src / "readme.md").write_text("hi")
    plan = build_plan(settings_for(src, out), [])
    assert len(plan.items) == 1
    assert plan.ignored == 1
    assert plan.unsupported == []


def test_collects_unsupported_with_reason(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    (src / "logo.svg").write_text("<svg/>")
    (src / "theme.mp3").write_bytes(b"ID3")
    plan = build_plan(settings_for(src, out), [])
    assert len(plan.items) == 1
    assert len(plan.unsupported) == 2
    reasons = " ".join(r for _, r in plan.unsupported)
    assert "image/svg+xml" in reasons
    assert "audio/mpeg" in reasons


def test_undecodable_image_extension_is_unsupported_not_fatal(tree, make_image):
    """A fake .jpg must not abort the build."""
    src, out = tree
    make_image(src / "good.jpg")
    (src / "broken.jpg").write_text("not an image at all")
    plan = build_plan(settings_for(src, out), [])
    assert len(plan.items) == 1
    assert len(plan.unsupported) == 1
    assert "broken.jpg" in str(plan.unsupported[0][0])


def test_orientation_swaps_target_dimensions(tmp_path, tree):
    """A 200x100 JPEG tagged orientation=6 displays as 100x200."""
    src, out = tree
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (200, 100), "blue").save(src / "rot.jpg", exif=exif)
    plan = build_plan(settings_for(src, out), [])
    output = plan.items[0].outputs[0]
    assert (output.width, output.height) == (100, 200)


def test_resized_dimensions_preserve_aspect(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg", size=(1200, 900))
    profiles = [Profile(match="*", widths=[400], filename="{stem}-{width}.{ext}")]
    plan = build_plan(settings_for(src, out), profiles)
    output = plan.items[0].outputs[0]
    assert (output.width, output.height) == (400, 300)


def test_traversal_template_is_rejected(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    profiles = [Profile(match="*", filename="/tmp/PWNED-{stem}.{ext}")]
    with pytest.raises(ConfigError, match="plain filename"):
        build_plan(settings_for(src, out), profiles)


def test_symlinked_output_subdir_cannot_escape_the_output_root(tree, make_image,
                                                               tmp_path):
    """The is_relative_to containment guard, a named control of this audit.

    A traversing filename template is rejected earlier by naming.render; this
    is the case only the resolve()-based check catches - the template is a
    plain filename and the output subdirectory itself is a symlink out of the
    output root.
    """
    src, out = tree
    make_image(src / "sub" / "a.jpg")
    escape = tmp_path / "escape"
    escape.mkdir()
    (out / "sub").symlink_to(escape, target_is_directory=True)

    with pytest.raises(ConfigError, match="would fall outside"):
        build_plan(settings_for(src, out), [])
    assert list(escape.iterdir()) == []


def test_collisions_are_detected_before_any_work(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    profiles = [Profile(match="*", widths=[400, 800], filename="{stem}.{ext}")]
    with pytest.raises(ConfigError, match="would be written by both"):
        build_plan(settings_for(src, out), profiles)


def test_all_collisions_reported_at_once(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    profiles = [Profile(match="*", widths=[400, 800, 1600],
                        filename="{stem}.{ext}")]
    with pytest.raises(ConfigError) as exc:
        build_plan(settings_for(src, out), profiles)
    assert str(exc.value).count("would be written by both") == 2


def test_unsupported_format_is_a_config_error(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    profiles = [Profile(match="*", formats=["nope"])]
    with pytest.raises(ConfigError, match="unsupported output format"):
        build_plan(settings_for(src, out), profiles)


def test_read_only_format_is_a_config_error(tree, make_image):
    """Formats Pillow can decode but not encode (like .cur) must fail at plan time."""
    src, out = tree
    make_image(src / "a.jpg")
    profiles = [Profile(match="*", formats=["cur"])]
    with pytest.raises(ConfigError, match="unsupported output format"):
        build_plan(settings_for(src, out), profiles)


def test_nonexistent_input_dir_is_a_config_error(tmp_path):
    with pytest.raises(ConfigError, match="input directory does not exist"):
        build_plan(settings_for(tmp_path / "missing", tmp_path / "out"), [])


def test_file_as_input_dir_is_a_config_error(tmp_path):
    f = tmp_path / "not-a-dir.jpg"
    f.write_bytes(b"x")
    with pytest.raises(ConfigError, match="input path is not a directory"):
        build_plan(settings_for(f, tmp_path / "out"), [])


@pytest.mark.parametrize("name", ["photo.JPG", "other.JPEG", "icon.PNG"])
def test_original_format_preserves_extension_case(tree, make_image, name):
    """Regression: photo.JPG re-encoded to photo.jpg, breaking case-sensitive
    servers, while passthrough kept the original casing."""
    src, out = tree
    make_image(src / name)
    plan = build_plan(settings_for(src, out), [])
    assert plan.items[0].outputs[0].path.name == name


def test_uppercase_extension_still_resolves_the_pil_format(tree, make_image):
    src, out = tree
    make_image(src / "photo.JPG")
    plan = build_plan(settings_for(src, out), [])
    assert plan.items[0].outputs[0].pil_format == "JPEG"


def test_reencode_and_passthrough_agree_on_casing(tree, make_image):
    """The two modes must not disagree about the output filename."""
    src, out = tree
    make_image(src / "photo.JPG")
    reencoded = build_plan(settings_for(src, out), [])
    passthrough = build_plan(settings_for(src, out, reencode=False), [])
    assert (reencoded.items[0].outputs[0].path.name
            == passthrough.items[0].outputs[0].path.name == "photo.JPG")


def test_explicit_format_uses_the_configured_casing(tree, make_image):
    src, out = tree
    make_image(src / "photo.JPG")
    profiles = [Profile(match="*", formats=["webp"])]
    plan = build_plan(settings_for(src, out), profiles)
    assert plan.items[0].outputs[0].path.name == "photo.webp"


def test_passthrough_when_nothing_to_do(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    plan = build_plan(settings_for(src, out, reencode=False), [])
    assert plan.items[0].passthrough is True


def test_not_passthrough_when_stripping(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg")
    plan = build_plan(
        settings_for(src, out, reencode=False, strip_metadata=True), [])
    assert plan.items[0].passthrough is False


def test_mirrors_directory_structure(tree, make_image):
    src, out = tree
    make_image(src / "nested" / "deep" / "a.jpg")
    plan = build_plan(settings_for(src, out), [])
    assert plan.items[0].outputs[0].path == out / "nested" / "deep" / "a.jpg"


def test_decompression_bomb_is_unsupported_not_fatal(tree, make_image, bomb_png):
    """Regression: the bomb escaped build_plan and aborted the whole run.

    _probe opened images under Pillow's compiled-in limit and
    DecompressionBombError subclasses Exception, not OSError, so it slipped
    past the except arm and surfaced as `internal error:`, exit 3.
    """
    src, out = tree
    make_image(src / "good.jpg")
    bomb_png(src / "bomb.png")
    plan = build_plan(settings_for(src, out), [])
    assert [p.name for p, _ in plan.unsupported] == ["bomb.png"]
    assert "exceeds limit" in plan.unsupported[0][1]
    assert [i.src.name for i in plan.items] == ["good.jpg"]


def test_max_pixels_lowers_the_limit_in_the_plan_phase(tree, make_image):
    """settings.max_pixels was only applied in pipeline.execute."""
    src, out = tree
    make_image(src / "a.jpg", size=(1200, 900))
    plan = build_plan(settings_for(src, out, max_pixels=5000), [])
    assert plan.items == []
    assert [p.name for p, _ in plan.unsupported] == ["a.jpg"]


def test_max_pixels_can_raise_the_limit(tree, bomb_png):
    """--max-pixels above Pillow's default must actually admit the file."""
    src, out = tree
    bomb_png(src / "big.png")
    raised = DEFAULT_MAX_PIXELS * 100
    assert 30000 * 30000 < raised
    plan = build_plan(settings_for(src, out, max_pixels=raised), [])
    assert plan.unsupported == []
    assert [i.src.name for i in plan.items] == ["big.png"]


def test_bomb_warning_band_is_advisory_not_a_rejection(tree, make_image):
    """A size between 1x and 2x the limit warns rather than raising.

    Pillow's band means "suspicious, proceed"; only DecompressionBombError,
    above 2x, means "refuse". So the file is still planned and the warning is
    handed back for the caller to log - Pillow writes it straight to stderr,
    outside the logger, where --quiet cannot suppress it.
    """
    src, out = tree
    make_image(src / "a.jpg", size=(100, 60))  # 6000 px, limit 5000, 2x = 10000
    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter("always")
        plan = build_plan(settings_for(src, out, max_pixels=5000), [])

    assert plan.unsupported == []
    assert [i.src.name for i in plan.items] == ["a.jpg"]
    assert len(plan.warnings) == 1
    assert "a.jpg" in plan.warnings[0]
    assert "exceeds limit" in plan.warnings[0]
    assert not [w for w in recorded
                if issubclass(w.category, Image.DecompressionBombWarning)]


def test_unrelated_warnings_are_left_alone(tree, make_image, monkeypatch):
    """Capturing the bomb warning must not silently swallow other warnings."""
    src, out = tree
    make_image(src / "a.jpg", size=(100, 100))

    real_open = Image.open

    def noisy_open(*args, **kwargs):
        warnings.warn("something else entirely", UserWarning)
        return real_open(*args, **kwargs)

    monkeypatch.setattr("pillowcase.planner.Image.open", noisy_open)
    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter("always")
        plan = build_plan(settings_for(src, out), [])

    assert plan.warnings == []
    assert [str(w.message) for w in recorded] == ["something else entirely"]


def test_max_pixels_limit_is_restored_after_planning(tree, make_image):
    src, out = tree
    make_image(src / "a.jpg", size=(100, 100))
    before = Image.MAX_IMAGE_PIXELS
    build_plan(settings_for(src, out, max_pixels=5000), [])
    assert Image.MAX_IMAGE_PIXELS == before


def test_globals_are_restored_when_planning_raises(tree, make_image):
    """The ConfigError path must restore the limit and the warning filters."""
    src, out = tree
    # Small enough to pass the lowered limit, so planning reaches the
    # collision check and raises from inside the try.
    make_image(src / "a.jpg", size=(50, 40))
    before_limit = Image.MAX_IMAGE_PIXELS
    before_filters = warnings.filters[:]
    profiles = [Profile(match="*", widths=[400, 800], filename="{stem}.{ext}")]

    with pytest.raises(ConfigError):
        build_plan(settings_for(src, out, max_pixels=5000), profiles)

    assert Image.MAX_IMAGE_PIXELS == before_limit
    assert warnings.filters == before_filters


def test_workitem_is_picklable(tree, make_image):
    """WorkItems cross a process boundary."""
    import pickle
    src, out = tree
    make_image(src / "a.jpg")
    plan = build_plan(settings_for(src, out), [])
    assert pickle.loads(pickle.dumps(plan.items[0])) == plan.items[0]
