import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from tools import snapshot_provenance as provenance


class KeylessSnapshot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.root = self.work / "final"
        self.root.mkdir()
        self.archive = self.work / "original.zip"
        self.version = "1.7.0"
        self.commit = "a" * 40
        self.org = "git.example.invalid/team/package"
        (self.root / ".codex-plugin").mkdir()
        for name in provenance.PLUGIN_MANIFESTS:
            (self.root / name).write_text('{"name":"draftmaru","version":"1.7.0"}')
        (self.root / "tool").write_text("original")
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.comment = self.commit.encode()
            for path in self.root.rglob("*"):
                archive.write(path, "draftmaru-plugin/" + path.relative_to(self.root).as_posix())
        self.api = f"https://api.github.com/repos/jonsoku-dev/draftmaru/releases/tags/v{self.version}"
        self.name = f"draftmaru-plugin-{self.version}.zip"
        self.url = f"https://github.com/jonsoku-dev/draftmaru/releases/download/v{self.version}/{self.name}"
        self.zip_bytes = self.archive.read_bytes()
        self.asset = {"name": self.name, "browser_download_url": self.url,
                      "digest": "sha256:" + provenance.digest(self.zip_bytes)}
        self.release = {"tag_name": "v" + self.version, "draft": False, "prerelease": False, "assets": [self.asset]}
        def transport(url, *, timeout):
            self.assertIn(url, (self.api, self.url))
            data = io.BytesIO(json.dumps(self.release).encode() if url == self.api else self.zip_bytes)
            data.geturl = lambda: url
            return data
        patcher = patch.object(provenance.request, "urlopen", side_effect=transport)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manifest = provenance.official_manifest(self.version, self.commit)

    def command(self, role, *args):
        return provenance.main([role, "--zip", str(self.archive), "--version", self.version,
                                "--canonical-commit", self.commit, "--root", str(self.root), *args])

    def organization(self, approved=None):
        approved = approved or provenance.digest(provenance.encoded(provenance.tree_inventory(self.root)))
        self.command("prepare", "--approved-tree-sha256", approved, "--organization", self.org)
        self.approval = (self.root / provenance.META / provenance.RECEIPT).read_bytes()

    def verify(self, version=None, **kwargs):
        return provenance.verify_candidate(self.root, version or self.version, self.commit, self.org,
                                           canonical_manifest=self.manifest, organization_approval=self.approval, **kwargs)

    def test_the_reusable_workflow_downloads_every_module_that_the_verifier_loads(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / '.github/workflows/fork-release-lineage.yml').read_text(encoding='utf-8')
        modules = re.search(r'for module in ([a-z_ ]+); do', workflow)[1].split()
        with tempfile.TemporaryDirectory() as folder:
            for module in modules:
                shutil.copy(root / 'tools' / f'{module}.py', folder)
            for module in modules:
                code = f'import sys; sys.path.insert(0, {folder!r}); import {module}'
                result = subprocess.run([sys.executable, '-IB', '-c', code], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_final_files_modes_and_evidence_are_bound(self):
        (self.root / "tool").unlink()
        new = self.root / "corporate"
        new.write_text("approved")
        new.chmod(0o755)
        self.organization()
        self.assertEqual(self.verify()["provenanceMode"], "keyless-snapshot")
        with self.assertRaises(ValueError):
            self.verify("2.0.0")
        for tamper in ("content", "mode", "addition", "deletion", "symlink", "metadata"):
            with self.subTest(tamper=tamper):
                if tamper == "content":
                    new.write_text("different")
                elif tamper == "mode":
                    new.chmod(0o644)
                elif tamper == "addition":
                    (self.root / "unapproved").touch()
                elif tamper == "deletion":
                    new.unlink()
                elif tamper == "symlink":
                    (self.root / "unapproved").symlink_to(new)
                else:
                    (self.root / provenance.META / "extra").touch()
                with self.assertRaises(ValueError):
                    self.verify()
                (self.root / "unapproved").unlink(missing_ok=True)
                new.write_text("approved")
                new.chmod(0o755)

    def test_rejects_wrong_archive_and_release_authority(self):
        self.archive.write_bytes(self.zip_bytes + b"extra")
        with self.assertRaisesRegex(ValueError, "ZIP digest mismatch"):
            provenance.official_manifest(self.version, self.commit, self.archive)
        for field, alternate in (("digest", None), ("name", "another.zip"),
                                 ("browser_download_url", "https://example.com/test.zip")):
            with self.subTest(field=field), patch.dict(self.asset, {field: alternate}), self.assertRaises(ValueError):
                provenance.official_manifest(self.version, self.commit)
        for field, alternate in (("prerelease", True), ("draft", True), ("tag_name", "v7.0.0"),
                                 ("assets", [self.asset, self.asset])):
            with self.subTest(field=field), patch.dict(self.release, {field: alternate}), self.assertRaises(ValueError):
                provenance.official_manifest(self.version, self.commit)

    def test_rejects_rewritten_marker_without_external_approval(self):
        self.organization()
        (self.root / "tool").write_text("edited")
        statement = json.loads(self.approval)
        statement["candidateTreeSha256"] = provenance.digest(provenance.encoded(provenance.tree_inventory(self.root)))
        (self.root / provenance.META / provenance.RECEIPT).write_bytes(provenance.encoded(statement))
        with self.assertRaises(ValueError):
            self.verify()

    def test_preparation_checks_reviewed_tree_and_receipt(self):
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.command("plan")
        plan = json.loads(stream.getvalue())
        self.assertEqual(plan["added"], [])
        (self.root / "tool").write_text("unreviewed edit")
        with self.assertRaises(SystemExit):
            self.organization(plan["candidateTreeSha256"])
        self.organization()
        receipt = self.root / ".figma-flow-source.json"
        receipt.write_bytes(b"source")
        def verify_receipt():
            return self.verify(source_receipt=b"source")
        self.assertEqual(verify_receipt()["provenanceMode"], "keyless-snapshot")
        receipt.chmod(0o755)
        with self.assertRaises(ValueError):
            verify_receipt()
        receipt.chmod(0o644)
        receipt.write_bytes(b"malformed")
        with self.assertRaises(ValueError):
            verify_receipt()

    def test_zip_commit_and_secondary_manifest_identity(self):
        with zipfile.ZipFile(self.archive, "a") as archive:
            archive.comment = b"b" * 40
        with self.assertRaisesRegex(ValueError, "ZIP commit"):
            provenance.archive_manifest(self.archive, self.version, self.commit)
        with zipfile.ZipFile(self.archive, "a") as archive:
            archive.comment = self.commit.encode()
        (self.root / ".codex-plugin/plugin.json").write_text('{"name":"other","version":"1.7.0"}')
        with self.assertRaises(SystemExit):
            self.organization()

    def test_portable_permissions_preserve_git_executable_flag(self):
        self.organization()
        tool = self.root / "tool"
        for mode in (0o600, 0o644, 0o664):
            tool.chmod(mode)
            self.verify()
        tool.chmod(0o755)
        with self.assertRaises(ValueError):
            self.verify()

    def test_checked_host_git_directory_only(self):
        self.organization()
        metadata = self.root / ".git"
        metadata.mkdir()
        with self.assertRaises(ValueError):
            self.verify()
        self.verify(git_metadata=True)
        metadata.rmdir()
        metadata.symlink_to(self.work)
        with self.assertRaises(ValueError):
            self.verify(git_metadata=True)

    def test_organization_can_approve_consistent_rename(self):
        for name in provenance.PLUGIN_MANIFESTS:
            (self.root / name).write_text('{"name":"team-flow","version":"1.7.0"}')
        self.organization()
        self.assertEqual(self.verify()["provenanceMode"], "keyless-snapshot")

    def _tar_from_root(self, package_prefix="", extra_entries=()):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as archive:
            if package_prefix:
                d = tarfile.TarInfo(package_prefix)
                d.type = tarfile.DIRTYPE
                d.mode = 0o755
                archive.addfile(d)
            for path in sorted(self.root.rglob("*")):
                rel = path.relative_to(self.root).as_posix()
                name = f"{package_prefix}/{rel}" if package_prefix else rel
                info = tarfile.TarInfo(name)
                if path.is_dir():
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    archive.addfile(info)
                else:
                    raw = path.read_bytes()
                    info.size = len(raw)
                    info.mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
                    archive.addfile(info, io.BytesIO(raw))
            for info, payload in extra_entries:
                archive.addfile(info, io.BytesIO(payload) if payload is not None else None)
        buf.seek(0)
        return buf

    def _zip_from_root(self, extra_entries=()):
        target = self.work / "candidate.zip"
        with zipfile.ZipFile(target, "w") as archive:
            root_dir = zipfile.ZipInfo("draftmaru-plugin/")
            root_dir.external_attr = (0o40755 << 16) | 0x10
            archive.writestr(root_dir, b"")
            for path in sorted(self.root.rglob("*")):
                rel = path.relative_to(self.root).as_posix()
                if path.is_dir():
                    info = zipfile.ZipInfo(f"draftmaru-plugin/{rel}/")
                    info.external_attr = (0o40755 << 16) | 0x10
                    archive.writestr(info, b"")
                else:
                    info = zipfile.ZipInfo(f"draftmaru-plugin/{rel}")
                    mode = 0o100755 if path.stat().st_mode & 0o111 else 0o100644
                    info.external_attr = mode << 16
                    archive.writestr(info, path.read_bytes())
            for info, payload in extra_entries:
                archive.writestr(info, payload)
        return target

    def test_in_memory_tar_and_zip_verification_match_disk_and_reject_tampering(self):
        (self.root / "tool").chmod(0o755)
        self.organization()
        expected = self.verify()
        # Tar root and subdirectory package_path parity
        for pkg_prefix, pkg_arg in (("", "."), ("nested/pkg", "nested/pkg")):
            with self.subTest(pkg=pkg_arg):
                actual = provenance.verify_tar_candidate(
                    self._tar_from_root(pkg_prefix), self.version, self.commit, self.org,
                    canonical_manifest=self.manifest, organization_approval=self.approval,
                    package_path=pkg_arg,
                )
                self.assertEqual(actual, expected)
        # ZIP parity
        cand_zip = self._zip_from_root()
        actual_zip = provenance.verify_zip_candidate(
            cand_zip, self.version, self.commit, self.org,
            canonical_manifest=self.manifest, organization_approval=self.approval,
        )
        self.assertEqual(actual_zip, expected)
        # Tar rejects symlink, empty dir, extra provenance file
        sym = tarfile.TarInfo("link")
        sym.type = tarfile.SYMTYPE
        sym.linkname = "tool"
        with self.assertRaises(provenance.UnsupportedArchiveMemberError):
            provenance.verify_tar_candidate(
                self._tar_from_root(extra_entries=((sym, None),)), self.version, self.commit, self.org,
                canonical_manifest=self.manifest, organization_approval=self.approval,
            )
        empty_dir = tarfile.TarInfo("empty")
        empty_dir.type = tarfile.DIRTYPE
        empty_dir.mode = 0o755
        with self.assertRaisesRegex(ValueError, "Empty package directory"):
            provenance.verify_tar_candidate(
                self._tar_from_root(extra_entries=((empty_dir, None),)), self.version, self.commit, self.org,
                canonical_manifest=self.manifest, organization_approval=self.approval,
            )
        extra_meta = tarfile.TarInfo(f"{provenance.META}/extra")
        extra_meta.size = 1
        extra_meta.mode = 0o644
        with self.assertRaisesRegex(ValueError, "provenance evidence"):
            provenance.verify_tar_candidate(
                self._tar_from_root(extra_entries=((extra_meta, b"x"),)), self.version, self.commit, self.org,
                canonical_manifest=self.manifest, organization_approval=self.approval,
            )
        # ZIP rejects unsafe prefix, empty dir, executable receipt, and symlink mode
        bad_prefix = zipfile.ZipInfo("other/file.txt")
        bad_prefix.external_attr = 0o100644 << 16
        with self.assertRaisesRegex(ValueError, "Unexpected archive prefix"):
            provenance.verify_zip_candidate(
                self._zip_from_root(extra_entries=((bad_prefix, b"x"),)), self.version, self.commit, self.org,
                canonical_manifest=self.manifest, organization_approval=self.approval,
            )
        empty_zip_dir = zipfile.ZipInfo("draftmaru-plugin/empty/")
        empty_zip_dir.external_attr = (0o40755 << 16) | 0x10
        with self.assertRaisesRegex(ValueError, "Empty package directory"):
            provenance.verify_zip_candidate(
                self._zip_from_root(extra_entries=((empty_zip_dir, b""),)), self.version, self.commit, self.org,
                canonical_manifest=self.manifest, organization_approval=self.approval,
            )
        sym_zip = zipfile.ZipInfo("draftmaru-plugin/link")
        sym_zip.external_attr = 0o120777 << 16
        with self.assertRaisesRegex(ValueError, "Duplicate or unsafe archive member"):
            provenance.verify_zip_candidate(
                self._zip_from_root(extra_entries=((sym_zip, b"tool"),)), self.version, self.commit, self.org,
                canonical_manifest=self.manifest, organization_approval=self.approval,
            )

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO rejection is POSIX behaviour")
    def test_tree_inventory_rejects_fifo_without_blocking(self):
        fifo = self.root / "named-pipe"
        os.mkfifo(fifo)
        unblocked = False

        def rescue():
            nonlocal unblocked
            unblocked = True
            with contextlib.suppress(OSError):
                os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))

        timer = threading.Timer(1.0, rescue)
        timer.daemon = True
        timer.start()
        try:
            with self.assertRaisesRegex(ValueError, "Unexpected package file type"):
                provenance.tree_inventory(self.root)
        finally:
            timer.cancel()
        self.assertFalse(unblocked, "tree_inventory blocked trying to open a FIFO")
        if hasattr(os, "O_NONBLOCK"):
            self.assertTrue(provenance._OPEN_REGULAR_FLAGS & os.O_NONBLOCK)
