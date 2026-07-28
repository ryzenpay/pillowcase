import mimetypes
from pathlib import Path

import pytest

from pillowcase.classify import Kind, classify, seed_media_types


@pytest.mark.parametrize("name,expected", [
    # Pillow can decode these
    ("photo.jpg", Kind.PROCESS),
    ("photo.JPG", Kind.PROCESS),
    ("icon.png", Kind.PROCESS),
    ("a.jfif", Kind.PROCESS),   # regression: was silently dropped
    ("b.ico", Kind.PROCESS),    # regression: was silently dropped
    ("c.jp2", Kind.PROCESS),    # regression: was silently dropped
    # media Pillow cannot decode -> warn
    ("logo.svg", Kind.UNSUPPORTED),
    ("theme.mp3", Kind.UNSUPPORTED),
    ("clip.mp4", Kind.UNSUPPORTED),
    ("raw.cr2", Kind.UNSUPPORTED),
    # not an asset at all -> silent
    ("readme.md", Kind.IGNORE),
    ("notes.txt", Kind.IGNORE),
    (".DS_Store", Kind.IGNORE),
    ("Makefile", Kind.IGNORE),
    ("fonts.woff2", Kind.IGNORE),
])
def test_classification(name, expected):
    kind, _ = classify(Path(name))
    assert kind is expected


def test_unsupported_reason_names_the_mime_type():
    _, reason = classify(Path("logo.svg"))
    assert "image/svg+xml" in reason


def test_non_unsupported_has_no_reason():
    for name in ("photo.jpg", "readme.md"):
        _, reason = classify(Path(name))
        assert reason is None


@pytest.fixture
def bare_mimetypes(monkeypatch):
    """Swap in a mimetypes db built from the stdlib table alone, then restore.

    ``MimeTypes(())`` reads no system files, which is what python:*-slim looks
    like — no /etc/mime.types. Note that ``mimetypes.init([])`` does NOT work
    here: it reuses the existing ``_db`` whenever one exists, so the seeding it
    is meant to exclude survives and the test reads back its own setup.

    Without this fixture the assertions below pass on any dev host that ships
    /etc/mime.types, whether or not classify.py seeds anything.
    """
    monkeypatch.setattr(mimetypes, "_db", mimetypes.MimeTypes(()))


@pytest.mark.parametrize("name,expected_mime", [
    ("image.cr2", "image/x-canon-cr2"),
    ("image.nef", "image/x-nikon-nef"),
    ("image.nrw", "image/x-nikon-nrw"),
    ("image.dng", "image/x-adobe-dng"),
    ("image.raw", "image/x-raw"),
    ("image.svg", "image/svg+xml"),
    ("sound.mp3", "audio/mpeg"),
    ("video.mp4", "video/mp4"),
])
def test_seeding_survives_a_bare_mime_database(bare_mimetypes, name,
                                               expected_mime):
    """Seeded extensions still classify with no host mime database present."""
    seed_media_types()  # classify.py does this at import; init([]) undid it
    kind, reason = classify(Path(name))
    assert kind is Kind.UNSUPPORTED
    assert expected_mime in reason


def test_the_seeding_is_what_makes_it_work(bare_mimetypes):
    """Guard against the test above passing for the wrong reason.

    No RAW format is in Python's built-in table, so with a bare mime database
    and no seeding they must fall through to IGNORE. If this starts failing,
    the stdlib has absorbed them and the test above no longer proves anything.
    """
    for name in ("image.cr2", "image.nef", "image.nrw", "image.dng",
                 "image.raw"):
        assert classify(Path(name))[0] is Kind.IGNORE
