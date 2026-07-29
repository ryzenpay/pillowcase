"""Orchestrate the plan and execute phases and tally the result."""

import logging
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .config import Settings
from .errors import EXIT_FAILED, EXIT_OK
from .pipeline import Result, execute
from .planner import Plan, WorkItem, build_plan
from .profiles import Profile

log = logging.getLogger("pillowcase")

_NO_EXTENSION = "(no extension)"


def _human_bytes(n: float) -> str:
    """Three significant figures: "340 KB", "4.1 KB", "1023 B"."""
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return (f"{n:.0f} {unit}" if unit == "B" or n >= 100
                    else f"{n:.1f} {unit}")
        n /= 1024
    return f"{n:.1f} GB"


def _file_size(path: Path) -> int | None:
    """Size in bytes, or None if the file vanished. Never fails the run."""
    try:
        return path.stat().st_size
    except OSError:
        return None


def _relative(path: Path, root: Path) -> str:
    """Root-relative and POSIX, so /input and /output don't repeat per line."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _extension(path: Path) -> str:
    return path.suffix.lstrip(".").lower() or _NO_EXTENSION


def _sizes(result: Result) -> tuple[int | None, int | None]:
    """(source, total written) bytes. Stat'ed once, used by report and -v."""
    before = _file_size(result.src)
    after = 0
    for path in result.written:
        size = _file_size(path)
        if size is None:
            return before, None
        after += size
    return before, after


def _transfer(before: int, after: int) -> str:
    return f"{_human_bytes(before)} -> {_human_bytes(after)}"


def _percent(before: int, after: int) -> str:
    return f"{round((after - before) / before * 100):+d}%"


def _describe(result: Result, settings: Settings,
              before: int | None, after: int | None) -> str:
    """The --verbose line for a single file: what was read and what it cost."""
    source = _relative(result.src, settings.input)
    destinations = ", ".join(_relative(path, settings.output)
                             for path in result.written)
    line = f"{source} -> {destinations}"

    if after is None:
        return line
    if result.passthrough:  # byte-identical, so a delta would read -0%
        return f"{line} (copied, {_human_bytes(after)})"
    if before is None or before == 0:
        return line
    return (f"{line} ({_transfer(before, after)}, "
            f"{_percent(before, after)})")


@dataclass
class _Group:
    """Running tally for one (filetype, config) pair."""
    files: int = 0
    success: int = 0
    failed: int = 0
    unsupported: int = 0
    before: int = 0
    after: int = 0
    sized: bool = True   # cleared by an unstattable file: totals incomplete
    copied: bool = True  # cleared by the first re-encode


class _Report:
    """Per-(filetype, config) tallies, emitted at the end.

    Unsupported files key on extension alone; they never reached a config.
    """

    def __init__(self) -> None:
        self._groups: dict[tuple[str, str | None], _Group] = {}

    def _get(self, key: tuple[str, str | None]) -> _Group:
        return self._groups.setdefault(key, _Group())

    def unsupported(self, path: Path) -> None:
        group = self._get((_extension(path), None))
        group.files += 1
        group.unsupported += 1

    def processed(self, result: Result, before: int | None,
                  after: int | None) -> None:
        group = self._get((_extension(result.src), result.group))
        group.files += 1
        group.success += 1
        if not result.passthrough:
            group.copied = False
        if before is None or after is None:
            group.sized = False
        else:
            group.before += before
            group.after += after

    def failed(self, result: Result) -> None:
        group = self._get((_extension(result.src), result.group))
        group.files += 1
        group.failed += 1

    def emit(self) -> None:
        for key, group in sorted(self._groups.items(), key=_group_order):
            log.info("%s", _render_group(key, group))


def _group_order(entry: tuple[tuple[str, str | None], _Group]):
    """Configured groups first, then biggest first, then alphabetical."""
    (extension, label), group = entry
    return (label is None, -group.files, extension)


def _render_group(key: tuple[str, str | None], group: _Group) -> str:
    extension, label = key
    if label is None:
        return f"{extension}: files={group.files} unsupported={group.unsupported}"

    line = (f"{extension} [{label}]: files={group.files} "
            f"success={group.success} failed={group.failed}")
    if not group.sized or group.before == 0:
        return line
    if group.copied:
        return f"{line}, copied {_human_bytes(group.after)}"
    return (f"{line}, {_transfer(group.before, group.after)} "
            f"({_percent(group.before, group.after)})")


def _execute_all(items: list[WorkItem], jobs: int):
    if jobs <= 1 or len(items) < 2:
        yield from (execute(item) for item in items)
        return
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        yield from pool.map(execute, items)


def run(settings: Settings, profiles: list[Profile]) -> int:
    plan: Plan = build_plan(settings, profiles)

    processed = written = failed = 0
    unsupported = len(plan.unsupported)

    # Guarded on the level, not left to the logger: the totals cost a stat()
    # per file, which --quiet should not pay.
    report = _Report() if log.isEnabledFor(logging.INFO) else None
    verbose = log.isEnabledFor(logging.DEBUG)

    for message in plan.warnings:
        log.warning("%s", message)

    for path, reason in plan.unsupported:
        log.warning("skipping %s: %s", path, reason)
        if report:
            report.unsupported(path)

    for result in _execute_all(plan.items, settings.jobs):
        for message in result.warnings:
            log.warning("%s", message)

        if result.unsupported is not None:
            unsupported += 1
            log.warning("skipping %s: %s", result.src, result.unsupported)
            if report:
                report.unsupported(result.src)
            continue

        if result.error is not None:
            failed += 1
            if not settings.continue_on_error:
                log.error("%s", result.error)
                if report:
                    report.emit()
                _summarise(processed, written, plan.ignored, unsupported, failed)
                return EXIT_FAILED
            log.warning("skipping %s: %s", result.src, result.error)
            if report:
                report.failed(result)
            continue

        processed += 1
        written += len(result.written)

        if report or verbose:
            before, after = _sizes(result)
            if report:
                report.processed(result, before, after)
            if verbose:
                log.debug("%s", _describe(result, settings, before, after))

    if report:
        report.emit()
    _summarise(processed, written, plan.ignored, unsupported, failed)
    return EXIT_FAILED if failed else EXIT_OK


def _summarise(processed: int, written: int, skipped: int,
               unsupported: int, failed: int) -> None:
    # stdout: this line is the machine-readable result.
    print(f"pillowcase: processed={processed} written={written} "
          f"skipped={skipped} unsupported={unsupported} failed={failed}")
