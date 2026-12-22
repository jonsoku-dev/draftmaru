"""Built-in optional Pull and Push Sink adapters."""
from __future__ import annotations

import json
import time
from typing import Any

import runtime_limits

from ..secrets import redact_value
from ..types import SendResult


def format_number(value: float | int) -> str:
    if isinstance(value, int) or float(value).is_integer():
        return str(int(value))
    return f'{float(value):.6g}'


def post_json_sink(
    sink: Any,
    payload: Any,
    sent_count: int,
    *,
    method: str = 'POST',
    default_timeout: float,
) -> SendResult:
    import http.client
    import urllib.error
    import urllib.request

    from .. import feedback

    started = time.monotonic()
    try:
        headers = sink.secret_resolver.resolve_headers(sink.sink_config.get('headers'))
    except ValueError as exc:
        return SendResult(
            ok=False,
            sent_count=0,
            error=redact_value(exc),
            latency_ms=(time.monotonic() - started) * 1000,
            retryable=False,
        )
    headers.setdefault('Content-Type', 'application/json')
    body = json.dumps(payload, ensure_ascii=True, allow_nan=False).encode('utf-8')
    request = urllib.request.Request(sink.sink_config['url'], data=body, headers=headers, method=method)
    timeout = float(sink.sink_config.get('timeout_sec', default_timeout))
    try:
        # A redirect would hand the configured API key to another host.
        opener = feedback._opener(vars(feedback), feedback._no_redirect())
        with opener.open(request, timeout=timeout) as response:
            status = int(getattr(response, 'status', 200))
            response.read(runtime_limits.NETWORK['maxErrorResponseBytes'])
            return SendResult(
                ok=200 <= status < 300,
                sent_count=sent_count,
                status_code=status,
                error=None if 200 <= status < 300 else f'HTTP {status}',
                latency_ms=(time.monotonic() - started) * 1000,
                retryable=status >= 500 or status == 429,
            )
    except urllib.error.HTTPError as exc:
        return SendResult(
            ok=False,
            sent_count=0,
            status_code=int(exc.code),
            error=f'HTTP {exc.code}',
            latency_ms=(time.monotonic() - started) * 1000,
            retryable=exc.code >= 500 or exc.code == 429,
        )
    except (OSError, http.client.HTTPException, ValueError) as exc:
        rejected = isinstance(exc, ValueError)  # http.client quotes the header value, which can hold a secret.
        return SendResult(
            ok=False,
            sent_count=0,
            error='Invalid sink URL or header value' if rejected else redact_value(exc),
            latency_ms=(time.monotonic() - started) * 1000,
            retryable=not rejected,
        )


from .pull_json import JsonPullAdapter
from .pull_prometheus import PrometheusPullAdapter
from .sink_http_json import HttpJsonSinkAdapter
from .sink_jsonl import JsonlFileSinkAdapter
from .sink_otlp_http import OtlpHttpSinkAdapter
from .sink_statsd import StatsdUdpSinkAdapter


def register_builtin_adapters(registry) -> None:
    """Register all built-in PullAdapter and PushSinkAdapter implementations."""
    registry.register_pull(PrometheusPullAdapter)
    registry.register_pull(JsonPullAdapter)
    registry.register_sink(HttpJsonSinkAdapter)
    registry.register_sink(OtlpHttpSinkAdapter)
    registry.register_sink(JsonlFileSinkAdapter)
    registry.register_sink(StatsdUdpSinkAdapter)


__all__ = [
    'PrometheusPullAdapter',
    'JsonPullAdapter',
    'HttpJsonSinkAdapter',
    'OtlpHttpSinkAdapter',
    'JsonlFileSinkAdapter',
    'StatsdUdpSinkAdapter',
    'register_builtin_adapters',
]
