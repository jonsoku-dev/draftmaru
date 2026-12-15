import copy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

from metrics.feedback import canonical_bytes
from metrics.improvement import build_diagnostics, validate_diagnostics

START = '2026-12-01T00:00:00Z'
END = '2026-12-02T00:00:00Z'
CHECKS = 'figma_flow_retouch_checks_total'
ISSUES = 'figma_flow_retouch_issues_total'


def observation(name, *, version='1.2.2', operation='import', value=1.0, **labels):
    return {
        'name': name, 'kind': 'counter', 'value': value, 'timestamp_iso': START,
        'plugin_version': version, 'labels': {'operation': operation, **labels},
    }


def report_for(events):
    return build_diagnostics(iter(events), start=START, end_exclusive=END)


class DiagnosticsTests(unittest.TestCase):
    def test_counts_and_rates_exclude_unknown_and_compare_across_operations(self):
        events = [
            observation(CHECKS, version='1.2.1', outcome='needs-retouch'),
            observation(CHECKS, version='1.2.1', outcome='verified'),
            observation(CHECKS, version='1.2.1', outcome='unknown', value=3.0),
            observation(CHECKS, outcome='verified', value=2.0),
            observation(CHECKS, operation='apply', outcome='needs-retouch'),
            observation(CHECKS, operation='apply', outcome='unknown'),
            observation(CHECKS, version='1.2.3', outcome='unknown'),
            observation(CHECKS, version='1.2.4', outcome='verified'),
        ]
        report = report_for(events)
        self.assertEqual(report['period'], {'start': START, 'end_exclusive': END})
        self.assertEqual(uuid.UUID(report['report_id']).version, 4)
        self.assertIn(
            {'version': '1.2.2', 'operation': 'apply', 'verified': 0, 'needs_retouch': 1, 'unknown': 1},
            report['checks'],
        )
        self.assertEqual(report['versions'], [
            {'version': '1.2.1', 'verified': 1, 'needs_retouch': 1, 'unknown': 3, 'retouch_rate': 0.5},
            {'version': '1.2.2', 'verified': 2, 'needs_retouch': 1, 'unknown': 1, 'retouch_rate': 0.333333},
            {'version': '1.2.3', 'verified': 0, 'needs_retouch': 0, 'unknown': 1, 'retouch_rate': None},
            {'version': '1.2.4', 'verified': 1, 'needs_retouch': 0, 'unknown': 0, 'retouch_rate': 0.0},
        ])
        self.assertEqual(validate_diagnostics(report), report)

    def test_ranks_repeats_by_version_operation_reason_stage_with_fixed_regressions(self):
        svg = observation(ISSUES, reason='web-svg-omission', stage='capture')
        bottom = observation(ISSUES, reason='web-bottom-missing', stage='verify')
        fallback = observation(ISSUES, reason='web-visual-fallback', stage='native')
        conflict = observation(ISSUES, operation='sync', reason='graph-conflict', stage='verify')
        native = observation(ISSUES, operation='apply', reason='native-unconfirmed', stage='native')
        partial = observation(ISSUES, reason='web-partial-coverage', stage='capture')
        events = [
            svg, bottom, fallback, conflict, native, partial, bottom, svg, svg, fallback, conflict, native, partial,
            {**svg, 'plugin_version': '1.2.1'},
            {**svg, 'labels': {**svg['labels'], 'operation': 'apply'}},
            {**bottom, 'labels': {**bottom['labels'], 'stage': 'capture'}},
            observation(ISSUES, reason='manual-confirmed', stage='verify', value=4),
        ]
        report = report_for(events)
        self.assertEqual(
            [(row['operation'], row['reason'], row['stage'], row['count']) for row in report['candidates']],
            [('import', 'web-svg-omission', 'capture', 3),
             ('apply', 'native-unconfirmed', 'native', 2),
             ('import', 'web-bottom-missing', 'verify', 2),
             ('import', 'web-partial-coverage', 'capture', 2),
             ('import', 'web-visual-fallback', 'native', 2),
             ('sync', 'graph-conflict', 'verify', 2)],
        )
        self.assertEqual(report['candidates'][0]['fixture'], 'tests/fixtures/web_fidelity_feedback/patterns.html')
        for row in report['candidates']:
            self.assertEqual(row['version'], '1.2.2')
            self.assertTrue((ROOT / row['fixture']).is_file())
            if row['check'].endswith('.cjs'):
                self.assertTrue((ROOT / row['check']).is_file())
            else:
                module, _, check = row['check'].rsplit('.', 2)
                self.assertIn(f'def {check}(', (ROOT / (module.replace('.', '/') + '.py')).read_text())
        other = report_for(reversed(events))
        self.assertNotEqual(other['report_id'], report['report_id'])
        self.assertEqual({**other, 'report_id': report['report_id']}, report)

    def test_utc_half_open_period_uses_both_timestamp_forms_and_drops_invalid_events(self):
        verified = observation(CHECKS, outcome='verified')
        end_unix = datetime(2026, 12, 2, tzinfo=timezone.utc).timestamp()
        events = [
            verified,
            {**verified, 'timestamp_iso': END, 'timestamp_unix': end_unix - 0.25},
            {**verified, 'timestamp_iso': '2026-11-30T23:59:59Z'},
            {**verified, 'timestamp_iso': END},
            {**verified, 'timestamp_iso': START, 'timestamp_unix': end_unix},
            {**verified, 'timestamp_iso': 'not a time', 'timestamp_unix': float('inf')},
            {**verified, 'timestamp_iso': '2026-12-01T00:00:00'},
            {**verified, 'name': 'figma_flow_operations_total'},
            {**verified, 'kind': 'gauge'},
            {**verified, 'labels': {'operation': 'raw-secret', 'outcome': 'verified'}},
            {**verified, 'labels': {'operation': 'import', 'outcome': 'unknown text'}},
            {**verified, 'plugin_version': '/Users/private/secret'},
            {**verified, 'plugin_version': '١.٢.٣'},
            observation(CHECKS, outcome='verified', value=True),
            observation(CHECKS, outcome='verified', value=1.25),
            observation(CHECKS, outcome='verified', value=10 ** 1000),
            {**verified, 'attributes': {'file_key': 'secret'}, 'extra': 'private'},
            None,
        ]
        report = report_for(events)
        self.assertEqual(report['checks'], [
            {'version': '1.2.2', 'operation': 'import', 'verified': 3, 'needs_retouch': 0, 'unknown': 0},
        ])
        self.assertNotIn(b'secret', canonical_bytes(report))
        self.assertNotIn(b'private', canonical_bytes(report))
        self.assertEqual(report_for([])['versions'], [])
        for start, end in ((START, START), (END, START), ('2026-10-01T00:00:00Z', END)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                build_diagnostics([], start=start, end_exclusive=end)

    def test_validator_rejects_unknown_data_bad_counts_and_inconsistent_totals(self):
        check = observation(CHECKS, outcome='needs-retouch')
        issue = observation(ISSUES, reason='web-svg-omission', stage='capture', value=2)
        report = report_for([check, issue])
        mutations = [
            lambda report: report.update(extra='private'),
            lambda report: report.update(report_id='1' * 36),
            lambda report: report['period'].update(end_exclusive=START),
            lambda report: report['checks'].append(report['checks'][0]),
            lambda report: report['checks'][0].update(operation='read'),
            lambda report: report['checks'][0].update(unknown=True),
            lambda report: report['checks'][0].update(verified=10 ** 9 + 1),
            lambda report: report['candidates'][0].update(reason='manual-confirmed'),
            lambda report: report['candidates'][0].update(stage='verify'),
            lambda report: report['candidates'][0].update(count=1),
            lambda report: report['candidates'][0].update(fixture='tests/fixtures/web_fidelity_feedback/page.html'),
            lambda report: report['candidates'][0].update(check='/tmp/file'),
            lambda report: report['versions'][0].update(needs_retouch=2),
            lambda report: report['versions'][0].update(retouch_rate=None),
            lambda report: report['versions'][0].update(retouch_rate=True),
            lambda report: report['versions'][0].update(retouch_rate=float('nan')),
            lambda report: report['versions'].clear(),
        ]
        for mutate in mutations:
            bad = copy.deepcopy(report)
            mutate(bad)
            with self.assertRaises(ValueError, msg=repr(bad)):
                validate_diagnostics(bad)

    def test_report_fails_if_complete_rows_exceed_bound(self):
        events = [
            observation(CHECKS, version=f'1.2.{patch}', outcome='verified')
            for patch in range(65)
        ]
        self.assertEqual(len(report_for(events[:-1])['checks']), 64)
        with self.assertRaises(ValueError):
            report_for(events)


if __name__ == '__main__':
    unittest.main()
