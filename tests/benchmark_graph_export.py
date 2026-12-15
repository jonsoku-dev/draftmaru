"""Time a complete local initial export with repeated, nested Design instances."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter_ns
from unittest.mock import patch

from benchmark_graph_sync import spacing_system


def nested_cards(count, copies):
    graph, native = spacing_system(count)
    nodes = native['nodes']
    for i, card in enumerate(graph['design_system']['components'].values()):
        instance = nodes[2 * i + 1]
        for j in range(1, copies):
            key = f'instance-{i}-{j}'
            card['native']['instanceKeys'].append(key)
            nodes.append({**instance, 'id': key})
    for node in nodes.copy():
        root = node['id']
        for name, parent in [('header', ''), ('body', ''), ('footer', ''), ('icon', 'header'),
                             ('title', 'header'), ('content', 'body'), ('label', 'content'), ('action', 'footer')]:
            nodes.append({'id': f'{root}/{name}', 'parentId': f'{root}/{parent}' if parent else root,
                          'type': 'TEXT' if name in ('label', 'title') else 'FRAME'})
    return graph, native


def sample(sync, count, copies):
    graph, native = nested_cards(count, copies)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source, bundle, web = root / 'graph.json', root / 'bundle', root / 'tokens.mjs'
        source.write_text(json.dumps(graph))
        with patch.object(sync.secrets, 'token_urlsafe', return_value='fixed-benchmark-session'):
            start = perf_counter_ns()
            sync.export_bundle(source, bundle, web, baseline=native)
            ms = (perf_counter_ns() - start) / 1e6
        files = [web, *sorted(bundle.iterdir())]
        return {'ms': ms, 'nodes': len(native['nodes']),
                'sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--cards', type=int, choices=(8, 128), default=128)
    parser.add_argument('--copies', type=int, choices=(2, 24), default=24)
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo.resolve() / 'tools'))
    import graph_sync
    print(json.dumps(sample(graph_sync, args.cards, args.copies)))
