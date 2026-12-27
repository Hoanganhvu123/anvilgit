# AnvilGit Bundle: Gitleaks

- **Slug**: `gitleaks`
- **Category**: `security`
- **Protocols**: `local`, `sarif`
- **Auth Scheme**: `local_socket`
- **Supported Events**: `secret.detected`, `push.blocked`
- **Config Prefix**: `ANVILGIT_BUNDLE_GITLEAKS_`

All credentials are resolved from environment variables at runtime and redacted in diagnostics.
