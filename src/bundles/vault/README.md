# AnvilGit Bundle: HashiCorp Vault

- **Slug**: `vault`
- **Category**: `security`
- **Protocols**: `https`, `kv2`
- **Auth Scheme**: `vault_token`
- **Supported Events**: `secret.rotated`, `lease.expired`
- **Config Prefix**: `ANVILGIT_BUNDLE_VAULT_`

All credentials are resolved from environment variables at runtime and redacted in diagnostics.
