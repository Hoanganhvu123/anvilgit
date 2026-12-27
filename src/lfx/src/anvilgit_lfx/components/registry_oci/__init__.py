"""RegistryOci components: OCI container image manifest nodes."""

NODES: tuple[str, ...] = ("manifest_parse", "digest_verify", "layer_index", "tag_mutate", "sbom_attach", "cosign_check", "gc_untagged", "push_manifest")
