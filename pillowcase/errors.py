"""Exception hierarchy and process exit codes."""

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2
EXIT_INTERNAL = 3


class PillowcaseError(Exception):
    """Base for every error pillowcase raises deliberately."""


class ConfigError(PillowcaseError):
    """Configuration / environment / validation error. Always fatal (exit 2).

    Per-file problems are not exceptions: ``pipeline.execute`` runs in a
    worker process and reports them as ``Result.unsupported`` (could not read
    the source — always warn and skip) or ``Result.error`` (read it but could
    not write it — governed by continue_on_error).
    """
