"""Tests for zero-reopen signed dynamic plan issuance and verification."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import dynamic_plan
import figma_control
import figma_workspace


class DynamicPlanTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='dm-plan-')
        self.base = Path(self._tmp.name).resolve()
        self.workspace = self.base / 'workspace'
        assigned = self.base / 'assigned.json'
        assigned.write_text('{"id": "12345"}', encoding='utf-8')
        figma_workspace.init(self.workspace, assigned)
        figma_control.enable(self.workspace, 43188)

    def tearDown(self):
        self._tmp.cleanup()

    def test_issue_verify_and_load(self):
        envelope = dynamic_plan.issue_plan(
            self.workspace,
            kind='delta-read',
            file_key='filekey123',
            page_id='12:1',
            payload={'nodeIds': ['12:2', '12:3'], 'includeDependencies': True},
            ttl_seconds=60,
        )
        verified = dynamic_plan.verify_plan(
            self.workspace,
            envelope,
            expected_file_key='filekey123',
            expected_page_id='12:1',
            expected_kernel_sha256=envelope['target_kernel_sha256'],
        )
        self.assertEqual(verified, envelope)
        loaded = dynamic_plan.load_plan(self.workspace, envelope['plan_id'])
        self.assertEqual(loaded, envelope)

    def signed(self, **changes):
        """An envelope that carries a correct signature for its (possibly wrong) content."""
        envelope = {**self.issue(), **changes}
        if 'payload' in changes:
            envelope['payload_sha256'] = hashlib.sha256(dynamic_plan._canonical_json(envelope['payload'])).hexdigest()
        unsigned = {key: value for key, value in envelope.items() if key != 'signature'}
        return {**unsigned, 'signature': dynamic_plan._sign(figma_control.config(self.workspace)['token'], unsigned)}

    def issue(self, **changes):
        return dynamic_plan.issue_plan(self.workspace, **{
            'kind': 'fast-read', 'file_key': 'filekey123', 'page_id': '12:1', 'payload': {}, **changes})

    def test_a_correct_signature_does_not_admit_a_wrong_envelope(self):
        now = time.time()
        for changes, message in [
            ({'schema': 'other'}, 'schema mismatch'),
            ({'plan_id': 'short'}, 'Invalid dynamic plan ID'),
            ({'plan_id': 7}, 'Invalid dynamic plan ID'),
            ({'payload': []}, 'must be a JSON object'),
            ({'payload': {'text': 'x' * (dynamic_plan._limits()['maxPayloadBytes'] + 1)}}, 'exceeds byte limit'),
            ({'payload_sha256': None}, 'digest mismatch'),
            ({'target_kernel_sha256': 'short'}, 'Invalid target kernel'),
            ({'issued_at': 'now'}, 'Invalid dynamic plan timestamps'),
            ({'issued_at': now, 'expires_at': now - 1}, 'Invalid dynamic plan timestamps'),
            ({'issued_at': now, 'expires_at': now + dynamic_plan._limits()['maxTtlSeconds'] + 1}, 'maximum allowed window'),
        ]:
            with self.subTest(changes=list(changes), message=message), self.assertRaisesRegex(ValueError, message):
                dynamic_plan.verify_plan(self.workspace, self.signed(**changes))

    def test_verification_refuses_wrong_expectations_and_unreadable_signatures(self):
        envelope = self.issue()
        for value, options, message in [
            ({**envelope, 'extra': 1}, {}, 'envelope fields'),
            ([], {}, 'envelope fields'),
            (envelope, {'now': float('nan')}, 'Invalid verification timestamp'),
            (envelope, {'expected_file_key': 'other'}, 'file_key mismatch'),
            (envelope, {'expected_page_id': '1:1'}, 'page_id mismatch'),
            (envelope, {'expected_kernel_sha256': 'f' * 64}, 'kernel digest mismatch'),
            ({**envelope, 'signature': 'short'}, {}, 'signature format'),
            ({**envelope, 'signature': 'f' * 64}, {}, 'signature verification failed'),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                dynamic_plan.verify_plan(self.workspace, value, **options)

    def test_issuing_refuses_values_outside_the_limits(self):
        limits = dynamic_plan._limits()
        for changes, message in [
            ({'payload': {'text': 'x' * (limits['maxPayloadBytes'] + 1)}}, 'exceeds byte limit'),
            ({'ttl_seconds': 0}, 'outside permitted bounds'),
            ({'ttl_seconds': limits['maxTtlSeconds'] + 1}, 'outside permitted bounds'),
            ({'ttl_seconds': 'soon'}, 'outside permitted bounds'),
            ({'target_kernel_sha256': 'F' * 64}, 'Invalid target kernel'),
        ]:
            with self.subTest(changes=list(changes)), self.assertRaisesRegex(ValueError, message):
                self.issue(**changes)
        self.assertFalse((self.workspace / '.control/dynamic-plans').exists())
        self.assertEqual(self.issue(target_kernel_sha256='a' * 64)['target_kernel_sha256'], 'a' * 64)

    def test_loading_reads_only_a_private_store_and_the_plan_named_by_the_file(self):
        unknown = 'a' * 32
        with self.assertRaisesRegex(ValueError, 'Invalid dynamic plan ID'):
            dynamic_plan.load_plan(self.workspace, '../plan')
        control = self.workspace / '.control'
        shutil.rmtree(control)
        with self.assertRaisesRegex(FileNotFoundError, unknown):
            dynamic_plan.load_plan(self.workspace, unknown)
        control.mkdir(mode=0o700)
        with self.assertRaisesRegex(FileNotFoundError, unknown):
            dynamic_plan.load_plan(self.workspace, unknown)

        plan = self.issue()
        store = control / 'dynamic-plans'
        with self.assertRaisesRegex(FileNotFoundError, unknown):
            dynamic_plan.load_plan(self.workspace, unknown)
        (store / f"{plan['plan_id']}.json").rename(store / f'{unknown}.json')
        with self.assertRaisesRegex(ValueError, 'does not match filename'):
            dynamic_plan.load_plan(self.workspace, unknown)

        (store / 'linked.json').symlink_to(store / f'{unknown}.json')
        with self.assertRaisesRegex(ValueError, 'Refusing symlink'):
            self.issue()
        for folder in (store, control):
            moved = folder.rename(self.base / ('moved-' + folder.name))
            folder.symlink_to(moved, target_is_directory=True)
            with self.subTest(folder=folder.name), self.assertRaisesRegex(ValueError, 'Refusing symlink'):
                dynamic_plan.load_plan(self.workspace, unknown)
            folder.unlink()
            moved.rename(folder)

    def test_rejects_tampering_expiry_scope_mismatch_and_invalid_kinds(self):
        envelope = dynamic_plan.issue_plan(
            self.workspace,
            kind='fast-read',
            file_key='filekey123',
            page_id='12:1',
            payload={'mode': 'full'},
            ttl_seconds=10,
        )

        # Payload tampering breaks payload_sha256 / signature.
        tampered = json.loads(json.dumps(envelope))
        tampered['payload']['mode'] = 'mutated'
        with self.assertRaises(ValueError):
            dynamic_plan.verify_plan(self.workspace, tampered)

        # Signature tampering fails constant-time HMAC check.
        bad_sig = dict(envelope)
        bad_sig['signature'] = ('0' if envelope['signature'][0] != '0' else '1') + envelope['signature'][1:]
        with self.assertRaisesRegex(ValueError, 'signature'):
            dynamic_plan.verify_plan(self.workspace, bad_sig)

        # Expiry check fails past expires_at.
        with self.assertRaisesRegex(ValueError, 'expired'):
            dynamic_plan.verify_plan(self.workspace, envelope, now=envelope['expires_at'] + 1.0)

        # Scope / kernel mismatches fail.
        with self.assertRaisesRegex(ValueError, 'file_key'):
            dynamic_plan.verify_plan(self.workspace, envelope, expected_file_key='otherfile')
        with self.assertRaisesRegex(ValueError, 'page_id'):
            dynamic_plan.verify_plan(self.workspace, envelope, expected_page_id='99:1')
        with self.assertRaisesRegex(ValueError, 'kernel'):
            dynamic_plan.verify_plan(self.workspace, envelope, expected_kernel_sha256='f' * 64)

        # Disallowed plan kinds fail.
        for bad_kind in ('apply', 'figjam-board', ''):
            with self.assertRaises(ValueError):
                dynamic_plan.issue_plan(
                    self.workspace,
                    kind=bad_kind,
                    file_key='filekey123',
                    page_id='12:1',
                    payload={},
                )

    def test_retention_cap_prunes_oldest_plans(self):
        fake_limits = {
            'maxPayloadBytes': 1024 * 1024,
            'defaultTtlSeconds': 60,
            'maxTtlSeconds': 300,
            'maxPlansRetained': 3,
            'maxRetainedPlanBytes': 1024 * 1024,
        }
        with patch.object(dynamic_plan, '_limits', return_value=fake_limits):
            ids = []
            for index in range(5):
                env = dynamic_plan.issue_plan(
                    self.workspace,
                    kind='selection-inspect',
                    file_key='filekey123',
                    page_id='12:1',
                    payload={'seq': index},
                )
                ids.append(env['plan_id'])
                os.utime(dynamic_plan.plans_dir(self.workspace) / f"{env['plan_id']}.json", (1000 + index, 1000 + index))
            kept = [path.stem for path in dynamic_plan.plans_dir(self.workspace).glob('*.json')]
            self.assertEqual(len(kept), 3)
            self.assertEqual(set(kept), set(ids[-3:]))

    def test_asset_export_removed_and_kind_payload_validation(self):
        self.assertNotIn('asset-export', dynamic_plan.ALLOWED_KINDS)
        with self.assertRaisesRegex(ValueError, r'asset_exchange'):
            dynamic_plan.issue_plan(
                self.workspace,
                kind='asset-export',
                file_key='filekey123',
                page_id='12:1',
                payload={'nodeIds': ['12:2']},
            )
        # delta-read requires non-empty unique list[str] nodeIds
        for bad_payload in ({}, {'nodeIds': []}, {'nodeIds': ['12:2', '12:2']}, {'nodeIds': [123]}):
            with self.assertRaises(ValueError):
                dynamic_plan.validate_kind_payload('delta-read', bad_payload)
        dynamic_plan.validate_kind_payload('delta-read', {'nodeIds': ['12:2', '12:3']})

        # token-preview requires nodeId/targetFrameId unless allowActiveSelection=True
        with self.assertRaises(ValueError):
            dynamic_plan.validate_kind_payload('token-preview', {})
        dynamic_plan.validate_kind_payload('token-preview', {'nodeId': '12:2'})
        dynamic_plan.validate_kind_payload('token-preview', {'targetFrameId': '12:2'})
        dynamic_plan.validate_kind_payload('token-preview', {'allowActiveSelection': True})

        # device-overlay requires action
        with self.assertRaises(ValueError):
            dynamic_plan.validate_kind_payload('device-overlay', {})
        dynamic_plan.validate_kind_payload('device-overlay', {'action': 'place', 'targetFrameId': '12:2'})

        # design-ops and design-look are checked at the envelope level only
        with self.assertRaises(ValueError):
            dynamic_plan.validate_kind_payload('design-ops', {'ops': []})
        dynamic_plan.validate_kind_payload('design-ops', {'ops': [{'op': 'set', 'target': '12:2', 'props': {}}]})
        with self.assertRaises(ValueError):
            dynamic_plan.validate_kind_payload('design-look', {})
        dynamic_plan.validate_kind_payload('design-look', {'list': ['pages']})

        # fast-read and selection-inspect permit benign extra dict keys
        dynamic_plan.validate_kind_payload('fast-read', {'mode': 'full', 'extra': 1})
        dynamic_plan.validate_kind_payload('selection-inspect', {'seq': 0})

        # verify_plan also rejects invalid payload even if properly signed externally
        env = dynamic_plan.issue_plan(
            self.workspace,
            kind='delta-read',
            file_key='filekey123',
            page_id='12:1',
            payload={'nodeIds': ['12:2']},
        )
        tampered_payload = {'nodeIds': ['12:2', '12:2']}
        env2 = dict(env)
        env2['payload'] = tampered_payload
        pb = dynamic_plan._canonical_json(tampered_payload)
        env2['payload_sha256'] = hashlib.sha256(pb).hexdigest()
        token = figma_control.config(self.workspace)['token']
        unsigned = {k: v for k, v in env2.items() if k != 'signature'}
        env2['signature'] = dynamic_plan._sign(token, unsigned)
        with self.assertRaises(ValueError):
            dynamic_plan.verify_plan(self.workspace, env2)


if __name__ == '__main__':
    unittest.main()
