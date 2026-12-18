"""Optional, adapter-first metrics and headless observability package for Figma Flow."""
from __future__ import annotations

import importlib

_EXPORTS: dict[str, tuple[str, str]] = {
    'config_fingerprint': ('.config', 'config_fingerprint'),
    'default_config': ('.config', 'default_config'),
    'load_effective_config': ('.config', 'load_effective_config'),
    'save_config': ('.config', 'save_config'),
    'user_config_path': ('.config', 'user_config_path'),
    'validate_config': ('.config', 'validate_config'),
    'workspace_config_path': ('.config', 'workspace_config_path'),
    'MetricsHub': ('.hub', 'MetricsHub'),
    'default_registry': ('.hub', 'default_registry'),
    'MetricRecorder': ('.ports', 'MetricRecorder'),
    'NullRecorder': ('.ports', 'NullRecorder'),
    'PullAdapter': ('.ports', 'PullAdapter'),
    'PushSinkAdapter': ('.ports', 'PushSinkAdapter'),
    'SourceAdapter': ('.ports', 'SourceAdapter'),
    'AdapterRegistry': ('.registry', 'AdapterRegistry'),
    'PrivacyFilter': ('.registry', 'PrivacyFilter'),
    'load_schema': ('.registry', 'load_schema'),
    'SecretResolver': ('.secrets', 'SecretResolver'),
    'redact_value': ('.secrets', 'redact_value'),
    'emit_cli_source_event': ('.sources', 'emit_cli_source_event'),
    'MetricEvent': ('.types', 'MetricEvent'),
    'MetricSample': ('.types', 'MetricSample'),
    'MetricSnapshot': ('.types', 'MetricSnapshot'),
    'SendResult': ('.types', 'SendResult'),
    'SinkHealth': ('.types', 'SinkHealth'),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str):
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    module_name, attr_name = target
    value = getattr(importlib.import_module(module_name, __name__), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
