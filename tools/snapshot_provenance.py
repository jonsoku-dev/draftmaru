"""Create and check canonical release ZIP and organization snapshot inventories."""
import argparse
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tarfile
from urllib import request
import tempfile
import zipfile

META = ".figma-flow-provenance"
RELEASE_REQUEST_TIMEOUT_SECONDS = 60
REPOSITORY = "jonsoku-dev/draftmaru"
RECEIPT = "snapshot.json"
PLUGIN_MANIFESTS = ("plugin.json", ".codex-plugin/plugin.json")
_PLUGIN_MANIFEST_SET = frozenset(PLUGIN_MANIFESTS)
_BAD_PATH_RE = re.compile(r"[\\:\x00-\x1f\x7f]")
_VERSION_RE = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
_COMMIT_RE = re.compile(r"[0-9a-f]{40}")
_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,127}")
_DIGEST_RE = re.compile(r"sha256:[a-f0-9]{64}")
_OPEN_REGULAR_FLAGS = (
    os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
)


class UnsupportedArchiveMemberError(ValueError):
    """Raised when a snapshot archive contains a non-regular, non-directory member."""


def encoded(value):
    # Same bytes as graph_document.canonical_json_bytes. The reusable workflow downloads only this module and fork_release_policy.
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('utf-8')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def _copy_and_digest(source, dest):
    h = hashlib.sha256()
    while block := source.read(1024 * 1024):
        h.update(block)
        dest.write(block)
    return h.hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def valid_path(name):
    parts = name.split("/")
    require(all(p not in ("", ".", "..") and p.casefold() != ".git" for p in parts)
            and parts[0].casefold() != META and not _BAD_PATH_RE.search(name),
            "Invalid package path")


def record(mode, checksum):
    require(not mode & 0o7000, "Special permission bits are not valid on package files")
    return {"mode": "100755" if mode & 0o111 else "100644", "sha256": checksum}


def header(version, commit):
    require(_VERSION_RE.fullmatch(version) and _COMMIT_RE.fullmatch(commit), "Invalid stable version or commit")
    return {"version": version, "canonicalCommit": commit}


def check_plugin_manifests(payloads, version, expected_name=None):
    for data in payloads:
        manifest = json.loads(data)
        require(isinstance(manifest, dict) and manifest.get("version") == version, "Plugin version mismatch")
        name = manifest.get("name")
        require(isinstance(name, str) and _NAME_RE.fullmatch(name)
                and (expected_name is None or name == expected_name), "Plugin name mismatch")
        expected_name = name


def archive_manifest(archive, version, commit, *, archive_hash=None):
    fields = header(version, commit)
    files = {}
    manifests = {}
    with Path(archive).open("rb") as stream:
        if archive_hash is None:
            archive_hash = file_digest(stream)
        with zipfile.ZipFile(stream) as z:
            require(z.comment == commit.encode("ascii"), "Release ZIP commit differs from canonical tag")
            names = set()
            prefix = "draftmaru-plugin/"
            prefix_len = len(prefix)
            for info in z.infolist():
                name = info.orig_filename
                require(name.startswith(prefix) and name not in names, "Invalid or duplicate ZIP entry")
                names.add(name)
                rel = name[prefix_len:].removesuffix("/")
                mode = info.external_attr >> 16
                if rel or name != prefix:
                    valid_path(rel)
                if info.is_dir():
                    require(stat.S_IFMT(mode) in (0, stat.S_IFDIR), "Invalid ZIP directory")
                    continue
                require(stat.S_IFMT(mode) in (0, stat.S_IFREG), "Invalid ZIP file type")
                with z.open(info) as data:
                    if rel in _PLUGIN_MANIFEST_SET:
                        raw = data.read()
                        files[rel] = record(mode or 0o644, digest(raw))
                        manifests[rel] = raw
                    else:
                        files[rel] = record(mode or 0o644, file_digest(data))
            require(all(name in manifests for name in PLUGIN_MANIFESTS), "Missing release ZIP plugin manifest")
            check_plugin_manifests((manifests[name] for name in PLUGIN_MANIFESTS), version, "draftmaru")
    return {**fields, "schema": 1, "archiveSha256": archive_hash, "files": files}


def _valid_segment(part, *, is_root=False):
    require(
        part not in ("", ".", "..")
        and part.casefold() != ".git"
        and (not is_root or part.casefold() != META)
        and not _BAD_PATH_RE.search(part),
        "Invalid package path",
    )


def tree_inventory(root, source_receipt=None, *, git_metadata=False):
    root = Path(root)
    receipt = root / ".figma-flow-source.json"
    if source_receipt is not None:
        mode = receipt.lstat().st_mode
        require(stat.S_ISREG(mode) and not mode & 0o7111 and receipt.read_bytes() == source_receipt,
                "Unexpected host source receipt")
    files = {}

    def visit(folder_path, prefix):
        is_root = not prefix
        with os.scandir(folder_path) as entries:
            for entry in entries:
                entry_name = entry.name
                name = entry_name if is_root else f"{prefix}/{entry_name}"
                if is_root:
                    if entry_name == META or (entry_name == ".figma-flow-source.json" and source_receipt is not None):
                        continue
                    if entry_name == ".git" and git_metadata:
                        mode = entry.stat(follow_symlinks=False).st_mode
                        if isinstance(git_metadata, bytes):
                            require(stat.S_ISREG(mode) and not mode & 0o7111 and Path(entry.path).read_bytes() == git_metadata,
                                    "Invalid registered Git worktree pointer")
                        else:
                            require(git_metadata is True and stat.S_ISDIR(mode), "Invalid host Git metadata directory")
                        continue
                _valid_segment(entry_name, is_root=is_root)
                if entry.is_symlink():
                    raise ValueError("Unexpected package file type")
                if entry.is_dir(follow_symlinks=False):
                    before = len(files)
                    visit(entry.path, name)
                    require(len(files) > before, "Empty package directory is not supported")
                elif entry.is_file(follow_symlinks=False):
                    try:
                        fd = os.open(entry.path, _OPEN_REGULAR_FLAGS)
                    except OSError as exc:
                        if exc.errno == errno.ELOOP:
                            raise ValueError("Unexpected package file type") from None
                        raise
                    with os.fdopen(fd, "rb") as data:
                        mode = os.fstat(fd).st_mode
                        require(stat.S_ISREG(mode), "Unexpected package file type")
                        files[name] = record(mode, file_digest(data))
                else:
                    raise ValueError("Unexpected package file type")

    visit(os.fspath(root), "")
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
    asset_name = f"draftmaru-plugin-{version}.zip"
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
    require(isinstance(expected, str) and _DIGEST_RE.fullmatch(expected),
            "Canonical release asset has no SHA-256 digest")
    with tempfile.TemporaryDirectory() as tmp:
        private_zip = Path(tmp) / "release.zip"
        source = Path(archive).open("rb") if archive is not None else request.urlopen(url, timeout=RELEASE_REQUEST_TIMEOUT_SECONDS)
        with source, private_zip.open("xb") as output:
            archive_hash = _copy_and_digest(source, output)
        require("sha256:" + archive_hash == expected, "Canonical ZIP digest mismatch")
        return archive_manifest(private_zip, version, commit, archive_hash=archive_hash)


def org_statement(version, commit, organization, base_hash, files):
    require(bool(organization), "Missing registered organization identity")
    return {**header(version, commit), "schema": 1, "organization": organization,
            "canonicalManifestSha256": base_hash, "candidateTreeSha256": digest(encoded(files))}


def _mark_ancestors(populated_dirs, rel):
    pos = rel.rfind("/")
    while pos != -1:
        parent = rel[:pos]
        if parent in populated_dirs:
            break
        populated_dirs.add(parent)
        pos = parent.rfind("/")


def _verify_inventory(version, canonical_commit, organization, *, canonical_manifest,
                      organization_approval, receipt_bytes, files, manifest_payloads):
    require(receipt_bytes == organization_approval, "Organization snapshot mismatch")
    statement = org_statement(version, canonical_commit, organization, digest(encoded(canonical_manifest)), files)
    require(receipt_bytes == encoded(statement), "Organization snapshot mismatch")
    check_plugin_manifests(manifest_payloads, version)
    return {**statement, "provenanceMode": "keyless-snapshot"}


def verify_candidate(root, version, canonical_commit, organization, *, canonical_manifest,
                     organization_approval, source_receipt=None, git_metadata=False):
    root = Path(root)
    try:
        evidence = root / META
        exact_dir(evidence, {RECEIPT})
        require(all(canonical_manifest.get(k) == v for k, v in header(version, canonical_commit).items()),
                "Canonical release mismatch")
        receipt_bytes = (evidence / RECEIPT).read_bytes()
        require(receipt_bytes == organization_approval, "Organization snapshot mismatch")
        files = tree_inventory(root, source_receipt, git_metadata=git_metadata)
        return _verify_inventory(
            version, canonical_commit, organization,
            canonical_manifest=canonical_manifest,
            organization_approval=organization_approval,
            receipt_bytes=receipt_bytes,
            files=files,
            manifest_payloads=((root / name).read_bytes() for name in PLUGIN_MANIFESTS),
        )
    except (OSError, UnicodeError, RecursionError, KeyError, TypeError) as exc:
        raise ValueError("Invalid snapshot evidence") from exc


def verify_tar_candidate(stream, version, canonical_commit, organization, *, canonical_manifest,
                         organization_approval, package_path="."):
    try:
        require(all(canonical_manifest.get(k) == v for k, v in header(version, canonical_commit).items()),
                "Canonical release mismatch")
        pkg = PurePosixPath(package_path)
        require(not pkg.is_absolute() and ".." not in pkg.parts, "Invalid package path")
        pkg_str = pkg.as_posix()
        rel_prefix = "" if pkg_str == "." else pkg_str + "/"
        rel_prefix_len = len(rel_prefix)
        meta_prefix = META + "/"
        meta_prefix_len = len(meta_prefix)
        files = {}
        dirs = set()
        populated_dirs = set()
        seen = set()
        meta_entries = {}
        manifests = {}
        meta_dir_seen = False
        with tarfile.open(fileobj=stream, mode="r|") as archive:
            for entry in archive:
                if not (entry.isfile() or entry.isdir()):
                    raise UnsupportedArchiveMemberError("Unsupported snapshot archive member")
                raw_name = entry.name
                norm = raw_name.rstrip("/") if entry.isdir() else raw_name
                if rel_prefix:
                    if norm == pkg_str:
                        require(entry.isdir(), "Invalid package path")
                        continue
                    require(raw_name.startswith(rel_prefix), "Invalid package path")
                    rel = norm[rel_prefix_len:]
                else:
                    if entry.isdir() and norm in ("", "."):
                        continue
                    rel = norm
                if rel == META:
                    require(entry.isdir(), "Unexpected or missing provenance evidence")
                    meta_dir_seen = True
                    continue
                if rel.startswith(meta_prefix):
                    meta_dir_seen = True
                    sub = rel[meta_prefix_len:]
                    require(sub == RECEIPT and entry.isfile() and not entry.mode & 0o7111
                            and RECEIPT not in meta_entries,
                            "Unexpected or missing provenance evidence")
                    extracted = archive.extractfile(entry)
                    require(extracted is not None, "Invalid snapshot evidence")
                    meta_entries[RECEIPT] = extracted.read()
                    continue
                valid_path(rel)
                require(rel not in seen, "Duplicate package path")
                seen.add(rel)
                if entry.isdir():
                    dirs.add(rel)
                    continue
                extracted = archive.extractfile(entry)
                require(extracted is not None, "Invalid snapshot evidence")
                if rel in _PLUGIN_MANIFEST_SET:
                    raw = extracted.read()
                    files[rel] = record(entry.mode, digest(raw))
                    manifests[rel] = raw
                else:
                    files[rel] = record(entry.mode, file_digest(extracted))
                _mark_ancestors(populated_dirs, rel)
        require(meta_dir_seen and set(meta_entries) == {RECEIPT}, "Unexpected or missing provenance evidence")
        require(not (dirs - populated_dirs), "Empty package directory is not supported")
        require(all(name in manifests for name in PLUGIN_MANIFESTS), "Invalid snapshot evidence")
        return _verify_inventory(
            version, canonical_commit, organization,
            canonical_manifest=canonical_manifest,
            organization_approval=organization_approval,
            receipt_bytes=meta_entries[RECEIPT],
            files=files,
            manifest_payloads=(manifests[name] for name in PLUGIN_MANIFESTS),
        )
    except UnsupportedArchiveMemberError:
        raise
    except (OSError, UnicodeError, RecursionError, KeyError, TypeError, tarfile.TarError) as exc:
        raise ValueError("Invalid snapshot evidence") from exc


def verify_zip_candidate(archive, version, canonical_commit, organization, *, canonical_manifest,
                         organization_approval, prefix="draftmaru-plugin/"):
    try:
        require(all(canonical_manifest.get(k) == v for k, v in header(version, canonical_commit).items()),
                "Canonical release mismatch")
        prefix_len = len(prefix)
        meta_prefix = META + "/"
        meta_prefix_len = len(meta_prefix)
        seen_raw = set()
        seen_rel = set()
        files = {}
        dirs = set()
        populated_dirs = set()
        meta_entries = {}
        manifests = {}
        meta_dir_seen = False
        with zipfile.ZipFile(archive) as zipped:
            for entry in zipped.infolist():
                require(entry.orig_filename == entry.filename and entry.filename.startswith(prefix),
                        "Unexpected archive prefix.")
                mode = entry.external_attr >> 16
                kind = stat.S_IFMT(mode)
                require(
                    entry.filename not in seen_raw
                    and not (mode & 0o7000)
                    and kind in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG),
                    "Duplicate or unsafe archive member: " + entry.filename,
                )
                seen_raw.add(entry.filename)
                rel = entry.filename[prefix_len:].removesuffix("/")
                if not rel:
                    require(entry.is_dir(), "Duplicate or unsafe archive member: " + entry.filename)
                    continue
                if rel == META:
                    require(entry.is_dir(), "Unexpected or missing provenance evidence")
                    meta_dir_seen = True
                    continue
                if rel.startswith(meta_prefix):
                    meta_dir_seen = True
                    sub = rel[meta_prefix_len:]
                    require(sub == RECEIPT and not entry.is_dir() and not (mode & 0o7111)
                            and RECEIPT not in meta_entries,
                            "Unexpected or missing provenance evidence")
                    with zipped.open(entry) as data:
                        meta_entries[RECEIPT] = data.read()
                    continue
                valid_path(rel)
                require(rel not in seen_rel, "Duplicate or unsafe archive member: " + entry.filename)
                seen_rel.add(rel)
                if entry.is_dir():
                    dirs.add(rel)
                    continue
                with zipped.open(entry) as data:
                    if rel in _PLUGIN_MANIFEST_SET:
                        raw = data.read()
                        files[rel] = record(mode or 0o644, digest(raw))
                        manifests[rel] = raw
                    else:
                        files[rel] = record(mode or 0o644, file_digest(data))
                _mark_ancestors(populated_dirs, rel)
        require(meta_dir_seen and set(meta_entries) == {RECEIPT}, "Unexpected or missing provenance evidence")
        require(not (dirs - populated_dirs), "Empty package directory is not supported")
        require(all(name in manifests for name in PLUGIN_MANIFESTS), "Invalid snapshot evidence")
        return _verify_inventory(
            version, canonical_commit, organization,
            canonical_manifest=canonical_manifest,
            organization_approval=organization_approval,
            receipt_bytes=meta_entries[RECEIPT],
            files=files,
            manifest_payloads=(manifests[name] for name in PLUGIN_MANIFESTS),
        )
    except (OSError, UnicodeError, RecursionError, KeyError, TypeError, zipfile.BadZipFile) as exc:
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
