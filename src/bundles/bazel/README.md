# AnvilGit Bundle: Bazel Remote

- **Slug**: `bazel`
- **Category**: `build`
- **Protocols**: `grpc`, `https`
- **Auth Scheme**: `mtls_cert`
- **Supported Events**: `action.cached`, `target.built`
- **Config Prefix**: `ANVILGIT_BUNDLE_BAZEL_`

All credentials are resolved from environment variables at runtime and redacted in diagnostics.
