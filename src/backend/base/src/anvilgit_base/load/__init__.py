"""AnvilGit domain package `load`: Declarative config, pipeline YAML, and bundle manifest loaders."""

from .contracts import LoadContract
from .exceptions import LoadError
from .types import LoadContext, LoadRecord

SUBMODULES: tuple[str, ...] = ("yaml_spec", "json_spec", "manifests", "env_bind", "includes", "defaults", "checks", "errors")

__all__ = [
    "LoadContext",
    "LoadContract",
    "LoadError",
    "LoadRecord",
    "SUBMODULES",
]
