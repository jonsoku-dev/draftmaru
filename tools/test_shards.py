#!/usr/bin/env python3
"""Run a deterministic shard of Python unittest files without altering the test set."""
import argparse
import fnmatch
from pathlib import Path
import sys
import unittest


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
    # shortcut: round-robin by sorted filename (index % total); switch to duration-weighted sharding if shard runtime skew grows.
    selected = [path for index, path in enumerate(files) if index % total == shard - 1]
    if not selected:
        raise ValueError(
            f'Shard {shard}/{total} selected 0 test files out of {len(files)} discovered'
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
    suite = unittest.TestSuite()
    for path in selected_files:
        suite.addTests(
            loader.discover(
                start_dir=str(path.parent),
                pattern=path.name,
                top_level_dir=top_str,
            )
        )
    if suite.countTestCases() == 0:
        raise ValueError(
            f'Shard selected {len(selected_files)} file(s) but loaded 0 test cases'
        )
    return suite


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start-dir', default='tests')
    parser.add_argument('--pattern', default='test*.py')
    parser.add_argument('--top-level-dir', default=None)
    parser.add_argument('--shard', type=int, required=True, help='1-based shard index (1..total)')
    parser.add_argument('--total', type=int, required=True, help='Total number of shards (>= 1)')
    parser.add_argument('-v', '--verbose', action='store_true')
    parser.add_argument('--list', action='store_true', dest='list_only')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        start_path = Path(args.start_dir).resolve()
        files = discover_test_files(start_path, pattern=args.pattern)
        selected = select_shard_files(files, args.shard, args.total)
        if args.list_only:
            for path in selected:
                print(path.relative_to(start_path).as_posix())
            return 0
        suite = load_shard_suite(start_path, selected, top_level_dir=args.top_level_dir)
    except ValueError as exc:
        print(f'test_shards: {exc}', file=sys.stderr)
        return 2
    runner = unittest.TextTestRunner(verbosity=2 if args.verbose else 1)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
