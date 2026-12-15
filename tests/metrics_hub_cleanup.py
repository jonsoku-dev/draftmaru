"""Shared cleanup helper for figma_control MetricsHub instances in tests."""
from pathlib import Path
import sys

_TOOLS = str(Path(__file__).resolve().parents[1] / 'tools')
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
import figma_control as control


def close_metrics_hub(workspace_root, *, flush=False):
    """Remove and close the cached MetricsHub for workspace_root, joining its worker threads."""
    key = str(Path(workspace_root).resolve())
    with control.METRICS_HUBS_LOCK:
        hub = control.METRICS_HUBS.pop(key, None)
    if hub is not None:
        try:
            if flush:
                hub.flush_all()
        finally:
            hub.close()
    return hub


def register_metrics_hub_cleanup(test_case, workspace_root, *, flush=False):
    """Register close_metrics_hub via addCleanup (must be called AFTER temp dir cleanup)."""
    test_case.addCleanup(close_metrics_hub, workspace_root, flush=flush)
