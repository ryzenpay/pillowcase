import pytest
from PIL import Image

from pillowcase.cli import main
from pillowcase.errors import EXIT_CONFIG, EXIT_OK


def test_cli_flags_beat_env(tree, make_image, monkeypatch):
    """Regression: this asserted only `code == EXIT_OK`, so it passed whatever
    quality the run actually used.

    What it uniquely guards is cli.py wiring vars(args) into overrides -
    test_config covers precedence at the settings layer - so it asserts on the
    Settings the CLI hands to run(), not on output bytes.
    """
    src, out = tree
    make_image(src / "a.jpg")
    monkeypatch.setenv("PILLOWCASE_QUALITY", "50")

    seen = {}

    def capture(settings, profiles):
        seen["settings"] = settings
        return EXIT_OK

    monkeypatch.setattr("pillowcase.cli.run", capture)
    code = main(["--input", str(src), "--output", str(out), "--quality", "90"])

    assert code == EXIT_OK
    assert seen["settings"].quality == 90
    assert seen["settings"].input == src
    assert seen["settings"].output == out


def test_env_still_applies_when_no_flag_is_given(tree, make_image, monkeypatch):
    """The other half of the precedence rule: without a flag, env must win
    over the default, so the test above cannot pass by ignoring env entirely."""
    src, out = tree
    make_image(src / "a.jpg")
    monkeypatch.setenv("PILLOWCASE_QUALITY", "50")

    seen = {}

    def capture(settings, profiles):
        seen["settings"] = settings
        return EXIT_OK

    monkeypatch.setattr("pillowcase.cli.run", capture)
    main(["--input", str(src), "--output", str(out)])

    assert seen["settings"].quality == 50


def test_bad_quality_is_exit_2_with_no_traceback(monkeypatch, capsys):
    monkeypatch.setenv("PILLOWCASE_QUALITY", "abc")
    assert main([]) == EXIT_CONFIG
    captured = capsys.readouterr()
    assert "config error" in captured.err
    assert "Traceback" not in captured.err


def test_collision_is_exit_2_not_a_traceback(tree, make_image, tmp_path):
    """Regression: this used to escape main() as a raw traceback with exit 1."""
    src, out = tree
    make_image(src / "a.jpg")
    cfg = tmp_path / "c.yml"
    cfg.write_text(
        'profiles:\n  - match: "*"\n    widths: [400, 800]\n'
        '    filename: "{stem}.{ext}"\n'
    )
    code = main(["--input", str(src), "--output", str(out), "--config", str(cfg)])
    assert code == EXIT_CONFIG


def test_traversal_template_is_exit_2(tree, make_image, tmp_path):
    """Regression: this used to write outside /output and exit 0."""
    src, out = tree
    make_image(src / "a.jpg")
    escape = tmp_path / "escaped"
    cfg = tmp_path / "c.yml"
    cfg.write_text(
        f'profiles:\n  - match: "*"\n    filename: "{escape}-{{stem}}.{{ext}}"\n'
    )
    code = main(["--input", str(src), "--output", str(out), "--config", str(cfg)])
    assert code == EXIT_CONFIG
    assert not list(tmp_path.glob("escaped-*"))


def test_symlinked_output_subdir_is_exit_2(tree, make_image, tmp_path):
    """End of the containment guard: a symlinked output subdirectory pointing
    outside the output root must reject the run, not write through it."""
    src, out = tree
    make_image(src / "sub" / "a.jpg")
    escape = tmp_path / "escape"
    escape.mkdir()
    (out / "sub").symlink_to(escape, target_is_directory=True)

    code = main(["--input", str(src), "--output", str(out)])
    assert code == EXIT_CONFIG
    assert list(escape.iterdir()) == []


def test_quiet_suppresses_warnings(tree, make_image, capsys):
    src, out = tree
    make_image(src / "a.jpg")
    (src / "logo.svg").write_text("<svg/>")
    main(["--input", str(src), "--output", str(out), "--quiet"])
    assert "logo.svg" not in capsys.readouterr().err


def test_quiet_suppresses_the_bomb_advisory_but_still_copies(tree, bomb_png,
                                                             capsys):
    """M5: Pillow wrote DecompressionBombWarning straight to stderr, outside
    the logger, so --quiet could not reach it. Routing it through the logger
    must silence it under --quiet without dropping the file (NF1)."""
    src, out = tree
    # 10000x10000 = 100M px: above the 89,478,485 default limit, below 2x.
    bomb_png(src / "pano.png", width=10000, height=10000)

    code = main(["--input", str(src), "--output", str(out),
                 "--no-reencode", "--quiet"])

    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert captured.err == ""
    assert "processed=1 written=1" in captured.out
    assert (out / "pano.png").exists()


def test_summary_goes_to_stdout(tree, make_image, capsys):
    src, out = tree
    make_image(src / "a.jpg")
    main(["--input", str(src), "--output", str(out)])
    captured = capsys.readouterr()
    assert "pillowcase: processed=1" in captured.out


def test_group_lines_show_by_default(tree, make_image, capsys):
    """The default level is INFO, so a plain run reports what it transformed
    without needing --verbose."""
    src, out = tree
    make_image(src / "a.jpg")
    main(["--input", str(src), "--output", str(out)])
    captured = capsys.readouterr()
    assert "INFO: jpg [default]: files=1 success=1 failed=0," in captured.err
    assert "pillowcase: processed=1" in captured.out


def test_quiet_suppresses_the_group_lines(tree, make_image, capsys):
    src, out = tree
    make_image(src / "a.jpg")
    main(["--input", str(src), "--output", str(out), "--quiet"])
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "pillowcase: processed=1" in captured.out


def test_verbose_adds_the_per_file_lines(tree, make_image, capsys):
    src, out = tree
    make_image(src / "a.jpg")
    main(["--input", str(src), "--output", str(out), "--verbose"])
    captured = capsys.readouterr()
    assert "INFO: jpg [default]: files=1 success=1 failed=0," in captured.err
    assert "DEBUG: a.jpg -> a.jpg (" in captured.err


def test_version_flag_prints_version_and_exits_0(capsys):
    from pillowcase import __version__
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_missing_input_directory_is_exit_2(tmp_path, capsys):
    code = main(["--input", str(tmp_path / "does-not-exist"),
                 "--output", str(tmp_path / "out")])
    assert code == EXIT_CONFIG
    assert "input directory does not exist" in capsys.readouterr().err
