"""Decide what to do with each file found in the input tree."""

import mimetypes
from enum import Enum
from pathlib import Path

from PIL import Image

try:  # register AVIF support if the plugin is installed
    import pillow_avif  # noqa: F401
except ImportError:
    pass

Image.init()

#: MIME top-level types that look like an asset we were meant to handle.
_ASSET_TYPES = ("image/", "video/", "audio/")

#: Registered unconditionally so classification never depends on the host's
#: mime database. Of these, only .svg/.mp3/.mp4 are in Python's built-in
#: table; every RAW format below reaches guess_type solely via /etc/mime.types,
#: which python:*-slim does not ship. Without seeding, a .cr2 in a container
#: would be silently ignored rather than warned about. Re-declaring the three
#: the stdlib already knows is free — add_type is idempotent.
_SEEDED_MEDIA_TYPES = {
    # Camera RAW formats
    ".cr2": "image/x-canon-cr2",
    ".crw": "image/x-canon-crw",
    ".nef": "image/x-nikon-nef",
    ".nrw": "image/x-nikon-nrw",
    ".dng": "image/x-adobe-dng",
    ".raw": "image/x-raw",
    # Vector/other media
    ".svg": "image/svg+xml",
    # Audio/video
    ".mp3": "audio/mpeg",
    ".mp4": "video/mp4",
}


def seed_media_types() -> None:
    """(Re-)register the media types above with the ``mimetypes`` module.

    Called at import. Exposed so a caller that reinitialises ``mimetypes``
    can restore the seeding.
    """
    for ext, mime_type in _SEEDED_MEDIA_TYPES.items():
        mimetypes.add_type(mime_type, ext)


seed_media_types()


class Kind(Enum):
    PROCESS = "process"
    UNSUPPORTED = "unsupported"
    IGNORE = "ignore"


def classify(path: Path) -> tuple[Kind, str | None]:
    """Classify a file by extension.

    Returns (kind, reason). ``reason`` is set only for UNSUPPORTED.
    """
    # registered_extensions() returns Pillow's own dict; membership is O(1)
    # and this runs once per input file, so don't copy it into a set.
    if path.suffix.lower() in Image.registered_extensions():
        return Kind.PROCESS, None

    mime, _ = mimetypes.guess_type(path.name)
    if mime and mime.startswith(_ASSET_TYPES):
        return Kind.UNSUPPORTED, f"{mime} is not decodable by Pillow"

    return Kind.IGNORE, None
