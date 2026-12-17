"""Create and check canonical release ZIP and organization snapshot inventories."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import shutil
from urllib import request
import tempfile
import zipfile

META = ".figma-flow-provenance"
RELEASE_REQUEST_TIMEOUT_SECONDS = 60
REPOSITORY = "jonsoku-dev/figma-flow"
RECEIPT = "snapshot.json"
PLUGIN_MANIFESTS = ("plugin.json", ".codex-plugin/plugin.json")


def encoded(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def valid_path(name):
    parts = name.split("/")
    require(all(p not in ("", ".", "..") and p.casefold() != ".git" for p in parts)
            and parts[0].casefold() != META and not re.search(r"[\\:\x00-\x1f\x7f]", name),
            "Invalid package path")


def record(mode, checksum):
    require(not mode & 0o7000, "Special permission bits are not valid on package files")
    return {"mode": "100755" if mode & 0o111 else "100644", "sha256": checksum}


def header(version, commit):
    require(re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version)
            and re.fullmatch(r"[0-9a-f]{40}", commit), "Invalid stable version or commit")
    return {"version": version, "canonicalCommit": commit}


def check_plugin_manifests(payloads, version, expected_name=None):
    for data in payloads:
        manifest = json.loads(data)
        require(isinstance(manifest, dict) and manifest.get("version") == version, "Plugin version mismatch")
        name = manifest.get("name")
        require(isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,127}", name)
                and (expected_name is None or name == expected_name), "Plugin name mismatch")
        expected_name = name


def archive_manifest(archive, version, commit):
    fields = header(version, commit)
    files = {}
    with Path(archive).open("rb") as stream:
        archive_hash = file_digest(stream)
        with zipfile.ZipFile(stream) as z:
            require(z.comment == commit.encode("ascii"), "Release ZIP commit differs from canonical tag")
            names = set()
            prefix = "figma-flow-plugin/"
            for info in z.infolist():
                name = info.orig_filename
                require(name.startswith(prefix) and name not in names, "Invalid or duplicate ZIP entry")
                names.add(name)
                rel = name[len(prefix):].removesuffix("/")
                mode = info.external_attr >> 16
                if rel or name != prefix:
                    valid_path(rel)
                if info.is_dir():
                    require(stat.S_IFMT(mode) in (0, stat.S_IFDIR), "Invalid ZIP directory")
                    continue
                require(stat.S_IFMT(mode) in (0, stat.S_IFREG), "Invalid ZIP file type")
                with z.open(info) as data:
                    files[rel] = record(mode or 0o644, file_digest(data))
            require(all(name in files for name in PLUGIN_MANIFESTS), "Missing release ZIP plugin manifest")
            check_plugin_manifests((z.read(prefix + name) for name in PLUGIN_MANIFESTS), version, "figma-flow")
    return {**fields, "schema": 1, "archiveSha256": archive_hash, "files": files}


def tree_inventory(root, source_receipt=None, *, git_metadata=False):
    receipt = root / ".figma-flow-source.json"
    if source_receipt is not None:
        mode = receipt.lstat().st_mode
        require(stat.S_ISREG(mode) and not mode & 0o7111 and receipt.read_bytes() == source_receipt,
                "Unexpected host source receipt")
    files = {}

    def visit(folder):
        for entry in folder.iterdir():
            name = entry.relative_to(root).as_posix()
            if name == META or (entry == receipt and source_receipt is not None):
                continue
            if name == ".git" and git_metadata:
                mode = entry.lstat().st_mode
                if isinstance(git_metadata, bytes):
                    require(stat.S_ISREG(mode) and not mode & 0o7111 and entry.read_bytes() == git_metadata,
                            "Invalid registered Git worktree pointer")
                else:
                    require(git_metadata is True and stat.S_ISDIR(mode), "Invalid host Git metadata directory")
                continue
            valid_path(name)
            mode = entry.lstat().st_mode
            if stat.S_ISDIR(mode):
                before = len(files)
                visit(entry)
                require(len(files) > before, "Empty package directory is not supported")
            else:
                require(stat.S_ISREG(mode), "Unexpected package file type")
                with entry.open("rb") as data:
                    files[name] = record(mode, file_digest(data))

    visit(root)
    return files


def exact_dir(path, names):
    require(not path.is_symlink() and path.is_dir() and {p.name for p in path.iterdir()} == names,
            "Unexpected or missing provenance evidence")
    for name in names:
        mode = (path / name).lstat().st_mode
        require(stat.S_ISREG(mode) and not mode & 0o7111, "Invalid provenance file type or permissions")


def official_manifest(version, commit, archive=None):
    header(version, commit)
    tag = "v" + version
    asset_name = f"figma-flow-plugin-{version}.zip"
    api = f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{tag}"
    url = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{asset_name}"
    with request.urlopen(api, timeout=RELEASE_REQUEST_TIMEOUT_SECONDS) as response:
        require(response.geturl() == api, "Unexpected release metadata origin")
        release = json.load(response)
    require(release.get("tag_name") == tag and release.get("draft") is False
            and release.get("prerelease") is False, "Expected a published stable canonical release")
    assets = [asset for asset in release["assets"] if asset.get("name") == asset_name]
    require(len(assets) == 1 and assets[0].get("browser_download_url") == url,
            "Canonical ZIP asset missing or ambiguous")
    expected = assets[0].get("digest")
    require(isinstance(expected, str) and re.fullmatch(r"sha256:[a-f0-9]{64}", expected),
            "Canonical release asset has no SHA-256 digest")
    with tempfile.TemporaryDirectory() as tmp:
        private_zip = Path(tmp) / "release.zip"
        source = Path(archive).open("rb") if archive is not None else request.urlopen(url, timeout=RELEASE_REQUEST_TIMEOUT_SECONDS)
        with source, private_zip.open("xb") as output:
            shutil.copyfileobj(source, output)
        with private_zip.open("rb") as stream:
            require("sha256:" + file_digest(stream) == expected, "Canonical ZIP digest mismatch")
        return archive_manifest(private_zip, version, commit)


def org_statement(version, commit, organization, base_hash, files):
    require(bool(organization), "Missing registered organization identity")
    return {**header(version, commit), "schema": 1, "organization": organization,
            "canonicalManifestSha256": base_hash, "candidateTreeSha256": digest(encoded(files))}


def verify_candidate(root, version, canonical_commit, organization, *, canonical_manifest,
                     organization_approval, source_receipt=None, git_metadata=False):
    root = Path(root)
    try:
        evidence = root / META
        exact_dir(evidence, {RECEIPT})
        require(all(canonical_manifest.get(k) == v for k, v in header(version, canonical_commit).items()),
                "Canonical release mismatch")
        files = tree_inventory(root, source_receipt, git_metadata=git_metadata)
        statement = org_statement(version, canonical_commit, organization, digest(encoded(canonical_manifest)), files)
        require((evidence / RECEIPT).read_bytes() == organization_approval == encoded(statement),
                "Organization snapshot mismatch")
        check_plugin_manifests(((root / name).read_bytes() for name in PLUGIN_MANIFESTS), version)
        return {**statement, "provenanceMode": "keyless-snapshot"}
    except (OSError, UnicodeError, RecursionError, KeyError, TypeError) as exc:
        raise ValueError("Invalid snapshot evidence") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="role", required=True)
    plan = subs.add_parser("plan")
    prepare = subs.add_parser("prepare")
    for sub in (plan, prepare):
        sub.add_argument("--zip", type=Path, help="Use a downloaded ZIP matching the official release digest")
        sub.add_argument("--version", required=True)
        sub.add_argument("--canonical-commit", required=True)
        sub.add_argument("--root", type=Path, required=True)
    prepare.add_argument("--organization", required=True)
    prepare.add_argument("--approved-tree-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        manifest = official_manifest(args.version, args.canonical_commit, args.zip)
        root = args.root.resolve()
        require(not os.path.lexists(root / META), "Evidence directory already exists")
        files = tree_inventory(root)
        check_plugin_manifests(((root / name).read_bytes() for name in PLUGIN_MANIFESTS), args.version)
        tree_hash = digest(encoded(files))
        base_hash = digest(encoded(manifest))
        if args.role == "plan":
            initial = manifest["files"]
            print(json.dumps({**header(args.version, args.canonical_commit), "candidateTreeSha256": tree_hash,
                              "canonicalManifestSha256": base_hash, "added": sorted(files.keys() - initial.keys()),
                              "deleted": sorted(initial.keys() - files.keys()),
                              "changed": sorted(name for name in files.keys() & initial if files[name] != initial[name])}))
            return
        require(args.approved_tree_sha256 == tree_hash, "Approved tree digest does not match final tree")
        statement = org_statement(args.version, args.canonical_commit, args.organization, base_hash, files)
        with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
            stage = Path(tmp) / META
            stage.mkdir()
            (stage / RECEIPT).write_bytes(encoded(statement))
            stage.rename(root / META)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
