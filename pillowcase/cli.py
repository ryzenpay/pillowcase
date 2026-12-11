"""Command-line entry point: argument parsing, logging, error containment."""

import argparse
import logging
import os
import sys
from pathlib import Path

from . import __version__
from .config import load_profiles, load_settings
from .errors import (EXIT_CONFIG, EXIT_INTERNAL, ConfigError, PillowcaseError)
from .runner import run


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pillowcase",
        description="Pure-Pillow image processing for static asset pipelines. "
                    "Every flag falls back to its PILLOWCASE_* environment "
                    "variable, then to a default.",
    )
    p.add_argument("-V", "--version", action="version",
                   version=f"%(prog)s {__version__}")
    p.add_argument("--input", type=Path, help="Source directory [/input]")
    p.add_argument("--output", type=Path, help="Destination directory [/output]")
    p.add_argument("--config", type=Path, dest="config_path",
                   help="Path to pillowcase.yml [/config/pillowcase.yml]")
    p.add_argument("--quality", type=int, help="Encode quality, 1-100 [82]")
    p.add_argument("--jobs", type=int, help="Worker processes [CPU count]")
    p.add_argument("--max-pixels", type=int, dest="max_pixels",
                   help="Decompression-bomb limit in pixels")

    for name, help_text in [
        ("strip-metadata", "Strip EXIF/ICC metadata"),
        ("reencode", "Re-encode even when nothing else changes"),
        ("resize", "Enable per-profile widths"),
        ("convert", "Enable per-profile formats"),
        ("continue-on-error", "Log and continue on a per-file failure"),
    ]:
        dest = name.replace("-", "_")
        group = p.add_mutually_exclusive_group()
        group.add_argument(f"--{name}", dest=dest, action="store_true",
                           default=None, help=help_text)
        group.add_argument(f"--no-{name}", dest=dest, action="store_false",
                           default=None, help=f"Disable: {help_text.lower()}")

    verbosity = p.add_mutually_exclusive_group()
    verbosity.add_argument("-v", "--verbose", action="store_true",
                           help="Log every file processed, not just a line "
                                "per filetype and config")
    verbosity.add_argument("-q", "--quiet", action="store_true",
                           help="Suppress group lines and warnings; summary "
                                "still printed")
    return p


def _setup_logging(verbose: bool, quiet: bool) -> None:
    # INFO by default: a build stage that reports only a summary line gives no
    # evidence of what it actually transformed.
    level = logging.DEBUG if verbose else logging.ERROR if quiet else logging.INFO
    log = logging.getLogger("pillowcase")
    log.setLevel(level)
    log.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    log.addHandler(handler)
    log.propagate = False


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    _setup_logging(args.verbose, args.quiet)

    overrides = {k: v for k, v in vars(args).items()
                 if k not in ("verbose", "quiet") and v is not None}

    try:
        settings = load_settings(os.environ, overrides=overrides)
        profiles = load_profiles(settings.config_path)
        return run(settings, profiles)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return EXIT_CONFIG
    except PillowcaseError as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_INTERNAL
    except Exception as e:  # never leak a traceback into a build log
        print(f"internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return EXIT_INTERNAL
