#!/usr/bin/env python3
"""Prove which Plugin API members the design-ops vocabulary reaches, and why the others are left out.

  check      exit 1 on a member without a class, or a contract entry that the typings do not have
  write      refresh library/design-ops/coverage.json
  markdown   the same facts grouped by designer task, for the docs
  observe    run the bridge tests and exit 1 on an operation, field or property that no finished batch used on the fake Figma

Every interface of the pinned typings needs a class, so a typings update that adds one fails the check.
"""
from __future__ import annotations

import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True

import argparse
from collections import Counter
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from design_ops_types import CONTRACT_PATH, catalog, contract, parse, typings

COVERAGE_PATH = CONTRACT_PATH.with_name('coverage.json')
BRIDGE = CONTRACT_PATH.parents[2] / 'figma-bridge'
CLASSES = ('op', 'prop', 'read', 'not-exposed', 'excluded', 'missing')

# Interfaces that are not part of a Figma Design document.
OUTSIDE = {
    'FigJam, Slides or Buzz only': 'BuzzAPI BuzzTextField BuzzMediaField TimerAPI StickableMixin StickyNode StampNode TableNode TableCellNode '
        'HighlightNode WashiTapeNode ShapeWithTextNode CodeBlockNode LabelSublayerNode ConnectorNode ConnectorEndpointPosition '
        'ConnectorEndpointPositionAndEndpointNodeId ConnectorEndpointEndpointNodeIdAndMagnet WidgetNode EmbedData EmbedNode LinkUnfurlData '
        'LinkUnfurlNode MediaData MediaNode SlideNode SlideRowNode SlideGridNode InteractiveSlideElementNode SlideTransition ColorPalette '
        'ColorPalettes ConstantsAPI',
    'plugin window, codegen, parameters, payments or storage': 'PaymentStatus PaymentsAPI ClientStorageAPI NotificationOptions '
        'NotificationHandler ShowUIOptions UIPostMessageOptions OnMessageProperties UIAPI CodegenEvent CodegenPreferences '
        'CodegenPreferencesEvent CodegenResult CodegenAPI LinkPreviewEvent PlainTextElement AuthEvent DevResourceOpenEvent DevResourcesAPI '
        'TextReviewAPI ParameterValues SuggestionResults ParameterInputEvent ParametersAPI RunParametersEvent OpenDevResourcesEvent',
    'an event payload, not document content': 'SlidesViewChangeEvent CanvasViewChangeEvent DropEvent DropItem DropFile DocumentChangeEvent '
        'StyleChangeEvent BaseDocumentChange BaseNodeChange CreateChange DeleteChange PropertyChange BaseStyleChange StyleCreateChange '
        'StyleDeleteChange StylePropertyChange NodeChangeEvent TextReviewEvent TextReviewRange RemovedNode',
    'a value that Figma returns': 'VersionHistoryResult LibraryVariableCollection LibraryVariable DevResource DevResourceWithNodeId Font '
        'StyledTextSegment TextStyleOverrideType Shader ShaderPropertyDefinition StyleConsumers BaseUser User ActiveUser FindAllCriteria '
        'AvailableAnimationStyle BaseAnimationStyle AppliedFigmaAnimationStyle AppliedCustomAnimationStyle ManualKeyframe ManualKeyframeTrack '
        'ManualKeyframeBinding KeyframeBinding Timeline GridTrackReorderEntry ComponentProperties ComponentPropertyDefinitions Rect Image Video '
        'ExportSettingsREST ExportSettingsSVGString',
    'Dev Mode only': 'Measurement',
    'an argument that an operation builds': 'GridTrackReorderOptions PhysicalSpring NormalizedSpring',
}
READ = re.compile(r'(?:get|find|list)[A-Z]\w*|cellAt|valuesByModeForCollectionAsync|resolveForConsumer|figmaAnimationStyles')
# Reads that the bridge does through another member.
SAME_ANSWER = {
    'getNodeByIdAsync': 'getNodeById', 'getStyleByIdAsync': 'getStyleById', 'getVariableByIdAsync': 'getVariableById',
    'getVariableCollectionByIdAsync': 'getVariableCollectionById', 'getLocalVariablesAsync': 'getLocalVariables',
    'getLocalVariableCollectionsAsync': 'getLocalVariableCollections',
    # The bridge puts these names together from the kind of the style.
    'look --list styles': ' '.join(f'getLocal{kind}Styles getLocal{kind}StylesAsync' for kind in ('Paint', 'Text', 'Effect', 'Grid', 'CustomAnimation')),
    'getStyledTextSegments': 'getRangeFontSize getRangeFontName getRangeFontWeight getRangeTextCase getRangeOpenTypeFeatures getRangeLetterSpacing '
        'getRangeHyperlink getRangeFills getRangeTextStyleId getRangeFillStyleId getRangeBoundVariable getRangeTextDecoration '
        'getRangeTextDecorationStyle getRangeTextDecorationOffset getRangeTextDecorationThickness getRangeTextDecorationColor '
        'getRangeTextDecorationSkipInk getRangeLineHeight getRangeListOptions getRangeListSpacing getRangeIndentation getRangeParagraphIndent '
        'getRangeParagraphSpacing getRangeTextWrapStyle',
}
# Reads that no command gives. Each needs its reason, so that the docs do not promise it.
NOT_EXPOSED = {
    'no command lists the uses of a component or style': 'getInstancesAsync getStyleConsumersAsync',
    'no command tells whether an item is published': 'getPublishStatusAsync',
    'look gives the values themselves; Dev Mode shows the CSS': 'getCSSAsync',
    'look gives the colours of each layer': 'getSelectionColors',
    'the list of fonts names the styles, not the axes of a variable font': 'getFontFamilyVariationAxes',
    'look gives the values of the modes of its own collection': 'valuesByModeForCollectionAsync',
    'the bridge finds layers by id, key and name path': 'findChildren findChild findAll findOne getTopLevelFrame',
    'data of plugins, not design content': 'getRelaunchData getPluginDataKeys getSharedPluginDataKeys',
    'images are read through a render': 'getImageByHash', 'the thumbnail can be set, not read': 'getFileThumbnailNode',
    'Dev Mode only': 'getMeasurements getMeasurementsForNode', 'Figma Slides or Buzz only': 'getSlideGrid getCanvasGrid',
}
EXCLUDED = {
    'PluginAPI': {
        'skipInvisibleInstanceChildren': 'a read speed setting of the plugin', 'currentPage setCurrentPageAsync': 'a batch works on the page it was issued for',
        'closePlugin notify showUI openExternal on once off': 'plugin window and lifecycle', 'commitUndo triggerUndo': 'the batch undoes itself',
        'createSlide createSlideRow createSticky createConnector createShapeWithText createCodeBlock createTable createLinkPreviewAsync createGif '
        'createCanvasRow setSlideGrid setCanvasGrid moveNodesToCoord': 'FigJam, Slides or Buzz only',
        'createNodeFromJSXAsync': 'widgets only', 'createBooleanOperation': 'deprecated; boolean', 'createImageAsync': 'needs network access; use "images"',
        'importShaderById loadBrushesAsync': 'runs by itself when a paint, effect or stroke needs it',
        'loadAllPagesAsync base64Encode base64Decode': 'plugin plumbing'},
    'BaseNodeMixin': {'setRelaunchData': 'a button for relaunching a plugin, not design content', 'toString': 'debug text'},
    'DevResourcesMixin': {'setDevResourcePreviewAsync': 'private API for Figma partners'},
    'ChildrenMixin': {'findWidgetNodesByWidgetId': 'widgets only'},
    'DocumentNode': {'appendChild': 'create puts new pages last', 'findWidgetNodesByWidgetId': 'widgets only'},
    'GridLayoutMixin': {'appendChildAt': 'create or move, then gridCell'},
    'PageNode': {'on once off loadAsync': 'plugin plumbing'},
    'MeasurementsMixin': {'addMeasurement editMeasurement deleteMeasurement': 'Dev Mode only'},
    'InstanceNode': {'resetOverrides': 'deprecated; instance-reset uses removeOverrides'},
    'ViewportAPI': {'center zoom slidesView canvasView': 'the view of the user; select can zoom to layers'},
    'UtilAPI': {'rgb rgba solidPaint normalizeMarkdown': 'the compiler expands colours'},
    'MotionAPI': {'physicalSpringToNormalized': 'a unit conversion'},
    'ExportMixin': {'exportAsync': None},
}
MISSING = {}
# Node type of the contract -> interface of the typings.
INTERFACES = {'TEXT_PATH': 'TextPathNode', 'BOOLEAN_OPERATION': 'BooleanOperationNode', 'TRANSFORM_GROUP': 'TransformGroupNode',
              'COMPONENT_SET': 'ComponentSetNode'}
STYLES = {'PAINT': 'PaintStyle', 'TEXT': 'TextStyle', 'EFFECT': 'EffectStyle', 'GRID': 'GridStyle', 'ANIMATION': 'CustomAnimationStyle'}


def interface(kind):
    return INTERFACES.get(kind) or kind.title() + 'Node'


def _spread(table):
    return {name: reason for names, reason in table.items() for name in names.split()}


def _reads():
    """How a getter is answered: ``(called by the bridge, {name: other member}, {name: why no command gives it})``."""
    source = '\n'.join(path.read_text(encoding='utf-8') for path in sorted(BRIDGE.glob('design_ops*.js')))
    return set(re.findall(r'\.(\w+)\b', source)), {name: by for by, names in SAME_ANSWER.items() for name in names.split()}, {
        name: why for why, names in NOT_EXPOSED.items() for name in names.split()}


def _value_types(table):
    """Interfaces that only shape a property or an argument; the compiler checks those field by field."""
    index = typings().index
    seen = set()
    todo = [spec['shape'] for spec in table['props'].values() if 'shape' in spec]
    todo += ['TextListOptions', 'ComponentPropertyOptions', 'ManualKeyframeTrackInput', 'KeyframeField', 'AnimationStyleConfiguration',
             'TransformModifier', 'VariableValue', 'MotionEasing', 'VariableAlias']
    while todo:
        for name in re.findall(r'\b[A-Z]\w+', todo.pop()):
            if name in seen or name not in index.declarations:
                continue
            seen.add(name)
            todo.append(index.declarations[name][-1]['signature'] or '')
            todo += [row['signature'] or '' for row in index.inherited(name)] + list(index.bases(name))
    return seen


def _operations(table):
    """``(owner, member) -> operation``. The owner ``*`` stands for every node."""
    result = {}
    for name, spec in table['ops'].items():
        for member in spec['api']:
            result[tuple(member.split('.'))] = name
    return result


def _property(owner, name, table, styles):
    """The contract property behind a writable member or its setter."""
    if owner in styles:
        return f'style {name}' if name in table['styleProps'] else None
    for key, spec in table['props'].items():
        if name in (key, spec.get('setter')):
            return key
    return None


def classify(table=None):
    """Return ``(rows, problems)``: one row for each writable property and method of the Design interfaces."""
    table = table or contract()
    index = typings().index
    outside = {owner: reason for reason, owners in OUTSIDE.items() for owner in owners.split()}
    values = _value_types(table)
    operations = _operations(table)
    ranges = {setter: name for name, setter in table['textRangeProps'].items()}
    styles = {*STYLES.values(), 'BaseStyleMixin'}
    called, same, silent = _reads()
    rows, problems = [], []
    for owner, members in index.by_owner.items():
        base = owner.split('.')[0]
        methods = {row['name'] for row in members if row['kind'] == 'MethodSignature'}
        if base in outside or base in values and not methods or '.' in owner and methods == set():
            continue
        excluded = _spread(EXCLUDED.get(owner, {}))
        seen = set()
        for row in members:
            name = row['name']
            writable = row['kind'] == 'PropertySignature' and not row['readonly']
            if name in seen or not writable and row['kind'] != 'MethodSignature':
                continue
            seen.add(name)
            entry = {'member': f'{owner}.{name}'}
            deprecated = '@deprecated' in (row.get('documentation') or '')
            operation = operations.get((owner, name)) or operations.get(('*', name)) if row['kind'] == 'MethodSignature' or (
                owner, name) in operations else None
            prop = _property(owner, name, table, styles)
            if operation:
                entry.update({'class': 'op', 'by': operation})
            elif prop:
                entry.update({'class': 'prop', 'by': prop})
            elif name in ranges:
                entry.update({'class': 'op', 'by': f'text-range {ranges[name]}'})
            elif entry['member'] in MISSING:
                entry.update({'class': 'missing', 'why': MISSING[entry['member']]})
            elif name in excluded and excluded[name] is None:
                entry.update({'class': 'read', 'by': 'render'})
            elif name in excluded:
                entry.update({'class': 'excluded', 'why': excluded[name]})
            elif writable and name in table['excludedProps']:
                entry.update({'class': 'excluded', 'why': table['excludedProps'][name]})
            elif row['kind'] == 'MethodSignature' and READ.fullmatch(name):
                if name not in called and name not in same and name not in silent:
                    problems.append(f'{entry["member"]} is a getter that the bridge does not call: add it to SAME_ANSWER or, with the reason, to NOT_EXPOSED')
                    continue
                entry.update({'class': 'read'} if name in called else {'class': 'read', 'by': same[name]} if name in same else {'class': 'not-exposed', 'why': silent[name]})
            elif deprecated:
                entry.update({'class': 'excluded', 'why': 'deprecated'})
            else:
                problems.append(f'{entry["member"]} has no class: add it to an "api" list of contract.json, or to the tables of this tool')
                continue
            rows.append(entry)
    return rows, problems


def contract_problems(table=None):
    """Contract entries that the typings do not have, or describe differently."""
    table = table or contract()
    types, index = typings(), typings().index
    problems = []
    every = {row['name'] for rows in index.by_owner.values() for row in rows}

    def known(owner, name):
        rows = index.by_owner.get(owner, []) if owner != '*' else [{'name': item} for item in every]
        return any(row['name'] == name for row in rows)

    for name, spec in table['ops'].items():
        for member in spec['api']:
            if not known(*member.split('.')):
                problems.append(f'operation {name}: {member} is not in the typings')
        for kind in spec.get('on', ()):
            if interface(kind) not in index.declarations:
                problems.append(f'operation {name}: unknown node type {kind}')
    problems += [f'OUTSIDE: {owner} is not in the typings' for owners in OUTSIDE.values() for owner in owners.split() if owner not in index.by_owner]
    problems += [f'refusedProps {name}: is still offered on {kind}' for kind, names in table['refusedProps'].items() for name in names
                 if kind in table['props'][name]['on']]
    problems += [f'EXCLUDED: {owner}.{name} is not in the typings' for owner, names in EXCLUDED.items() for name in _spread(names)
                 if not known(owner, name)]
    for name, setter in table['textRangeProps'].items():
        if setter not in every:
            problems.append(f'textRangeProps {name}: {setter} is not in the typings')
    nodes = [kind for kind in index.declarations if kind.endswith('Node')]
    tables = [('props', table['props'], interface, nodes), ('styleProps', table['styleProps'], STYLES.get, ())]
    for label, props, owner_of, _ in tables:
        for name, spec in props.items():
            if spec.get('since') or spec['value'] in ('bindings', 'modes') or name == 'gridCell':
                continue
            field = spec.get('setter') or name
            enums = set()
            for kind in spec['on']:
                rows = [row for row in index.inherited(owner_of(kind)) if row['name'] == field]
                if not rows:
                    problems.append(f'{label} {name}: {owner_of(kind)} has no {field}')
                elif rows[-1]['kind'] == 'PropertySignature' and rows[-1]['readonly'] and spec.get('via') != 'resize':
                    problems.append(f'{label} {name}: {owner_of(kind)}.{field} is readonly')
                elif spec['value'] == 'enum':
                    enums |= set(types.literals(parse(rows[-1]['signature'].split(':', 1)[1].rstrip(' ;')))) - {None}
            if spec['value'] == 'enum' and enums != set(spec['enum']):
                problems.append(f"{label} {name}: values differ from the typings: {sorted(enums ^ set(spec['enum']))}")
            if 'shape' in spec:
                for word in re.findall(r'\b[A-Z][a-z]\w+', spec['shape']):
                    if word not in ('Array', 'ReadonlyArray') and types.named(word) is None:
                        problems.append(f'{label} {name}: type {word} is not in the typings')
    # A property that the contract offers on fewer layers than the typings do; refusedProps says why Figma would not take it.
    receivers = {kind for spec in table['props'].values() for kind in spec['on']}
    for name, spec in table['props'].items():
        field = spec.get('setter') or name
        for kind in sorted(receivers - set(spec['on'])):
            rows = [row for row in index.inherited(interface(kind)) if row['name'] == field]
            if rows and name not in table['refusedProps'].get(kind, {}) and not (rows[-1]['kind'] == 'PropertySignature' and rows[-1]['readonly'] and spec.get('via') != 'resize'):
                problems.append(f'props {name}: also exists on {kind}')
    grouped = Counter(name for group in catalog()['groups'] for name in [*group['ops'], *group['props']])
    for name in {*table['ops'], *table['props']} ^ set(grouped):
        problems.append(f'catalog.json: {name} must be in exactly one group')
    problems += [f'catalog.json: {name} is in {count} groups' for name, count in grouped.items() if count > 1]
    return problems


def build():
    rows, problems = classify()
    counts = Counter(row['class'] for row in rows)
    source = json.loads((CONTRACT_PATH.parents[1] / 'figma-api' / 'source.json').read_bytes())
    return {
        'description': 'Generated by tools/design_ops_coverage.py write. Every writable property and method of the Figma Design interfaces.',
        'typings': source['version'],
        'counts': {name: counts.get(name, 0) for name in CLASSES},
        'members': {row['member']: {key: value for key, value in row.items() if key != 'member'} for row in rows},
        'newer': {name: spec['since'] for name, spec in contract()['props'].items() if 'since' in spec},
        'refused': contract()['refusedProps'],
        'outside': OUTSIDE,
        'uiOnly': [{key: row[key] for key in ('id', 'feature', 'reason')} for row in catalog()['uiOnly']],
    }, problems + contract_problems()


# A property that the bridge writes through another member.
WRITTEN_BY = {'width': 'resize resizeWithoutConstraints', 'height': 'resize resizeWithoutConstraints', 'gridCell': 'setGridChildPosition',
              'modes': 'setExplicitVariableModeForCollection'}
# A member that an operation covers through another one -> the record that proves it.
SAME_EFFECT = {'InstanceNode.mainComponent': {'INSTANCE.swapComponent'}, 'SectionNode.resizeWithoutConstraints': {'SECTION.resize'},
               'VariablesAPI.createVariableAliasByIdAsync': {'VariablesAPI.createVariableAlias'},
               'ExtendedVariableCollection.removeOverridesForVariable': {'variable.removeOverrideForMode'}}
# Owner in the typings -> the kinds of object that tests/helpers/observed_api.cjs names.
OWNERS = {'Variable': ('variable',), 'VariableCollection': ('collection', 'extended collection'), 'ExtendedVariableCollection': ('extended collection',),
          'AnnotationCategory': ('category',), 'BaseStyleMixin': tuple(f'{kind} style' for kind in STYLES), **{name: (f'{kind} style',) for kind, name in STYLES.items()}}


def required(table=None):
    """``{what a test must have done: the records that prove it}`` for the operations, their fields and values, and every property on every kind."""
    table = table or contract()
    index = typings().index
    kinds = {interface(kind): kind for spec in table['props'].values() for kind in spec['on']} | {'DocumentNode': 'DOCUMENT'}
    result = {f'create {kind}': {f'op create.type={kind}'} for kind in table['nodeTypes']['creatable']}
    for name, spec in table['ops'].items():
        for field in [part for item in spec['req'] for part in item.split('|')] + spec['opt']:
            result[f'{name}: {field}'] = {f'op {name}.{field}'}
        for field, values in spec.get('enum', {}).items():
            result.update({f'{name}: {field} {value}': {f'op {name}.{field}={value}'} for value in values})
        for member in spec['api']:
            owner, method = member.split('.')
            holders = OWNERS.get(owner) or (tuple(kinds.values()) if owner == '*' else [kind for node, kind in kinds.items() if any(
                row['name'] == method for row in index.inherited(node)) and (owner == node or owner in _ancestors(node))] or (owner,))
            result[f'{name}: {member}'] = {f'{holder}.{method}' for holder in holders} | SAME_EFFECT.get(member, set())
    result['create: children'] = {'op create.parent'}  # the compiler turns nested children into operations
    for name, spec in table['props'].items():
        for kind in spec['on']:
            if spec['value'] != 'bindings':
                result[f'{kind} {name}'] = {f'{kind}.{member}' for member in (name, spec.get('setter'), *WRITTEN_BY.get(name, '').split()) if member}
    for name, spec in table['styleProps'].items():
        result.update({f'{kind} style {name}': {f'{kind} style.{name}'} for kind in spec['on']})
    for name, setter in table['textRangeProps'].items():
        # The same rule as in design_ops_rules: TEXT_PATH has no lists.
        on = ['TEXT'] if name in ('listOptions', 'indentation') else table['props'].get(name, {'on': ('TEXT', 'TEXT_PATH')})['on']
        result.update({f'{kind} text range {name}': {f'{kind}.{setter}'} for kind in ('TEXT', 'TEXT_PATH') if kind in on})
    for name in [*table['bindable']['node'], *table['bindable']['text']]:
        for kind in table['props']['bind']['on']:
            on = table['props'][name]['on'] if name in table['props'] else ('TEXT', 'TEXT_PATH')
            if kind in on:
                result[f'{kind} bind {name}'] = {f'{kind}.setBoundVariable:{name}'}
    return result


def _ancestors(name):
    index, seen, todo = typings().index, set(), [name]
    while todo:
        for base in index.bases(todo.pop()):
            if base not in seen:
                seen.add(base)
                todo.append(base)
    return seen


def observe():
    """Run the bridge tests and return what their finished batches did to the fake Figma."""
    root = CONTRACT_PATH.parents[2]
    with tempfile.TemporaryDirectory(prefix='design-ops-observed-') as folder:
        done = subprocess.run(['node', '--test', *map(str, sorted((root / 'tests').glob('test_design_ops*.cjs')))], cwd=root,
                              env={**os.environ, 'DESIGN_OPS_OBSERVED': folder}, capture_output=True, text=True, encoding='utf-8')
        if done.returncode:
            raise RuntimeError('the bridge tests fail: ' + done.stdout[-2000:] + done.stderr[-2000:])
        return {row for path in Path(folder).glob('*.json') for row in json.loads(path.read_bytes())}


def missed(records, table=None):
    return sorted(name for name, proofs in required(table).items() if not proofs & records)


def markdown(data):
    table = contract()
    lines = ['# Figma Design coverage / Figma Design 지원 범위', '',
             f"Plugin API typings {data['typings']}: " + ', '.join(f'{count} {name}' for name, count in data['counts'].items()) + '.', '']
    for group in catalog()['groups']:
        lines += [f"## {group['title']} / {group['titleKo']}", '']
        if group['ops']:
            lines += ['| Operation | What it does | Plugin API |', '| --- | --- | --- |']
            for name, row in group['ops'].items():
                members = [member.split('.')[1] for member in table['ops'][name]['api']]
                if name == 'text-range':
                    members = ['setRange...']
                shown = ', '.join(f'`{member}`' for member in members[:4]) + (f' and {len(members) - 4} more' if len(members) > 4 else '')
                lines.append(f"| `{name}` | {row['summary']} | {shown} |")
            lines.append('')
        if group['props']:
            lines += ['Properties: ' + ', '.join(f'`{name}`' for name in group['props']) + '.', '']
        manual = [row for row in catalog()['uiOnly'] if row['group'] == group['id']]
        if manual:
            lines += ['Only in the Figma editor / Figma 편집기에서만 가능:', '']
            lines += [f"- {row['feature']}. {row['reason']}" for row in manual] + ['']
    silent = {}
    for name, row in data['members'].items():
        if row['class'] == 'not-exposed':
            silent.setdefault(row['why'], []).append(f'`{name}`')
    lines += ['## Readable in the Plugin API, but not through a command / Plugin API로 읽을 수 있지만 명령이 없는 정보', '',
              '- `ExportMixin.exportAsync`: a render gives PNG, JPG, SVG or PDF, and MP4, WebM or GIF of an animated frame that lies directly on a page.',
              *(f"- {', '.join(names)}: {why}" for why, names in silent.items()), '']
    missing = [(name, row['why']) for name, row in data['members'].items() if row['class'] == 'missing']
    if missing:
        lines += ['## Not covered yet / 아직 지원하지 않음', '', *(f'- `{name}`: {why}' for name, why in missing), '']
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='design_ops_coverage.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('check', 'write', 'markdown', 'observe'))
    args = parser.parse_args(argv)
    if args.command == 'observe':
        rows = missed(observe())
        for name in rows:
            print(f'no test did this: {name}', file=sys.stderr)
        print(json.dumps({'required': len(required()), 'missed': len(rows)}))
        return 1 if rows else 0
    data, problems = build()
    if args.command == 'markdown':
        print(markdown(data))
        return 0
    text = json.dumps(data, ensure_ascii=False, indent=1) + '\n'
    if args.command == 'write':
        COVERAGE_PATH.write_text(text, encoding='utf-8')
    elif not COVERAGE_PATH.is_file() or COVERAGE_PATH.read_text(encoding='utf-8') != text:
        problems.append('coverage.json is out of date; run design_ops_coverage.py write')
    for problem in problems:
        print(problem, file=sys.stderr)
    print(json.dumps({'typings': data['typings'], **data['counts'], 'problems': len(problems)}))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
