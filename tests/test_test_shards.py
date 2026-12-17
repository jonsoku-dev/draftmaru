"""Verify deterministic unittest sharding covers the full discovered suite cleanly."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import test_shards


def collect_test_ids(suite):
    ids = []

    def walk(node):
        for item in node:
            if isinstance(item, unittest.TestSuite):
                walk(item)
            else:
                ids.append(item.id())

    walk(suite)
    return ids


class TestShardsTests(unittest.TestCase):
    def test_shards_cover_full_unittest_discover_without_overlap(self):
        tests_dir = ROOT / 'tests'
        full_suite = unittest.TestLoader().discover(start_dir=str(tests_dir))
        full_ids = collect_test_ids(full_suite)
        full_set = set(full_ids)
        self.assertEqual(len(full_ids), len(full_set), 'Full discover must have unique test IDs')

        files = test_shards.discover_test_files(tests_dir)
        self.assertIn((tests_dir / 'test_test_shards.py').resolve(), files)

        for total in (4, 3):
            with self.subTest(total=total):
                seen = set()
                shard_counts = []
                for shard in range(1, total + 1):
                    selected = test_shards.select_shard_files(files, shard, total)
                    self.assertTrue(selected)
                    suite = test_shards.load_shard_suite(tests_dir, selected)
                    ids = collect_test_ids(suite)
                    id_set = set(ids)
                    self.assertEqual(len(ids), len(id_set), f'Duplicate IDs within shard {shard}/{total}')
                    overlap = seen & id_set
                    self.assertEqual(overlap, set(), f'Overlap with earlier shards in {shard}/{total}: {overlap}')
                    seen |= id_set
                    shard_counts.append(len(ids))
                self.assertEqual(seen, full_set)
                self.assertEqual(sum(shard_counts), len(full_ids))

    def test_empty_shard_fails_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('test_alpha.py', 'test_beta.py'):
                (root / name).write_text(
                    'import unittest\n'
                    'class Sample(unittest.TestCase):\n'
                    '    def test_ok(self): self.assertTrue(True)\n',
                    encoding='utf-8',
                )
            for extra in ([], ['--list']):
                with self.subTest(extra=extra):
                    proc = subprocess.run(
                        [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                         '--start-dir', str(root), '--shard', '3', '--total', '4', *extra],
                        capture_output=True, text=True, timeout=30,
                    )
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn('0 test files', proc.stderr)
            for shard in (1, 2):
                proc = subprocess.run(
                    [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                     '--start-dir', str(root), '--shard', str(shard), '--total', '2'],
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_zero_test_cases_in_selected_file_fails_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'test_empty.py').write_text('VALUE = 1\n', encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                 '--start-dir', str(root), '--shard', '1', '--total', '1'],
                capture_output=True, text=True, timeout=30,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('0 test cases', proc.stderr)

    def test_invalid_shard_arguments_fail_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'test_one.py').write_text(
                'import unittest\nclass T(unittest.TestCase):\n    def test_x(self): pass\n',
                encoding='utf-8',
            )
            for shard, total in ((0, 4), (5, 4), (1, 0), (-1, 2)):
                with self.subTest(shard=shard, total=total):
                    proc = subprocess.run(
                        [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                         '--start-dir', str(root), '--shard', str(shard), '--total', str(total)],
                        capture_output=True, text=True, timeout=30,
                    )
                    self.assertNotEqual(proc.returncode, 0)

    def test_subpackage_discovery_matches_unittest_discover(self):
        saved_path, saved_modules = list(sys.path), set(sys.modules)
        self.addCleanup(lambda: (
            sys.path.__setitem__(slice(None), saved_path),
            [sys.modules.pop(name, None) for name in set(sys.modules) - saved_modules],
        ))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'test_root.py').write_text(
                'import unittest\nclass RootT(unittest.TestCase):\n    def test_r(self): pass\n',
                encoding='utf-8',
            )
            pkg = root / 'nested_pkg'
            pkg.mkdir()
            (pkg / '__init__.py').write_text('', encoding='utf-8')
            (pkg / 'test_nested.py').write_text(
                'import unittest\nclass NestedT(unittest.TestCase):\n    def test_n(self): pass\n',
                encoding='utf-8',
            )
            plain = root / 'not_a_pkg'
            plain.mkdir()
            (plain / 'test_ignored.py').write_text(
                'import unittest\nclass IgnoredT(unittest.TestCase):\n    def test_i(self): pass\n',
                encoding='utf-8',
            )
            full_ids = set(collect_test_ids(unittest.TestLoader().discover(start_dir=str(root))))
            files = test_shards.discover_test_files(root)
            union = set()
            for shard in (1, 2):
                selected = test_shards.select_shard_files(files, shard, 2)
                union |= set(collect_test_ids(test_shards.load_shard_suite(root, selected)))
            self.assertEqual(union, full_ids)
            self.assertEqual(len(union), 2)

    def test_script_invocation_puts_cwd_on_sys_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / 'sample_pkg'
            pkg.mkdir()
            (pkg / '__init__.py').write_text('ANSWER = 42\n', encoding='utf-8')
            tests_dir = root / 'suite'
            tests_dir.mkdir()
            (tests_dir / 'test_cwd_import.py').write_text(
                'import unittest\n'
                'from sample_pkg import ANSWER\n'
                'class CwdImportTests(unittest.TestCase):\n'
                '    def test_imports_from_cwd(self): self.assertEqual(ANSWER, 42)\n',
                encoding='utf-8',
            )
            proc = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                 '--start-dir', 'suite', '--shard', '1', '--total', '1'],
                cwd=root, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn('Ran 1 test', proc.stderr)

    def test_ci_workflow_shards_are_isolated_and_cover_all_shards(self):
        for rel in ('library/delivery/test.yml.in', '.github/workflows/test.yml'):
            text = (ROOT / rel).read_text(encoding='utf-8')
            self.assertIn('fail-fast: false', text, rel)
            shard_lines = [line for line in text.splitlines() if 'tools/test_shards.py' in line]
            self.assertTrue(shard_lines, rel)
            self.assertTrue(all('tools/test_env.py' in line for line in shard_lines), rel)
            shard_entries = [int(m.group(1)) for m in re.finditer(r'kind:\s*shard\s*\n\s*shard:\s*(\d+)', text)]
            self.assertTrue(shard_entries, f'{rel} must declare kind: shard entries')
            expected_total = len(shard_entries)
            self.assertEqual(sorted(shard_entries), list(range(1, expected_total + 1)), rel)
            for shard in range(1, expected_total + 1):
                self.assertIn(f'shard: {shard}', text, f'{rel} missing shard {shard}')
            for line in shard_lines:
                self.assertIn('--shard "${{ matrix.shard }}"', line, rel)
                total_match = re.search(r'--total\s+(\d+)', line)
                self.assertIsNotNone(total_match, f'{rel} missing --total on shard command: {line}')
            # A step without the condition would run on the push that skips every other step.
            _lookup, *steps = text.split('    steps:\n', 1)[1].split('\n      - ')
            for step in steps:
                self.assertIn("if: steps.pull_request.outputs.passed != 'true'", step, rel)
                self.assertEqual(int(total_match.group(1)), expected_total, rel)
            self.assertIn('kind: other', text, rel)

    def test_plan_worker_batches_partitions_exact_files_and_prioritizes_heavy_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = ('test_alpha.py', 'test_beta.py', 'test_figma_control.py', 'test_snapshot_distribution.py', 'test_zeta.py')
            files = []
            for name in names:
                p = root / name
                p.write_text('import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n', encoding='utf-8')
                files.append(p.resolve())
            batches = test_shards.plan_worker_batches(files, workers=4, batch_size=2)
            self.assertEqual([b[0].name for b in batches[:2]], ['test_snapshot_distribution.py', 'test_figma_control.py'])
            self.assertEqual(len(batches[0]), 1)
            self.assertEqual(len(batches[1]), 1)
            flattened = [p for batch in batches for p in batch]
            self.assertEqual(len(flattened), len(files))
            self.assertEqual(set(flattened), set(files))

    def test_parallel_workers_run_full_temp_suite_and_match_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for idx in range(4):
                (root / f'test_m{idx}.py').write_text(
                    f'import os, unittest\nclass M{idx}(unittest.TestCase):\n'
                    f'    def test_case(self): self.assertTrue(bool(os.environ.get("XDG_CONFIG_HOME")))\n',
                    encoding='utf-8',
                )
            proc = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                 '--start-dir', str(root), '--workers', '2'],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn('Ran 4 tests', proc.stderr)

    def test_parallel_workers_fail_nonzero_on_failing_test(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'test_ok.py').write_text(
                'import unittest\nclass Ok(unittest.TestCase):\n    def test_ok(self): pass\n',
                encoding='utf-8',
            )
            (root / 'test_bad.py').write_text(
                'import unittest\nclass Bad(unittest.TestCase):\n    def test_fail(self): self.fail("boom")\n',
                encoding='utf-8',
            )
            proc = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                 '--start-dir', str(root), '--workers', '2'],
                capture_output=True, text=True, timeout=30,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('boom', proc.stderr)
            self.assertIn('FAILED (failures=1', proc.stderr)

    def test_parallel_workers_fail_nonzero_on_empty_test_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'test_ok.py').write_text(
                'import unittest\nclass Ok(unittest.TestCase):\n    def test_ok(self): pass\n',
                encoding='utf-8',
            )
            (root / 'test_empty.py').write_text('VALUE = 1\n', encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                 '--start-dir', str(root), '--workers', '2'],
                capture_output=True, text=True, timeout=30,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('0 test cases', proc.stderr)

    def test_invalid_worker_arguments_fail_exit_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'test_one.py').write_text(
                'import unittest\nclass T(unittest.TestCase):\n    def test_x(self): pass\n',
                encoding='utf-8',
            )
            for raw in ('0', '-2', 'bogus'):
                with self.subTest(raw=raw):
                    proc = subprocess.run(
                        [sys.executable, '-B', str(ROOT / 'tools/test_shards.py'),
                         '--start-dir', str(root), '--workers', raw],
                        capture_output=True, text=True, timeout=30,
                    )
                    self.assertEqual(proc.returncode, 2)

    def test_select_shard_files_balances_heavy_files_and_preserves_order(self):
        files = test_shards.discover_test_files(ROOT / 'tests')
        heavy_names = set(test_shards.HEAVY_TEST_FILES)
        shards = [test_shards.select_shard_files(files, shard, 4) for shard in range(1, 5)]
        heavy_counts = [sum(1 for path in shard if path.name in heavy_names) for shard in shards]
        total_counts = [len(shard) for shard in shards]
        self.assertLessEqual(max(heavy_counts) - min(heavy_counts), 1, heavy_counts)
        self.assertLessEqual(max(total_counts) - min(total_counts), 1, total_counts)
        top_four = list(test_shards.HEAVY_TEST_FILES[:4])
        top_owners = {
            name: index
            for index, shard in enumerate(shards)
            for path in shard
            if (name := path.name) in top_four
        }
        self.assertEqual(len(set(top_owners.values())), 4, top_owners)
        for shard in shards:
            self.assertEqual(shard, sorted(shard, key=files.index))

    def test_plan_worker_batches_interleaves_same_prefix_light_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = [f'test_a_{i}.py' for i in range(4)] + [f'test_z_{i}.py' for i in range(4)]
            files = []
            for name in names:
                p = root / name
                p.write_text('import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n', encoding='utf-8')
                files.append(p.resolve())
            batches = test_shards.plan_worker_batches(files, workers=2, batch_size=2)
            self.assertEqual(len(batches), 4)
            for batch in batches:
                prefixes = {path.name[:6] for path in batch}
                self.assertEqual(len(prefixes), 2, [path.name for path in batch])

    def test_select_shard_files_matches_reference_snake_bucket_algorithm(self):
        rank = {name: index for index, name in enumerate(test_shards.HEAVY_TEST_FILES)}

        def reference(files, shard, total):
            file_list = list(files)
            heavy = sorted(
                (index for index, path in enumerate(file_list) if path.name in rank),
                key=lambda index: (rank[file_list[index].name], index),
            )
            light = [index for index, path in enumerate(file_list) if path.name not in rank]
            buckets = [[] for _ in range(total)]
            for pos, index in enumerate(heavy):
                cycle, offset = divmod(pos, total)
                bucket = offset if cycle % 2 == 0 else total - 1 - offset
                buckets[bucket].append(index)
            for index in light:
                bucket = min(range(total), key=lambda idx: (len(buckets[idx]), idx))
                buckets[bucket].append(index)
            return [file_list[index] for index in sorted(buckets[shard - 1])]

        for heavy_count in (0, 1, 3, 5, 8, 12):
            for light_count in (0, 1, 2, 7, 13):
                if heavy_count + light_count == 0:
                    continue
                files = [Path(f'tests/{name}') for name in test_shards.HEAVY_TEST_FILES[:heavy_count]]
                files += [Path(f'tests/test_light_{idx:02d}.py') for idx in range(light_count)]
                files.sort()
                for total in range(1, min(len(files), 7) + 1):
                    for shard in range(1, total + 1):
                        self.assertEqual(
                            test_shards.select_shard_files(files, shard, total),
                            reference(files, shard, total),
                            (heavy_count, light_count, total, shard),
                        )


if __name__ == '__main__':
    unittest.main()
