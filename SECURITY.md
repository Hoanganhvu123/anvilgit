# Security Policy

## Supported Versions

| Version | Security Support |
|---|---|
| `3.0.x` | Supported (active flagship release) |
| `2.0.x` | Security fixes only |
| `1.0.x` | End of life — upgrade to `3.0.x` |

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report suspected vulnerabilities privately via **GitHub Security Advisories** (`Security -> Advisories -> Report a vulnerability`) on `https://github.com/Hoanganhvu123/anvilgit` with:
1. Affected component, route, or protocol surface (e.g., Git Smart HTTP, Git LFS, Actions/CI parser, MCP Hub, Auth/CORS, Audit Chain).
2. Minimal reproduction steps or proof-of-concept request.
3. Expected vs. observed impact.

We acknowledge valid security reports within **48 hours** and coordinate disclosure once a fix is verified and released.

## Security Architecture Guarantees

AnvilGit enforces defense-in-depth controls tested on every CI run:

- **SSRF Isolation (`HTTP 400`)**: Blocks RFC-1918, loopback (`127.0.0.1`, `[::1]`, `0.0.0.0`, `localhost`), link-local / cloud metadata (`169.254.169.254`), integer/hex IP obfuscations (`2130706433`, `0x7f000001`), and non-HTTP schemes (`file://`, `gopher://`, `ftp://`, `dict://`, `ldap://`, `ldaps://`) across webhooks, repository mirrors, `.gitlab-ci.yml` remote `include:`, `.github/workflows` definitions, and all `100` MCP tools.
- **Path Traversal Prevention (`HTTP 400`)**: Raw-path + decoded-path validation blocks `..`, `%2e%2e`, `%2f`, `%5c`, backslashes, and malformed SHA-256 OIDs across `/git/{org}/{repo}.git/*` Smart HTTP and Git LFS endpoints.
- **ReDoS Guard (`HTTP 400`)**: Semantic AST code search rejects catastrophic nested quantifiers (`/(a+)+$/`, `regex:([a-z]+)*$`) before evaluation.
- **Outermost CORS + Credential Enforcement**: `CORSMiddleware` is mounted outermost so `401` rejections on invalid/revoked Bearer JWTs or `X-API-Key` credentials behave predictably across all 5 HTTP verbs (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`).
- **Tamper-Evident Immutable Audit Logs**: `audit_logs` rejects all `PATCH`, `PUT`, and `DELETE` mutations with `HTTP 403` and validates every record against a continuous SHA-256 hash chain + Merkle root.
- **OWASP Export Safety**: CSV exports neutralize formula-injection prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`).
- **Zero `shell=True`**: All Git subprocess invocations use strict argument lists without shell interpolation.
- **Production Deployment Hygiene**: Always set a strong unique `ANVILGIT_JWT_SECRET` (minimum 32 random bytes), PostgreSQL password, and MinIO credentials via environment variables before exposing AnvilGit on a network.
