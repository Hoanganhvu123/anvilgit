# AnvilGit Bundle: Firecracker MicroVM

- **Slug**: `firecracker_sandbox`
- **Category**: `sandbox`
- **Protocols**: `unix`, `vsock`
- **Auth Scheme**: `local_socket`
- **Supported Events**: `vm.booted`, `vm.destroyed`
- **Config Prefix**: `ANVILGIT_BUNDLE_FIRECRACKER_SANDBOX_`

All credentials are resolved from environment variables at runtime and redacted in diagnostics.
