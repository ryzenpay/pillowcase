# Contributing to pillowcase

Thank you for considering contributing to `pillowcase`!

## Development setup

Requires Python 3.12+ (and Docker if you want to run the end-to-end container smoke test).

```bash
git clone https://github.com/ryzenpay/pillowcase.git
cd pillowcase
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Running tests

Run the unit and integration test suite:

```bash
pytest
```

Run the end-to-end multi-stage Docker build smoke test:

```bash
./tests/run.sh
```

## Code style & guidelines

- Keep dependencies minimal — `pillowcase` is intentionally pure Python + Pillow + PyYAML.
- Preserve the clean phase separation:
  - `config.py` / `profiles.py`: parsing and validation
  - `planner.py` / `naming.py` / `classify.py`: serial planning, containment, collision detection
  - `pipeline.py`: pure, picklable per-file execution (safe for `ProcessPoolExecutor`)
  - `runner.py` / `cli.py`: orchestration, logging, and exit codes
- Configuration and validation errors must raise `ConfigError` (exit code `2`) rather than leaking tracebacks.
- Add or update `pytest` tests for every bug fix or new behavior.
- If you update `[project.dependencies]` in `pyproject.toml`, keep `requirements.txt` in sync (used for Docker layer caching).

## Submitting a pull request

1. Fork the repository and create a branch from `main`.
2. Make your changes with clear, focused commits.
3. Ensure `pytest` passes locally.
4. Open a pull request describing the problem, solution, and any user-facing changes.
