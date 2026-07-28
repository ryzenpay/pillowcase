"""Orchestrate the plan and execute phases and tally the result."""

import logging
from concurrent.futures import ProcessPoolExecutor

from .config import Settings
from .errors import EXIT_FAILED, EXIT_OK
from .pipeline import execute
from .planner import Plan, WorkItem, build_plan
from .profiles import Profile

log = logging.getLogger("pillowcase")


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

    for message in plan.warnings:
        log.warning("%s", message)

    for path, reason in plan.unsupported:
        log.warning("skipping %s: %s", path, reason)

    for result in _execute_all(plan.items, settings.jobs):
        for message in result.warnings:
            log.warning("%s", message)

        if result.unsupported is not None:
            unsupported += 1
            log.warning("skipping %s: %s", result.src, result.unsupported)
            continue

        if result.error is not None:
            failed += 1
            if not settings.continue_on_error:
                log.error("%s", result.error)
                _summarise(processed, written, plan.ignored, unsupported, failed)
                return EXIT_FAILED
            log.warning("skipping %s: %s", result.src, result.error)
            continue

        processed += 1
        written += len(result.written)

    _summarise(processed, written, plan.ignored, unsupported, failed)
    return EXIT_FAILED if failed else EXIT_OK


def _summarise(processed: int, written: int, skipped: int,
               unsupported: int, failed: int) -> None:
    # stdout: this line is the machine-readable result.
    print(f"pillowcase: processed={processed} written={written} "
          f"skipped={skipped} unsupported={unsupported} failed={failed}")
