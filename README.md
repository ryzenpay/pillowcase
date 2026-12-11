# pillowcase

**Zero-bloat, pure-Pillow image optimization for multi-stage Docker builds and static asset pipelines.**

[![CI](https://github.com/ryzenpay/pillowcase/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/ryzenpay/pillowcase/actions/workflows/docker-publish.yml)
[![Container](https://img.shields.io/badge/ghcr.io-ryzenpay%2Fpillowcase-blue?logo=docker&logoColor=white)](https://github.com/ryzenpay/pillowcase/pkgs/container/pillowcase)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Drop `pillowcase` into a multi-stage `Dockerfile` (or run it locally as a CLI) to compress, resize, convert (WebP, AVIF, JPEG, PNG, and more), and strip metadata from an entire directory tree of images — mirroring the input structure into your output directory with zero native toolchain headaches.

---

## Why pillowcase?

- **Built for multi-stage Docker builds** — Runs unprivileged in `python:3.12-slim` with no ImageMagick, libvips, or Node/Sharp build dependencies.
- **Modern formats out of the box** — Supports every format Pillow encodes, including **WebP**, **AVIF**, **JPEG**, **PNG**, **GIF**, **TIFF**, and **ICO**.
- **Rule-based profiles (`pillowcase.yml`)** — Match glob patterns to generate responsive widths, multiple formats, custom filenames, and per-directory quality settings.
- **Smart image handling** — Auto-applies EXIF orientation before resizing, composites transparent PNGs onto white (not black) when converting to JPEG, uses libjpeg DCT `draft()` for faster downscales, and copies byte-for-byte when no transform is needed.
- **Parallel & predictable** — Plans every output path upfront in a serial pass (catching filename collisions and bad configs before decoding a single pixel), then encodes in parallel across CPU cores.
- **Safe by default** — Enforces decompression-bomb pixel limits, rejects path-traversal templates and symlinked output escapes, and never leaks raw tracebacks into build logs.
- **Clear build telemetry** — Logs per-filetype/profile byte savings by default (`INFO`), per-file details with `--verbose`, and a machine-readable summary line on `stdout`.

---

## Quick start

### 1. Multi-stage Docker build (recommended)

Use `pillowcase` as a build stage and copy the optimized `/output` directly into your serving image:

```dockerfile
FROM ghcr.io/ryzenpay/pillowcase:latest AS pillowcase
COPY ./raw-images /input
COPY ./pillowcase.yml /config/pillowcase.yml
ENV PILLOWCASE_QUALITY=80
RUN ["/entrypoint.sh"]

FROM nginx:alpine
COPY --from=pillowcase /output /usr/share/nginx/html/img
```

> [!NOTE]
> The `RUN ["/entrypoint.sh"]` line is required: `docker build` never invokes `ENTRYPOINT`/`CMD`, so `RUN` is what actually processes the copied images during the `pillowcase` stage.

### 2. Standalone Docker run

Process a local directory without installing Python:

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/raw-images:/input:ro" \
  -v "$PWD/dist:/output" \
  -v "$PWD/pillowcase.yml:/config/pillowcase.yml:ro" \
  ghcr.io/ryzenpay/pillowcase:latest --quality 80
```

> Passing `--user "$(id -u):$(id -g)"` ensures the unprivileged container user (`uid 10001`) can write to your bind-mounted `/output` directory with matching host ownership.

### 3. Local CLI

Requires Python 3.12+:

```bash
pip install git+https://github.com/ryzenpay/pillowcase.git
pillowcase --input ./raw-images --output ./dist --config ./pillowcase.yml --quality 85 --verbose
```

---

## Example output

By default, `pillowcase` logs grouped savings to `stderr` and prints a machine-readable summary to `stdout`:

```text
WARNING: skipping /input/logo.svg: image/svg+xml is not decodable by Pillow
INFO: jpg [*.hero.*]: files=4 success=4 failed=0, 6.2 MB -> 1.4 MB (-77%)
INFO: png [default]: files=12 success=12 failed=0, 3.8 MB -> 1.9 MB (-50%)
INFO: svg: files=1 unsupported=1
pillowcase: processed=16 written=24 skipped=2 unsupported=1 failed=0
```

Add `-v` / `--verbose` to also see every input → output mapping with per-file deltas:

```text
DEBUG: hero/banner.jpg -> hero/banner-800w.webp, hero/banner-1600w.webp (1.8 MB -> 312 KB, -83%)
```

---

## Configuration (`pillowcase.yml`)

The config file defines a top-level `profiles` list. Each profile's `match` glob (`fnmatch`) is tested against each input file's POSIX path relative to `PILLOWCASE_INPUT`. **The first matching profile wins.** Files matching no profile use the global settings.

See [pillowcase.example.yml](pillowcase.example.yml) for a ready-to-use starting point.

| Key              | Type           | Default (when unset)           | Description                                                      |
|------------------|----------------|--------------------------------|------------------------------------------------------------------|
| `match`          | `string`       | *(required)*                   | Glob pattern matched against the file's relative path.           |
| `quality`        | `int`          | `PILLOWCASE_QUALITY`           | Encode quality (`1`–`100`) for JPEG, WebP, and AVIF.             |
| `widths`         | `list[int\|str]`| `["original"]`                | Target widths in pixels, and/or `"original"` for native size.    |
| `formats`        | `list[string]` | `["original"]`                 | Output formats (e.g. `webp`, `avif`, `jpg`, `png`, `original`).  |
| `filename`       | `string`       | `"{stem}{width_suffix}.{ext}"` | Output filename template (must resolve to a bare filename).      |
| `strip_metadata` | `bool`         | `PILLOWCASE_STRIP_METADATA`    | Strip EXIF and ICC profile metadata.                             |
| `reencode`       | `bool`         | `PILLOWCASE_REENCODE`          | Force re-encode even when no other transform applies.            |
| `resize`         | `bool`         | `PILLOWCASE_RESIZE`            | Gate: enable/disable `widths` for this profile.                  |
| `convert`        | `bool`         | `PILLOWCASE_CONVERT`           | Gate: enable/disable `formats` for this profile.                 |

### Gate semantics & passthrough

- `resize` and `convert` act as **gates**: when `resize` resolves to `false`, `widths` collapses to `["original"]`; when `convert` resolves to `false`, `formats` collapses to `["original"]`.
- **Byte-for-byte passthrough**: if `reencode` is `false`, `widths` is `["original"]`, `formats` is `["original"]`, and `strip_metadata` is `false`, the file is copied directly without decoding or re-encoding.

### Filename templates

| Token            | Meaning                                                                  |
|------------------|--------------------------------------------------------------------------|
| `{stem}`         | Source filename without extension.                                       |
| `{ext}`          | Output extension (e.g. `webp`, `jpg`). Preserves source case for `original`. |
| `{width}`        | Output width in pixels.                                                  |
| `{height}`       | Output height in pixels (aspect ratio preserved).                        |
| `{width_suffix}` | `""` for `"original"`, or `"-{height}x{width}"` for explicit widths.     |

Any template that produces duplicate output paths (collisions) or attempts path traversal (`/`, `\`, `:`, `..`) is rejected upfront as a config error (exit code `2`) before any file is written.

**Worked example** — a `1200x900` `photo.jpg` with `widths: [400, "original"]`, `formats: [webp, jpg]`, and the default template `"{stem}{width_suffix}.{ext}"`:

```text
photo-300x400.webp
photo-300x400.jpg
photo.webp          # width_suffix is "" for the "original" sentinel
photo.jpg
```

*(Note: `"original"` is a sentinel entry; an explicit integer width like `1200` always receives a `-{height}x{width}` suffix even if it equals the source width.)*

---

## Recipes

<details>
<summary><strong>WebP with original-format fallback</strong></summary>

```yaml
profiles:
  - match: "*"
    formats: [webp, original]
```

</details>

<details>
<summary><strong>Responsive thumbnails</strong></summary>

```yaml
profiles:
  - match: "thumbnails/*"
    quality: 65
    widths: [200, 400, 800]
    formats: [webp]
    filename: "{stem}-{width}w.{ext}"
```

</details>

<details>
<summary><strong>Next-gen hero images (AVIF + WebP + metadata stripped)</strong></summary>

```yaml
profiles:
  - match: "*.hero.*"
    quality: 80
    widths: [800, 1600]
    formats: [avif, webp, original]
    filename: "{stem}-{width}w.{ext}"
    strip_metadata: true
```

</details>

<details>
<summary><strong>Strip metadata only (keep original size & format)</strong></summary>

```yaml
profiles:
  - match: "*"
    strip_metadata: true
    resize: false
    convert: false
```

</details>

---

## CLI & Environment variables

Every setting can be passed as a CLI flag or environment variable. Precedence is **CLI flag > environment variable > default**.

| CLI flag | Environment variable | Default | Description |
|---|---|---|---|
| `--input PATH` | `PILLOWCASE_INPUT` | `/input` | Source directory of images. |
| `--output PATH` | `PILLOWCASE_OUTPUT` | `/output` | Destination directory. |
| `--config PATH` | `PILLOWCASE_CONFIG` | `/config/pillowcase.yml` | Path to `pillowcase.yml` (ignored if missing). |
| `--quality N` | `PILLOWCASE_QUALITY` | `82` | Default encode quality (`1`–`100`). |
| `--strip-metadata` / `--no-strip-metadata` | `PILLOWCASE_STRIP_METADATA` | `false` | Strip EXIF and ICC metadata. |
| `--reencode` / `--no-reencode` | `PILLOWCASE_REENCODE` | `true` | Re-encode even if no other transform applies. |
| `--resize` / `--no-resize` | `PILLOWCASE_RESIZE` | `true` | Enable per-profile `widths`. |
| `--convert` / `--no-convert` | `PILLOWCASE_CONVERT` | `true` | Enable per-profile `formats`. |
| `--continue-on-error` / `--no-continue-on-error` | `PILLOWCASE_CONTINUE_ON_ERROR` | `false` | Log and continue on per-file write failures. |
| `--jobs N` | `PILLOWCASE_JOBS` | CPU count | Worker processes used for encoding (`1`–`1024`). |
| `--max-pixels N` | `PILLOWCASE_MAX_PIXELS` | `89478485` | Decompression-bomb pixel limit. |
| `-v`, `--verbose` | — | `false` | Log every processed file (`DEBUG`). |
| `-q`, `--quiet` | — | `false` | Suppress group lines and warnings; still prints summary. |
| `-V`, `--version` | — | — | Print version and exit. |

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Success. |
| `1` | At least one image failed to process/write. |
| `2` | Configuration or validation error (bad flag, YAML, template, collision, missing input). |
| `3` | Unexpected internal error. |

---

## Unsupported & non-image files

Files in `PILLOWCASE_INPUT` are classified by extension against Pillow's decoder registry:

- **Decodable images** — Processed normally.
- **Media Pillow cannot decode** (`.svg`, `.mp3`, `.mp4`, camera RAW `.cr2`/`.nef`/`.dng`/etc.) — Skipped with a `WARNING` on `stderr`. Never fails the build.
- **Everything else** (`.md`, `.txt`, `.DS_Store`, `.woff2`) — Skipped silently (`skipped` count).

A file with an image extension that cannot be decoded (e.g. a truncated or fake `.jpg`, or a decompression bomb above `2x` `max_pixels`) is also skipped with a warning regardless of `PILLOWCASE_CONTINUE_ON_ERROR`. Only failures *after* a successful decode (such as write errors) are governed by `continue_on_error`.

---

## How it works

1. **Plan (`pillowcase/planner.py`)** — Walks the input tree serially, probes image headers (including EXIF orientation) without decoding pixels, expands filename templates, enforces output-root containment, and checks all output paths for collisions before any work begins.
2. **Execute (`pillowcase/pipeline.py`)** — Dispatches self-contained `WorkItem`s across a `ProcessPoolExecutor` (or serially for 1 job / 1 file) to decode, transpose, resize, flatten alpha if needed, and encode.
3. **Report (`pillowcase/runner.py`)** — Aggregates per-filetype/profile byte deltas, emits grouped `INFO` logs to `stderr`, and prints the final `pillowcase:` summary to `stdout`.

---

## Development & Testing

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Unit & integration test suite
pytest

# End-to-end multi-stage Docker smoke test (requires Docker)
./tests/run.sh
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines and [SECURITY.md](SECURITY.md) for security reporting.

---

## License

[MIT](LICENSE)
