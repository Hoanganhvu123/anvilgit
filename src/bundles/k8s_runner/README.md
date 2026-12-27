# AnvilGit Bundle: Kubernetes Runner

- **Slug**: `k8s_runner`
- **Category**: `sandbox`
- **Protocols**: `https`, `k8s`
- **Auth Scheme**: `service_account`
- **Supported Events**: `pod.scheduled`, `pod.completed`
- **Config Prefix**: `ANVILGIT_BUNDLE_K8S_RUNNER_`

All credentials are resolved from environment variables at runtime and redacted in diagnostics.
