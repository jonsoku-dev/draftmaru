"""Core MetricsHub: thread-safe aggregation, live gauges, fail-open per-sink dispatch, and doctor."""
from __future__ import annotations

from collections import deque
from contextlib import nullcontext
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import socket
import threading
import time
import uuid
from typing import Any, Callable

from .adapters import register_builtin_adapters
from .adapters.sink_jsonl import JsonlFileSinkAdapter
from .config import config_fingerprint, load_effective_config
from .journal import LocalJournalSink, owns_path
from . import local_context as context_projection
from .ports import PushSinkAdapter
from .registry import AdapterRegistry, PrivacyFilter, load_schema
from .secrets import SecretResolver, redact_value
from .sources import register_builtin_sources
from .types import MetricEvent, MetricSample, MetricSnapshot, SendResult, now_iso, now_unix_ns


# The implementation this process loaded, even if installation files change later.
LOADED_VERSION = json.loads((Path(__file__).resolve().parents[2] / 'plugin.json').read_bytes())['version']


def default_registry() -> AdapterRegistry:
    """Create a registry populated with all built-in Source, Pull, and Sink adapters."""
    schema = load_schema()
    registry = AdapterRegistry(schema)
    register_builtin_sources(registry)
    register_builtin_adapters(registry)
    return registry


def _label_key(labels: dict[str, str]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((str(k), str(v)) for k, v in labels.items()))


def _labels_from_key(key: tuple[tuple[str, str], ...]) -> dict[str, str]:
    return dict(key)


class _SinkWorker:
    """Independent bounded queue + background flush worker with circuit breaker."""

    def __init__(
        self,
        adapter: PushSinkAdapter,
        sink_cfg: dict[str, Any],
        hub: 'MetricsHub',
        *,
        max_queue_size: int,
        local_only: bool = False,
    ):
        self.adapter = adapter
        self.sink_cfg = dict(sink_cfg)
        self.sink_id = str(sink_cfg['id'])
        self.sink_type = str(sink_cfg['type'])
        self.hub = hub
        self.max_queue_size = max_queue_size
        self.batch_size = int(sink_cfg.get('batch_size', 50))
        self.flush_interval_sec = float(sink_cfg.get('flush_interval_sec', 15))
        self.max_retries = int(sink_cfg.get('max_retries', 2))
        raw_sources = sink_cfg.get('include_sources')
        self.include_sources: set[str] | None = set(raw_sources) if raw_sources is not None else None
        self.exclude_metrics: set[str] = set(sink_cfg.get('exclude_metrics') or [])
        self.local_only = local_only

        self._lock = threading.Lock()
        self._flush_lock = threading.Lock() if local_only else nullcontext()
        self._queue: deque[dict[str, Any]] = deque()
        self._wake = threading.Event()
        self._stop = threading.Event()

        self.sent_total = 0
        self.failed_total = 0
        self.dropped_total = 0
        self.consecutive_failures = 0
        self.circuit_open_until = 0.0
        self.last_error: str | None = None
        self.last_success_iso: str | None = None
        self.last_attempt_iso: str | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f'draftmaru-metrics-{self.sink_id}',
            daemon=True,
        )
        self._thread.start()

    def admits(self, source: str, metric_name: str) -> bool:
        if self.include_sources is not None and source not in self.include_sources:
            return False
        if metric_name in self.exclude_metrics:
            return False
        return True

    def _admitted(self, snapshot: MetricSnapshot) -> MetricSnapshot:
        specs = self.hub.schema['metrics']
        return replace(snapshot, **{
            kind: [row for row in getattr(snapshot, kind) if self.admits(specs[row['name']]['source'], row['name'])]
            for kind in ('counters', 'gauges', 'histograms')
        })

    def enqueue(self, item: dict[str, Any]) -> None:
        if not self.admits(str(item.get('source', '')), str(item.get('name', ''))):
            return
        dropped_count = 0
        with self._lock:
            while len(self._queue) >= self.max_queue_size:
                self._queue.popleft()
                self.dropped_total += 1
                dropped_count += 1
            self._queue.append(item)
            should_wake = len(self._queue) >= self.batch_size
        if not self.local_only:
            for _ in range(dropped_count):
                self.hub._record_internal_drop(self.sink_id)
        if should_wake:
            self._wake.set()

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self.flush_interval_sec)
            self._wake.clear()
            if not self.local_only:
                try:
                    self.hub.maybe_reload()  # Before a batch leaves the queue: new settings may replace this worker.
                except Exception:
                    continue  # Settings that cannot be read: the events wait until somebody repairs them.
            if self._stop.is_set():
                break
            self.flush_once()

    def flush_once(self, *, ignore_circuit: bool = False) -> SendResult | None:
        with self._flush_lock:
            if not ignore_circuit and time.monotonic() < self.circuit_open_until:
                return None
            if not self.local_only and self.hub._provenance.get('errors'):
                return None  # The events wait until somebody repairs the settings.
            with self._lock:
                batch: list[dict[str, Any]] = []
                while self._queue and len(batch) < self.batch_size:
                    batch.append(self._queue.popleft())
            if not batch and self.sink_cfg.get('mode') != 'snapshot':
                return None
            try:
                snapshot = None if self.local_only else self._admitted(self.hub.snapshot())
            except Exception:  # The snapshot reads the settings again, and they can hold a mistake.
                with self._lock:
                    self._queue.extendleft(reversed(batch))
                raise
            return self._deliver_with_retry(batch, snapshot)

    def _deliver_with_retry(self, batch: list[dict[str, Any]], snapshot: MetricSnapshot | None) -> SendResult:
        last_result = SendResult(ok=False, error='No delivery attempted', retryable=False)
        for attempt in range(self.max_retries + 1):
            last_result = self.adapter.send(batch, snapshot)
            if last_result.ok:
                break
            if not last_result.retryable or attempt >= self.max_retries:
                break
            backoff = min(2.0, 0.1 * (2 ** attempt))
            if self._stop.wait(backoff):
                break
        now_str = now_iso()
        with self._lock:
            self.last_attempt_iso = now_str
            if last_result.ok:
                self.sent_total += last_result.sent_count or len(batch)
                self.consecutive_failures = 0
                self.circuit_open_until = 0.0
                self.last_error = None
                self.last_success_iso = now_str
            else:
                self.failed_total += 1
                self.consecutive_failures += 1
                self.last_error = last_result.error or 'Delivery failed'
                if self.consecutive_failures >= 5:
                    self.circuit_open_until = time.monotonic() + 30.0
        if not self.local_only:
            self.hub._record_internal_export(self.sink_id, 'ok' if last_result.ok else 'error')
        return last_result

    def health(self) -> dict[str, Any]:
        with self._lock:
            return {
                'id': self.sink_id,
                'type': self.sink_type,
                'enabled': True,
                'queue_depth': len(self._queue),
                'sent_total': self.sent_total,
                'failed_total': self.failed_total,
                'dropped_total': self.dropped_total,
                'consecutive_failures': self.consecutive_failures,
                'circuit_open': time.monotonic() < self.circuit_open_until,
                'last_error': self.last_error,
                'last_success_iso': self.last_success_iso,
                'last_attempt_iso': self.last_attempt_iso,
            }

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread not in (None, threading.current_thread()):
            self._thread.join(timeout=1.0)
        try:
            self.adapter.close()
        except Exception:
            pass


class MetricsHub:
    """Central thread-safe metrics aggregator, pull renderer, and async push dispatcher."""

    def __init__(
        self,
        workspace_root: str | object = None,
        *,
        registry: AdapterRegistry | None = None,
        secret_resolver: SecretResolver | None = None,
        start_workers: bool = True,
    ):
        self.workspace_root = str(workspace_root) if workspace_root is not None else None
        self.registry = registry if registry is not None else default_registry()
        self.schema = self.registry.schema
        self.secret_resolver = secret_resolver if secret_resolver is not None else SecretResolver()
        self._start_workers = start_workers
        self._lock = threading.RLock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._histograms: dict[tuple[str, tuple[tuple[str, str], ...]], dict[str, Any]] = {}
        self._gauge_collectors: list[Callable[[], list[MetricSample]]] = []
        self._workers: dict[str, _SinkWorker] = {}
        self._journal_worker: _SinkWorker | None = None
        self._closed = False
        self._config_fp: tuple[Any, ...] | None = None
        self._config: dict[str, Any] = {}
        self._provenance: dict[str, Any] = {}
        self._privacy: PrivacyFilter = PrivacyFilter(self.schema)
        self._instance = uuid.uuid4().hex
        self.plugin_version = LOADED_VERSION
        self._salt = hashlib.sha256((self.workspace_root or 'global').encode('utf-8')).hexdigest()[:16]
        self.reload(force=True)

    def reload(self, *, force: bool = False) -> bool:
        """Reload global + workspace configs if changed on disk."""
        fp = config_fingerprint(self.workspace_root)
        with self._lock:
            if self._closed or (not force and fp == self._config_fp):
                return False
            cfg, prov = load_effective_config(self.workspace_root, schema=self.schema, registry=self.registry)
            if prov['errors'] and self._config:  # Keep the sinks with their waiting events until somebody repairs the settings.
                self._config, self._provenance, self._config_fp = cfg, prov, fp
                return True
            privacy_cfg = dict(cfg.get('privacy') or {})
            privacy = PrivacyFilter(self.schema, privacy_cfg, salt=self._salt)
            if privacy.include_host_tag and 'host' not in privacy.static_tags:
                privacy.static_tags['host'] = socket.gethostname()[:privacy.max_label_len]

            old_workers = []
            new_workers: dict[str, _SinkWorker] = {}
            max_q = int(self.schema['limits']['maxQueueSize'])
            if cfg['enabled'] and self.workspace_root and os.name == 'posix':
                if self._journal_worker is None:
                    journal = LocalJournalSink(self.workspace_root, self.schema, self.plugin_version)
                    self._journal_worker = _SinkWorker(
                        journal, journal.sink_config, self, max_queue_size=max_q, local_only=True,
                    )
                    if self._start_workers:
                        self._journal_worker.start()
            elif self._journal_worker is not None:
                old_workers.append(self._journal_worker)
                self._journal_worker = None

            if prov['export_enabled']:
                for sink_cfg in cfg.get('sinks') or []:
                    if not sink_cfg.get('enabled', True):
                        continue
                    try:
                        enriched = dict(sink_cfg)
                        if self.workspace_root:
                            enriched['_workspace_root'] = self.workspace_root
                        current = self._workers.get(sink_cfg['id'])
                        if (current is not None and current.sink_cfg == enriched
                                and (current._thread is None or current._thread.is_alive())):
                            new_workers[current.sink_id] = current
                            continue
                        adapter = self._create_sink(enriched)
                        worker = _SinkWorker(adapter, enriched, self, max_queue_size=max_q)
                        if self._start_workers:
                            worker.start()
                        new_workers[worker.sink_id] = worker
                    except Exception as exc:
                        prov.setdefault('sink_errors', []).append({
                            'id': sink_cfg.get('id'),
                            'error': redact_value(exc),
                        })

            self._config = cfg
            self._provenance = prov
            new_mode = privacy.mode != self._privacy.mode
            if new_mode:
                self._relabel_unlocked(privacy)
            for sink_id, worker in self._workers.items():
                if new_workers.get(sink_id) is not worker:
                    old_workers.append(worker)
                if sink_id in new_workers:
                    self._requeue_unlocked(worker, new_workers[sink_id], privacy if new_mode else None)
            self._privacy = privacy
            self._workers = new_workers
            self._config_fp = fp

        for worker in old_workers:
            worker.close()
        return True

    def _requeue_unlocked(self, old: _SinkWorker, new: _SinkWorker, privacy: PrivacyFilter | None) -> None:
        """Queue the waiting events again under the new settings. PRIVACY is given when its mode changed."""
        with old._lock:
            waiting = list(old._queue)
            old._queue.clear()
        for item in waiting:
            if not self._provenance['export_sources'].get(item['source']):
                continue
            if privacy is not None:
                labels = privacy.filter_labels(item['name'], item['labels']) if item['name'] in self.schema['metrics'] else {}
                item = {**item, 'labels': labels, 'attributes': privacy.filter_attributes(item['attributes'])}
            new.enqueue(item)

    def _relabel_unlocked(self, privacy: PrivacyFilter) -> None:
        """Apply a new privacy mode to the stored values and add up those that now have the same labels."""
        def relabel(key: tuple[str, tuple[tuple[str, str], ...]]) -> tuple[str, tuple[tuple[str, str], ...]]:
            return key[0], _label_key(privacy.filter_labels(key[0], _labels_from_key(key[1])))

        counters: dict[Any, float] = {}
        for key, value in self._counters.items():
            counters[relabel(key)] = counters.get(relabel(key), 0.0) + value
        histograms: dict[Any, dict[str, Any]] = {}
        for key, entry in self._histograms.items():
            total = histograms.setdefault(relabel(key), entry)
            if total is not entry:
                total['sum'] += entry['sum']
                total['count'] += entry['count']
                total['counts'] = [a + b for a, b in zip(total['counts'], entry['counts'], strict=True)]
        self._counters, self._histograms = counters, histograms
        self._gauges = {relabel(key): value for key, value in self._gauges.items()}

    def maybe_reload(self) -> None:
        if config_fingerprint(self.workspace_root) != self._config_fp:
            self.reload(force=False)

    def _create_sink(self, config: dict[str, Any]) -> PushSinkAdapter:
        adapter = self.registry.create_sink(config, secret_resolver=self.secret_resolver)
        if (self.workspace_root and isinstance(adapter, JsonlFileSinkAdapter)
                and owns_path(self.workspace_root, adapter._resolved_path())):
            adapter.close()
            raise ValueError('Configured JSONL sinks require a path outside the local metrics journal')
        return adapter

    def is_enabled(self) -> bool:
        self.maybe_reload()
        with self._lock:
            return bool(self._config.get('enabled'))

    def source_enabled(self, source_id: str) -> bool:
        self.maybe_reload()
        with self._lock:
            return self._source_enabled_unlocked(source_id)

    def _source_enabled_unlocked(self, source_id: str) -> bool:
        return bool(self._config['enabled'] and self._config['sources'].get(source_id))

    def is_pull_enabled(self, format_id: str) -> bool:
        self.maybe_reload()
        with self._lock:
            if not self._provenance['export_enabled']:
                return False
            pull = self._config.get('pull') or {}
            return bool(pull.get('enabled') and format_id in (pull.get('formats') or []))

    def pull_auth_config(self) -> tuple[str, str | None]:
        self.maybe_reload()
        with self._lock:
            pull = self._config.get('pull') or {}
            return str(pull.get('auth', 'control-token')), pull.get('bearer_secret')

    def register_gauge_collector(self, collector: Callable[[], list[MetricSample]]) -> None:
        with self._lock:
            self._gauge_collectors.append(collector)

    def _record_internal_export(self, sink_id: str, status: str) -> None:
        with self._lock:
            key = ('draftmaru_metrics_export_total', (('sink', sink_id), ('status', status)))
            self._counters[key] = self._counters.get(key, 0.0) + 1.0

    def _record_internal_drop(self, sink_id: str) -> None:
        with self._lock:
            key = ('draftmaru_metrics_queue_dropped_total', (('sink', sink_id),))
            self._counters[key] = self._counters.get(key, 0.0) + 1.0

    def _store_sample_unlocked(self, sample: MetricSample) -> MetricSample | None:
        spec = self.schema['metrics'].get(sample.name)
        if not spec:
            return None
        clean_labels = self._privacy.filter_labels(sample.name, sample.labels)
        lkey = _label_key(clean_labels)
        mkey = (sample.name, lkey)
        kind = spec['type']
        if kind == 'counter':
            self._counters[mkey] = self._counters.get(mkey, 0.0) + float(sample.value)
        elif kind == 'gauge':
            self._gauges[mkey] = float(sample.value)
        elif kind == 'histogram':
            bounds = tuple(float(b) for b in spec.get('buckets') or [])
            entry = self._histograms.get(mkey)
            if entry is None:
                entry = {'bounds': bounds, 'counts': [0] * (len(bounds) + 1), 'sum': 0.0, 'count': 0}
                self._histograms[mkey] = entry
            val = float(sample.value)
            entry['sum'] += val
            entry['count'] += 1
            for idx, bound in enumerate(bounds):
                if val <= bound:
                    entry['counts'][idx] += 1
            entry['counts'][-1] += 1
        return MetricSample(
            name=sample.name,
            kind=kind,
            value=float(sample.value),
            labels=clean_labels,
            source=sample.source,
            timestamp_ns=sample.timestamp_ns,
        )

    def inc(self, name: str, value: float = 1.0, labels: dict[str, str] | None = None, *, source: str = 'operations') -> None:
        self._record_sample(MetricSample(name=name, kind='counter', value=value, labels=labels or {}, source=source))

    def set_gauge(self, name: str, value: float, labels: dict[str, str] | None = None, *, source: str = 'operations') -> None:
        self._record_sample(MetricSample(name=name, kind='gauge', value=value, labels=labels or {}, source=source))

    def observe(self, name: str, value: float, labels: dict[str, str] | None = None, *, source: str = 'operations') -> None:
        self._record_sample(MetricSample(name=name, kind='histogram', value=value, labels=labels or {}, source=source))

    def _enqueue_local_unlocked(self, sample: MetricSample, *, context=None) -> bool:
        worker = self._journal_worker
        if worker is not None:
            event = worker.adapter.event(sample, context=context)
            if event is not None:
                worker.enqueue(event)
                return True
        return False

    def emit_local_event(self, name: str, labels: dict[str, str], *, source: str = 'quality') -> None:
        """Record a local-only diagnostic counter observation with closed label vocabularies."""
        self.maybe_reload()
        with self._lock:
            if self._source_enabled_unlocked(source):
                self._enqueue_local_unlocked(MetricSample(name=name, kind='counter', value=1.0, labels=labels, source=source))

    def _record_sample(self, sample: MetricSample) -> None:
        self.maybe_reload()
        with self._lock:
            if not self._source_enabled_unlocked(sample.source):
                return
            self._enqueue_local_unlocked(sample)
            if not self._provenance['export_sources'].get(sample.source):
                return
            stored = self._store_sample_unlocked(sample)
            if stored:
                event = MetricEvent(name=stored.name, source=stored.source, kind=sample.kind, value=stored.value,
                                    labels=stored.labels, timestamp_ns=stored.timestamp_ns).to_dict()
                for worker in self._workers.values():
                    worker.enqueue(event)

    def record_source(self, source_id: str, payload: dict[str, Any], *, local_context=None) -> int:
        if not self.source_enabled(source_id):
            return 0
        adapter = self.registry.get_source(source_id)
        if adapter is None:
            return 0
        samples, events = adapter.normalize(payload)
        if local_context is not None:
            local_context = context_projection.project(local_context)
        stored_count = 0
        with self._lock:
            if not self._source_enabled_unlocked(source_id):
                return 0
            export = self._provenance['export_sources'].get(source_id)
            for sample in samples:
                context = local_context if sample.name == 'draftmaru_operations_total' else None
                journalled = self._enqueue_local_unlocked(sample, context=context)
                stored = export and self._store_sample_unlocked(sample) is not None
                if journalled or stored:
                    stored_count += 1
            if not export:
                return stored_count
            filtered_events: list[dict[str, Any]] = []
            for event in events:
                clean_labels = self._privacy.filter_labels(event.name, event.labels) if event.name in self.schema['metrics'] else {}
                clean_attrs = self._privacy.filter_attributes(event.attributes)
                filtered_events.append(MetricEvent(
                    name=event.name,
                    source=event.source,
                    kind=event.kind,
                    value=event.value,
                    labels=clean_labels,
                    attributes=clean_attrs,
                    timestamp_ns=event.timestamp_ns,
                ).to_dict())
            for item in filtered_events:
                for worker in self._workers.values():
                    worker.enqueue(item)
        return stored_count

    def snapshot(self) -> MetricSnapshot:
        """Return a thread-safe point-in-time MetricSnapshot including live gauges."""
        self.maybe_reload()
        with self._lock:
            ts = now_unix_ns()  # the instant the counters below were read; interval reports border on it
            collectors = list(self._gauge_collectors)
            sources = dict(self._provenance['export_sources'])
            privacy = self._privacy
            counters = [
                {'name': name, 'labels': _labels_from_key(lkey), 'value': val}
                for (name, lkey), val in sorted(self._counters.items())
            ]
            gauges_map = dict(self._gauges)
            histograms = []
            for (name, lkey), entry in sorted(self._histograms.items()):
                buckets = [
                    [bound, entry['counts'][idx]]
                    for idx, bound in enumerate(entry['bounds'])
                ]
                buckets.append(['+Inf', entry['counts'][-1]])
                histograms.append({
                    'name': name,
                    'labels': _labels_from_key(lkey),
                    'count': entry['count'],
                    'sum': entry['sum'],
                    'buckets': buckets,
                })
            workers = list(self._workers.values())

        # Evaluate dynamic live gauges outside hub lock to prevent lock ordering issues.
        dynamic_samples: list[MetricSample] = []
        for collector in collectors:
            try:
                dynamic_samples.extend(collector())
            except Exception:
                pass
        for sample in dynamic_samples:
            if sample.name in self.schema['metrics']:
                try:
                    clean_labels = privacy.filter_labels(sample.name, sample.labels)
                    gauges_map[(sample.name, _label_key(clean_labels))] = float(sample.value)
                except ValueError:
                    pass

        gauges = [
            {'name': name, 'labels': _labels_from_key(lkey), 'value': val}
            for (name, lkey), val in sorted(gauges_map.items())
        ]
        sink_health = [worker.health() for worker in workers]
        return MetricSnapshot(
            schema=self.schema['snapshotSchema'],
            generated_at_iso=now_iso(ts),
            generated_at_ns=ts,
            privacy_mode=privacy.mode,
            sources=sources,
            counters=counters,
            gauges=gauges,
            histograms=histograms,
            sink_health=sink_health,
            static_tags=dict(privacy.static_tags),
            instance=self._instance,
            plugin_version=self.plugin_version,
        )

    def render_pull(self, format_id: str) -> tuple[str, bytes]:
        """Render the current snapshot using the registered PullAdapter."""
        adapter = self.registry.create_pull(format_id)
        snap = self.snapshot()
        return adapter.content_type, adapter.render(snap, schema=self.schema)

    def flush_all(self, *, limit: float | None = None) -> dict[str, SendResult | None]:
        """Drain the local journal, then all sink queues. After LIMIT seconds, leave out the sinks that did not finish."""
        try:
            self.maybe_reload()
        except Exception:
            pass  # `serve` drains here when it stops, also after a mistake in the settings.
        with self._lock:
            workers = list(self._workers.items())
            journal = self._journal_worker
        if journal is not None:
            self._drain_worker(journal)
        if limit is None:
            return {sink_id: self._drain_worker(worker) for sink_id, worker in workers}
        results: dict[str, SendResult | None] = {}
        threads = [threading.Thread(target=lambda sink_id=sink_id, worker=worker: results.update({sink_id: self._drain_worker(worker)}),
                                    daemon=True) for sink_id, worker in workers]
        for thread in threads:
            thread.start()
        end = time.monotonic() + limit
        for thread in threads:
            thread.join(max(0.0, end - time.monotonic()))
        return dict(results)

    @staticmethod
    def _drain_worker(worker: _SinkWorker) -> SendResult | None:
        last: SendResult | None = None
        while True:
            result = worker.flush_once(ignore_circuit=True)
            if result is None:
                return last
            last = result
            with worker._lock:
                if not result.ok or not worker._queue:
                    return result

    def test_sink(self, sink_id: str, *, dry_run: bool = False) -> dict[str, Any]:
        """Validate and optionally send a single synthetic probe item to one configured sink."""
        self.maybe_reload()
        with self._lock:
            sinks = list(self._config.get('sinks') or [])
            privacy = self._privacy
        sink_cfg = next((row for row in sinks if row.get('id') == sink_id), None)
        if sink_cfg is None:
            raise ValueError(f'Unknown sink id: {sink_id}')
        enriched = dict(sink_cfg)
        if self.workspace_root:
            enriched['_workspace_root'] = self.workspace_root
        adapter = self._create_sink(enriched)
        secret_status = self.secret_resolver.inspect_refs(sink_cfg)
        probe_event = MetricEvent(
            name='draftmaru_operations_total',
            source='operations',
            kind='counter',
            value=1.0,
            labels=privacy.filter_labels('draftmaru_operations_total', {'task_kind': 'discover', 'operation': 'read', 'state': 'ok'}),
            attributes={'probe': True},
        ).to_dict()
        snapshot = self.snapshot()
        try:
            if dry_run:
                return {
                    'sink_id': sink_id,
                    'type': adapter.sink_type,
                    'dry_run': True,
                    'ok': all(ref['present'] for ref in secret_status),
                    'healthcheck': adapter.healthcheck(),
                    'secret_refs': secret_status,
                    'sample_item': probe_event,
                }
            result = adapter.send([probe_event], snapshot)
            return {
                'sink_id': sink_id,
                'type': adapter.sink_type,
                'dry_run': False,
                'ok': result.ok,
                'status_code': result.status_code,
                'sent_count': result.sent_count,
                'latency_ms': round(result.latency_ms, 2) if result.latency_ms is not None else None,
                'error': result.error,
                'healthcheck': adapter.healthcheck(),
                'secret_refs': secret_status,
            }
        finally:
            adapter.close()

    def doctor_report(self, *, live_state: dict[str, Any] | None = None, server_online: bool = True) -> dict[str, Any]:
        """Build a headless diagnostic report without revealing secrets."""
        self.maybe_reload()
        snap = self.snapshot()
        with self._lock:
            cfg = dict(self._config)
            prov = dict(self._provenance)
            workers = dict(self._workers)

        secret_refs = self.secret_resolver.inspect_refs(cfg)
        sink_rows = []
        for row in cfg.get('sinks') or []:
            sid = row.get('id')
            worker = workers.get(sid)
            enriched = dict(row)
            if self.workspace_root:
                enriched['_workspace_root'] = self.workspace_root
            hc: dict[str, Any] = {'sink_id': sid, 'type': row.get('type')}
            try:
                temp_adapter = self._create_sink(enriched)
                try:
                    hc = temp_adapter.healthcheck()
                finally:
                    temp_adapter.close()
            except Exception as exc:
                hc['validation_error'] = redact_value(exc)
            sink_rows.append({
                'id': sid,
                'type': row.get('type'),
                'enabled': bool(row.get('enabled', True)),
                'healthcheck': hc,
                'runtime': worker.health() if worker else None,
            })

        recommendations: list[str] = []
        if prov['errors']:
            recommendations.append('Repair the metrics settings file in provenance.errors. Nothing is recorded or sent until then.')
        elif not cfg.get('enabled'):
            recommendations.append('Enable metrics with: figma_control.py metrics enable --workspace <WORKSPACE>')
        if not server_online:
            recommendations.append('Start the local relay server with: figma_control.py serve --workspace <WORKSPACE>')
        for ref in secret_refs:
            if not ref['present']:
                recommendations.append(f"Provide missing {ref['kind']} secret reference: {ref['ref']}")
        if live_state and not live_state.get('plugin_online'):
            recommendations.append('Reopen the registered Draftmaru plugin once in Figma Desktop to resume polling.')

        return {
            'schema': self.schema['doctorSchema'],
            'generated_at': now_iso(),
            'server_online': server_online,
            'enabled': bool(cfg.get('enabled')),
            'provenance': prov,
            'privacy': {
                'scope_labels': cfg.get('privacy', {}).get('scope_labels', 'strict'),
                'include_host_tag': cfg.get('privacy', {}).get('include_host_tag', False),
                'static_tag_keys': sorted((cfg.get('privacy', {}).get('static_tags') or {}).keys()),
            },
            'sources': dict(cfg.get('sources') or {}),
            'pull': {
                'enabled': bool(prov['export_enabled'] and cfg['pull']['enabled']),
                'auth': cfg.get('pull', {}).get('auth', 'control-token'),
                'formats': list(cfg.get('pull', {}).get('formats') or []),
            },
            'secret_refs': secret_refs,
            'sinks': sink_rows,
            'live_state': live_state or {},
            'gauges': snap.gauges,
            'recommendations': recommendations,
        }

    def close(self) -> None:
        with self._lock:
            self._closed = True  # A worker that still runs must not start new ones for changed settings.
            workers = list(self._workers.values())
            self._workers = {}
            if self._journal_worker is not None:
                workers.append(self._journal_worker)
                self._journal_worker = None
        for worker in workers:
            worker.close()
