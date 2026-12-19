#!/usr/bin/env python3
"""Run a deterministic shard of Python unittest files without altering the test set."""
import argparse
import concurrent.futures
import fnmatch
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HEAVY_TEST_FILES = (
    'test_invariants_durable_state.py',
    'test_interactive_capture_release.py',
    'test_snapshot_distribution.py',
    'test_invariants_planners.py',
    'test_invariants_release_guard.py',
    'test_publish_guard.py',
    'test_promote_idea.py',
    'test_owned_production_workspace_interactions.py',
    'test_relay_publication.py',
    'test_booking_design_pipeline.py',
    'test_asset_exchange.py',
    'test_split_marketplace.py',
    'test_owned_production_workspace_rail_memory.py',
    'test_affected_tests.py',
    'test_fork_release_policy.py',
    'test_invariants_graph_core.py',
    'test_design_review.py',
    'test_figma_control.py',
    'test_alignment_audit.py',
    'test_registry_intent.py',
    'test_figma_bridge.py',
    'test_plugin_startup.py',
    'test_fork_archive_admission.py',
    'test_config_transactions.py',
    'test_figma_live_preview.py',
    'test_check_project.py',
    'test_direct_design.py',
    'test_startup_local_clone_changes.py',
    'test_figma_draft.py',
    'test_regressions_0170.py',
    'test_delivery_review.py',
    'test_traceable_handoff.py',
    'test_finalize_history_scope.py',
    'test_graph_generated.py',
    'test_safe_node_tests.py',
    'test_split_marketplace_update.py',
    'test_booking_design_evidence.py',
    'test_figma_workspace.py',
    'test_asset_find_recovery.py',
    'test_review_status.py',
)
_HEAVY_TEST_RANK_SOURCE = HEAVY_TEST_FILES
_HEAVY_TEST_RANK = {name: index for index, name in enumerate(HEAVY_TEST_FILES)}
_WORKER_SENTINEL = '__TEST_SHARDS_JSON__ '


def _heavy_rank():
    global _HEAVY_TEST_RANK, _HEAVY_TEST_RANK_SOURCE
    if _HEAVY_TEST_RANK_SOURCE is not HEAVY_TEST_FILES:
        _HEAVY_TEST_RANK = {name: index for index, name in enumerate(HEAVY_TEST_FILES)}
        _HEAVY_TEST_RANK_SOURCE = HEAVY_TEST_FILES
    return _HEAVY_TEST_RANK


def discover_test_files(start_dir, pattern='test*.py'):
    """Return sorted test files matching unittest.TestLoader.discover semantics."""
    start_path = Path(start_dir).resolve()
    if not start_path.is_dir():
        raise ValueError(f'Test start directory does not exist: {start_dir}')
    found = []

    def walk(directory):
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            if entry.is_dir():
                if (entry / '__init__.py').is_file():
                    walk(entry)
            elif (
                entry.is_file()
                and entry.suffix == '.py'
                and entry.stem.isidentifier()
                and fnmatch.fnmatch(entry.name, pattern)
            ):
                found.append(entry)

    walk(start_path)
    return sorted(found, key=lambda p: p.relative_to(start_path).as_posix())


def select_shard_files(files, shard, total):
    """Select the 1-based shard slice of sorted test files, refusing empty shards."""
    if total < 1:
        raise ValueError(f'Shard total must be >= 1 (got {total})')
    if shard < 1 or shard > total:
        raise ValueError(f'Shard index must be between 1 and {total} (got {shard})')
    file_list = list(files)
    target = shard - 1
    rank = _heavy_rank()
    heavy = []
    light = []
    for index, path in enumerate(file_list):
        name_rank = rank.get(path.name)
        if name_rank is not None:
            heavy.append((name_rank, index))
        else:
            light.append(index)
    if not heavy:
        chosen_indices = light[target::total]
    else:
        heavy.sort()
        stride = total * 2
        chosen_indices = [item[1] for item in heavy[target::stride]]
        chosen_indices.extend(item[1] for item in heavy[stride - 1 - target::stride])
        cycles, rem = divmod(len(heavy), total)
        if rem == 0:
            chosen_indices.extend(light[target::total])
        else:
            short_count = total - rem
            if cycles % 2 == 0:
                if target >= rem and target - rem < len(light):
                    chosen_indices.append(light[target - rem])
            elif target < short_count and target < len(light):
                chosen_indices.append(light[target])
            chosen_indices.extend(light[short_count + target::total])
        chosen_indices.sort()
    selected = [file_list[index] for index in chosen_indices]
    if not selected:
        raise ValueError(
            f'Shard {shard}/{total} selected 0 test files out of {len(file_list)} discovered'
        )
    return selected


def load_shard_suite(start_dir, selected_files, top_level_dir=None):
    """Load unittest cases for selected_files using unittest discover per file."""
    start_path = Path(start_dir).resolve()
    top_path = Path(top_level_dir).resolve() if top_level_dir else start_path
    cwd_str = str(Path.cwd().resolve())
    if cwd_str not in sys.path:
        sys.path.insert(0, cwd_str)
    top_str = str(top_path)
    if top_str not in sys.path:
        sys.path.insert(0, top_str)
    loader = unittest.TestLoader()
    loader._top_level_dir = top_str
    suite = unittest.TestSuite()
    for path in selected_files:
        rel = Path(path).resolve().relative_to(top_path)
        module_name = '.'.join((*rel.parent.parts, rel.stem))
        suite.addTests(loader.loadTestsFromName(module_name))
    if suite.countTestCases() == 0:
        raise ValueError(
            f'Shard selected {len(selected_files)} file(s) but loaded 0 test cases'
        )
    return suite


def resolve_workers(raw):
    """Parse --workers ('auto' or positive integer)."""
    if isinstance(raw, int) and not isinstance(raw, bool):
        count = raw
    elif raw == 'auto':
        return max(1, min(os.cpu_count() or 1, 10))
    else:
        try:
            count = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f'Worker count must be a positive integer or "auto" (got {raw!r})') from exc
    if count < 1:
        raise ValueError(f'Worker count must be >= 1 (got {count})')
    return count


def plan_worker_batches(selected_files, workers, batch_size=5):
    """Partition selected_files into deterministic worker batches without changing coverage."""
    resolve_workers(workers)
    files = list(selected_files)
    if not files:
        return []
    if workers == 1 or len(files) <= 1:
        return [files]
    rank = _heavy_rank()
    heavy = sorted((path for path in files if path.name in rank), key=lambda path: (rank[path.name], str(path)))
    light = [path for path in files if path.name not in rank]
    batches = [[path] for path in heavy]
    if light:
        chunk = min(batch_size, max(1, (len(light) + workers - 1) // workers))
        batch_count = (len(light) + chunk - 1) // chunk
        for offset in range(batch_count):
            batches.append(light[offset::batch_count])
    flattened = [path for batch in batches for path in batch]
    if len(flattened) != len(files) or set(flattened) != set(files):
        raise AssertionError('Worker batch partitioning changed the test file set')
    return batches


def _run_worker_batch(start_path, top_level_dir, batch_files, *, verbose=False):
    with tempfile.TemporaryDirectory(prefix='figma-flow-shard-worker-') as xdg:
        env = {**os.environ, 'XDG_CONFIG_HOME': str(Path(xdg).resolve())}
        command = [
            sys.executable,
            '-B',
            str(Path(__file__).resolve()),
            '--start-dir',
            str(start_path),
        ]
        if top_level_dir is not None:
            command.extend(['--top-level-dir', str(top_level_dir)])
        if verbose:
            command.append('-v')
        command.extend(['--_worker-files', *(str(path) for path in batch_files)])
        process = subprocess.Popen(
            command,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=os.name == 'posix',
        )
        try:
            stdout, stderr = process.communicate()
            code = process.returncode
        finally:
            if os.name == 'posix':
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif process.poll() is None:
                process.kill()
                process.wait()
    meta = None
    clean_lines = []
    for line in stderr.splitlines():
        if line.startswith(_WORKER_SENTINEL):
            try:
                meta = json.loads(line[len(_WORKER_SENTINEL):])
                continue
            except ValueError:
                pass
        clean_lines.append(line)
    clean_stderr = '\n'.join(clean_lines)
    ok = (
        code == 0
        and isinstance(meta, dict)
        and bool(meta.get('successful'))
        and int(meta.get('testsRun', 0)) > 0
    )
    return ok, meta, batch_files, stdout, clean_stderr


def run_parallel(start_path, selected_files, workers, *, top_level_dir=None, verbose=False):
    """Execute selected_files across isolated worker processes without dropping any test."""
    batches = plan_worker_batches(selected_files, workers)
    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, len(batches))) as pool:
        outcomes = list(pool.map(
            lambda batch: _run_worker_batch(start_path, top_level_dir, batch, verbose=verbose),
            batches,
        ))
    elapsed = time.perf_counter() - started
    tests_run = 0
    skipped = 0
    failures = 0
    errors = 0
    bad_batches = 0
    for ok, meta, batch_files, stdout, clean_stderr in outcomes:
        if isinstance(meta, dict):
            tests_run += int(meta.get('testsRun', 0))
            skipped += int(meta.get('skipped', 0))
            batch_failures = int(meta.get('failures', 0))
            batch_errors = int(meta.get('errors', 0))
            failures += batch_failures
            errors += batch_errors
        else:
            batch_failures = 0
            batch_errors = 0
        if not ok:
            bad_batches += 1
            if meta is None or (batch_failures == 0 and batch_errors == 0):
                errors += 1
            label = ', '.join(path.name for path in batch_files)
            print(f'=== FAILED WORKER BATCH ({label}) ===', file=sys.stderr)
            if stdout.strip():
                print(stdout.rstrip(), file=sys.stderr)
            if clean_stderr.strip():
                print(clean_stderr.rstrip(), file=sys.stderr)
    print(f'Ran {tests_run} tests in {elapsed:.3f}s across {workers} workers', file=sys.stderr)
    if bad_batches == 0 and tests_run > 0 and failures == 0 and errors == 0:
        print(f'\nOK (skipped={skipped})' if skipped else '\nOK', file=sys.stderr)
        return 0
    print(f'\nFAILED (failures={failures}, errors={errors})', file=sys.stderr)
    return 1


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start-dir', default='tests')
    parser.add_argument('--pattern', default='test*.py')
    parser.add_argument('--top-level-dir', default=None)
    parser.add_argument('--shard', type=int, default=1, help='1-based shard index (1..total)')
    parser.add_argument('--total', type=int, default=1, help='Total number of shards (>= 1)')
    parser.add_argument('--workers', default='1', help='Worker processes ("1" serial, N >= 1, or "auto")')
    parser.add_argument('--_worker-files', nargs='+', default=None, help=argparse.SUPPRESS)
    parser.add_argument('-v', '--verbose', action='store_true')
    parser.add_argument('--list', action='store_true', dest='list_only')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        workers = resolve_workers(args.workers)
        start_path = Path(args.start_dir).resolve()
        if args._worker_files is not None:
            worker_files = [Path(item).resolve() for item in args._worker_files]
            suite = load_shard_suite(start_path, worker_files, top_level_dir=args.top_level_dir)
            runner = unittest.TextTestRunner(verbosity=2 if args.verbose else 1)
            result = runner.run(suite)
            summary = {
                'testsRun': result.testsRun,
                'skipped': len(result.skipped),
                'failures': len(result.failures),
                'errors': len(result.errors),
                'successful': result.wasSuccessful(),
            }
            print(_WORKER_SENTINEL + json.dumps(summary), file=sys.stderr)
            return 0 if result.wasSuccessful() else 1
        files = discover_test_files(start_path, pattern=args.pattern)
        selected = select_shard_files(files, args.shard, args.total)
        if args.list_only:
            for path in selected:
                print(path.relative_to(start_path).as_posix())
            return 0
        if workers > 1:
            return run_parallel(
                start_path,
                selected,
                workers,
                top_level_dir=args.top_level_dir,
                verbose=args.verbose,
            )
        suite = load_shard_suite(start_path, selected, top_level_dir=args.top_level_dir)
    except ValueError as exc:
        print(f'test_shards: {exc}', file=sys.stderr)
        return 2
    runner = unittest.TextTestRunner(verbosity=2 if args.verbose else 1)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
