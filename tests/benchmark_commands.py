"""Measure everyday commands: the best wall time of fresh processes, with no cached bytecode.

Pass --repo to measure another checkout on the same machine. The direction review hashes show whether its output changed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter

COMMANDS = {
    'publish_guard tree': ['tools/publish_guard.py', 'tree'],
    'ssot_scan check': ['tools/ssot_scan.py', 'check'],
    'maintenance check': ['tools/maintenance.py', 'check'],
    'figma_control setup-status': ['tools/figma_control.py', 'setup-status'],
    'figma_workspace --help': ['tools/figma_workspace.py', '--help'],
}


def direction_review(repo):
    """Draft, agent review and selection on the test fixture; returns the hashes of the two rendered files."""
    sys.path[:0] = [str(repo / 'tests'), str(repo / 'tools')]
    from direction_fixture import selected_direction
    with tempfile.TemporaryDirectory() as base, selected_direction(base) as case:
        out = Path(case.manifest).parent
        return {name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in ('review.html', 'direction-comparison.jpg')}


def best(argv, repo, repeat):
    times = []
    for _ in range(repeat):
        start = perf_counter()
        result = subprocess.run([sys.executable, '-B', *argv], cwd=repo, capture_output=True, text=True, check=False)
        times.append(round((perf_counter() - start) * 1000, 1))
    return min(times), result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--repeat', type=int, default=5)
    parser.add_argument('--direction-review', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    repo = args.repo.resolve()
    if args.direction_review:
        print(json.dumps(direction_review(repo)))
    else:
        rows = {label: best(argv, repo, args.repeat)[0] for label, argv in COMMANDS.items()}
        rows['direction review'], review = best([__file__, '--repo', str(repo), '--direction-review'], repo, args.repeat)
        print(json.dumps({'best_ms': rows, 'direction_review_sha256': json.loads(review.stdout)}, indent=2))
