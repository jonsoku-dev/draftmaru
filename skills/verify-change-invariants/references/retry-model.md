# Recovery model with TLC

[RetryCommit.tla](examples/RetryCommit.tla) models two operations interleaving around a durable append to a shared ledger. A crash loses the operation's volatile phase. Recovery reconstructs it by consulting the ledger. The [normal configuration](examples/RetryCommit.cfg) checks that completed operations have a ledger entry and that each operation commits at most once. The [negative configuration](examples/RetryCommitNegative.cfg) changes only recovery so it forgets an existing commit. Its expected trace commits one operation, crashes it, recovers it as ready and commits it again.

The model assumes an atomic, durable append, unique operation identities across retries, and crash or recovery events for either operation. The ledger can contain at most two entries in the normal model. The scope is safety over two operations. Progress, storage corruption and multiple workers sharing an operation identity are outside this example.

From the project root, set `VERIFY_CHANGE_SKILL_DIR` and `TLA2TOOLS_JAR` to the locations of this skill directory and an existing TLA+ Tools release v1.7.4 JAR. Use absolute paths for both. Use `TLC_JAVA` only if the Java launcher is outside your PATH. The example uses TLA+'s standard library. The commands run TLC in a temporary sibling of the project and print both logs.

```sh
(
  set -eu
  : "${VERIFY_CHANGE_SKILL_DIR:?Set the skill directory}"
  : "${TLA2TOOLS_JAR:?Set the TLA+ Tools v1.7.4 JAR path}"
  project_dir=$(pwd -P)
  model_dir=$(mktemp -d "$(dirname "$project_dir")/verify-retry.XXXXXX")
  trap 'rm -rf "$model_dir"' EXIT
  cp "$VERIFY_CHANGE_SKILL_DIR"/references/examples/RetryCommit* "$model_dir/"
  cd "$model_dir"
  "${TLC_JAVA:-java}" -cp "$TLA2TOOLS_JAR" tlc2.TLC -workers 1 \
    -config RetryCommit.cfg RetryCommit.tla > normal.log 2>&1 || {
      cat normal.log
      exit 1
    }
  cat normal.log
  grep -F 'Model checking completed. No error has been found.' normal.log

  negative_status=0
  "${TLC_JAVA:-java}" -cp "$TLA2TOOLS_JAR" tlc2.TLC -workers 1 \
    -config RetryCommitNegative.cfg RetryCommit.tla > negative.log 2>&1 ||
    negative_status=$?
  cat negative.log
  test "$negative_status" -ne 0
  grep -F 'Invariant NoDuplicateCommit is violated.' negative.log
)
```

When adapting this example, map `Commit` and `Recover` to the actual write and retry paths. Model extra steps if a crash can occur partway through them. Replay the duplicate-commit trace using the real entry point with a fault immediately after the durable write, then verify the final persisted result.
