"""Refuse to package an archive from an unaligned fork or an altered snapshot."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from tests import test_snapshot_distribution as snapshots
import release_archive

TOOL = Path(__file__).resolve().parents[1] / 'tools/release_archive.py'


class SnapshotArtifactAdmission(unittest.TestCase):
    def setUp(self):
        self.fixture = snapshots.SnapshotDistributionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.load_approved_candidate()
        self.inventory = self.fixture.host.inventory()

    def test_installed_git_checkout_and_changed_executable_mode(self):
        fixture = self.fixture
        candidate = fixture.host.candidate(None, self.inventory)
        fixture.host.verify_upstream(candidate)
        installed = {'pluginId':snapshots.startup.NAME + '@company-private', 'name':snapshots.startup.NAME,
                     'marketplaceName':'company-private', 'version':snapshots.VERSION,
                     'installedPath':str(fixture.organization)}
        self.assertEqual(fixture.host.verify_install(installed, candidate, self.inventory), fixture.organization)
        runtime = fixture.organization / 'runtime.py'
        before = runtime.read_bytes()
        runtime.write_bytes(b'changed after verification')
        with self.assertRaisesRegex(ValueError, 'installed-bytes-unverified'):
            fixture.host.verify_install(installed, candidate, self.inventory)
        runtime.write_bytes(before)
        runtime.chmod(runtime.stat().st_mode ^ 0o100)
        with self.assertRaisesRegex(ValueError, 'snapshot mismatch'):
            fixture.host.verify_install(installed, candidate, self.inventory)

    def test_registered_local_git_and_linked_worktree(self):
        fixture = self.fixture
        linked = fixture.root / 'linked'
        fixture.git(fixture.organization, 'worktree', 'add', '--detach', str(linked), 'HEAD')
        for registered in (fixture.organization, linked):
            with self.subTest(registered=registered.name):
                inventory = {**self.inventory, 'source_type':'local', 'registered_source':str(registered),
                             'marketplace_root':str(registered), 'installedPath':str(registered),
                             'release_provenance':False}
                candidate = fixture.host.candidate(None, inventory)
                fixture.host.verify_upstream(candidate)
                fixture.host.verify_registered_target(candidate, inventory)
                with patch.object(fixture.host, 'command') as command:
                    with self.assertRaisesRegex(ValueError, 'snapshot-local-update-requires-registered-git'):
                        fixture.host.upgrade(candidate, inventory)
                    command.assert_not_called()
                fixture.host.discard()
        copied = fixture.root / 'copied'
        shutil.copytree(linked, copied)
        with self.assertRaises(ValueError):
            fixture.host.verify_snapshot_install(copied, candidate)

    def test_installed_git_origin_must_match_registered_organization(self):
        fixture = self.fixture
        candidate = fixture.host.candidate(None, self.inventory)
        fixture.host.verify_upstream(candidate)
        fixture.git(fixture.organization, 'remote', 'set-url', 'origin', 'https://github.com/another/project')
        with self.assertRaisesRegex(ValueError, 'installed-snapshot-repository-unverified'):
            fixture.host.verify_snapshot_install(fixture.organization, candidate)
