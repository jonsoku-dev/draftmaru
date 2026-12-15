"""Measure local Design sync stages on a deterministic, fully bound spacing update."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter_ns


def spacing_system(count):
    tokens, components, variables, nodes = {}, {}, [], []
    for i in range(count):
        properties, bindings = {}, {}
        for field in ('paddingLeft', 'paddingRight', 'paddingTop', 'paddingBottom'):
            name = f'spacing/{i}/{field}'
            identity = f'var-{len(tokens)}'
            tokens[name] = {'type': 'FLOAT', 'value': 16}
            variables.append({'id': identity, 'name': name, 'resolvedType': 'FLOAT',
                              'valuesByMode': {'mode': 16}, 'variableCollectionId': 'collection'})
            properties[field] = name
            bindings[field] = {'type': 'VARIABLE_ALIAS', 'id': identity}
        main, instance = f'main-{i}', f'instance-{i}'
        components[f'card-{i}'] = {'properties': properties, 'web': {'selector': f'#card-{i}'},
                                  'native': {'mainKeys': [main], 'instanceKeys': [instance]}}
        for key, kind in ((main, 'COMPONENT'), (instance, 'INSTANCE')):
            nodes.append({'id': key, 'type': kind, 'parentId': 'page', 'mainComponentId': main,
                          **dict.fromkeys(properties, 16), 'boundVariables': bindings})
    return ({'design_system': {'version': 1, 'tokens': tokens, 'components': components}},
            {'fileKey': 'file', 'pageId': 'page', 'variables': variables, 'nodes': nodes,
             'collections': [{'id': 'collection', 'modes': [{'modeId': 'mode'}], 'defaultModeId': 'mode'}]})


def sample(sync, size):
    graph, native = spacing_system(size)
    results = {}

    def measure(stage, fn, *args):
        start = perf_counter_ns()
        value = fn(*args)
        ms = (perf_counter_ns() - start) / 1e6
        raw = (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)).encode()
        results[stage] = {'ms': ms, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
        return value

    plan = measure('plan', sync.build_plan, graph, native)
    actual = measure('normalize', sync.normalize, native, plan)
    measure('verify', sync.verify_readback, plan, actual)
    plan['pairing'] = False
    plan['previous_graph_sha256'] = plan['graph_sha256']
    for token in plan['tokens']:
        token['value'] = 18
        graph['design_system']['tokens'][token['key']]['value'] = 18
    plan['graph_sha256'] = sync.resolve_design_system(graph)['graphSha256']
    manifest = measure('manifest', sync.selection_manifest, plan)
    if len(manifest['changes']) != 8 * size:
        raise ValueError('incomplete change coverage')
    measure('panel', sync.graph_panel, 'sync', plan, plan, 'fixed-session')
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('components', type=int, choices=(32, 256, 1024, 2048))
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo.resolve() / 'tools'))
    import graph_sync
    print(json.dumps(sample(graph_sync, args.components)))
