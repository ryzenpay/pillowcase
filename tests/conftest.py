import logging
import struct
import zlib

import pytest
from PIL import Image


@pytest.fixture(autouse=True)
def _restore_pillowcase_logger():
    """Snapshot and restore the pillowcase logger to prevent test pollution.

    _setup_logging in cli.py mutates the logger permanently (clears handlers,
    sets propagate=False). This fixture restores the state before each test.
    """
    log = logging.getLogger("pillowcase")
    snapshot = {
        "handlers": log.handlers[:],
        "level": log.level,
        "propagate": log.propagate,
    }
    yield
    log.handlers = snapshot["handlers"]
    log.setLevel(snapshot["level"])
    log.propagate = snapshot["propagate"]


@pytest.fixture
def tree(tmp_path):
    """Returns (input_dir, output_dir), both created."""
    src = tmp_path / "in"
    out = tmp_path / "out"
    src.mkdir()
    out.mkdir()
    return src, out


@pytest.fixture
def make_image():
    def _make(path, size=(1200, 900), color="red", mode="RGB", **save_kwargs):
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new(mode, size, color).save(path, **save_kwargs)
        return path
    return _make


@pytest.fixture
def bomb_png():
    """Writes a PNG whose header declares 900M pixels, above Pillow's default.

    Only the header is real. Pillow's bomb check runs on the declared size
    inside Image.open, before any pixel data is touched, which is exactly the
    hostile input this guards against - and it keeps the fixture 65 bytes
    instead of gigabytes.
    """
    def _chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    def _make(path, width=30000, height=30000):
        """width x height defaults to 900M px, above 2x the default limit.
        Pass a size between 1x and 2x the limit for the warning band."""
        path.parent.mkdir(parents=True, exist_ok=True)
        ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        path.write_bytes(b"\x89PNG\r\n\x1a\n"
                         + _chunk(b"IHDR", ihdr)
                         + _chunk(b"IDAT", zlib.compress(b""))
                         + _chunk(b"IEND", b""))
        return path
    return _make


@pytest.fixture
def oriented_jpeg(tmp_path):
    """A 200x100 JPEG tagged orientation=6, so it should display as 100x200."""
    path = tmp_path / "oriented.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (200, 100), "blue").save(path, exif=exif)
    return path
