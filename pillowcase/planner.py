"""Plan phase: decide every output path before any pixel is decoded.

Runs serially in the parent process and owns all shared state (the collision
registry), which is what lets ``pipeline.execute`` be a pure function safe to
run in a worker process.
"""

import warnings
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from .classify import Kind, classify
from .config import Settings
from .errors import ConfigError
from .naming import CollisionRegistry, render
from .profiles import EffectiveProfile, Profile, match_profile, resolve

#: EXIF orientation values that transpose width and height.
_SWAPPED_ORIENTATIONS = (5, 6, 7, 8)
_ORIENTATION_TAG = 274


@dataclass(frozen=True)
class Output:
    path: Path
    pil_format: str
    width: int
    height: int

@dataclass(frozen=True)
class WorkItem:
    src: Path
    outputs: tuple[Output, ...]
    quality: int
    strip_metadata: bool
    passthrough: bool
    max_pixels: int
    group: str = "default"


@dataclass
class Plan:
    items: list[WorkItem]
    unsupported: list[tuple[Path, str]]
    ignored: int
    #: Advisory messages about planned files, for the caller to log.
    warnings: list[str] = field(default_factory=list)


def _probe(path: Path) -> tuple[int, int, list[str]]:
    """Return display dimensions without decoding pixels, plus any advisories.

    Applies EXIF orientation so downstream width maths matches what a viewer
    actually renders.

    Pillow's decompression-bomb warning band - between 1x and 2x the limit -
    means "suspicious, proceed"; only DecompressionBombError, above 2x, means
    "refuse". So the warning is captured and returned for the caller to log
    rather than being promoted to an error: promoting it would reject files
    that passthrough mode copies without ever decoding them. Capturing also
    keeps Pillow's raw stderr write out of the build log, which is the point
    of routing it through the logger in the first place.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", Image.DecompressionBombWarning)
        with Image.open(path) as img:
            width, height = img.size
            try:
                orientation = img.getexif().get(_ORIENTATION_TAG)
            except Exception:
                orientation = None

    notes: list[str] = []
    for entry in caught:
        if issubclass(entry.category, Image.DecompressionBombWarning):
            notes.append(str(entry.message))
        else:
            # Unrelated warnings keep their normal behaviour; only the bomb
            # warning is ours to reroute.
            warnings.warn_explicit(entry.message, entry.category,
                                   entry.filename, entry.lineno)

    if orientation in _SWAPPED_ORIENTATIONS:
        return height, width, notes
    return width, height, notes


def _is_passthrough(eff: EffectiveProfile) -> bool:
    return (not eff.reencode
            and eff.widths == ["original"]
            and eff.formats == ["original"]
            and not eff.strip_metadata)


def _pil_format(ext: str) -> str | None:
    fmt = Image.registered_extensions().get(f".{ext}")
    if fmt is None or fmt not in Image.SAVE:
        return None
    return fmt


def _plan_outputs(src: Path, eff: EffectiveProfile, dest_dir: Path,
                  registry: CollisionRegistry,
                  output_root: Path) -> tuple[list[Output], list[str]]:
    source_width, source_height, notes = _probe(src)
    # Keep the source's original casing: "photo.JPG" must not become
    # "photo.jpg". Only the registry lookup below is lowercased.
    src_ext = src.suffix.lstrip(".")
    outputs: list[Output] = []

    for w in eff.widths:
        is_original = (w == "original")
        target_w = source_width if is_original else int(w)
        target_h = (source_height if target_w == source_width
                    else max(1, round(source_height * target_w / source_width)))

        for fmt in eff.formats:
            out_ext = src_ext if fmt == "original" else str(fmt)
            pil_format = _pil_format(out_ext.lower())
            if pil_format is None:
                raise ConfigError(f"{src}: unsupported output format {out_ext!r}")

            values = {
                "stem": src.stem,
                "ext": out_ext,
                "width": target_w,
                "height": target_h,
                "width_suffix": "" if is_original else f"-{target_h}x{target_w}",
            }
            name = render(eff.filename, values)
            out_path = dest_dir / name

            resolved = out_path.resolve()
            if not resolved.is_relative_to(output_root):
                raise ConfigError(
                    f"{src}: output {resolved} would fall outside "
                    f"{output_root}"
                )

            registry.reserve(out_path, src)
            outputs.append(Output(path=out_path, pil_format=pil_format,
                                  width=target_w, height=target_h))
    return outputs, notes


def build_plan(settings: Settings, profiles: list[Profile]) -> Plan:
    """Walk the input tree and resolve every output path.

    Raises ConfigError for template and collision problems, reporting all
    collisions at once rather than failing on the first.
    """
    # The plan phase opens every candidate file, so it must honour the
    # configured limit rather than Pillow's compiled-in one. Serial,
    # parent-process-only code, so this process global is safe here; the
    # finally restores it on the ConfigError path as well as the happy one.
    # _probe deals with the warning band; anything above 2x the limit raises
    # DecompressionBombError and is caught per file below.
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = settings.max_pixels
    try:
        return _walk(settings, profiles)
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit


def _walk(settings: Settings, profiles: list[Profile]) -> Plan:
    input_root = settings.input
    if not input_root.exists():
        raise ConfigError(f"input directory does not exist: {input_root}")
    if not input_root.is_dir():
        raise ConfigError(f"input path is not a directory: {input_root}")
    output_root = settings.output.resolve()
    registry = CollisionRegistry()
    items: list[WorkItem] = []
    unsupported: list[tuple[Path, str]] = []
    advisories: list[str] = []
    ignored = 0

    for src in sorted(p for p in input_root.rglob("*") if p.is_file()):
        kind, reason = classify(src)
        if kind is Kind.IGNORE:
            ignored += 1
            continue
        if kind is Kind.UNSUPPORTED:
            unsupported.append((src, reason))
            continue

        rel = src.relative_to(input_root)
        profile = match_profile(rel.as_posix(), profiles)
        eff = resolve(settings, profile)
        dest_dir = settings.output / rel.parent
        passthrough = _is_passthrough(eff)

        try:
            outputs, notes = _plan_outputs(src, eff, dest_dir, registry,
                                           output_root)
        except (UnidentifiedImageError, OSError,
                Image.DecompressionBombError) as e:
            # DecompressionBombError subclasses Exception, not OSError, so it
            # needs naming explicitly — letting it escape aborts the whole run.
            unsupported.append((src, f"cannot decode ({e})"))
            continue

        advisories.extend(f"{src}: {note}" for note in notes)

        items.append(WorkItem(
            src=src,
            outputs=tuple(outputs),
            quality=eff.quality,
            strip_metadata=eff.strip_metadata,
            passthrough=passthrough,
            max_pixels=settings.max_pixels,
            group=profile.match if profile is not None else "default",
        ))

    if registry.conflicts:
        raise ConfigError(
            "output filename collisions:\n  " + "\n  ".join(registry.conflicts)
        )
    return Plan(items=items, unsupported=unsupported, ignored=ignored,
                warnings=advisories)
