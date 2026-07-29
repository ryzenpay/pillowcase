import os
import re
import warnings

import pytest
from PIL import Image

from pillowcase.config import load_settings
from pillowcase.errors import EXIT_FAILED, EXIT_OK
from pillowcase.pipeline import Result
from pillowcase.profiles import Profile
from pillowcase.runner import _describe, _human_bytes, run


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


def _info(caplog):
    return [r.message for r in caplog.records if r.levelname == "INFO"]


def test_one_line_per_filetype_and_config(tree, make_image, caplog):
    """The grouped report is the default-visibility record of what ran.

    Regression: nothing below WARNING was ever logged, so a build stage that
    processed 225 files printed one summary line and no evidence of the work.
    """
    src, out = tree
    for i in range(3):
        make_image(src / f"a{i}.jpg")
    make_image(src / "b.png")
    make_image(src / "sub" / "c.png")

    with caplog.at_level("INFO", logger="pillowcase"):
        assert go(src, out) == EXIT_OK

    messages = _info(caplog)
    assert len(messages) == 2
    assert messages[0].startswith("jpg [default]: files=3 success=3 failed=0,")
    assert messages[1].startswith("png [default]: files=2 success=2 failed=0,")


def test_the_same_filetype_under_two_configs_is_two_lines(tree, make_image,
                                                          caplog):
    """The point of keying on config as well as extension: a blended row would
    average two different qualities into a meaningless delta."""
    src, out = tree
    make_image(src / "hero.jpg")
    make_image(src / "plain.jpg")
    profiles = [Profile(match="hero.*", quality=30)]

    with caplog.at_level("INFO", logger="pillowcase"):
        assert go(src, out, profiles=profiles) == EXIT_OK

    messages = _info(caplog)
    assert len(messages) == 2
    assert any(m.startswith("jpg [hero.*]: files=1 success=1 failed=0,")
               for m in messages)
    assert any(m.startswith("jpg [default]: files=1 success=1 failed=0,")
               for m in messages)


def test_group_line_reports_the_aggregate_size_delta(tree, make_image, caplog):
    src, out = tree
    make_image(src / "a.jpg", size=(1200, 900))
    make_image(src / "b.jpg", size=(800, 600))

    with caplog.at_level("INFO", logger="pillowcase"):
        assert go(src, out, quality=20) == EXIT_OK

    assert re.fullmatch(
        r"jpg \[default\]: files=2 success=2 failed=0, "
        r"[\d.]+ (B|KB|MB|GB) -> [\d.]+ (B|KB|MB|GB) \([-+]\d+%\)",
        _info(caplog)[0],
    )


def test_passthrough_group_says_copied_and_has_no_delta(tree, make_image,
                                                        caplog):
    """A passthrough copy is byte-identical, so a delta would be a meaningless
    `-0%` on the line."""
    src, out = tree
    make_image(src / "a.jpg")

    with caplog.at_level("INFO", logger="pillowcase"):
        assert go(src, out, reencode=False) == EXIT_OK

    assert re.fullmatch(
        r"jpg \[default\]: files=1 success=1 failed=0, copied [\d.]+ "
        r"(B|KB|MB|GB)",
        _info(caplog)[0],
    )


def test_unsupported_files_group_on_extension_alone(tree, make_image, caplog):
    """They never reached a config, so labelling them with one would lie."""
    src, out = tree
    make_image(src / "a.jpg")
    (src / "logo.svg").write_text("<svg/>")
    (src / "one.mp3").write_bytes(b"ID3")
    (src / "two.mp3").write_bytes(b"ID3")
    (src / "readme.md").write_text("hi")

    with caplog.at_level("INFO", logger="pillowcase"):
        assert go(src, out) == EXIT_OK

    messages = _info(caplog)
    # Configured groups first, then unsupported ones, biggest first.
    assert messages[0].startswith("jpg [default]: files=1 success=1 failed=0,")
    assert messages[1] == "mp3: files=2 unsupported=2"
    assert messages[2] == "svg: files=1 unsupported=1"
    # Silently-ignored files stay silent.
    assert not any("readme" in m or "md" in m.split(":")[0] for m in messages)


def test_a_failed_file_is_counted_in_its_group(tree, make_image, caplog):
    src, out = tree
    make_image(src / "a.jpg")
    make_image(src / "b.jpg")
    (out / "b.jpg").mkdir(parents=True)  # a directory blocks the write

    with caplog.at_level("INFO", logger="pillowcase"):
        assert go(src, out, continue_on_error=True) == EXIT_FAILED

    assert _info(caplog)[0].startswith("jpg [default]: files=2 success=1 failed=1,")


def test_verbose_adds_a_line_per_file(tree, make_image, caplog):
    """Regression: -v set the level to DEBUG but nothing in the package logged
    below WARNING, so the flag was a no-op and its help text was false."""
    src, out = tree
    make_image(src / "hero.jpg")
    profiles = [Profile(match="*", widths=[400, 800], formats=["webp"],
                        filename="{stem}-{width}w.{ext}")]

    with caplog.at_level("DEBUG", logger="pillowcase"):
        assert go(src, out, profiles=profiles) == EXIT_OK

    debug = [r.message for r in caplog.records if r.levelname == "DEBUG"]
    assert len(debug) == 1
    assert debug[0].startswith("hero.jpg -> hero-400w.webp, hero-800w.webp (")


def test_unstattable_file_drops_the_size_clause(tree):
    """A vanished file must degrade the line, not abort an otherwise good run.

    Exercised at the formatter because the integration path cannot make stat()
    fail on one file without breaking the directory walk that found it.
    """
    src, out = tree
    settings = load_settings({}, overrides={"input": src, "output": out})
    result = Result(src=src / "a.jpg", written=[out / "a.jpg"])

    assert _describe(result, settings, None, None) == "a.jpg -> a.jpg"


@pytest.mark.parametrize("size, expected", [
    (0, "0 B"),
    (1, "1 B"),
    (1023, "1023 B"),
    (1024, "1.0 KB"),
    (4198, "4.1 KB"),
    (348_160, "340 KB"),
    (1_258_291, "1.2 MB"),
    (2 ** 30, "1.0 GB"),
])
def test_human_bytes(size, expected):
    assert _human_bytes(size) == expected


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
