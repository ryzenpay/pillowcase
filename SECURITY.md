# Security Policy

## Supported versions

Security fixes are applied to the latest release on `main` and published to `ghcr.io/ryzenpay/pillowcase:latest`.

| Version | Supported |
| ------- | --------- |
| `0.2.x` | Yes       |
| `< 0.2` | No        |

## Built-in security controls

Because `pillowcase` processes image files and user-provided YAML configs in CI/CD pipelines, it enforces several defenses by default:

- **Decompression-bomb protection**: Enforces `PILLOWCASE_MAX_PIXELS` (default `89,478,485`) during both header probing and pixel decoding.
- **Output containment**: Rejects filename templates containing path separators (`/`, `\`, `:`), `..`, or unknown/attribute-access format expressions, and verifies `resolved.is_relative_to(output_root)` to block symlink escapes.
- **Safe YAML parsing**: Uses `yaml.safe_load` exclusively.
- **Unprivileged container**: The Docker image runs as non-root user `pillow` (`uid 10001`).

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report them privately via [GitHub Security Advisories](https://github.com/ryzenpay/pillowcase/security/advisories/new) with:

- A clear description of the vulnerability and its impact.
- Minimal steps to reproduce (or a crafted input/config).
- Any suggested fix, if you have one.

We aim to acknowledge reports within 72 hours and coordinate a fix before public disclosure.
