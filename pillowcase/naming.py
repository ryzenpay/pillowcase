"""Render output filenames and guarantee they stay inside the output dir."""

from pathlib import Path
from string import Formatter

from .errors import ConfigError

#: Any of these in a rendered name means it is not a plain filename.
#: '/' covers POSIX absolute paths and traversal, '\' covers Windows
#: separators and UNC prefixes, ':' covers drive-relative names like "D:foo"
#: that carry no separator at all. Rejecting ':' also costs nothing real —
#: it is already illegal in a filename on Windows and macOS.
_FORBIDDEN = ("/", "\\", ":")
_FORMATTER = Formatter()


def render(template: str, values: dict) -> str:
    """Expand a filename template and validate it is a bare filename.

    Raises ConfigError if a token is unknown, malformed, uses attribute/index
    access, or if the result could escape the destination directory (absolute
    path, separator, or ``..``).
    """
    try:
        for _, field_name, _, _ in _FORMATTER.parse(template):
            if field_name is None:
                continue
            if field_name not in values:
                raise ConfigError(
                    f"unknown token in filename template {template!r}: "
                    f"{field_name!r}"
                )
        name = template.format(**values)
    except ConfigError:
        raise
    except (KeyError, IndexError, ValueError, AttributeError) as e:
        raise ConfigError(
            f"invalid filename template {template!r}: {e}"
        ) from e

    if _escapes(name):
        raise ConfigError(
            f"filename template {template!r} produced {name!r}, which must be "
            "a plain filename: no absolute paths, no '/', '\\' or ':', and no "
            "'..' segments"
        )
    return name


def _escapes(name: str) -> bool:
    return name in ("", ".", "..") or any(c in name for c in _FORBIDDEN)


class CollisionRegistry:
    """Tracks which source file claimed each output path.

    Records every conflict rather than failing on the first, so the planner
    can report them all in one pass.
    """

    def __init__(self) -> None:
        self._owners: dict[Path, Path] = {}
        self.conflicts: list[str] = []

    def reserve(self, out_path: Path, src: Path) -> bool:
        """Claim ``out_path`` for ``src``. Returns False if already claimed."""
        owner = self._owners.get(out_path)
        if owner is not None:
            self.conflicts.append(
                f"{out_path} would be written by both {owner} and {src} "
                "(add {width}, {width_suffix}, or {ext} to the filename template)"
            )
            return False
        self._owners[out_path] = src
        return True
