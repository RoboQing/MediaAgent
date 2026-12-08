"""Host-side helpers behind the local collect-mounts and path-sample commands, which run without a Service.

Their output is the evidence that suggest_mounts and verify_path_sample consume. Interfaces import them from here
so that path handling stays below the application layer. Relies on no Service attribute.
"""

from ..paths.topology import collect_mounts, sample_signature

__all__ = ["collect_mounts", "sample_signature"]
