# AnvilGit Bundle: PostgreSQL

- **Slug**: `postgres`
- **Category**: `data`
- **Protocols**: `sql`, `tcp`
- **Auth Scheme**: `db_uri`
- **Supported Events**: `migration.applied`, `pool.saturated`
- **Config Prefix**: `ANVILGIT_BUNDLE_POSTGRES_`

All credentials are resolved from environment variables at runtime and redacted in diagnostics.
