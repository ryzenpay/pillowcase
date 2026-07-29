"""Execute phase: decode, transform, and encode one work item.

``execute`` is a pure function of its WorkItem and returns a picklable
Result. It never raises for expected failures, so it is safe to hand to a
ProcessPoolExecutor.
"""

import shutil
import warnings
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

try:  # register AVIF support if the plugin is installed
    import pillow_avif  # noqa: F401
except ImportError:
    pass

from .planner import Output, WorkItem

#: Formats that can store an alpha channel.
_ALPHA_FORMATS = {"PNG", "WEBP", "AVIF", "GIF", "TIFF"}
_ALPHA_MODES = ("RGBA", "LA", "PA", "RGBa", "La")
_WHITE = (255, 255, 255)


@dataclass
class Result:
    src: Path
    written: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unsupported: str | None = None
    error: str | None = None
    passthrough: bool = False
    group: str = "default"


def _save_kwargs(pil_format: str, quality: int) -> dict:
    if pil_format in ("JPEG", "WEBP", "AVIF"):
        kw = {"quality": quality}
        if pil_format == "JPEG":
            kw["optimize"] = True
        if pil_format == "WEBP":
            kw["method"] = 6
        return kw
    if pil_format == "PNG":
        return {"optimize": True}
    return {}


def _has_alpha(img: Image.Image) -> bool:
    return img.mode in _ALPHA_MODES or (
        img.mode == "P" and "transparency" in img.info
    )


def _flatten_onto_white(img: Image.Image) -> Image.Image:
    """Composite transparency onto white.

    ``convert("RGB")`` alone composites onto black, which is why transparent
    PNGs previously converted to JPEG with black backgrounds.
    """
    rgba = img.convert("RGBA")
    background = Image.new("RGB", rgba.size, _WHITE)
    background.paste(rgba, mask=rgba.getchannel("A"))
    return background


def _prepare(img: Image.Image, output: Output) -> Image.Image:
    frame = img
    if (output.width, output.height) != img.size:
        frame = img.resize((output.width, output.height),
                           resample=Image.Resampling.LANCZOS,
                           reducing_gap=2.0)
    if output.pil_format not in _ALPHA_FORMATS and _has_alpha(frame):
        frame = _flatten_onto_white(frame)
    elif frame.mode in ("P", "CMYK") and output.pil_format == "JPEG":
        frame = frame.convert("RGB")
    return frame


def _save(frame: Image.Image, output: Output, kwargs: dict) -> None:
    """Save one frame, retrying once through RGB.

    Some modes have no encoder for the target format at all - I;16 (16-bit
    PNG), I (32-bit int TIFF) and F (float TIFF) to JPEG all raise
    ``cannot write mode ... as JPEG``. _prepare cannot enumerate them
    exhaustively, so this mirrors the catch-all fallback the pre-rewrite
    pipeline had. A second failure is a genuine write error and propagates to
    the caller, which records it as result.error.
    """
    try:
        frame.save(output.path, format=output.pil_format, **kwargs)
    except OSError:
        frame.convert("RGB").save(output.path, format=output.pil_format,
                                  **kwargs)


def _passthrough(item: WorkItem) -> Result:
    result = Result(src=item.src, passthrough=True, group=item.group)
    for output in item.outputs:
        output.path.parent.mkdir(parents=True, exist_ok=True)
        if item.src.resolve() != output.path.resolve():
            shutil.copy2(item.src, output.path)
        result.written.append(output.path)
    return result


def execute(item: WorkItem) -> Result:
    """Process one work item. Never raises for expected failures."""
    if item.passthrough:
        try:
            return _passthrough(item)
        except OSError as e:
            # Prefixed with the source the same way _write_all does: on the
            # fatal path runner logs result.error alone, so an unprefixed
            # message would not say which file failed.
            return Result(src=item.src, group=item.group,
                          error=f"{item.src}: cannot copy ({e})")

    result = Result(src=item.src, group=item.group)
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = item.max_pixels

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            try:
                with Image.open(item.src) as opened:
                    # draft() must precede load(): it lets libjpeg scale during
                    # DCT decode, typically 2-4x faster on JPEG downscales.
                    # Draft to the LARGEST output, never outputs[0]: draft()
                    # permanently reduces the decoded raster, so any output
                    # bigger than the drafted size would be upscaled from it.
                    if opened.format == "JPEG":
                        opened.draft("RGB", (max(o.width for o in item.outputs),
                                             max(o.height for o in item.outputs)))
                    opened.load()

                    if getattr(opened, "n_frames", 1) > 1:
                        result.warnings.append(
                            f"{item.src}: {opened.n_frames} frames, only the "
                            "first is kept (animated re-encoding unsupported)"
                        )

                    img = ImageOps.exif_transpose(opened)
                    # Snapshot once; never mutate img.info.
                    info = dict(img.info)
                    _write_all(item, img, info, result)
            except (UnidentifiedImageError, Image.DecompressionBombError,
                    Image.DecompressionBombWarning) as e:
                result.unsupported = f"cannot decode ({e})"
            except OSError as e:
                result.unsupported = f"cannot decode ({e})"
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit

    return result


def _write_all(item: WorkItem, img: Image.Image, info: dict,
               result: Result) -> None:
    dest_dir = item.outputs[0].path.parent
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        # A write-side failure, not a decode failure. Letting this OSError
        # reach execute()'s handler classified it as unsupported, i.e. warn and
        # skip with exit 0, so an unwritable /output produced a green build
        # with nothing in it - and blamed the source file for it.
        result.error = f"{item.src}: cannot create {dest_dir} ({e})"
        return
    for output in item.outputs:
        try:
            frame = _prepare(img, output)
            kwargs = _save_kwargs(output.pil_format, item.quality)
            if not item.strip_metadata:
                if "exif" in info:
                    kwargs["exif"] = info["exif"]
                if "icc_profile" in info:
                    kwargs["icc_profile"] = info["icc_profile"]
            _save(frame, output, kwargs)
            result.written.append(output.path)
        except Exception as e:
            result.error = (
                f"{item.src}: cannot write {output.path.name} "
                f"(width={output.width}, format={output.pil_format}): {e}"
            )
            return
