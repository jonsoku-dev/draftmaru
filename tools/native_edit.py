#!/usr/bin/env python3
"""Prepare an exact, bounded native edit transaction; preparing never edits Figma."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import schema_ids
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
import tempfile

from graph_design_system import SUPPORTED_PROPERTY_TYPES, _validate_property, _validate_value
from graph_sync import graph_panel
from specification_contract import spec_label_prelude
from graph_document import clone_json, decode_json
import design_adoption
import local_endpoint
import private_io
import runtime_limits

ROOT = Path(__file__).resolve().parents[1]
WEB_LIMITS = runtime_limits.WEB_DESIGN
PLAN_SCHEMA = schema_ids.ID['nativeEditPlan']
NODE_EDIT_POLICY = json.loads((ROOT/'figma-bridge/edit-contract.json').read_bytes())['nodeEdits']
DESIGN_OPERATIONS = {'component_lab', 'platform_review', 'adoption', 'theme', 'prototype_flow'}
NODE_FIELDS = frozenset(NODE_EDIT_POLICY['fields'])
ID = local_endpoint.NODE_ID_RE


MAX_SAFE_JS_INT = (1 << 53) - 1
MAX_PLAN_BYTES = 128_000
MAX_PROVISION_PLAN_BYTES = 2_000_000
PROVISION_SCHEMAS = frozenset((
    schema_ids.ID['componentFamiliesProvision'],
    schema_ids.ID['starterCtaProvision'],
))


def _check_js_safe_integers(root):
    stack = [root]
    while stack:
        value = stack.pop()
        if type(value) is int:
            if abs(value) > MAX_SAFE_JS_INT:
                raise ValueError('Integer exceeds JavaScript exact safe integer range')
        elif isinstance(value, list):
            stack.extend(value)
        elif isinstance(value, dict):
            stack.extend(value.values())


def validate_plan(plan):
    if not isinstance(plan, dict) or plan.get('schema') != PLAN_SCHEMA:
        raise ValueError('Explicit native edit plan schema required')
    _check_js_safe_integers(plan)
    variants = set(plan) - {'schema', 'file_key', 'page_id'}
    if 'code_inputs' in variants and variants - {'code_inputs'} in ({'adoption'}, {'variableedit'}):
        variants.remove('code_inputs')
    if not {'file_key', 'page_id'} <= plan.keys() or len(variants) != 1 or not variants <= DESIGN_OPERATIONS | {
        'edits', 'variableedit', 'specifications', 'provision', 'graph_review', 'web_design', 'asset_exchange', 'refactor'
    }:
        raise ValueError('Plan requires exact file/page and one supported edit variant')
    if not isinstance(plan['file_key'], str) or not local_endpoint.FILE_KEY_SLUG_RE.fullmatch(plan['file_key']) or not isinstance(plan['page_id'], str) or not ID.fullmatch(plan['page_id']):
        raise ValueError('Exact safe native file/page identity required')
    if 'code_inputs' in plan:
        from component_lab import check_inputs
        check_inputs(plan)
    if 'component_lab' in plan:
        from component_lab import extract
        extract(plan['component_lab'])
        return plan
    if 'platform_review' in plan:
        from platform_design import compile_review
        compile_review(plan['platform_review'])
        return plan
    if 'adoption' in plan:
        design_adoption.compile_adoption(plan['adoption'], ID)
        return plan
    if 'prototype_flow' in plan:
        design_adoption.validate_prototype(plan['prototype_flow'], ID)
        return plan
    if 'theme' in plan:
        theme = plan['theme']
        design_adoption.exact(theme, 'frame collection_id before after')
        if (not isinstance(theme['frame'], str) or not ID.fullmatch(theme['frame']) or
                not all(isinstance(value, str) and 0 < len(value) <= 160 for value in
                        [theme['collection_id'], *(v for v in (theme['before'], theme['after']) if v is not None)])):
            raise ValueError('Exact theme frame, collection and mode IDs required')
        return plan
    if 'asset_exchange' in plan:
        exchange = plan['asset_exchange']
        if not isinstance(exchange, dict):
            raise ValueError('Asset exchange requires a scoped object')
        if exchange.get('mode') == 'export':
            from asset_export import validate_export
            validate_export(exchange)
        else:
            from asset_place import validate_place
            validate_place(exchange)
        return plan
    if 'refactor' in plan:
        import figma_refactor
        figma_refactor.validate_refactor_plan(plan['refactor'])
        return plan
    if 'specifications' in plan:
        from specifications import validate_update
        return validate_update(plan)
    if 'web_design' in plan:
        from web_design import validate_graph, validate_interaction_evidence
        web = plan['web_design']
        required = {'schema', 'graph_id', 'graph_sha256', 'source_graph_path', 'screens'}
        if (not isinstance(web, dict) or not required <= web.keys()
                or web.keys() - required - {'preview_width', 'readback_scope', 'carousel', 'tabs', 'disclosure', 'web_tokens', 'web_token_modes', 'auto_layout_grids', 'component_library_section'}
                or web['schema'] != schema_ids.ID['webDesign']
                or not local_endpoint.SHA256_RE.fullmatch(str(web['graph_sha256']))):
            raise ValueError('Pinned web design graph required')
        if web.get('readback_scope', 'page') not in ('page', 'screens'):
            raise ValueError('Web design readback requires page or screens scope')
        if 'preview_width' in web and (type(web['preview_width']) is not int or not 360 <= web['preview_width'] <= 480):
            raise ValueError('Bounded web preview width required')
        source = Path(web['source_graph_path'])
        if (not source.is_absolute() or source.is_symlink() or not source.is_file()
                or source.stat().st_size > WEB_LIMITS['maxGraphBytes']):
            raise ValueError('Pinned web design source graph changed')
        source_bytes=source.read_bytes()
        if len(source_bytes)>WEB_LIMITS['maxGraphBytes'] or hashlib.sha256(source_bytes).hexdigest()!=web['graph_sha256']:
            raise ValueError('Pinned web design source graph changed')
        try: canonical=decode_json(source_bytes)
        except ValueError as error: raise ValueError('Pinned web design source graph is not valid JSON') from error
        source_screens=validate_graph(canonical)
        validate_interaction_evidence(source, canonical)
        if canonical['id']!=web['graph_id']:
            raise ValueError('Pinned graph ID differs from the selected canonical graph')
        selected_ids=[screen.get('id') for screen in web['screens'] if isinstance(screen,dict)]
        if len(selected_ids)!=len(web['screens']) or len(set(selected_ids))!=len(selected_ids):
            raise ValueError('Unique selected WEB screen IDs required')
        canonical_selection=[screen for screen in source_screens if screen['id'] in set(selected_ids)]
        if not 1 <= len(canonical_selection) <= 16 or canonical_selection!=web['screens']:
            raise ValueError('Web screen plan must exactly match selected pinned canonical screen content')
        for field, err in (
            ('carousel', 'Web carousel plan must exactly match the pinned canonical transition graph'),
            ('tabs', 'Web tabs plan must exactly match the pinned canonical transition graph'),
            ('web_tokens', 'Pinned web tokens do not match canonical graph'),
            ('web_token_modes', 'Pinned web token modes do not match canonical graph'),
            ('auto_layout_grids', 'Pinned auto-layout grids do not match canonical graph'),
            ('component_library_section', 'Pinned component library section does not match canonical graph'),
        ):
            if web.get(field) != canonical.get(field) or (field in web) != (field in canonical):
                raise ValueError(err)
        source_carousel=canonical.get('carousel')
        if source_carousel and not {state['screenId'] for state in source_carousel['states']} <= set(selected_ids):
            raise ValueError('Web screen plan must include every pinned carousel state')
        source_tabs=canonical.get('tabs')
        if source_tabs and not {state['screenId'] for state in source_tabs['states']} <= set(selected_ids):
            raise ValueError('Web screen plan must include every pinned tab state')
        source_disclosure=canonical.get('disclosure')
        if web.get('disclosure') != source_disclosure or ('disclosure' in web and source_disclosure is None):
            raise ValueError('Web disclosure plan must exactly match the pinned canonical transition graph')
        if source_disclosure and not {state['screenId'] for state in source_disclosure['states']} <= set(selected_ids):
            raise ValueError('Web screen plan must include every pinned disclosure state')
        return plan
    if 'graph_review' in plan:
        review = plan['graph_review']
        if not isinstance(review, dict) or set(review) != {'source_graph_path', 'source_graph_sha256', 'projection'}:
            raise ValueError('Graph review needs a pinned source graph and bounded projection')
        source = Path(review['source_graph_path'])
        if (not source.is_absolute() or source.is_symlink() or not source.is_file()
                or not isinstance(review['source_graph_sha256'], str)
                or not local_endpoint.SHA256_RE.fullmatch(review['source_graph_sha256'])):
            raise ValueError('Pinned graph review source is missing or changed')
        projection = review['projection']
        if not isinstance(projection, dict) or set(projection) != {'id', 'title', 'nodes', 'edges'}:
            raise ValueError('Graph review projection has an unsupported shape')
        nodes = projection.get('nodes')
        if not isinstance(nodes, list) or any(not isinstance(row, dict) or not isinstance(row.get('id'), str) for row in nodes):
            raise ValueError('Graph review projection must select canonical node IDs')
        from review_graph import project_graph
        expected, source_sha256 = project_graph(source, [row['id'] for row in nodes])
        if source_sha256 != review['source_graph_sha256'] or hashlib.sha256(source.read_bytes()).hexdigest() != source_sha256:
            raise ValueError('Pinned graph review source changed after plan creation')
        if projection != expected:
            raise ValueError('Graph review projection differs from its exact pinned canonical source')
        return plan
    if 'provision' in plan:
        provision = plan['provision']
        if isinstance(provision, dict) and provision.get('schema') == schema_ids.ID['componentFamiliesProvision']:
            from family_provision import validate_provision
            return validate_provision(plan)
        from starter_cta import validate_provision as validate_starter_provision
        return validate_starter_provision(plan)
    if 'variableedit' in plan:
        row = plan['variableedit']
        if not isinstance(row, dict) or set(row) != {'variable_id', 'mode_id', 'before', 'after'}:
            raise ValueError('Variable edit requires variable_id/mode_id/before/after')
        if not all(isinstance(row[k], str) and row[k].strip() and len(row[k]) <= 200 for k in ('variable_id', 'mode_id')):
            raise ValueError('Existing variable and mode IDs required')
        for value in (row['before'], row['after']):
            kind = 'STRING' if isinstance(value, str) else 'COLOR' if isinstance(value, dict) else 'FLOAT'
            _validate_value(kind, value, row['variable_id'])
            if kind == 'STRING':
                _validate_property('fontFamily', kind, value)
                if value != value.strip('\ufeff'):
                    raise ValueError('invalid component property value: fontFamily')
            if kind == 'FLOAT' and value < 0:
                raise ValueError('Supported native variable sizes must be non-negative')
        if type(row['before']) is not type(row['after']) and not all(type(v) in (int, float) for v in (row['before'], row['after'])):
            raise ValueError('Variable value type must stay unchanged')
        return plan
    rows = plan['edits']
    if not isinstance(rows, list) or not 1 <= len(rows) <= NODE_EDIT_POLICY['maxEdits']:
        raise ValueError(f"Provide 1–{NODE_EDIT_POLICY['maxEdits']} explicit node edits")
    seen, fonts = set(), set()
    for row in rows:
        if not isinstance(row, dict) or set(row) not in ({'node_id', 'field', 'before', 'after'}, {'node_id', 'main_id', 'field', 'before', 'after'}):
            raise ValueError('Exact node_id/field/before/after (plus scoped main_id for text) required')
        if not isinstance(row['node_id'], str) or not ID.fullmatch(row['node_id']) or not isinstance(row['field'], str) or row['field'] not in NODE_FIELDS:
            raise ValueError('Unsupported native node or field')
        key = (row['node_id'], row['field'])
        if key in seen:
            raise ValueError('Duplicate native edit target')
        seen.add(key)
        text = row['field'] in ('fontSize', 'fontFamily', 'color')
        if text != ('main_id' in row) or text and (not isinstance(row['main_id'], str) or not ID.fullmatch(row['main_id'])):
            raise ValueError('Text edits require their exact local main_id; component fields do not')
        if row['field'].startswith('font'):
            if row['node_id'] in fonts:
                raise ValueError('Only one font mutation per text node per transaction')
            fonts.add(row['node_id'])
        for value in (row['before'], row['after']):
            _validate_value(SUPPORTED_PROPERTY_TYPES[row['field']], value, row['field'])
            _validate_property(row['field'], SUPPORTED_PROPERTY_TYPES[row['field']], value)
            if row['field'] == 'fontFamily' and value != value.strip('\ufeff'):
                raise ValueError('invalid component property value: fontFamily')
    return plan


def prepare(plan_path, out, plugin_id=None):
    plan_src = Path(plan_path)
    if plan_src.is_symlink() or not plan_src.is_file() or plan_src.stat().st_size > WEB_LIMITS['maxGraphBytes']:
        raise ValueError('Bounded native edit plan required')
    raw = plan_src.read_bytes()
    if len(raw) > WEB_LIMITS['maxGraphBytes']:
        raise ValueError('Bounded native edit plan required')
    parsed = decode_json(raw)
    if not isinstance(parsed, dict):
        raise ValueError('Explicit native edit plan schema required')
    is_provision = (
        isinstance(parsed.get('provision'), dict)
        and parsed['provision'].get('schema') in PROVISION_SCHEMAS
    )
    plan_limit = MAX_PROVISION_PLAN_BYTES if is_provision else MAX_PLAN_BYTES
    if len(raw) > plan_limit and 'web_design' not in parsed:
        raise ValueError('Bounded plan JSON required')
    plan = validate_plan(parsed)
    if plugin_id and not re.fullmatch(r'\d+', plugin_id):
        raise ValueError('Use the actual assigned numeric plugin ID')
    output = Path(out)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'Native edit bundle output already exists: {output}')
    if output.parent.is_symlink() or private_io.has_user_symlink_ancestor(output):
        raise ValueError('Native edit bundle output cannot traverse symlink directories')
    design = DESIGN_OPERATIONS.intersection(plan)
    private_plan = bool(design) or 'code_inputs' in plan or any(key in plan for key in ('specifications', 'provision', 'graph_review', 'web_design', 'asset_exchange', 'refactor'))
    session = secrets.token_hex(16)
    digest = hashlib.sha256(raw).hexdigest()
    runtime_plan = clone_json(plan)
    if 'recovery' in plan.get('prototype_flow', {}):
        from design_evidence import recovery_reactions
        # Both workspace prepare and batch replay stage bundles two levels below the signed workspace.
        observed = recovery_reactions(output.parent.parent, plan)
        runtime_plan['prototype_flow']['recovery'] = {'observed': observed}
    if 'adoption' in plan:
        runtime_plan['adoption'] = design_adoption.compile_adoption(plan['adoption'], ID)
    asset_pins = runtime_plan.pop('code_inputs', {}).get('files', [])
    if 'component_lab' in plan:
        from component_lab import extract
        runtime_plan['component_lab'] = extract(plan['component_lab'], asset_pins)
    if 'platform_review' in plan:
        from platform_design import compile_review
        runtime_plan['platform_review'] = compile_review(plan['platform_review'], asset_pins)
        asset_pins.append(plan['platform_review']['graph'])
    exchange = plan.get('asset_exchange')
    if exchange and exchange['mode'] in ('place', 'find'):
        from asset_place import prepare_place
        source_dir = Path(plan_path).resolve().parent
        runtime_plan['asset_exchange'] = prepare_place(exchange, source_dir)
        for item in exchange['items']:
            source = item.get('source', {})
            if 'path' in source:
                asset_pins.append({'path': str(source_dir / source['path']), 'sha256': source['sha256']})
    if 'web_design' in runtime_plan:
        from web_design import embed_local_assets
        asset_pins = embed_local_assets(runtime_plan['web_design'])
    if 'provision' in runtime_plan:
        for field in ('source_graph_path', 'design_source_path', 'token_source_path', 'readback_path', 'label_source_path'):
            runtime_plan['provision'].pop(field, None)
    if 'graph_review' in runtime_plan:
        runtime_plan['graph_review'].pop('source_graph_path', None)
    if 'web_design' in runtime_plan:
        runtime_plan['web_design'].pop('source_graph_path', None)
    if 'refactor' in runtime_plan:
        runtime_plan['refactor'].pop('readback_path', None)
    data = dict(file_key=plan['file_key'], page_id=plan['page_id'], allowed_page_ids=[plan['page_id']])
    if exchange:
        mode = exchange['mode']
        row_fields = ('node_id', 'filename', 'format') if mode == 'export' else ('id',)
        data['asset_receipt'] = {
            'schema': schema_ids.ID['assetReadback'], 'mode': mode, 'plan_sha256': digest,
            'items': [{key: item[key] for key in row_fields} for item in exchange['items']],
        }
    if plan.get('web_design', {}).get('readback_scope') == 'screens':
        data['web_screen_receipt'] = {
            'graph_sha256': plan['web_design']['graph_sha256'],
            'screen_ids': [screen['id'] for screen in plan['web_design']['screens']],
        }
    if design or 'graph_review' in plan or 'web_design' in plan or 'refactor' in plan or exchange:
        rows = []
    elif 'provision' in plan:
        rows = [plan['provision']]
    else:
        rows = plan['specifications']['targets'] if 'specifications' in plan else plan.get('edits', [plan.get('variableedit')])
    ui_plan = dict(tokens=[], components=[], collection_id='', graph_sha256=digest)
    if design:
        name = next(iter(design))
        content = runtime_plan[name]
        if name == 'component_lab':
            ui_plan['tokens'] = [dict(key=name, root_variable_name='Astryx · Kyoto', before=None,
                                     value=content['mapping']['props'])]
        elif name == 'platform_review':
            ui_plan['tokens'] = [dict(key=platform, root_variable_name=platform, before=content['approved'],
                                     value=spec) for platform,spec in content['platforms'].items()]
        elif name == 'adoption':
            ui_plan['tokens'] = [dict(key=token['name'], root_variable_name=token['name'], value=token['values'],
                                      before=None, create=True) for token in content['tokens']]
            ui_plan['components'] = [dict(id=row['node'] + '.' + row['field'], main_keys=[row['main']],
                instance_keys=row['instances'], properties={row['field']:row['token']}) for row in content['bindings']]
        elif name == 'prototype_flow' and 'recovery' in content:
            ui_plan['tokens'] = [dict(key=content['actions'][0]['source'], root_variable_name='ON_CLICK',
                                      before=content['recovery']['observed'], value=[])]
        else:
            ui_plan['tokens'] = [dict(key=name, root_variable_name=name, before=content.get('before'),
                                     value=content.get('actions', content.get('after')))]
    elif 'refactor' in plan:
        ref = plan['refactor']
        ui_plan['tokens'] = [
            dict(key=promo['token_name'], root_variable_name=promo['token_name'],
                 before=promo['bindings'][0].get('before'), value=promo['value'], create=True)
            for promo in ref.get('variable_promotions', [])
        ] + [
            dict(key=promo['style_name'], root_variable_name=promo['style_name'],
                 before=None, value=promo['style_name'], create=True)
            for key in ('text_style_promotions', 'effect_style_promotions', 'grid_style_promotions')
            for promo in ref.get(key, [])
        ] + [
            dict(key=conv['frame_id'], root_variable_name=f"layoutMode:{conv['frame_id']}",
                 before=conv['before_layout_mode'], value=conv['direction'])
            for conv in ref.get('auto_layout_conversions', [])
        ]
        ui_plan['components'] = [
            dict(id=ext.get('component_name', ext['template_node_id']),
                 main_keys=[ext['template_node_id']],
                 instance_keys=[tgt['node_id'] for tgt in ext.get('instance_targets', [])],
                 properties={'instances': str(len(ext.get('instance_targets', [])))})
            for ext in ref.get('component_extractions', [])
        ]
    # Standard graph panel carries the same read/apply consent protocol; all edits remain in the pinned plan.
    for index, row in enumerate(rows):
        if 'provision' in plan:
            if row.get('schema') == schema_ids.ID['componentFamiliesProvision']:
                csets = row['contract']['componentSets']
                insts = row['contract']['instances']
                fam_summary = ', '.join(cs['family'] for cs in csets)
                ui_plan['tokens'].append(dict(
                    key=str(index),
                    root_variable_name=row['contract']['workbench']['name'],
                    value=f'Provision or verify {len(csets)} families ({fam_summary}) and {len(insts)} instances on pinned page',
                    before='Existing page siblings, instance overrides, and manual placement preserved',
                ))
                ui_plan['components'] = [
                    dict(
                        id=cs['id'],
                        main_keys=[v['key'] for v in cs['variants']],
                        instance_keys=[i['key'] for i in insts if i['setId'] == cs['id']],
                        properties={p['id']: p['type'] for p in cs['properties']},
                    )
                    for cs in csets
                ]
            else:
                ui_plan['tokens'].append(dict(key=str(index), root_variable_name='Little Hands booking CTA workbench',
                    value='Create or validate one owned frame on the pinned existing page',
                    before='Existing page and siblings preserved; main bookingCTA; instances reserve-preview and reserve-login'))
            continue
        if 'specifications' in plan:
            before = (row['before']['specification'] or {}).get('specification', {}).get('display_text', '')
            matches = [e for e in plan['specifications']['board']['entries'] if e['hyperlink'] == {'type':'NODE','value':row['node_id']}]
            if len(matches) != 1:
                raise ValueError('One exact observed board hyperlink per specification target required')
            entry = matches[0]
            ui_plan['tokens'].append(dict(key=str(index), root_variable_name=row['after']['title']+' ('+str(index+1)+')', value=row['after']['display_text'], before=before or entry['characters']))
            continue
        target = (row['node_id'] + '.' + row['field']) if 'node_id' in row else row['variable_id'] + ':' + row['mode_id']
        ui_plan['tokens'].append(dict(key=str(index), root_variable_name=target, value=row['after'], before=row['before']))
    grouped = {}
    for row in plan.get('edits', []):
        main = row.get('main_id', row['node_id'])
        grouped.setdefault(main, {})[row['field']] = str(len(grouped))
    if not ui_plan['components']:
        ui_plan['components'] = [dict(id=main, main_keys=[main], instance_keys=[], properties=fields) for main, fields in grouped.items()]
    source = spec_label_prelude() + 'var NATIVE_EDIT_PLAN_SCHEMA = ' + json.dumps(PLAN_SCHEMA) + ';\n' + '\n'.join((ROOT/'figma-bridge'/name).read_text() for name in ('native_style_token_helpers.js', 'native_layer_look.js', 'native_semantic_read.js'))
    source += '\nconst NATIVE_EDIT_SESSION = ' + json.dumps(session) + ';\nconst NATIVE_EDIT_SHA256 = ' + json.dumps(digest) + ';\nconst NATIVE_EDIT_PLAN = ' + json.dumps(runtime_plan, ensure_ascii=True, allow_nan=False) + ';\n'
    if design:
        if 'adoption' in plan or 'component_lab' in plan:
            source += '\n' + (ROOT/'figma-bridge/graph_token_sync.js').read_text()
        source += '\n' + (ROOT/'figma-bridge/design_adoption.js').read_text()
        if 'platform_review' in plan or 'component_lab' in plan:
            source += '\n' + (ROOT/'figma-bridge/platform_design.js').read_text()
        if 'component_lab' in plan:
            source += '\n' + (ROOT/'figma-bridge/component_lab.js').read_text()
    if 'graph_review' in plan:
        source += '\n' + (ROOT/'figma-bridge/native_graph_review.js').read_text()
    if 'web_design' in plan:
        source += '\n' + (ROOT/'figma-bridge/web_design.js').read_text()
    if 'refactor' in plan:
        source += '\n' + (ROOT/'figma-bridge/native_refactor.js').read_text()
    if 'specifications' in plan:
        for helper in ('native_annotations.js', 'design_note_board.js', 'native_specifications.js'):
            source += '\n' + (ROOT/'figma-bridge'/helper).read_text()
    if 'provision' in plan:
        if plan['provision'].get('schema') == schema_ids.ID['componentFamiliesProvision']:
            source += '\n' + (ROOT/'figma-bridge/semantic_components.js').read_text()
        source += '\n' + (ROOT/'figma-bridge/native_provision.js').read_text()
    if exchange:
        module = 'asset_export.js' if exchange['mode'] == 'export' else 'asset_place.js'
        source += '\nconst ASSET_READBACK_SCHEMA = ' + json.dumps(schema_ids.ID['assetReadback']) + ';\n'
        limits = {name: dict(runtime_limits.LIMITS['assetExchange'][name]) for name in ('export', 'place')}
        source += 'const ASSET_EXCHANGE_LIMITS = ' + json.dumps(limits) + ';\n'
        source += (ROOT/'figma-bridge/asset_identity.js').read_text() + '\n'
        source += (ROOT/'figma-bridge'/module).read_text() + '\n'
    source += '\n' + (ROOT/'figma-bridge/native_edit.js').read_text()
    if output.parent.is_symlink() or private_io.has_user_symlink_ancestor(output):
        raise ValueError('Native edit bundle output cannot traverse symlink directories')
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'Native edit bundle output already exists: {output}')
    staging_parent = output.parent.resolve(strict=True)
    staging = Path(tempfile.mkdtemp(prefix='.native-edit-stage-', dir=str(staging_parent)))
    try:
        (staging/'code.js').write_text(source)
        (staging/'ui.html').write_text(graph_panel('sync', data, ui_plan, session=session))
        (staging/'native-edit-plan.json').write_bytes(raw)
        if private_plan:
            pins = [dict(path=str(Path(plan_path).resolve()), sha256=digest)]
            if 'specifications' in plan:
                pins.append(plan['specifications']['source_graph'])
            elif 'provision' in plan:
                provision = plan['provision']
                if provision.get('schema') == schema_ids.ID['componentFamiliesProvision']:
                    pins.append({'path': provision['source_graph_path'], 'sha256': provision['graph_sha256']})
                    if 'design_source_path' in provision:
                        pins.append({'path': provision['design_source_path'], 'sha256': provision['design_source_sha256']})
                    pins.append({'path': provision['readback_path'], 'sha256': provision['readback_sha256']})
                else:
                    pins.extend({'path': provision[path_field], 'sha256': provision[digest_field]} for path_field, digest_field in (
                        ('source_graph_path', 'graph_sha256'), ('token_source_path', 'token_source_sha256'), ('readback_path', 'readback_sha256')))
                    if 'label_source_path' in provision:
                        pins.append({'path': provision['label_source_path'], 'sha256': provision['label_source_sha256']})
            elif 'graph_review' in plan:
                review = plan['graph_review']
                pins.append({'path': review['source_graph_path'], 'sha256': review['source_graph_sha256']})
            elif 'web_design' in plan:
                web = plan['web_design']
                pins.append({'path': web['source_graph_path'], 'sha256': web['graph_sha256']})
            elif 'refactor' in plan and plan['refactor'].get('readback_path'):
                pins.append({'path': plan['refactor']['readback_path'], 'sha256': plan['refactor']['readback_sha256']})
            pins.extend(asset_pins)
            unique_pins = {}
            for pin in pins:
                old = unique_pins.get(pin['path'])
                if old is not None and old != pin['sha256']:
                    raise ValueError('One source path resolved to conflicting digests')
                unique_pins[pin['path']] = pin['sha256']
            pins = [{'path': path, 'sha256': sha256} for path, sha256 in unique_pins.items()]
            (staging/'source-inputs.json').write_text(json.dumps({'schema':schema_ids.ID['sourcePins'],'pins':pins}, indent=2)+'\n')
            (staging/'source-inputs.json').chmod(0o600)
            (staging/'native-edit-plan.json').chmod(0o600)
            (staging/'code.js').chmod(0o600)
            (staging/'ui.html').chmod(0o600)
        manifest = dict(name='Draftmaru · Scoped native edit', api='1.0.0', main='code.js', ui='ui.html', editorType=['figma'], documentAccess='dynamic-page', networkAccess={'allowedDomains':['none']}, enablePrivatePluginApi=True)
        if plugin_id:
            manifest['id'] = plugin_id
        (staging/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
        if private_plan:
            (staging/'manifest.json').chmod(0o600)
        staging.chmod(0o700 if private_plan else 0o755)
        resolved_out = staging_parent / output.name
        if resolved_out.exists() or resolved_out.is_symlink():
            raise FileExistsError(f'Native edit bundle output already exists: {output}')
        staging.rename(resolved_out)
        return dict(manifest=str((output/'manifest.json').resolve()), plan=str((output/'native-edit-plan.json').resolve()), file_key=plan['file_key'], page_id=plan['page_id'], plan_sha256=digest, status='prepared-not-executed')
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def build_graph_review_plan(graph_path, node_ids, file_key, page_id, out):
    from review_graph import project_graph
    graph_path = Path(graph_path).expanduser().absolute()
    if graph_path.is_symlink() or not graph_path.is_file():
        raise ValueError('Canonical graph must be a regular local file')
    projection, source_sha256 = project_graph(graph_path, node_ids)
    if hashlib.sha256(graph_path.read_bytes()).hexdigest() != source_sha256:
        raise ValueError('Canonical graph changed during projection')
    plan = {
        'schema': PLAN_SCHEMA,
        'file_key': file_key,
        'page_id': page_id,
        'graph_review': {
            'source_graph_path': str(graph_path.resolve()),
            'source_graph_sha256': source_sha256,
            'projection': projection,
        },
    }
    validate_plan(plan)
    output = Path(out).expanduser().absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'Refusing to overwrite graph review plan: {output}')
    if not output.parent.is_dir() or output.parent.is_symlink() or private_io.has_user_symlink_ancestor(output):
        raise ValueError('Graph review plan parent must be an existing local directory')
    resolved_output = output.parent.resolve(strict=True) / output.name
    private_io.write_private_new(resolved_output, (json.dumps(plan, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8'))
    return {'plan': str(output), 'graph_sha256': source_sha256, 'node_count': len(projection['nodes']), 'edge_count': len(projection['edges']), 'status': 'prepared-not-executed'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    build = sub.add_parser('prepare')
    build.add_argument('--plan', required=True)
    build.add_argument('--out', required=True)
    build.add_argument('--plugin-id')
    review = sub.add_parser('graph-review')
    review.add_argument('--graph', required=True)
    review.add_argument('--node', action='append', default=[])
    review.add_argument('--file-key', required=True)
    review.add_argument('--page-id', required=True)
    review.add_argument('--out', required=True)
    web = sub.add_parser('web-design')
    web.add_argument('--graph', required=True); web.add_argument('--file-key', required=True); web.add_argument('--page-id', required=True); web.add_argument('--out', required=True)
    web.add_argument('--screen', action='append', default=[])
    web.add_argument('--preview-width', type=int)
    web.add_argument('--readback-scope', choices=('page', 'screens'), default='page',
                     help='Return full page semantics or only layers owned by the selected graph screens.')
    tabs = sub.add_parser('web-tabs')
    tabs.add_argument('--graph', required=True, help='Existing canonical graph with captured WEB screens')
    tabs.add_argument('--observations', required=True, help='Observed browser tab states and click receipts')
    tabs.add_argument('--out', required=True, help='New canonical graph path; existing files are preserved')
    disclosure = sub.add_parser('web-disclosure')
    disclosure.add_argument('--graph', required=True, help='Existing canonical graph with captured WEB screens')
    disclosure.add_argument('--observations', required=True, help='Observed browser disclosure states and click receipts')
    disclosure.add_argument('--out', required=True, help='New canonical graph path; existing files are preserved')
    carousel = sub.add_parser('web-carousel')
    carousel.add_argument('--graph', required=True, help='Existing canonical graph with captured WEB screens')
    carousel.add_argument('--observations', required=True, help='Bounded browser carousel state and transition receipts')
    carousel.add_argument('--out', required=True, help='New canonical graph path; existing files are preserved')
    families = sub.add_parser('component-families')
    families.add_argument('--graph', required=True, help='Canonical graph.json or design.json with componentFamilies')
    families.add_argument('--readback', required=True, help='Full current-page native discovery JSON')
    families.add_argument('--file-key', required=True)
    families.add_argument('--page-id', required=True)
    families.add_argument('--out', required=True)
    families.add_argument('--owner-key', default='nf01.component-families')
    families.add_argument('--workbench-name', default='NF-01 · Component families workbench')
    args = parser.parse_args()
    try:
        if args.command == 'graph-review':
            print(json.dumps(build_graph_review_plan(args.graph, args.node, args.file_key, args.page_id, args.out)))
        elif args.command == 'component-families':
            from family_provision import prepare as prepare_families
            print(json.dumps(prepare_families(
                args.graph, args.readback, args.file_key, args.page_id, args.out,
                owner_key=args.owner_key, workbench_name=args.workbench_name,
            ), ensure_ascii=False))
        elif args.command == 'web-design':
            from web_design import build_plan
            print(json.dumps(build_plan(args.graph, args.file_key, args.page_id, args.out, args.screen, args.preview_width, args.readback_scope)))
        elif args.command == 'web-tabs':
            from web_design import join_tab_observations
            print(json.dumps(join_tab_observations(args.graph, args.observations, args.out)))
        elif args.command == 'web-disclosure':
            from web_design import join_disclosure_observations
            print(json.dumps(join_disclosure_observations(args.graph, args.observations, args.out)))
        elif args.command == 'web-carousel':
            from web_design import join_carousel_observations
            print(json.dumps(join_carousel_observations(args.graph, args.observations, args.out)))
        else:
            print(json.dumps(prepare(args.plan, args.out, args.plugin_id)))
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as error:
        print(json.dumps({'status':'blocked', 'error':str(error)}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
