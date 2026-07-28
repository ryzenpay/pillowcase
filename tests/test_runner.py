import os
import warnings

import pytest
from PIL import Image

from pillowcase.config import load_settings
from pillowcase.errors import EXIT_FAILED, EXIT_OK
from pillowcase.profiles import Profile
from pillowcase.runner import run


def go(src, out, profiles=(), **kw):
    settings = load_settings({}, overrides={"input": src, "output": out, **kw})
    return run(settings, list(profiles))


def test_happy_path(tree, make_image, capsys):
    src, out = tree
    make_image(src / "a.jpg")
    assert go(src, out) == EXIT_OK
    assert "processed=1 written=1" in capsys.readouterr().out


def test_unsupported_files_warn_and_do_not_fail(tree, make_image, capsys, caplog):
    # caplog, not capsys, for log records: pytest's logging plugin attaches a
    # root handler, so warnings never reach stderr during a test run.
    src, out = tree
    make_image(src / "a.jpg")
    (src / "logo.svg").write_text("<svg/>")
    (src / "theme.mp3").write_bytes(b"ID3")
    (src / "broken.jpg").write_text("not an image")

    with caplog.at_level("WARNING", logger="pillowcase"):
        assert go(src, out) == EXIT_OK

    captured = capsys.readouterr()
    assert "unsupported=3" in captured.out
    assert "failed=0" in captured.out

    logged = caplog.text
    assert "logo.svg" in logged
    assert "theme.mp3" in logged
    assert "broken.jpg" in logged


def test_unsupported_ignores_continue_on_error(tree, make_image):
    """Undecodable files skip even with the default continue_on_error=false."""
    src, out = tree
    make_image(src / "a.jpg")
    (src / "broken.jpg").write_text("not an image")
    assert go(src, out, continue_on_error=False) == EXIT_OK


def test_ignored_files_are_silent(tree, make_image, capsys, caplog):
    src, out = tree
    make_image(src / "a.jpg")
    (src / "readme.md").write_text("hi")
    with caplog.at_level("WARNING", logger="pillowcase"):
        go(src, out)
    assert "skipped=1" in capsys.readouterr().out
    assert "readme.md" not in caplog.text


def test_serial_and_parallel_agree(tree, make_image):
    src, out = tree
    for i in range(6):
        make_image(src / f"a{i}.jpg", size=(400, 300))
    assert go(src, out, jobs=1) == EXIT_OK
    serial = sorted(p.name for p in out.rglob("*") if p.is_file())
    for p in out.rglob("*"):
        if p.is_file():
            p.unlink()
    assert go(src, out, jobs=4) == EXIT_OK
    assert sorted(p.name for p in out.rglob("*") if p.is_file()) == serial


def test_mirrors_nested_structure(tree, make_image):
    src, out = tree
    make_image(src / "deep" / "nested" / "a.jpg")
    go(src, out)
    assert (out / "deep" / "nested" / "a.jpg").exists()


def test_empty_input_succeeds(tree):
    src, out = tree
    assert go(src, out) == EXIT_OK


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_unwritable_nested_output_fails_the_build(tree, make_image, capsys,
                                                  caplog):
    """Regression: this exited 0 with nothing written, calling a write-side
    permission error `cannot decode`."""
    src, out = tree
    make_image(src / "sub" / "photo.jpg")
    out.chmod(0o555)
    try:
        with caplog.at_level("ERROR", logger="pillowcase"):
            code = go(src, out)
    finally:
        out.chmod(0o755)

    assert code == EXIT_FAILED
    captured = capsys.readouterr()
    assert "written=0" in captured.out
    assert "unsupported=0" in captured.out
    assert "failed=1" in captured.out
    assert "cannot decode" not in caplog.text


def test_warning_band_file_is_still_copied_in_passthrough(tree, make_image,
                                                          bomb_png, capsys,
                                                          caplog):
    """Regression: promoting DecompressionBombWarning to an error in the plan
    phase dropped files that copy-only mode used to copy.

    _passthrough never decodes, so a 1x-2x-of-limit panorama was previously
    copied byte for byte. Rejecting it means `COPY --from=... /output` ships a
    site with a missing image, exit 0. Pillow's band means "suspicious,
    proceed"; only DecompressionBombError, above 2x, means "refuse".
    """
    src, out = tree
    make_image(src / "small.jpg", size=(80, 60))
    # 10000x10000 = 100M px: above the 89,478,485 default, below 2x.
    bomb_png(src / "pano.png", width=10000, height=10000)

    with caplog.at_level("WARNING", logger="pillowcase"):
        assert go(src, out, reencode=False) == EXIT_OK

    captured = capsys.readouterr()
    assert "processed=2 written=2" in captured.out
    assert "unsupported=0" in captured.out
    assert "failed=0" in captured.out
    assert (out / "pano.png").read_bytes() == (src / "pano.png").read_bytes()
    assert "pano.png" in caplog.text
    assert "exceeds limit" in caplog.text


def test_warning_band_advisory_goes_through_the_logger(tree, bomb_png, capsys):
    """The advisory must be a pillowcase log record, not Pillow's raw stderr
    write, so that --quiet can suppress it while the file is still copied."""
    src, out = tree
    bomb_png(src / "pano.png", width=10000, height=10000)

    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter("always")
        assert go(src, out, reencode=False) == EXIT_OK

    assert not [w for w in recorded
                if issubclass(w.category, Image.DecompressionBombWarning)]
    assert "processed=1 written=1" in capsys.readouterr().out
    assert (out / "pano.png").exists()


def test_a_bomb_does_not_take_down_the_run(tree, make_image, bomb_png, capsys,
                                           caplog):
    """Regression: one hostile PNG aborted the whole build with exit 3.

    DecompressionBombError escaped build_plan, so no file was processed and a
    Docker build stage saw `internal error:` instead of a warn-and-skip.
    """
    src, out = tree
    make_image(src / "good.jpg")
    bomb_png(src / "bomb.png")

    with caplog.at_level("WARNING", logger="pillowcase"):
        assert go(src, out) == EXIT_OK

    captured = capsys.readouterr()
    assert "processed=1 written=1" in captured.out
    assert "unsupported=1" in captured.out
    assert "failed=0" in captured.out
    assert "bomb.png" in caplog.text
    assert (out / "good.jpg").exists()
