#!/usr/bin/env python3
"""Compile Figma Design prototype flows (flowStartingPoints & reactions) into multi-device journeys."""
from __future__ import annotations

if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
from collections import deque
import json
from pathlib import Path
import sys

import private_io
import runtime_limits
import schema_ids

_SUPPORTED_TRIGGERS = {'ON_CLICK', 'ON_DRAG', 'MOUSE_DOWN', 'ON_PRESS', 'AFTER_TIMEOUT'}
_BACK_NAV_TYPES = {'BACK', 'CLOSE'}
_SAME_SCREEN_NAV_TYPES = {'CHANGE_TO', 'SCROLL_TO'}


def _farm_limits():
    return runtime_limits.LIMITS['deviceFarm']


def _check_not_control_envelope(doc: dict, label: str = 'input') -> None:
    if not isinstance(doc, dict):
        raise ValueError('Figma prototype document must be an object')
    if 'result' in doc and ('plan_id' in doc or 'operation_id' in doc) and 'nodes' not in doc:
        raise ValueError(
            f'Prototype journey {label} appears to be an outer CLI control envelope '
            '(contains result with plan_id/operation_id and no top-level nodes); '
            'pass its inner .readback or .result object instead'
        )


def _index_nodes(figma_doc: dict) -> tuple[dict[str, dict], dict[str, str], list[dict]]:
    nodes_by_id: dict[str, dict] = {}
    owner_frame: dict[str, str] = {}
    starts: list[dict] = []

    def walk(node: dict, current_frame_id: str | None) -> None:
        if not isinstance(node, dict):
            return
        nid = str(node.get('id') or '')
        ntype = str(node.get('type') or '')
        if ntype == 'SECTION':  # A section only holds screens; it is not one.
            current_frame_id = None
        next_frame = nid if (current_frame_id is None and ntype in ('FRAME', 'COMPONENT', 'INSTANCE')) else current_frame_id
        if nid:
            nodes_by_id[nid] = node
            if next_frame:
                owner_frame[nid] = next_frame
        for child in node.get('children') or ():
            walk(child, next_frame)

    if isinstance(figma_doc.get('flowStartingPoints'), list):
        starts.extend(figma_doc['flowStartingPoints'])

    raw_nodes = figma_doc.get('nodes')
    if isinstance(raw_nodes, list):
        copies: dict[str, dict] = {}
        page_ids: set[str] = set()
        for row in raw_nodes:
            if not isinstance(row, dict) or not row.get('id'):
                continue
            nid = str(row['id'])
            copy = {**row, 'children': list(row.get('children') or [])}
            copies[nid] = copy
            if str(copy.get('type') or '') == 'PAGE':
                page_ids.add(nid)
                if not starts and isinstance(copy.get('flowStartingPoints'), list):
                    starts.extend(copy['flowStartingPoints'])
        roots: list[dict] = []
        for nid, copy in copies.items():
            pid = str(copy.get('parentId') or '')
            if pid and pid in copies:
                if not any(isinstance(ch, dict) and str(ch.get('id') or '') == nid for ch in copies[pid]['children']):
                    copies[pid]['children'].append(copy)
            if pid in page_ids and str(copy.get('type') or '') in ('FRAME', 'COMPONENT', 'SECTION'):
                roots.append(copy)
            elif not pid and str(copy.get('type') or '') in ('FRAME', 'COMPONENT', 'SECTION'):
                roots.append(copy)
        for root in roots:
            walk(root, str(root.get('id') or '') or None)
        for nid, copy in copies.items():
            if nid not in nodes_by_id:
                nodes_by_id[nid] = copy

    for root in figma_doc.get('roots') or figma_doc.get('frames') or ():
        walk(root, str(root.get('id') or '') or None)

    for key, val in (raw_nodes or {}).items() if isinstance(raw_nodes, dict) else ():
        if isinstance(val, dict):
            node = {'id': key, **val} if 'id' not in val else val
            walk(node, owner_frame.get(key) or key)

    if not starts and isinstance(figma_doc.get('page'), dict):
        page = figma_doc['page']
        if isinstance(page.get('flowStartingPoints'), list):
            starts.extend(page['flowStartingPoints'])
        for child in page.get('children') or ():
            walk(child, str(child.get('id') or '') or None)

    return nodes_by_id, owner_frame, starts


def _app_id(node: dict) -> str:
    """The element ID that somebody gave the layer. The semanticKey of Draftmaru is not one, because the app does not have to know it."""
    name = str(node.get('name') or '')
    for val in (*(node.get(key) for key in ('testID', 'accessibilityIdentifier', 'testTag', 'data-testid')), name[3:] if name.startswith('id:') else ''):
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ''


def _text(node: dict) -> str:
    txt = node.get('characters') or node.get('text')
    return txt.strip() if isinstance(txt, str) else ''


def _label(node: dict, *, linked: bool = False) -> dict | None:
    """The first text layer that a button shows. Inside a card, a part with a link of its own leads to another place, so it counts only when ``linked``."""
    if node.get('visible') is False:
        return None
    if _text(node):
        return node
    parts = (child for child in node.get('children') or () if isinstance(child, dict) and (linked or not child.get('reactions')))
    return next(filter(None, (_label(child, linked=linked) for child in parts)), None)


def _shown_layers(node: dict | None, variants: dict[str, dict]) -> list[dict]:
    """Each layer that the app shows, in order. ``variants`` has what an instance shows now in place of the first variant, by the ID of the instance."""
    if not isinstance(node, dict) or node.get('visible') is False:
        return []
    key, children = str(node.get('id') or ''), node.get('children') or ()
    if key in variants:
        children, variants = [variants[key]], {other: value for other, value in variants.items() if other != key}
    return [node, *(layer for child in children for layer in _shown_layers(child, variants))]


def _screen_summary(node: dict | None, screen_id: str) -> dict:
    if node is None:
        return {'screen_id': screen_id, 'name': screen_id, 'expect_text': [], 'expect_id': []}
    texts: list[str] = []
    ids: list[str] = []

    def collect(cur: dict) -> None:
        if not isinstance(cur, dict) or cur.get('visible') is False:
            return
        txt = cur.get('characters') or cur.get('text')
        if isinstance(txt, str) and txt.strip() and len(texts) < 4:
            texts.append(txt.strip())
        given = _app_id(cur)
        if given and len(ids) < 4:
            ids.append(given)
        for child in cur.get('children') or ():
            collect(child)

    collect(node)
    return {
        'screen_id': screen_id,
        'name': str(node.get('name') or screen_id),
        'expect_text': texts,
        'expect_id': ids,
    }


def _collect_reactions(root_node: dict) -> list[tuple[dict, dict, dict | None]]:
    """Each reaction with its layer and the nearest instance that holds the layer."""
    found: list[tuple[dict, dict, dict | None]] = []

    def walk(node: dict, instance: dict | None) -> None:
        if not isinstance(node, dict) or node.get('visible') is False:  # Nobody can touch a hidden layer.
            return
        if node.get('type') == 'INSTANCE':
            instance = node
        for reaction in node.get('reactions') or ():
            if isinstance(reaction, dict):
                found.append((node, reaction, instance))
        for child in node.get('children') or ():
            walk(child, instance)

    walk(root_node, None)
    return found


def _followed_action(actions: list) -> tuple[dict, bool] | None:
    """The first action that leaves the screen, and whether a condition holds it."""
    for action in actions:
        if not isinstance(action, dict):
            continue
        if action.get('type') == 'CONDITIONAL':
            block = (action.get('conditionalBlocks') or [{}])[0]
            inner = _followed_action(block.get('actions') or [])
            if inner:
                return inner[0], True
        elif (action.get('type') or 'NODE') in ('NODE', 'URL', *_BACK_NAV_TYPES):
            return action, False
    return None


def _reaction_to_action(trigger_type: str, nav: str) -> str:
    if nav in _BACK_NAV_TYPES:
        return 'back'
    if nav == 'URL':
        return 'open_url'
    if trigger_type == 'ON_DRAG':
        return 'swipe'
    if trigger_type == 'MOUSE_DOWN':
        return 'long_press'
    if trigger_type == 'AFTER_TIMEOUT':
        return 'wait_idle'
    return 'tap'


def _selector_for_node(node: dict, variant: dict | None, shown: list[dict], below: list[dict]) -> dict:
    """How the app knows the layer. ``variant`` is what an instance shows now in place of the first one, ``shown`` are the layers of the
    screen or overlay with the layer, and ``below`` those of the screens under the overlay."""
    # The link is often on the frame of a button. The app shows the text in it, not the name of the layer.
    label = variant and _label(variant) or _label(node) or _label(node, linked=True)
    for key, read, layer in (('id', _app_id, node), ('text', _text, label)):
        if layer and (value := read(layer)):
            same = [other is layer for other in shown if read(other) == value]
            under = any(read(other) == value for other in below)
            if True not in same or len(same) == 1 and not under:
                return {key: value}
            # A page keeps what is under an overlay and a phone can leave it out, so count from the end there.
            return {key: value, 'occurrence': same.index(True) - (len(same) if under else 0)}
    for key in ('semanticKey', 'semantic_id'):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            return {'id': val.strip()}
    name = node.get('name')
    if isinstance(name, str) and name.strip():
        return {'text': name.strip()}
    return {'id': str(node.get('id') or 'unknown')}


def _next_trail(trail: list[tuple[str, bool]], nav: str, target_id: str) -> list[tuple[str, bool]]:
    """What the app shows after a link, from the start up: each screen, and whether it lies over the one before."""
    if nav == 'OVERLAY':
        return [*trail, (target_id, True)]
    if nav == 'SWAP':  # It takes the place of the overlay or screen, so the way back does not pass that one again.
        return [*trail[:-1], (target_id, trail[-1][1])]
    while trail[-1][1]:  # A new screen closes the overlays.
        trail = trail[:-1]
    return trail if trail[-1][0] == target_id else [*trail, (target_id, False)]


def compile_journey(
    figma_doc: dict,
    *,
    start_flow_id: str | None = None,
    max_steps: int | None = None,
) -> dict:
    """Compile Figma prototype flows into a bounded deterministic verification journey."""
    _check_not_control_envelope(figma_doc, 'input')
    limit_cap = int(_farm_limits()['maxStepsPerJourney'])
    step_limit = limit_cap if max_steps is None else min(limit_cap, max(1, int(max_steps)))
    nodes_by_id, owner_frame, starts = _index_nodes(figma_doc)
    if not starts:
        first_frames = [
            nid for nid, node in nodes_by_id.items()
            if node.get('type') in ('FRAME', 'COMPONENT') and owner_frame.get(nid) == nid
        ]
        sectioned: set[str] = set()  # Parents come first in nodes_by_id, so this reaches every depth.
        for nid, node in nodes_by_id.items():
            if node.get('type') == 'SECTION' or nid in sectioned:
                sectioned.update(str(child.get('id')) for child in node.get('children') or () if isinstance(child, dict))
        # A section often holds a component kit, so a screen on the page or a frame in a section comes before its components.
        first_frames.sort(key=lambda nid: (nid in sectioned, nid in sectioned and nodes_by_id[nid]['type'] == 'COMPONENT'))
        if first_frames:
            starts = [{'nodeId': first_frames[0], 'name': nodes_by_id[first_frames[0]].get('name', 'Start')}]
    if not starts:
        raise ValueError('No flowStartingPoints or root frames found')

    chosen = None
    if start_flow_id:
        chosen = next((s for s in starts if s.get('nodeId') == start_flow_id or s.get('name') == start_flow_id), None)
        if chosen is None:
            raise ValueError(f'Prototype flow start not found: {start_flow_id}')
    else:
        chosen = starts[0]

    start_id = str(chosen['nodeId'])
    start_node = nodes_by_id.get(start_id)
    start_summary = _screen_summary(start_node, start_id)

    steps: list[dict] = [
        {
            'step_id': 'step-0',
            'action': 'launch',
            'source_screen_id': start_id,
            'target_screen_id': start_id,
            'figma_frame_id': start_id,
            'figma_frame_name': start_summary['name'],
            'checks': {
                'expect_text': start_summary['expect_text'],
                'expect_id': start_summary['expect_id'],
                'check_touch_targets': True,
                'check_keyboard_occlusion': True,
            },
        }
    ]

    visited = {start_id}
    visited_edges: set[tuple[str, str, str]] = set()
    # Each screen waits with the screens and the steps that lead to it from the start.
    # A variant waits the same way, with the instance that shows it: it changes that instance, not the screen.
    queue = deque([(start_id, [(start_id, False)], steps[:], None, {})])
    app_place = (start_id, [(start_id, False)])
    skipped_cycles = 0

    while queue and len(steps) < step_limit:
        place_id, stack_trail, path, shown_by, variants = queue.popleft()
        screen_id = stack_trail[-1][0]
        place_node = nodes_by_id.get(place_id)
        if place_node is None:
            continue
        layers = _shown_layers(nodes_by_id.get(screen_id), variants)
        first = max(index for index, (_, over) in enumerate(stack_trail) if not over)
        below = [layer for under, _ in stack_trail[first:-1] for layer in _shown_layers(nodes_by_id.get(under), {})]
        for source_node, reaction, instance in _collect_reactions(place_node):
            if len(steps) >= step_limit:
                break
            trigger = (reaction.get('trigger') or {}).get('type') or 'ON_CLICK'
            if trigger not in _SUPPORTED_TRIGGERS:
                continue
            actions = reaction.get('actions') or [reaction.get('action') or {}]
            action_obj, in_branch = _followed_action(actions) or (actions[0], False)
            if not isinstance(action_obj, dict):
                continue
            atype = str(action_obj.get('type') or 'NODE')
            nav = str(action_obj.get('navigation') or (atype if atype in ('URL', *_BACK_NAV_TYPES) else 'NAVIGATE'))
            dest_id = str(action_obj.get('destinationId') or '')
            if nav in _BACK_NAV_TYPES:
                dest_id = stack_trail[-2:][0][0]
            edge_key = (str(source_node.get('id') or ''), nav, dest_id or str(action_obj.get('url') or ''))
            if edge_key in visited_edges:
                continue
            # One device runs the steps one after another, so bring the app back to this screen first.
            replay = [] if app_place == (place_id, stack_trail) else path
            if len(steps) + len(replay) >= step_limit:
                break
            visited_edges.add(edge_key)
            steps.extend({**step, 'step_id': f'step-{index}', 'replay_of': step['step_id']}
                         for index, step in enumerate(replay, len(steps)))

            step_action = _reaction_to_action(trigger, nav)
            target_screen_id = owner_frame.get(dest_id, dest_id) if dest_id and nav not in _SAME_SCREEN_NAV_TYPES else screen_id
            dest_node = nodes_by_id.get(target_screen_id)
            dest_summary = _screen_summary(dest_node, target_screen_id)
            variant = dest_id if nav == 'CHANGE_TO' else ''
            next_id = variant or target_screen_id
            next_trail = stack_trail if target_screen_id == screen_id else _next_trail(stack_trail, nav, target_screen_id)
            shown = _screen_summary(nodes_by_id.get(next_id), next_id)
            step_entry: dict = {
                'step_id': f'step-{len(steps)}',
                'action': step_action,
                'trigger': trigger,
                'navigation': nav,
                'source_screen_id': screen_id,
                'source_node_id': str(source_node.get('id') or ''),
                'target_screen_id': target_screen_id,
                'figma_frame_id': target_screen_id,
                'figma_frame_name': dest_summary['name'],
                'checks': {
                    'expect_text': shown['expect_text'],
                    'expect_id': shown['expect_id'],
                    'check_touch_targets': True,
                    'check_keyboard_occlusion': True,
                },
            }
            if step_action == 'open_url':
                step_entry['url'] = str(action_obj.get('url') or 'https://example.invalid')
            elif step_action not in ('back', 'wait_idle'):
                changed = shown_by if source_node is place_node else None
                step_entry['target'] = _selector_for_node(changed or source_node, changed and place_node, layers, below)
            if in_branch or action_obj.get('type') == 'CONDITIONAL':
                step_entry['branch_note'] = 'Compiled default primary branch'

            steps.append(step_entry)
            if nav in _BACK_NAV_TYPES:
                app_trail = stack_trail[:-1] or stack_trail
                app_place = (app_trail[-1][0], app_trail)
            elif nav == 'URL':
                app_place = None
            elif next_id == screen_id:
                app_place = (place_id, stack_trail)
            else:
                app_place = (next_id, next_trail)
            if dest_id and next_id not in visited:
                visited.add(next_id)
                holder = (instance or shown_by or source_node) if variant else {}
                queue.append((next_id, next_trail, [*path, step_entry], holder or None,
                              {**variants, str(holder.get('id') or ''): nodes_by_id.get(variant)} if variant else {}))
            elif dest_id:
                skipped_cycles += 1

    return {
        'schema': schema_ids.ID['prototypeJourney'],
        'flow_id': start_id,
        'flow_name': str(chosen.get('name') or start_summary['name']),
        'step_count': len(steps),
        'screen_count': len({step['target_screen_id'] for step in steps}),
        'skipped_cycles': skipped_cycles,
        'steps': steps,
    }


def export_platform_spec(
    journey: dict,
    *,
    platform: str,
    target_id: str,
    device: str,
    app: dict | None = None,
    agent_port: int | None = None,
) -> dict:
    """Export a compiled prototype journey into a ``device_farm`` matrix manifest."""
    if not isinstance(journey, dict) or journey.get('schema') != schema_ids.ID['prototypeJourney']:
        raise ValueError('Invalid prototype journey schema')
    clean_platform = platform.strip().casefold()
    if clean_platform not in ('ios', 'android', 'web'):
        raise ValueError(f'Unsupported journey target platform: {platform}')
    target = {
        'id': target_id,
        'platform': clean_platform,
        'device': device,
        'app': app or {},
    }
    if agent_port is not None:
        if clean_platform == 'web':
            target['cdp_port'] = agent_port
        else:
            target['agent_port'] = agent_port
    return {
        'schema': schema_ids.ID['deviceMatrix'],
        'name': f"{journey.get('flow_name', 'journey')} ({clean_platform})",
        'figma_frame': {'id': journey['flow_id'], 'name': journey.get('flow_name', '')},
        'targets': [target],
        'steps': [
            {
                **{k: v for k, v in step.items() if k in ('action', 'target', 'url', 'checks')},
                'figma_frame_id': step['figma_frame_id'],
                'step_id': step['step_id'],
            }
            for step in journey['steps']
        ],
    }


def preflight_journey(
    doc: dict,
    *,
    manifest: dict | None = None,
    start_flow_id: str | None = None,
) -> dict:
    """Validate journey input, reaction count, target config, baseline frames, and approval_sha256."""
    import device_farm

    _check_not_control_envelope(doc, 'input')
    is_compiled = doc.get('schema') == schema_ids.ID['prototypeJourney']
    issues: list[str] = []
    reaction_count = 0
    baseline_frames_present = False
    journey: dict | None = None

    if is_compiled:
        journey = doc
        reaction_count = sum(1 for step in doc.get('steps') or [] if step.get('action') != 'launch' and 'replay_of' not in step)
        baseline_frames_present = bool(doc.get('flow_id')) and all(bool(s.get('figma_frame_id')) for s in doc.get('steps') or [])
    else:
        nodes_by_id, _, _ = _index_nodes(doc)
        reaction_count = sum(len(n.get('reactions') or []) for n in nodes_by_id.values() if isinstance(n, dict))
        try:
            journey = compile_journey(doc, start_flow_id=start_flow_id)
            baseline_frames_present = all(s.get('figma_frame_id') in nodes_by_id for s in journey.get('steps') or [])
        except ValueError as exc:
            issues.append(str(exc))

    target_configured = False
    approval_sha256 = None
    if manifest is not None:
        try:
            plan = device_farm.plan_matrix(manifest)
            approval_sha256 = plan['approval_sha256']
            targets = manifest.get('targets') or []
            target_configured = bool(targets) and all(
                bool(t.get('platform')) and bool(t.get('device')) for t in targets if isinstance(t, dict)
            )
            if not target_configured:
                issues.append('Target manifest missing platform or device configuration')
        except ValueError as exc:
            issues.append(f'Invalid target manifest: {exc}')

    if not baseline_frames_present:
        issues.append('One or more baseline frame IDs are missing from journey input')

    ok = not issues
    return {
        'ok': ok,
        'reaction_count': reaction_count,
        'step_count': journey['step_count'] if journey else 0,
        'screen_count': journey['screen_count'] if journey else 0,
        'baseline_frames_present': baseline_frames_present,
        'target_configured': target_configured,
        'approval_sha256': approval_sha256,
        'issues': issues,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    cmp_cmd = sub.add_parser('compile', help='Compile Figma prototype reactions into journey JSON')
    cmp_cmd.add_argument('--input', type=Path, required=True)
    cmp_cmd.add_argument('--start-flow-id')
    cmp_cmd.add_argument('--out', type=Path)

    exp_cmd = sub.add_parser('export-spec', help='Export journey JSON into device_farm matrix manifest')
    exp_cmd.add_argument('--journey', type=Path, required=True)
    exp_cmd.add_argument('--platform', choices=('ios', 'android', 'web'), required=True)
    exp_cmd.add_argument('--target-id', required=True)
    exp_cmd.add_argument('--device', required=True)
    exp_cmd.add_argument('--app-url')
    exp_cmd.add_argument('--package', dest='app_package')
    exp_cmd.add_argument('--bundle-id')
    exp_cmd.add_argument('--port', type=int)
    exp_cmd.add_argument('--out', type=Path)

    pf_cmd = sub.add_parser('preflight', help='Preflight check journey input, targets, baseline frames, and approval digest')
    pf_cmd.add_argument('--input', type=Path, required=True)
    pf_cmd.add_argument('--manifest', type=Path)
    pf_cmd.add_argument('--start-flow-id')

    args = parser.parse_args(argv)
    try:
        if args.command == 'compile':
            doc = json.loads(args.input.read_bytes())
            res = compile_journey(doc, start_flow_id=args.start_flow_id)
            if args.out is not None:
                private_io.atomic_write_json(args.out, res)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.command == 'preflight':
            doc = json.loads(args.input.read_bytes())
            manifest = json.loads(args.manifest.read_bytes()) if args.manifest is not None else None
            res = preflight_journey(doc, manifest=manifest, start_flow_id=args.start_flow_id)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res['ok'] else 1
        journey = json.loads(args.journey.read_bytes())
        app: dict = {}
        if args.app_url:
            app['url'] = args.app_url
        if args.app_package:
            app['package'] = args.app_package
        if args.bundle_id:
            app['bundle_id'] = args.bundle_id
        res = export_platform_spec(
            journey,
            platform=args.platform,
            target_id=args.target_id,
            device=args.device,
            app=app or None,
            agent_port=args.port,
        )
        if args.out is not None:
            private_io.atomic_write_json(args.out, res)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f'prototype-journey: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
