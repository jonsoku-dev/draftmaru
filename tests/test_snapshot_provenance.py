import json
import contextlib
import io
from pathlib import Path
import tempfile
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
            (self.root / name).write_text('{"name":"figma-flow","version":"1.7.0"}')
        (self.root / "tool").write_text("original")
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.comment = self.commit.encode()
            for path in self.root.rglob("*"):
                archive.write(path, "figma-flow-plugin/" + path.relative_to(self.root).as_posix())
        self.api = f"https://api.github.com/repos/jonsoku-dev/figma-flow/releases/tags/v{self.version}"
        self.name = f"figma-flow-plugin-{self.version}.zip"
        self.url = f"https://github.com/jonsoku-dev/figma-flow/releases/download/v{self.version}/{self.name}"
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
