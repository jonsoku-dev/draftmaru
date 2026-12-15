#!/usr/bin/env python3
"""Project a planning graph to editable Design frames. Only prepare, never run a write."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
from pathlib import Path
import re

from graph_document import decode_json
from design_adoption import exact, require
import schema_ids

from platform_setup import PLATFORMS


def projection(graph):
    exact(graph, 'id version plan requirement shared platforms steps')
    require(isinstance(graph['id'], str) and re.fullmatch('[a-z][a-z0-9-]{0,49}', graph['id'])
            and graph['version'] == 1, 'Unknown platform graph')
    shared = graph['shared']
    exact(shared, 'tokens roles states')
    exact(shared['tokens'], 'surface accent ink radius')
    exact(shared['roles'], 'title summary edit save cancel')
    exact(shared['states'], 'confirmed editing')
    exact(graph['platforms'], 'web ios android')
    texts = [graph['plan'], graph['requirement'], *shared['roles'].values(), *shared['states'].values()]
    require(all(isinstance(s, str) and 0 < len(s.strip()) <= 120 for s in texts), 'Bounded planning labels required')
    require(isinstance(graph['steps'], list) and 2 <= len(graph['steps']) <= 16, 'Bounded steps required')
    rows = []
    for index, step in enumerate(graph['steps']):
        exact(step, 'state action dates amount')
        require(step['state'] in ('confirmed', 'editing') and
                step['action'] in ('open', 'edit', 'save', 'cancel', '1박', '2박') and
                (index == 0) == (step['action'] == 'open') and
                all(isinstance(s, str) and 0 < len(s) <= 48 for s in (step['dates'], step['amount'])),
                'Invalid booking step')
        rows.append(dict(step, state=shared['states'][step['state']]))
    result = {}
    for name in PLATFORMS:
        spec = graph['platforms'][name]
        require(isinstance(spec, dict) and set(spec) <= {'width','navigation','control','layout','large','tokens'},
                'Undeclared platform override')
        width, scale = spec.get('width'), spec.get('large')
        require(type(width) is int and 320 <= width <= 960 and type(scale) in (int, float) and 1 <= scale <= 2,
                'Invalid width or large type size')
        require(spec.get('navigation') in ('inline','stack','back') and
                spec.get('control') in ('button','segmented','filter-chip') and
                spec.get('layout') in ('center','safe-area','column'), 'Unknown platform convention')
        overrides = spec.get('tokens', {})
        require(isinstance(overrides, dict) and overrides.keys() <= shared['tokens'].keys(), 'Unknown token override')
        tokens = {**shared['tokens'], **overrides}
        require(type(tokens['radius']) is int and 0 <= tokens['radius'] <= 32 and
                all(isinstance(tokens[k], str) and re.fullmatch('#[0-9a-fA-F]{6}', tokens[k])
                    for k in ('surface', 'ink', 'accent')), 'Invalid platform token')
        result[name] = dict(spec, tokens=tokens)
    return dict(id=graph['id'], plan=graph['plan'], note=graph['requirement'],
                roles=shared['roles'], steps=rows, platforms=result)


def compile_review(spec, pins=None):
    exact(spec, 'graph approved large runs')
    exact(spec['graph'], 'path sha256')
    path = Path(spec['graph']['path'])
    require(path.is_absolute() and path.resolve() == path and path.is_file(), 'Regular local planning graph required')
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require(spec['graph']['sha256'] == digest and type(spec['large']) is bool and
            (spec['approved'] is None or isinstance(spec['approved'], str) and re.fullmatch('[a-f0-9]{64}', spec['approved'])),
            'Recheck the approved revision and planning graph')
    data = projection(decode_json(raw))
    structure = dict(data, platforms={name:dict({k:v for k,v in item.items() if k not in ('tokens','large')},
                                              radius=item['tokens']['radius'])
                                     for name,item in data['platforms'].items()})
    fingerprint = hashlib.sha256(json.dumps(structure,sort_keys=True).encode()).hexdigest()
    runs = spec['runs']
    require(isinstance(runs, list) and len(runs) <= len(PLATFORMS) and (not runs or spec['large']),
            'Use at most one large-text observation per target')
    evidence = {}
    from platform_report import checked
    for row in runs:
        exact(row,'path sha256')
        report = Path(row['path'])
        require(report.is_absolute() and report.resolve() == report and report.name == 'result.json',
                'Use the original verification result')
        record, attachments = checked(report, decode_json(raw), digest)
        request = record['request']
        target = request['platform']
        require(row['sha256'] == attachments[0][1] and target not in evidence and request['large'] is True,
                'Missing or stale large-text observation')
        evidence[target] = dict(result=record['status'], sha256=row['sha256'], build=request['environment']['build'])
        if pins is not None:
            pins.extend(dict(path=str(file),sha256=checksum) for file,checksum in attachments)
    return dict(data, sha256=digest, structure=fingerprint, approved=spec['approved'], large=spec['large'],
                evidence=evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('graph', 'file-key', 'page-id', 'out'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--approved')
    parser.add_argument('--run', type=Path, action='append', default=[])
    parser.add_argument('--large', action='store_true')
    args = parser.parse_args()
    path = Path(args.graph).resolve(strict=True)
    spec = dict(graph=dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest()),
                approved=args.approved, large=args.large,
                runs=[dict(path=str(run.resolve()), sha256=hashlib.sha256(run.read_bytes()).hexdigest())
                      for run in args.run])
    plan = dict(schema=schema_ids.ID['nativeEditPlan'], file_key=args.file_key, page_id=args.page_id,
                platform_review=spec)
    from native_edit import validate_plan
    validate_plan(plan)
    with Path(args.out).open('x') as output:
        json.dump(plan, output, ensure_ascii=False, indent=2)
    print(json.dumps(compile_review(spec), ensure_ascii=False))


if __name__ == '__main__':
    main()
