# Optional: verify that a copy matches an original release

You do not need this page to fork, copy, install or publish Draftmaru. See [use Draftmaru in your own fork, copy or marketplace](../CONTRIBUTING.md#forks).

It is for an organization that needs a machine check that its copy comes from the latest stable release of the original and that the organization approved it. Such a copy must use the same version as that release.

| Your repository | Method |
|---|---|
| A fork that keeps the Git history of the original | [Git lineage check](#git-lineage) |
| A separate repository that started from a ZIP or copied files | [Keyless snapshot](#keyless-snapshot) |

Both methods end with `python3 -B tools/fork_release_policy.py --checkout . --ref HEAD`. If the plugin is in a subfolder, add `--package-path RELATIVE_DIR`. On the installed side, `plugin_startup.py require --strict-source` demands the same proof. For a catalog, `--strict-source` needs a stable version and the full commit `sha` in the [catalog entry](../CONTRIBUTING.md#separate-git-catalog).

<a id="git-lineage"></a>

## A fork that keeps the Git history

1. Merge the commit of the original's latest stable tag into your branch. A ZIP copy, squash or cherry-pick leaves that commit out of your history and fails. Use a snapshot instead.
2. Set `CANONICAL_COMMIT` to that commit. `git merge-base --is-ancestor "$CANONICAL_COMMIT" HEAD` must exit with 0. Keep the version in both plugin manifests equal to the original's.
3. In a job of your own with the full history, run `fork_release_policy.py` and check for `status: aligned`. Tag the same commit with your organization's tag. To repeat the check while you build the ZIP, run `python3 -B tools/release_archive.py --verify-lineage --ref "$ORG_TAG" --archive "$OUT_ZIP"`.

To keep fork maintainers from removing the check, run it in a job that they cannot change, and protect the release branches and tags. Run the checker from a checkout of the original that you reviewed, not from the fork: `python3 -IB "$VERIFIER/tools/fork_release_policy.py" --package-path . --checkout "$CANDIDATE" --ref "$REF"`. Version 4.1.0 and earlier had a reusable GitHub workflow for this. A pinned commit SHA of such a version still works.

<a id="keyless-snapshot"></a>

## Keyless snapshot

The checker looks up the latest stable tag and commit of the original. It compares the ZIP with the SHA-256 in the official release API, then checks the commit in the ZIP comment and the path, executable bit and SHA-256 of each file. Your approval is a protected tag in your own repository. You need no signing key and no trust file on the installing machine.

1. Download the official ZIP of the latest stable release to `ZIP`. Extract the files under `draftmaru-plugin/` into a clean folder, `PACKAGE`, and apply your changes. Keep only the files to ship and their executable bits. Set `VERSION` to the version without a prefix, `COMMIT` to the full commit SHA of the original tag, and `VERIFIER` to a checkout of the original that you reviewed.
2. Review the added, changed and deleted files and the SHA-256 of the final tree. Keep the digest in your approval record. Use it as `APPROVED_TREE_SHA256` in the next step.

   ```sh
   python3 -B "$VERIFIER/tools/snapshot_provenance.py" plan \
     --root "$PACKAGE" --version "$VERSION" --canonical-commit "$COMMIT" --zip "$ZIP"
   ```

3. Run this in your protected release job. `ORG_URI` is the normalized URL of the repository that publishes your releases and approval tags, for example `https://github.com/acme/draftmaru`.

   ```sh
   python3 -B "$VERIFIER/tools/snapshot_provenance.py" prepare \
     --root "$PACKAGE" --version "$VERSION" --canonical-commit "$COMMIT" --zip "$ZIP" \
     --organization "$ORG_URI" --approved-tree-sha256 "$APPROVED_TREE_SHA256"
   ```

4. Commit the generated `.draftmaru-provenance/snapshot.json` with your release. Then publish a commit that holds only the same bytes as `snapshot.json` in its root, and point the tag `refs/tags/draftmaru-approvals/v<VERSION>` at it. `ORG_REMOTE` is your registered remote.

   ```sh
   blob=$(git hash-object -w -- "$PACKAGE/.draftmaru-provenance/snapshot.json")
   tree=$(printf '100644 blob %s\tsnapshot.json\n' "$blob" | git mktree)
   approval=$(git commit-tree "$tree" -m "Approve Draftmaru $VERSION")
   git push "$ORG_REMOTE" "$approval:refs/tags/draftmaru-approvals/v$VERSION"
   ```

   Let only the approval job create these tags, and forbid changing or deleting them. Require review on the branch that holds the approval job, and restrict direct changes to it.

5. When the tag is on the remote, run `python3 -B "$VERIFIER/tools/fork_release_policy.py" --checkout . --ref HEAD` on your commit. Build the ZIP with `tools/release_archive.py --ref "$ORG_TAG" --archive "$OUT_ZIP"`. Ship from the approved tag, then run the startup check on an actual install.

With the snapshot marker, the startup check, the lineage check and ZIP packaging all look up the original release and your approval tag. They block when the approval is missing or different, or when a file or executable bit changed after approval. To stop using the strict check, leave `.draftmaru-provenance/` out of your next release.
