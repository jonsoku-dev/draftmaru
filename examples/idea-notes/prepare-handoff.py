"""Copy the Idea Notes project and bind its list renderer to a Design frame."""
import argparse
import json
from pathlib import Path
import shutil


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--out', required=True, type=Path)
for field in ('file-key', 'page-id', 'node-id'):
    parser.add_argument('--' + field, required=True)
args = parser.parse_args()

shutil.copytree(Path(__file__).resolve().parent, args.out, ignore=shutil.ignore_patterns(Path(__file__).name))
graph_path = args.out / 'graph.json'
graph = json.loads(graph_path.read_text())
code = next(row for row in graph['nodes'] if row['id'] == 'CODE-001')
code['source'] = 'app/app.js#render'
graph_path.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + '\n')
bindings_path = args.out / 'bindings.json'
bindings = json.loads(bindings_path.read_text())
bindings['traceable_handoff'] = {'targets': {'SCR-001': {
    'figma': {'file_key': args.file_key, 'page_id': args.page_id, 'node_id': args.node_id},
    'code_node': 'CODE-001',
}}}
bindings_path.write_text(json.dumps(bindings, ensure_ascii=False, indent=2) + '\n')
