"""Metrics settings, sinks and commands: what each one refuses, sends and reports."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import shlex
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import figma_control
import metrics
import private_io
from metrics import cli, feedback
from metrics.adapters import OtlpHttpSinkAdapter
from metrics.adapters.sink_statsd import format_statsd_line
from metrics.config import config_fingerprint
from metrics.ports import PullAdapter, PushSinkAdapter, SourceAdapter
from metrics.registry import AdapterRegistry, PrivacyFilter, load_schema
from metrics.types import MetricSample, MetricSnapshot, SendResult

SCHEMA = load_schema()
CONFIG = SCHEMA['configSchema']
OPERATION = {'event': 'operation_terminal', 'task_kind': 'discover', 'operation': 'read', 'state': 'ok'}
EVENT = {'name': 'draftmaru_operations_total', 'kind': 'counter', 'value': 1.0, 'source': 'operations', 'labels': {'state': 'ok'}}


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.received.append(json.loads(body))
        status = self.server.statuses.pop(0) if self.server.statuses else 200
        self.send_response(status)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        body = self.server.reply
        self.send_response(self.server.statuses.pop(0) if self.server.statuses else 200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class MetricsCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()
        self.root = self.dir / 'workspace'
        self.root.mkdir(mode=0o700)
        environment = patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.dir / 'xdg')})
        environment.start()
        self.addCleanup(environment.stop)

    def receiver(self, *statuses, reply=b'{}'):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
        server.received, server.statuses, server.reply = [], list(statuses), reply
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.url = f'http://127.0.0.1:{server.server_port}/ingest'
        return server

    def hub(self, *, registry=None, start_workers=False, **config):
        metrics.save_config(metrics.workspace_config_path(self.root), {'schema': CONFIG, 'enabled': True, **config}, registry=registry)
        hub = metrics.MetricsHub(self.root, registry=registry or metrics.default_registry(), start_workers=start_workers)
        self.addCleanup(hub.close)
        return hub

    def sink_threads(self, sink_id):
        return [thread for thread in threading.enumerate() if thread.name == f'draftmaru-metrics-{sink_id}']

    def wait_for(self, done):
        end = time.monotonic() + 10
        while not done():
            self.assertLess(time.monotonic(), end, 'Nothing happened in 10 seconds')
            time.sleep(0.01)

    def sink(self, **config):
        sink = metrics.default_registry().create_sink({'id': 'sink', **config})
        self.addCleanup(sink.close)
        return sink

    def cli(self, *arguments):
        parser = argparse.ArgumentParser()
        cli.register_metrics_subparser(parser.add_subparsers(dest='command'))
        with redirect_stdout(StringIO()) as printed:
            code, output = cli.run_metrics_cli(parser.parse_args(['metrics', *map(str, arguments)]))
        return code, printed.getvalue() + output


class ConfigTests(MetricsCase):
    def test_each_wrong_setting_is_named(self):
        def sink(**values):
            return {'sinks': [{'id': 'a', 'type': 'http-json', **values}]}

        for change, message in (
                ({'extra': 1}, 'Unknown metrics config keys: extra'), ({'schema': 'other'}, f'schema must be {CONFIG}'), ({'enabled': 1}, '"enabled" must be a boolean'),
                ({'privacy': {'other': 1}}, 'Invalid privacy section'), ({'privacy': {'scope_labels': 'open'}}, 'Invalid privacy.scope_labels'), ({'privacy': {'include_host_tag': 'yes'}}, 'include_host_tag must be a boolean'),
                ({'privacy': {'static_tags': {f't{n}': 1 for n in range(17)}}}, 'Invalid privacy.static_tags'), ({'privacy': {'static_tags': {'bad key': 1}}}, "Invalid static tag 'bad key'"), ({'privacy': {'static_tags': {'team': []}}}, "Invalid static tag 'team'"),
                ({'sources': {'other': True}}, 'Unknown source'), ({'sources': {'quality': 1}}, "Source toggle 'quality' must be a boolean"),
                ({'pull': {'other': 1}}, 'Invalid pull section'), ({'pull': {'enabled': 1}}, 'pull.enabled must be a boolean'), ({'pull': {'auth': 'open'}}, "Invalid pull.auth mode: 'open'"),
                ({'pull': {'auth': 'bearer-secret'}}, 'requires pull.bearer_secret'), ({'pull': {'formats': []}}, 'Invalid pull.formats'), ({'pull': {'formats': ['json', 'json']}}, 'Invalid pull.formats'),
                ({'sinks': {}}, 'sinks'), ({'sinks': ['a']}, 'must be an object with a valid id'), (sink(id='bad id'), "Invalid sink id: 'bad id'"), (sink(type='smtp'), "Unsupported sink type: 'smtp'"),
                (sink(enabled=1), 'Sink a enabled must be boolean'), (sink(include_sources=['other']), 'include_sources contains unknown source'), (sink(exclude_metrics=['']), 'exclude_metrics must be a list'),
                (sink(batch_size=0), 'batch_size out of range'), (sink(flush_interval_sec=0), 'flush_interval_sec out of range'), (sink(timeout_sec=True), 'timeout_sec out of range'), (sink(max_retries=6), 'max_retries out of range')):
            with self.subTest(message=message, change=change), self.assertRaisesRegex(ValueError, message.replace('.', r'\.')):
                metrics.validate_config({'schema': CONFIG, **change})
        with self.assertRaisesRegex(ValueError, 'must be a JSON object'):
            metrics.validate_config([])
        saved = metrics.validate_config({'schema': CONFIG, 'privacy': {'static_tags': {'team': 7, 'long': 'x' * 200}}, 'sinks': [{'id': 'a', 'type': 'http-json'}, {'id': 'a', 'type': 'statsd-udp'}]})
        self.assertEqual(saved['privacy']['static_tags'], {'team': '7', 'long': 'x' * 128})
        self.assertEqual(saved['sinks'], [{'id': 'a', 'type': 'statsd-udp'}])

    def test_each_wrong_sink_setting_is_named(self):
        local = {'url': 'http://127.0.0.1/x'}
        for kind, values, message in (
                ('http-json', {}, 'requires a non-empty url'), ('http-json', {'url': 'ftp://host/x'}, 'must use http:// or https://'), ('http-json', {'url': 'https://user:pass@host/x'}, 'Do not embed credentials'), ('http-json', {'url': 'http://127.0.0.1:port/x'}, 'valid host and port'),
                ('http-json', {**local, 'allow_insecure_http': 1}, 'allow_insecure_http must be a boolean'), ('http-json', {**local, 'method': 'GET'}, 'Unsupported HTTP sink method: GET'), ('http-json', {**local, 'mode': 'all'}, 'Unsupported HTTP sink mode: all'), ('http-json', {**local, 'headers': {'X': 1}}, 'string-to-string'),
                ('http-json', {**local, 'payload_mapping': {'other': 1}}, 'only admits envelope and fields'), ('http-json', {**local, 'payload_mapping': {'envelope': ''}}, 'envelope must be a non-empty string'), ('http-json', {**local, 'payload_mapping': {'fields': []}}, 'fields must be an object'),
                ('otlp-http', {**local, 'allow_insecure_http': 1}, 'allow_insecure_http must be a boolean'), ('otlp-http', {**local, 'headers': ['X']}, 'string-to-string'),
                ('jsonl-file', {'path': ' '}, 'requires a non-empty path'), ('jsonl-file', {'path': 'x', 'max_bytes': 1}, 'max_bytes must be between'), ('jsonl-file', {'path': 'x', 'max_files': 21}, 'max_files must be between 1 and 20'),
                ('statsd-udp', {'host': 'a b'}, 'valid non-empty host'), ('statsd-udp', {'port': 0}, 'port must be an integer'), ('statsd-udp', {'prefix': 'a b'}, 'prefix may contain only'), ('statsd-udp', {'dogstatsd_tags': 1}, 'dogstatsd_tags must be a boolean'), ('statsd-udp', {'max_packet_bytes': 1}, 'max_packet_bytes must be between 256')):
            with self.subTest(kind=kind, values=values), self.assertRaisesRegex(ValueError, message):
                self.sink(type=kind, **values)

    def test_a_linked_settings_file_changes_the_fingerprint(self):
        path = metrics.workspace_config_path(self.root)
        self.assertEqual(config_fingerprint(self.root)[1], ('missing',))
        path.parent.mkdir(exist_ok=True)
        path.symlink_to(self.dir / 'elsewhere.json')
        self.assertEqual(config_fingerprint(self.root)[1], ('symlink', str(path)))
        self.assertEqual(len(config_fingerprint()), 1)


class RegistryTests(MetricsCase):
    def test_adapters_need_a_name_and_unknown_names_are_refused(self):
        registry = AdapterRegistry(SCHEMA)
        for call, message in ((lambda: registry.register_source(SourceAdapter()), 'source_id'), (lambda: registry.register_pull(PullAdapter), 'format_id'), (lambda: registry.register_sink(PushSinkAdapter), 'sink_type'),
                              (lambda: registry.create_pull('xml'), 'Unsupported pull format adapter: xml'), (lambda: registry.create_sink({'type': 'smtp'}), 'Unsupported push sink adapter: smtp')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                call()

    def test_schema_file_must_be_the_metrics_schema(self):
        path = self.dir / 'schema.json'
        path.write_text(json.dumps({**SCHEMA, 'version': 7}), encoding='utf-8')
        self.assertEqual(load_schema(path)['version'], 7)
        path.write_text('{"schema": "other"}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Unsupported metrics schema file'):
            load_schema(path)

    def test_privacy_filter_keeps_only_declared_and_scoped_values(self):
        for config, message in (({'scope_labels': 'open'}, 'Unsupported privacy mode'), ({'static_tags': ['a']}, 'static_tags must be an object'), ({'static_tags': {f't{n}': 1 for n in range(17)}}, 'exceeds schema limit'), ({'static_tags': {'a b': 1}}, "Invalid static tag name: 'a b'")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                PrivacyFilter(SCHEMA, config)
        scoped, strict = PrivacyFilter(SCHEMA, {'scope_labels': 'scoped'}), PrivacyFilter(SCHEMA)
        with self.assertRaisesRegex(ValueError, 'Unregistered metric name: other'):
            scoped.filter_labels('other', {})
        labels = {'state': 'ok\nnow', 'operation': None, 7: 'x', 'other': 'x', 'page_id': '1:2', 'task_key': ' '}
        self.assertEqual(scoped.filter_labels('draftmaru_operations_total', labels), {'state': 'ok now', 'page_id': '1:2'})
        attributes = {'probe': True, 'note': 'a\tb', 'bad key': 1, 'nested': {}, 'user_id': 'u1', 'file_key': None}
        self.assertEqual(scoped.filter_attributes(attributes), {'probe': True, 'note': 'a b', 'user_id': 'u1'})
        self.assertEqual(strict.filter_attributes(attributes), {'probe': True, 'note': 'a b'})
        self.assertEqual(strict.filter_attributes('text'), {})

class SinkTests(MetricsCase):
    SNAPSHOT = MetricSnapshot(
        schema=SCHEMA['snapshotSchema'], generated_at_ns=1_800_000_000_000_000_000, generated_at_iso='2027-01-15T08:00:00Z', privacy_mode='strict', sources={}, sink_health=[], static_tags={'team': 'a|b'},
        counters=[], gauges=[{'name': 'draftmaru_plugin_online', 'labels': {}, 'value': 0.5}], histograms=[])

    def test_http_sink_sends_the_mapping_and_the_chosen_mode(self):
        server = self.receiver()
        fields = {'event': '{{name}}', 'text': 'state {{labels}}', 'nested': {'list': ['{{value}}', 7]}}
        sink = self.sink(type='http-json', url=server.url, payload_mapping={'envelope': 'events', 'fields': fields})
        self.assertTrue(sink.send([EVENT], self.SNAPSHOT).ok)
        self.assertEqual(server.received[0]['events'][0]['event'], EVENT['name'])
        self.assertEqual(server.received[0]['events'][0]['nested'], {'list': [1.0, 7]})
        self.assertIn('ok', server.received[0]['events'][0]['text'])
        self.assertEqual(server.received[0]['snapshot']['gauges'], self.SNAPSHOT.gauges)
        for mode, mapping, keys in (('events', {'envelope': 'events'}, {'events'}), ('snapshot', {'envelope': 'events'}, {'snapshot'}),
                                    ('events', None, {'schema', 'sent_at', 'static_tags', 'items'}), ('snapshot', None, {'schema', 'sent_at', 'static_tags', 'snapshot'})):
            with self.subTest(mode=mode, mapping=mapping):
                self.assertEqual(set(self.sink(type='http-json', url=server.url, mode=mode, payload_mapping=mapping).build_payload([EVENT], self.SNAPSHOT)), keys)
        sink = self.sink(type='http-json', url=server.url, payload_mapping={'envelope': 'events'})
        self.assertEqual(sink.build_payload([EVENT], None), {'events': [EVENT]})

    def test_http_sink_reports_failures_without_raising(self):
        broken = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(broken.close)

        def garbage():
            connection, _ = broken.accept()
            with connection:
                connection.recv(65536)
                connection.sendall(b'not http\r\n\r\n')

        thread = threading.Thread(target=garbage, daemon=True)
        thread.start()
        result = self.sink(type='http-json', url=f'http://127.0.0.1:{broken.getsockname()[1]}/x').send([EVENT])
        thread.join(5)
        self.assertEqual((result.ok, result.sent_count, result.retryable), (False, 0, True))
        server = self.receiver(500, 400)
        sink = self.sink(type='http-json', url=server.url)
        self.assertEqual([(row.ok, row.status_code, row.retryable) for row in (sink.send([EVENT]), sink.send([EVENT]))], [(False, 500, True), (False, 400, False)])
        with patch.dict(os.environ, {'METRICS_SECRET': 'private\nvalue'}):
            for reference, retryable in (('${METRICS_ABSENT}', False), ('${METRICS_SECRET}', False)):
                result = self.sink(type='http-json', url=server.url, headers={'X-Key': reference}).send([EVENT])
                self.assertEqual((result.ok, result.retryable), (False, retryable))
                self.assertNotIn('private', result.error)
        self.assertEqual(len(server.received), 2)

    def test_prometheus_gets_valid_label_names_for_every_tag_that_the_settings_accept(self):
        hub = self.hub(privacy={'static_tags': {'cost-center': '7', '1st.team': 'a', 'cost_center': '8'}})
        hub.set_gauge('draftmaru_active_operation_age_seconds', 1, {'state': 'ok'})
        self.assertIn('{_1st_team="a",cost_center="8",state="ok"} 1', hub.render_pull('prometheus')[1].decode())

    def test_text_formats_keep_every_digit_of_a_value(self):
        hub = self.hub()
        hub.observe('draftmaru_operation_e2e_ms', 1234567.891)
        self.assertIn('draftmaru_operation_e2e_ms_sum 1234567.891\n', hub.render_pull('prometheus')[1].decode())
        self.assertEqual(format_statsd_line({**EVENT, 'value': 1234567.891, 'labels': {}}), 'draftmaru_operations_total:1234567.891|c')

    def test_otlp_sink_encodes_gauges_and_events_without_a_snapshot(self):
        server = self.receiver()
        sink = self.sink(type='otlp-http', url=server.url)
        sink.send([], self.SNAPSHOT)
        sink.send([EVENT, {**EVENT, 'value': 2}])
        gauge, event = (body['resourceMetrics'][0]['scopeMetrics'][0]['metrics'][0] for body in server.received)
        self.assertEqual((gauge['name'], gauge['gauge']['dataPoints'][0]['asDouble']), ('draftmaru_plugin_online', 0.5))
        self.assertEqual([point['asInt'] for point in event['gauge']['dataPoints']], ['1', '2'])
        self.assertEqual(sink.healthcheck(), {'sink_id': 'sink', 'type': 'otlp-http', 'url': server.url})

    def test_statsd_sink_splits_packets_and_falls_back_to_gauges(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(listener.close)
        listener.bind(('127.0.0.1', 0))
        listener.settimeout(5)
        sink = self.sink(type='statsd-udp', port=listener.getsockname()[1], max_packet_bytes=256)
        self.assertEqual(sink.send([EVENT] * 8).sent_count, 8)
        packets = [listener.recv(4096) for _ in range(2)]
        self.assertEqual([len(packet) <= 256 for packet in packets], [True, True])
        self.assertEqual(b'\n'.join(packets).split(b'\n'), [b'draftmaru_operations_total:1|c|#state:ok'] * 8)
        self.assertEqual(sink.send([], self.SNAPSHOT).sent_count, 1)
        self.assertEqual(listener.recv(4096), b'draftmaru_plugin_online:0.5|g|#team:a_b')
        self.assertEqual((sink.send([]).ok, sink.send([]).sent_count), (True, 0))
        plain = self.sink(type='statsd-udp', port=listener.getsockname()[1], dogstatsd_tags=False)
        plain.send([EVENT])
        self.assertEqual(listener.recv(4096), b'draftmaru_operations_total:1|c')
        never_seen = {'name': 'draftmaru_plugin_last_seen_age_seconds', 'kind': 'gauge', 'value': -1.0}
        plain.send([never_seen])
        self.assertEqual(listener.recv(4096), b'draftmaru_plugin_last_seen_age_seconds:0|g\ndraftmaru_plugin_last_seen_age_seconds:-1|g')
        sink.send([never_seen])
        self.assertEqual(listener.recv(4096), b'draftmaru_plugin_last_seen_age_seconds:-1|g')
        result = self.sink(type='statsd-udp', host='256.256.256.256.invalid', port=9).send([EVENT])
        self.assertEqual((result.ok, result.retryable), (False, True))

    def test_jsonl_sink_writes_a_snapshot_and_refuses_a_link(self):
        sink = self.sink(type='jsonl-file', path='$WORKSPACE/metrics.jsonl', _workspace_root=str(self.root))
        self.assertEqual(sink.send([], self.SNAPSHOT).sent_count, 1)
        target = self.root / 'metrics.jsonl'
        self.assertEqual(json.loads(target.read_text())['kind'], 'snapshot')
        self.assertEqual((sink.send([]).ok, len(target.read_text().splitlines())), (True, 1))
        self.assertEqual(sink.healthcheck()['max_files'], 3)
        target.rename(self.root / 'kept.jsonl')
        target.symlink_to(self.root / 'kept.jsonl')
        result = sink.send([EVENT])
        self.assertEqual((result.ok, result.error), (False, 'Refusing symlink jsonl-file target'))
        self.assertEqual(len((self.root / 'kept.jsonl').read_text().splitlines()), 1)

    def test_a_file_that_ends_in_a_cut_row_gets_the_next_batch_on_its_own_lines(self):
        path = self.dir / 'metrics.jsonl'
        path.write_text('{"name": "a"}\n{"name": "b')  # What a full disk leaves of a batch.
        sink = self.sink(type='jsonl-file', path=str(path))
        self.assertTrue(sink.send([{'name': 'c'}]).ok)
        self.assertTrue(sink.send([{'name': 'd'}]).ok)
        self.assertEqual(path.read_text().splitlines(), ['{"name": "a"}', '{"name": "b', '{"name": "c"}', '{"name": "d"}'])


class HubTests(MetricsCase):
    def test_worker_retries_then_reports_and_survives_a_broken_adapter(self):
        sent = []

        class Flaky(PushSinkAdapter):
            sink_type = 'flaky'

            def send(self, items, snapshot=None):
                sent.append(len(items))
                return SendResult(ok=len(sent) == 2, sent_count=len(items), error='busy', retryable=True)

            def close(self):
                raise RuntimeError('already gone')

        registry = metrics.default_registry()
        registry.register_sink(Flaky)
        hub = self.hub(registry=registry, sinks=[
            {'id': 'flaky', 'type': 'flaky', 'max_retries': 1, 'exclude_metrics': ['draftmaru_plugin_online']}, {'id': 'off', 'type': 'flaky', 'enabled': False}])
        hub.set_gauge('draftmaru_plugin_online', 1)
        hub.flush_all()
        self.assertEqual(sent, [])
        hub.record_source('operations', {'task_kind': 'discover', 'operation': 'read', 'state': 'ok'})
        hub.inc('draftmaru_operations_total', labels={'task_kind': 'discover', 'operation': 'read', 'state': 'ok'})
        hub.flush_all()
        self.assertEqual(len(sent), 2)
        health = {row['id']: row for row in hub.doctor_report()['sinks']}
        self.assertEqual((health['flaky']['runtime']['sent_total'], health['flaky']['runtime']['failed_total']), (sent[0], 0))
        self.assertFalse(health['off']['enabled'])
        self.assertEqual(PushSinkAdapter.healthcheck(Flaky({'id': 'x', 'type': 'flaky'})), {'sink_id': 'x', 'type': 'flaky'})

    def test_a_snapshot_holds_only_the_metrics_that_the_sink_admits(self):
        server = self.receiver()
        route = {'url': server.url, 'include_sources': ['quality'], 'exclude_metrics': ['draftmaru_quality_issues_total']}
        hub = self.hub(sources={'operations': True, 'quality': True}, sinks=[{'id': 'rest', 'type': 'http-json', **route}, {'id': 'otlp', 'type': 'otlp-http', **route}])
        hub.set_gauge('draftmaru_plugin_online', 1)
        hub.record_source('operations', {'event': 'operation_terminal', 'task_kind': 'discover', 'operation': 'read', 'state': 'ok', 'e2e_ms': 42})
        hub.record_source('quality', {'passed': False, 'strict': False, 'errors': 1, 'warnings': 0})
        self.assertEqual(len(hub.snapshot().histograms), 1)
        hub.flush_all()
        rest, otlp = server.received
        self.assertEqual([[row['name'] for row in rest['snapshot'][kind]] for kind in ('counters', 'gauges', 'histograms')], [['draftmaru_quality_checks_total'], [], []])
        self.assertEqual([row['name'] for row in otlp['resourceMetrics'][0]['scopeMetrics'][0]['metrics']], ['draftmaru_quality_checks_total'])

    def test_a_stricter_privacy_mode_also_covers_the_values_that_are_already_stored(self):
        hub = self.hub(sources={'operations': True}, privacy={'scope_labels': 'scoped'})
        for key in ('FileOne', 'FileTwo'):
            hub.record_source('operations', {'event': 'operation_terminal', 'task_kind': 'discover', 'operation': 'read', 'state': 'ok', 'e2e_ms': 42, 'file_key': key})
            hub.set_gauge('draftmaru_uncertain_operations', 3, {'file_key': key})
        self.assertIn(b'FileOne', hub.render_pull('json')[1])
        config = json.loads(metrics.workspace_config_path(self.root).read_text())
        metrics.save_config(metrics.workspace_config_path(self.root), {**config, 'privacy': {'scope_labels': 'strict'}})
        body = hub.render_pull('json')[1]
        self.assertNotIn(b'File', body)
        snapshot = json.loads(body)
        self.assertEqual([(row['name'], row['value']) for row in snapshot['counters']], [('draftmaru_operations_total', 2)])
        self.assertEqual([row['value'] for row in snapshot['gauges']], [3])
        self.assertEqual([(row['count'], row['sum'], row['buckets'][-1]) for row in snapshot['histograms']], [(2, 84, ['+Inf', 2])])

    def test_events_that_wait_for_a_sink_survive_a_change_of_the_settings(self):
        old, new = self.receiver(), self.receiver()
        row = {'type': 'http-json', 'mode': 'events'}
        config = {'schema': CONFIG, 'enabled': True, 'privacy': {'scope_labels': 'scoped'}, 'sources': {'operations': True, 'quality': True, 'workspace': True},
                  'sinks': [{**row, 'id': 'same', 'url': old.url}, {**row, 'id': 'moved', 'url': old.url}]}
        hub = self.hub(**config)
        hub.record_source('operations', {'event': 'operation_terminal', 'task_kind': 'discover', 'operation': 'read', 'state': 'ok', 'file_key': 'FileOne'})
        hub.record_source('quality', {'passed': True, 'strict': False, 'errors': 0, 'warnings': 0})
        # A source that is off now sends nothing more, and a stricter privacy mode covers the events that wait.
        config['sources'] = {'operations': True, 'quality': False, 'workspace': False}
        config['privacy'] = {'scope_labels': 'strict'}
        config['sinks'][1]['url'] = new.url
        metrics.save_config(metrics.workspace_config_path(self.root), config)
        hub.flush_all()
        for server in (old, new):
            events = [event for body in server.received for event in body['items']]
            self.assertEqual({event['source'] for event in events}, {'operations'})
            self.assertNotIn('FileOne', json.dumps(events))

    def test_a_settings_file_that_cannot_be_read_does_not_turn_recording_on(self):
        path, stopped = metrics.workspace_config_path(self.root), {'schema': CONFIG, 'enabled': False}
        for name, content, mode in (('mode', stopped, 0o644), ('key', {**stopped, 'note': 1}, 0o600), ('json', None, 0o600)):
            with self.subTest(name=name):
                hub = self.hub(enabled=False)
                private_io.atomic_write_json(path, content)
                path.chmod(mode)
                if content is None:
                    path.write_text('{"enabled": false,}')
                fresh = metrics.MetricsHub(self.root, start_workers=False)
                self.addCleanup(fresh.close)
                for current in (hub, fresh):
                    self.assertEqual(current.record_source('operations', OPERATION), 0)
                    current.flush_all()
                    report = current.doctor_report()
                    self.assertEqual((report['enabled'], len(report['provenance']['errors'])), (False, 1))
                    self.assertIn('Repair the metrics settings', report['recommendations'][0])
                self.assertFalse((self.root / 'metrics-local/events.jsonl').exists())

    def test_a_readable_layer_does_not_replace_a_stop_in_a_layer_that_cannot_be_read(self):
        self.hub(sources={'operations': True}, pull={'enabled': True})
        path = metrics.user_config_path()
        metrics.save_config(path, {'schema': CONFIG, 'enabled': False})
        path.chmod(0o644)
        config, provenance = metrics.load_effective_config(self.root)
        self.assertEqual((config['enabled'], provenance['export_enabled']), (False, False))

    def test_a_sink_goes_on_after_a_mistake_in_the_settings_is_repaired(self):
        path = metrics.workspace_config_path(self.root)
        for mistake in ({'privacy': {'scope_labels': ['strict']}}, {'pull': {'auth': []}}):
            with self.subTest(mistake=mistake):
                server = self.receiver()
                hub = self.hub(start_workers=True, sinks=[{'id': 'rest', 'type': 'http-json', 'mode': 'events', 'url': server.url, 'batch_size': 2, 'flush_interval_sec': 1}])
                config, tried = json.loads(path.read_text()), threading.Event()

                def reload(hub=hub, tried=tried, **options):
                    try:
                        return metrics.MetricsHub.reload(hub, **options)
                    finally:
                        tried.set()

                hub.record_source('operations', OPERATION)
                with patch.object(hub, 'reload', reload):
                    private_io.atomic_write_json(path, {**config, **mistake})
                    self.assertTrue(tried.wait(10))
                private_io.atomic_write_json(path, config)
                hub.record_source('operations', OPERATION)
                self.wait_for(lambda server=server: sum(len(body['items']) for body in server.received) == 2)

    def test_the_waiting_events_stay_while_a_settings_file_cannot_be_read(self):
        path = metrics.workspace_config_path(self.root)
        for mistake in ('{"schema": ', {'enabled': 'yes'}, {'note': 1}, {'sinks': [{'id': 'rest', 'type': 'http-json', 'batch_size': 5000}]}):
            with self.subTest(mistake=mistake):
                server = self.receiver()
                hub = self.hub(sinks=[{'id': 'rest', 'type': 'http-json', 'mode': 'events', 'url': server.url}])
                config = json.loads(path.read_text())
                hub.record_source('operations', OPERATION)
                if isinstance(mistake, str):
                    path.write_text(mistake)
                else:
                    private_io.atomic_write_json(path, {**config, **mistake})
                self.assertEqual(hub.record_source('operations', OPERATION), 0)
                self.assertEqual(hub.flush_all(), {'rest': None})
                self.assertEqual((len(hub.doctor_report()['provenance']['errors']), server.received), (1, []))
                private_io.atomic_write_json(path, config)
                hub.record_source('operations', OPERATION)
                self.assertTrue(hub.flush_all()['rest'].ok)
                self.assertEqual(sum(len(body['items']) for body in server.received), 2)

    def test_a_flush_during_a_mistake_in_the_settings_saves_the_journal_and_keeps_the_events(self):
        server, path = self.receiver(), metrics.workspace_config_path(self.root)
        hub = self.hub(sinks=[{'id': 'rest', 'type': 'http-json', 'mode': 'events', 'url': server.url}])
        config = json.loads(path.read_text())
        hub.record_source('operations', OPERATION)
        private_io.atomic_write_json(path, {**config, 'pull': {'auth': []}})
        with patch.object(threading, 'excepthook'):
            self.assertEqual(hub.flush_all(limit=5), {})  # As `serve` does when it stops.
        self.assertIn('draftmaru_operations_total', (self.root / 'metrics-local/events.jsonl').read_text())
        private_io.atomic_write_json(path, config)
        self.assertTrue(hub.flush_all()['rest'].ok)
        self.assertEqual(len(server.received[0]['items']), 1)

    def test_a_change_of_the_settings_starts_a_sink_again_whose_adapter_failed(self):
        sent = []

        class Broken(PushSinkAdapter):
            sink_type = 'broken'

            def send(self, items, snapshot=None):
                sent.append(len(items))
                if len(sent) == 1:
                    raise RuntimeError('broken')
                return SendResult(ok=True, sent_count=len(items))

        registry = metrics.default_registry()
        registry.register_sink(Broken)
        config = {'schema': CONFIG, 'enabled': True, 'sinks': [{'id': 'broken', 'type': 'broken', 'batch_size': 1}]}
        with patch.object(threading, 'excepthook'):
            hub = self.hub(registry=registry, start_workers=True, **config)
            hub.record_source('operations', OPERATION)
            self.wait_for(lambda: sent and not self.sink_threads('broken'))
        metrics.save_config(metrics.workspace_config_path(self.root), {**config, 'sources': {'quality': False}}, registry=registry)
        hub.record_source('operations', OPERATION)
        self.wait_for(lambda: len(sent) == 2)

    def test_a_closed_hub_starts_no_sink_for_settings_that_changed(self):
        config = {'schema': CONFIG, 'enabled': True, 'sinks': [{'id': 'closed', 'type': 'statsd-udp'}]}
        hub = self.hub(start_workers=True, **config)
        config['sinks'][0]['prefix'] = 'other'
        metrics.save_config(metrics.workspace_config_path(self.root), config)
        hub.close()
        self.assertEqual(self.sink_threads('closed'), [])
        self.assertEqual(hub.flush_all(), {})

    def test_host_tag_failed_collectors_and_missing_secrets_are_visible(self):
        hub = self.hub(privacy={'include_host_tag': True}, sinks=[{'id': 'remote', 'type': 'http-json', 'url': 'https://metrics.example/x', 'headers': {'Authorization': 'Bearer ${METRICS_ABSENT}'}}])

        def broken():
            raise RuntimeError('collector failed')

        hub.register_gauge_collector(broken)
        hub.register_gauge_collector(lambda: [MetricSample(name='draftmaru_plugin_online', kind='gauge', value=1.0), MetricSample(name='unknown', kind='gauge', value=1.0)])
        snapshot = hub.snapshot()
        self.assertEqual(snapshot.static_tags['host'], socket.gethostname()[:128])
        self.assertIn(('draftmaru_plugin_online', 1.0), [(row['name'], row['value']) for row in snapshot.gauges])
        self.assertNotIn('unknown', [row['name'] for row in snapshot.gauges])
        self.assertIn('Provide missing env secret reference: METRICS_ABSENT', ' '.join(hub.doctor_report()['recommendations']))
        self.assertFalse(hub.reload())
        with self.assertRaisesRegex(ValueError, 'Unknown sink id: other'):
            hub.test_sink('other')

    def test_an_unreadable_secret_file_is_a_failed_delivery_and_the_sink_goes_on(self):
        server, path = self.receiver(), self.dir / 'token'
        path.write_text('value')
        path.chmod(0o200)
        hub = self.hub(sinks=[{'id': 'rest', 'type': 'http-json', 'url': server.url, 'headers': {'Authorization': f'file:{path}'}}])
        hub.inc('draftmaru_operations_total')
        result = hub.flush_all()['rest']
        self.assertEqual((result.ok, result.error), (False, 'Secret file cannot be read: Permission denied'))
        self.assertEqual(hub.doctor_report()['sinks'][0]['runtime']['last_error'], result.error)
        path.chmod(0o600)
        hub.inc('draftmaru_operations_total')
        self.assertTrue(hub.flush_all()['rest'].ok)

    def test_private_secret_files(self):
        path = self.dir / 'token'
        path.write_text('value\n')
        sink = self.sink(type='http-json', url='https://metrics.example/x')
        path.chmod(0o644)
        for prepare, message in ((lambda: None, 'owner-only permissions'), (lambda: (path.chmod(0o600), path.write_text('x' * 20000)), 'exceeds 16 KiB'), (path.unlink, 'existing regular file')):
            prepare()
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                sink.secret_resolver.resolve(f'file:{path}')
        self.assertFalse(sink.secret_resolver.inspect_refs({'headers': {'X': f'file:{path}'}})[0]['present'])
        with self.assertRaisesRegex(ValueError, 'must be a string'):
            sink.secret_resolver.resolve(7)


class CommandTests(MetricsCase):
    def config(self):
        return json.loads(metrics.workspace_config_path(self.root).read_text())

    def assertRefused(self, message, *arguments):
        code, output = self.cli(*arguments)
        self.assertEqual((code, list(json.loads(output))), (2, ['error']))
        self.assertIn(message, output)

    def test_a_refused_setting_is_named(self):
        for arguments, message in ((('add-sink', '--id', 'x', '--type', 'jsonl-file'), 'requires a non-empty path'), (('add-sink', '--id', 'my sink', '--type', 'statsd-udp'), "Invalid sink id: 'my sink'"),
                                   (('add-sink', '--id', 'x', '--type', 'http-json', '--mapping-json', '{bad'), '--mapping-json is not valid JSON'),
                                   (('remove-sink', '--id', 'typo'), 'Unknown sink id: typo'), (('test', '--sink', 'typo'), 'Unknown sink id: typo')):
            with self.subTest(message=message):
                self.assertRefused(message, *arguments, '--workspace', self.root)

    def test_add_sink_stores_every_option_and_prints_no_address(self):
        code, output = self.cli('add-sink', '--workspace', self.root, '--id', 'rest', '--type', 'http-json', '--url', 'http://metrics.example/x', '--allow-insecure-http', '--method', 'PUT', '--mode', 'events', '--timeout', '2', '--max-retries', '1',
                                '--include-source', 'quality', '--exclude-metric', 'draftmaru_plugin_online', '--mapping-json', '{"envelope": "events"}')
        self.assertEqual(code, 0)
        self.assertNotIn('metrics.example', output)
        self.assertEqual(self.config()['sinks'], [{'id': 'rest', 'type': 'http-json', 'enabled': True, 'url': 'http://metrics.example/x', 'method': 'PUT', 'mode': 'events', 'timeout_sec': 2.0, 'max_retries': 1,
                                                   'include_sources': ['quality'], 'exclude_metrics': ['draftmaru_plugin_online'], 'payload_mapping': {'envelope': 'events'}, 'allow_insecure_http': True, 'headers': {}}])
        self.cli('add-sink', '--workspace', self.root, '--id', 'file', '--type', 'jsonl-file', '--path', self.dir / 'out.jsonl', '--max-bytes', '65536', '--max-files', '2')
        self.assertEqual({key: self.config()['sinks'][1][key] for key in ('path', 'max_bytes', 'max_files')}, {'path': str(self.dir / 'out.jsonl'), 'max_bytes': 65536, 'max_files': 2})

    def test_the_commands_of_the_guide_send_what_the_receiver_asks_for(self):
        guide = (Path(__file__).resolve().parents[1] / 'docs/guide.md').read_text().replace('\\\n', ' ')
        for line in guide.splitlines():
            _, tool, command = line.partition('tools/figma_control.py metrics ')
            if tool and command.split()[0] in ('init', 'enable', 'set-source', 'add-sink'):
                self.assertEqual(self.cli(*shlex.split(command.replace('WORKSPACE', str(self.root))))[0], 0, line)
        exported = metrics.load_effective_config(self.root)[1]['export_sources']
        for sink in self.config()['sinks']:
            self.assertEqual([name for name in sink.get('include_sources', []) if not exported[name]], [])

    def test_pull_and_privacy_commands_store_secrets_without_printing_them(self):
        code, output = self.cli('set-pull', '--workspace', self.root, '--auth', 'bearer-secret', '--bearer-secret', '${PULL_TOKEN}')
        self.assertEqual((code, 'PULL_TOKEN' in output), (0, False))
        self.assertEqual(self.config()['pull'], {'auth': 'bearer-secret', 'bearer_secret': '${PULL_TOKEN}'})
        self.cli('set-privacy', '--workspace', self.root, '--include-host-tag', 'true', '--tag', 'team=design')
        self.assertEqual(self.config()['privacy'], {'include_host_tag': True, 'static_tags': {'team': 'design'}})
        self.assertRefused('pass --force', 'init', '--workspace', self.root)
        self.cli('init', '--workspace', self.root, '--force')
        self.assertEqual(self.config(), {'schema': CONFIG})

    def test_commands_refuse_unclear_input(self):
        for arguments, message in ((('set-pull', '--workspace', 'x', '--enabled', 'maybe'), 'Expected true or false'), (('set-privacy', '--workspace', 'x', '--tag', 'team'), 'Expected KEY=VALUE')):
            errors = StringIO()
            with self.subTest(message=message), redirect_stderr(errors), self.assertRaises(SystemExit):
                self.cli(*arguments)
            self.assertIn(message, errors.getvalue())
        for arguments, message in ((('enable',), 'Specify --workspace PATH or --global'), (('watch', '--workspace', self.root, '--interval', '0'), 'Watch interval'), (('watch', '--workspace', self.root, '--count', '0'), 'Watch count')):
            with self.subTest(message=message):
                self.assertRefused(message, *arguments)
        path = metrics.workspace_config_path(self.root)
        path.parent.mkdir(exist_ok=True)
        for text, mode, message in (('{"enabled"', 0o600, 'not valid JSON: Expecting'), ('[]', 0o200, 'Cannot read or write the metrics settings'), ('[]', 0o600, 'not a JSON object')):
            path.write_text(text)
            path.chmod(mode)
            with self.subTest(message=message):
                self.assertRefused(message, 'enable', '--workspace', self.root)
        path.rename(self.dir / 'real.json')
        path.symlink_to(self.dir / 'real.json')
        self.assertRefused('symlink', 'enable', '--workspace', self.root)
        self.assertEqual((self.dir / 'real.json').read_text(), '[]')

    def test_offline_commands_answer_from_the_files(self):
        self.cli('set-pull', '--workspace', self.root, '--enabled', 'true', '--format', 'json')
        self.assertEqual(json.loads(self.cli('snapshot', '--workspace', self.root)[1])['schema'], SCHEMA['snapshotSchema'])
        code, output = self.cli('watch', '--workspace', self.root, '--until-ready')
        self.assertEqual((code, json.loads(output)['server_online']), (2, False))
        self.assertEqual(self.cli('flush', '--workspace', self.root)[0], 2)

    def test_an_interrupted_watch_has_printed_its_samples(self):
        printed = StringIO()
        with patch.object(cli.time, 'sleep', side_effect=[None, KeyboardInterrupt]), redirect_stdout(printed), \
                self.assertRaises(KeyboardInterrupt):
            figma_control.main(['metrics', 'watch', '--workspace', str(self.root), '--count', '30'])
        self.assertEqual([json.loads(line)['sample'] for line in printed.getvalue().splitlines()], [1, 2])

    def test_a_snapshot_is_not_empty_when_the_running_server_refuses_to_answer(self):
        server = self.receiver(404, reply=b'{"error": "Metrics pull endpoint is disabled"}')
        with patch.object(cli.local_endpoint, 'read_endpoint', return_value=(server.server_port, 'fixture-token')):
            code, output = self.cli('snapshot', '--workspace', self.root)
        self.assertEqual(code, 2)
        self.assertIn('metrics set-pull --enabled true --auth control-token --format prometheus --format json', json.loads(output)['error'])

    def test_a_running_server_that_answers_badly_is_reported(self):
        for status, reply, message in ((404, b'{}', 'need metrics enabled with JSON pull'), (200, b'<html>', 'unreadable metrics snapshot'), (200, b'[]', 'unexpected schema'),
                                       (200, json.dumps({'schema': SCHEMA['snapshotSchema'], 'instance': 'a' * 32, 'plugin_version': '1.0.0', 'generated_at_ns': 1, 'counters': [{'name': 'draftmaru_operations_total', 'value': [1]}]}).encode(), 'Unexpected local metrics data'),
                                       (200, json.dumps({'schema': SCHEMA['snapshotSchema'], 'instance': 'a' * 32, 'plugin_version': '1.0.0', 'generated_at_ns': 1, 'counters': [7]}).encode(), 'Unexpected local metrics data')):
            server = self.receiver(status, reply=reply)
            with self.subTest(message=message), patch.object(cli.local_endpoint, 'read_endpoint', return_value=(server.server_port, 'fixture-token')):
                code, output = self.cli('feedback-start', '--workspace', self.root, '--out', self.dir / 'start.json')
                self.assertEqual(code, 2)
                self.assertIn(message, json.loads(output)['error'])
        server = self.receiver(503)
        with patch.object(cli.local_endpoint, 'read_endpoint', return_value=(server.server_port, 'fixture-token')):
            self.assertEqual(self.cli('flush', '--workspace', self.root), (2, ''))
        self.assertFalse((self.dir / 'start.json').exists())

    def test_report_commands_name_unusable_files_and_times(self):
        code, output = self.cli('improve', '--workspace', self.root, '--end-exclusive', 'yesterday')
        self.assertEqual((code, 'UTC timestamp for --end-exclusive' in output), (2, True))
        (self.dir / 'file').write_text('x')
        server = self.receiver(reply=json.dumps({'schema': SCHEMA['snapshotSchema'], 'instance': 'a' * 32, 'plugin_version': '1.0.0', 'generated_at_ns': 1}).encode())
        with patch.object(cli.local_endpoint, 'read_endpoint', return_value=(server.server_port, 'fixture-token')):
            code, output = self.cli('feedback-start', '--workspace', self.root, '--out', self.dir / 'file/start.json')
        self.assertEqual((code, 'Cannot read or write the feedback file' in output), (2, True))
        code, output = self.cli('improve', '--workspace', self.root, '--out', self.dir / 'file/report.json')
        self.assertEqual((code, json.loads(output)['error']), (2, 'Check the private journal and output path permissions'))


class ReportRuleTests(unittest.TestCase):
    BASE = {'schema': feedback.SCHEMA, 'plugin_id': 'draftmaru', 'plugin_version': '1.2.2', 'report_id': '5b2f1a34-9d0c-4d8e-8a51-0c1d2e3f4a5b', 'interval': 'complete',
            'period': {'start': '2026-12-01T00:00:00Z', 'end_exclusive': '2026-12-02T00:00:00Z'},
            'operations': [{'operation': 'selection-info', 'outcome': 'ok', 'completed_count': 4, 'queue_ms': {'count': 4, 'sum': 10, 'cumulative_buckets': {'100': 4, '+Inf': 4}}}]}

    def test_each_wrong_field_is_named(self):
        change = {'change_type': 'PROPERTY_CHANGE', 'origin': 'unknown', 'count': 1}
        for path, value, message in (
                (('schema',), 'other', 'report.schema must be'), (('plugin_id',), 'other', 'report.plugin_id must be'), (('plugin_version',), '1', 'MAJOR.MINOR.PATCH'), (('report_id',), 'text', 'lowercase canonical UUIDv4'),
                (('period',), [], 'report.period must be an object'), (('period', 'start'), '2026-13-01T00:00:00Z', 'period.start is not a valid UTC time'), (('operations',), {}, 'report.operations must be a list'),
                (('operations', 0, 'completed_count'), 3, 'count exceeds completed_count'), (('operations', 0, 'queue_ms', 'cumulative_buckets'), {'+Inf': 4}, 'cumulative_buckets needs'), (('operations', 0, 'queue_ms', 'cumulative_buckets'), {'x': 4, '+Inf': 4}, 'non-numeric bucket bound'),
                (('live_changes',), {'changes': {}, 'gaps': []}, 'live_changes.changes must be a list'), (('live_changes',), {'changes': [change, change], 'gaps': []}, r'live_changes.changes\[1\] repeats its labels')):
            report = copy.deepcopy(self.BASE)
            target = report
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                feedback.validate_report(report)
        self.assertEqual(feedback.validate_report(self.BASE)['operations'][0]['completed_count'], 4)

    def test_interval_counts_what_changed_and_marks_a_reset(self):
        labels = {'operation': 'selection-info', 'state': 'ok'}

        def totals(at, operations, change, *, buckets=None, instance='a' * 32, version='1.0.0'):
            buckets = buckets or {'100': operations, '+Inf': operations}
            return feedback.totals({
                'schema': SCHEMA['snapshotSchema'], 'instance': instance, 'plugin_version': version, 'generated_at_ns': at * 1_000_000_000, 'sources': {'live_changes': True},
                'counters': [{'name': 'draftmaru_operations_total', 'labels': labels, 'value': operations}, {'name': 'draftmaru_live_changes_total', 'labels': {'change_type': 'PROPERTY_CHANGE', 'origin': 'private'}, 'value': change},
                             {'name': 'draftmaru_live_change_gaps_total', 'labels': {'reason': 'native_overflow'}, 'value': change}, {'name': 'draftmaru_metrics_export_total', 'labels': {'status': 'ok'}, 'value': change},
                             {'name': 'draftmaru_metrics_export_total', 'labels': {'status': 'error'}, 'value': 1}, {'name': 'draftmaru_metrics_queue_dropped_total', 'value': 2}, {'name': 'other', 'value': 9}],
                'histograms': [{'name': 'draftmaru_operation_queue_ms', 'labels': labels, 'count': operations, 'sum': operations * 10.0, 'buckets': list(buckets.items())}] if operations else []})

        start = totals(100, 2, 1)
        self.assertEqual(start['delivery'], {'export_ok': 1, 'export_error': 1, 'queue_dropped': 2})
        report = feedback.build_report(start, totals(200, 5, 4))
        self.assertEqual((report['interval'], report['operations'][0]['completed_count'], report['delivery']), ('complete', 3, {'export_ok': 3, 'export_error': 0, 'queue_dropped': 0}))
        self.assertEqual(report['operations'][0]['queue_ms'], {'count': 3, 'sum': 30.0, 'cumulative_buckets': {'100': 3, '+Inf': 3}})
        self.assertEqual(report['live_changes'], {'changes': [{'change_type': 'PROPERTY_CHANGE', 'origin': 'unknown', 'count': 3}], 'gaps': [{'reason': 'native_overflow', 'count': 3}]})
        for end in (totals(200, 1, 4), totals(200, 5, 0), totals(200, 5, 4, buckets={'250': 5, '+Inf': 5}), {**totals(200, 5, 4), 'operations': {}}, {**totals(200, 5, 4), 'gaps': {}}):
            reset = feedback.build_report(start, end)
            self.assertEqual((reset['interval'], reset['operations'], 'live_changes' in reset), ('counter_reset', [], False))
        with self.assertRaisesRegex(ValueError, 'older than the start file'):
            feedback.build_report(start, totals(50, 5, 4))
        for wrong in ({'instance': 'short'}, {'version': 'dev'}):
            with self.assertRaisesRegex(ValueError, 'restart serve'):
                totals(200, 5, 4, **wrong)

    def test_a_start_file_must_be_private_and_unchanged(self):
        start = feedback.totals({'schema': SCHEMA['snapshotSchema'], 'instance': 'a' * 32, 'plugin_version': '1.0.0', 'generated_at_ns': 10 ** 9})
        self.assertEqual(feedback.validate_start(start), start)
        for change, message in (({'schema': 'other'}, 'start header is invalid'), ({'changes': []}, 'start.changes must be an object'), ({'gaps': {'other': 1}}, 'outside the allowlist')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                feedback.validate_start({**start, **change})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'start.json'
            path.write_text(json.dumps(start))
            path.chmod(0o644)
            for prepare, message in ((lambda: None, r'must be owner-only \(0600\)'), (lambda: (path.unlink(), path.mkdir()), 'must be a regular file')):
                prepare()
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    feedback.load_start_file(path)
            path.rmdir()
            path.write_text('{')
            path.chmod(0o600)
            with self.assertRaisesRegex(ValueError, 'Report is not JSON'):
                feedback.load_report_file(path)


if __name__ == '__main__':
    unittest.main()
