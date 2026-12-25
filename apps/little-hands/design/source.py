#!/usr/bin/env python3
"""Project authoring adapter. Only supplied real SSR/DOM observations become layers."""
import argparse
import hashlib
import html
import json
import math
import os
import re
import shutil
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
APP = ROOT.parent
STATIC_ROOT = Path(os.environ.get("LH_STATIC_ROOT", str(APP / "staticfiles")))
TOOLS = ROOT.parents[2] / 'tools'
sys.path.insert(0, str(TOOLS))
from graph_design_system import _atomic_write, _locked_graph, resolve_design_system
from specification_contract import derive_specifications, render_screen_spec

CAPTURE_PLAN = json.loads((ROOT / 'capture-plan.json').read_bytes())
STATES = [(s['id'], s['title'], s['template'], s['requirements'], s['route']) for s in CAPTURE_PLAN['screens']]
REQS = [(r['id'], r['title'], r['test']) for r in CAPTURE_PLAN['requirements']]
PLATFORM = CAPTURE_PLAN['platform']

SCREEN_MEANING = CAPTURE_PLAN['screenMeaning']
WEB_BEHAVIOR = CAPTURE_PLAN['webBehavior']


_JSON_SCALARS = (str, int, float, bool, type(None))
_SAFE_RE = re.compile(r'[^A-Za-z0-9_-]')
_HEX_COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}')
_RGBA_COLOR_RE = re.compile(r'rgba?\(([^)]+)\)')
_NATIVE_KEY_SELECTOR_RE = re.compile(r'\[data-native-key="([^"]+)"\]')
_LABEL_KEY_RE = re.compile(r'<label\b[^>]*data-native-key="([^"]+)"[^>]*>(.*?)</label>', re.S)
_TAG_RE = re.compile(r'<[^>]+>')
_CSS_HREF_RE = re.compile(r'href="(/static/[^"]+\.css)"')


def _clone_json(value):
    t = type(value)
    if t in _JSON_SCALARS:
        return value
    if t is list:
        return [_clone_json(item) for item in value]
    if t is dict:
        return {k: _clone_json(v) for k, v in value.items()}
    return json.loads(json.dumps(value))


def write_json(path, value):
    content=json.dumps(value,ensure_ascii=False,indent=2)+'\n'
    if not path.is_file() or path.read_text()!=content:path.write_text(content,encoding='utf-8')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe(value):
    return _SAFE_RE.sub('-', value)


class GalleryParser(HTMLParser):
    def __init__(self, state):
        super().__init__(convert_charrefs=False)
        self.state, self.depth, self.output, self.counter = state, 0, [], {}

    def handle_starttag(self, tag, attrs):
        if tag == 'body':
            self.depth = 1
            return
        if not self.depth:
            return
        attrs = dict(attrs)
        key = attrs.get('data-native-key')
        if key:
            base = self.state + '-' + safe(key)
            count = self.counter.get(base, 0) + 1
            self.counter[base] = count
            attrs['id'] = base if count == 1 else base + '-occurrence-' + str(count)
        elif attrs.get('id'):
            attrs['id'] = self.state + '-' + attrs['id']
        for name in ('href','for','aria-labelledby','aria-describedby'):
            if name not in attrs:
                continue
            val = attrs[name]
            if name == 'href':
                if val.startswith('#'):
                    attrs[name] = '#' + self.state + '-' + val[1:]
            else:
                attrs[name] = ' '.join(self.state + '-' + part for part in val.split())
        for name in ('src','href'):
            val = attrs.get(name, '')
            if val.startswith('/static/littlehands/'):
                attrs[name] = '../source_assets/littlehands/' + val.removeprefix('/static/littlehands/')
        if tag == 'form':
            attrs['inert'] = None
            attrs.pop('action',None)
        if tag == 'button':
            attrs['type'] = 'button'
        text = '<' + tag + ''.join(' ' + k + ('="' + html.escape(v, quote=True) + '"' if v is not None else '') for k,v in attrs.items()) + '>'
        self.output.append(text)

    def handle_endtag(self, tag):
        if tag == 'body':
            self.depth = 0
        elif self.depth:
            self.output.append('</' + tag + '>')

    def handle_data(self, data):
        if self.depth:
            self.output.append(data)

    def handle_entityref(self, name):
        if self.depth:
            self.output.append('&' + name + ';')

    def handle_charref(self, name):
        if self.depth:
            self.output.append('&#' + name + ';')


def color(value, palette, fallback=None):
    if value in ('transparent','rgba(0, 0, 0, 0)','none',None):
        return fallback
    if _HEX_COLOR_RE.fullmatch(value):
        hex_value = value.lower()
    else:
        match = _RGBA_COLOR_RE.fullmatch(value)
        if not match:
            raise ValueError('Unsupported measured color ' + str(value))
        values = [float(v.strip()) for v in match[1].split(',')]
        if len(values) == 4 and values[3] != 1:
            if values[3] == 0:
                return fallback
            raise ValueError('Translucent CSS paint needs explicit authoring: ' + value)
        hex_value = '#' + ''.join(f'{round(v):02x}' for v in values[:3])
    for key, val in palette.items():
        if val.lower() == hex_value:
            return key
    key = 'css-' + hex_value[1:]
    palette[key] = hex_value
    return key


def restore_transport_aliases(data, path):
    prior={}; resolutions=[]
    for text in data['texts']:
        style=text.get('style')
        if style=='[Circular]':
            if text['selector'] not in prior:
                raise ValueError('Unresolvable transport style alias: '+text['id'])
            original=prior[text['selector']]
            text['style']=_clone_json(original['style'])
            resolutions.append({'key':text['id'],'actual_style_source':original['id'],'selector':text['selector'],'capture':path.name,'reason':'CUA transport serialized a repeated style object as [Circular]; exact same measured DOM selector, no inferred style.'})
        elif isinstance(style,dict):prior[text['selector']]=text
        else:raise ValueError('Unsupported actual text style representation: '+text['id'])
    data['_transport_alias_resolutions']=resolutions


def copy_static(route, output=ROOT):
    if not route.startswith('/static/') or '..' in Path(route).parts:
        raise ValueError('Owned static route required: '+route)
    relative=Path(route.removeprefix('/static/'))
    source=STATIC_ROOT/relative
    if not source.is_file():
        canonical=APP/'static'/relative
        match=re.fullmatch(r'(.+)\.([0-9a-f]{12})\.([^.]+)',relative.name)
        if not canonical.is_file() and match:
            canonical=canonical.with_name(match[1]+'.'+match[3])
            if not canonical.is_file() or hashlib.md5(canonical.read_bytes()).hexdigest()[:12]!=match[2]:
                raise ValueError('Actual hashed static bytes required via --static-root: '+route)
        if not canonical.is_file():raise ValueError('Actual static bytes unavailable: '+route)
        source=canonical
    destination=output/'source_assets'/relative
    destination.parent.mkdir(parents=True,exist_ok=True)
    if not destination.is_file() or destination.read_bytes()!=source.read_bytes():shutil.copyfile(source,destination)
    if source.suffix in ('.woff2','.ttf'):
        license_path=source.parent/'OFL.txt'
        if not license_path.is_file():license_path=APP/'static/littlehands/fonts/OFL.txt'
        if not license_path.is_file():raise ValueError('Actual font license must accompany exported font bytes.')
        license_destination=destination.parent/'OFL.txt'
        if not license_destination.is_file() or license_destination.read_bytes()!=license_path.read_bytes():shutil.copyfile(license_path,license_destination)
    if source.suffix=='.css':
        for url in re.findall(r'url\([\"\']?([^\)\"\']+)',source.read_text()):
            if not urlsplit(url).scheme and not url.startswith('data:'):
                asset=(relative.parent/url).as_posix()
                copy_static('/static/'+asset, output)
    return destination


def load_captures():
    found = {}
    for path in sorted((ROOT/'captures').glob('*.json')):
        data = json.loads(path.read_text())
        if data.get('schema') != 'little-hands-browser-measurement-v1':
            continue
        sid = data['state']
        if sid not in {'state-'+row[0] for row in STATES}:
            raise ValueError('Unknown measured state: '+sid)
        vp = 'desktop' if data['viewport']['width'] == 1200 else 'mobile' if data['viewport']['width'] == 390 else None
        if vp is None:
            raise ValueError('Only actual1200/390 captures enter canonical layout: '+str(path))
        if (sid,vp) in found:
            raise ValueError('Duplicate state/viewport capture: '+sid+'/'+vp)
        if data.get('fonts_ready') != 'loaded':
            raise ValueError('Wait for actual fonts to load before capture: '+sid+'/'+vp)
        for collection in ('texts','controls','surfaces','images'):
            for item in data[collection]:
                if not item['id'].startswith(sid+'-') or len(item['box']) != 4 or not all(isinstance(n,(int,float)) and math.isfinite(n) for n in item['box']):
                    raise ValueError('Invalid actual DOM geometry in '+str(path))
        if not data.get('html'):
            raise ValueError('Sanitized actual HTML required in '+str(path))
        restore_transport_aliases(data,path)
        found[sid,vp] = (data,path)
    return found


def resolve_target(sid, control, captures, overrides):
    key = sid + '/' + control['id']
    if key in overrides:
        return overrides[key]
    href = control.get('href')
    if href and href.startswith('#'):
        return None
    if control.get('action') == 'logout':
        return 'publichome'
    if control.get('method') == 'POST' and control['tag'] == 'button':
        return {'login':'memberhome','signup':'memberhome','sessionavailable':'review','review':'confirmed','cancelconfirm':'cancelled','reschedule':None,'staffcreate':None,'staffedit':None}.get(sid.removeprefix('state-'))
    if not href or urlsplit(href).scheme or href.startswith('//'):
        return None
    path = urlsplit(href).path
    if path == '/':
        observed=[row[0] for (state,vp),row in captures.items() if state==sid]
        if observed:return 'memberhome' if any(control.get('native_key')=='nav-bookings' for data in observed for control in data['controls']) else 'publichome'
        return 'publichome' if sid in ('state-publichome','state-login','state-signup','state-403','state-404') else 'memberhome'
    fixed = {row[4]:row[0] for row in STATES if row[4] and row[4] != '/'}
    if path in fixed:
        return fixed[path]
    def represented(names):
        matches=[name for name in names if any(state=='state-'+name and data['route']==path for (state,vp),(data,record) in captures.items())]
        if len(matches)==1:return matches[0]
        if len(matches)>1 and sid.removeprefix('state-') in matches:return sid.removeprefix('state-')
        if len(matches)>1 and sid in ('state-cancelconfirm','state-reschedule'):return 'confirmed' if 'confirmed' in matches else None
        return None
    if re.fullmatch(r'/sessions/\d+/',path):
        return represented(['sessionavailable'])
    if re.fullmatch(r'/bookings/[^/]+/cancel/',path):
        return represented(['cancelconfirm'])
    if re.fullmatch(r'/bookings/[^/]+/reschedule/',path):
        return represented(['reschedule'])
    if re.fullmatch(r'/bookings/[^/]+/',path):
        return represented(['confirmed','waitlisted','cancelled'])
    if re.fullmatch(r'/staff/sessions/\d+/edit/',path):
        return represented(['staffedit'])
    if re.fullmatch(r'/staff/sessions/\d+/',path):
        return represented(['staffroster'])
    return None


def inline_label_records(data):
    records=[];skip=set();texts=data['texts'];n=len(texts);labels=None
    fields=('fontFamily','fontWeight','fontSize','leading','letter_spacing','ink')
    for index,text in enumerate(texts):
        if index in skip:continue
        record=_clone_json(text)
        if index+1<n and texts[index+1]['value']=='*':
            match=_NATIVE_KEY_SELECTOR_RE.fullmatch(text['selector'])
            if match:
                next_text=texts[index+1]
                if (all(text['style'][key]==next_text['style'][key] for key in fields) and
                    abs(text['box'][1]-next_text['box'][1])<.5 and
                    abs(text['box'][0]+text['box'][2]-next_text['box'][0])<1):
                    if labels is None:
                        labels = {}
                        for key, body in _LABEL_KEY_RE.findall(data['html']):
                            if key not in labels:
                                labels[key] = ' '.join(html.unescape(_TAG_RE.sub('', body)).split())
                    literal = labels.get(match[1], '')
                    if literal == text['value'].strip() + ' *':
                        record.update(value=literal,raw_value=literal,box=[text['box'][0],text['box'][1],next_text['box'][0]+next_text['box'][2]-text['box'][0],text['box'][3]],merged_fragments=[text['id'],next_text['id']])
                        skip.add(index+1)
        records.append(record)
    return records


def used_line_records(data):
    records=inline_label_records(data)
    by_selector={}
    for text in records:
        if text.get('text_context',{}).get('block_content'):
            by_selector.setdefault(text['selector'],[]).append(text)
    for selector,rows in by_selector.items():
        computed=rows[0]['style']['leading'];content=rows[0]['content_box']
        indices={round((row['box'][1]-content[1])/computed) for row in rows}
        count=len(indices)
        if indices!=set(range(count)) or abs(content[3]-count*computed)>1:continue
        used=content[3]/count
        for row in rows:
            index=round((row['box'][1]-content[1])/computed)
            row['native_line_metrics']={'computed_css_leading':computed,'observed_content_box':content,'observed_line_count':count,'derived_used_pitch':used}
            row['box'][1]=content[1]+index*used;row['box'][3]=used
            row['style']['leading']=used
    return records


def font_role(weight, tokens):
    return 'display' if weight >= tokens['typography']['display_min_weight'] else 'body'


def _load_native_calibrations(tokens):
    style_weights = {}
    for font_token in tokens['fonts'].values():
        style_weights.setdefault(font_token['native_style'], font_token['weight'])
    by_key = {}
    for filename in ('native-font-calibration.json', 'native-font-calibration-v2.json'):
        path = ROOT / filename
        if not path.is_file():
            continue
        calibration = json.loads(path.read_text())
        if calibration.get('schema') != 'littlehands-native-font-calibration-v1' or not calibration.get('source_evidence', {}).get('artifact_sha256'):
            raise ValueError('Pinned actual native text calibration required.')
        file_sha = sha(path)
        for row in calibration['texts']:
            if row.get('type') != 'TEXT' or row.get('textAutoResize') != 'WIDTH_AND_HEIGHT':
                continue
            if (row.get('lineHeight') or {}).get('unit') != 'PIXELS' or (row.get('letterSpacing') or {}).get('unit') != 'PIXELS':
                continue
            font = row.get('fontName') or {}
            variation = font.get('variationSettings') or {}
            weight = variation['wght'] if 'wght' in variation else style_weights.get(font.get('style'))
            chars = row.get('characters')
            family = font.get('family')
            font_style = font.get('style')
            font_size = row.get('fontSize')
            if not (isinstance(chars, str) and isinstance(family, str) and isinstance(font_style, str)
                    and isinstance(font_size, (int, float)) and (weight is None or isinstance(weight, (int, float)))):
                continue
            by_key.setdefault((chars, family, font_style, weight, font_size), []).append((row, calibration, path, file_sha))
    return by_key


def observed_native_text(text, tokens=None, *, calibrations=None):
    if tokens is None:
        tokens = json.loads((ROOT / 'tokens.json').read_bytes())
    if calibrations is None:
        calibrations = _load_native_calibrations(tokens)
    style=text['style'];value=text.get('raw_value',text['value']);face=tokens['fonts'][font_role(style['fontWeight'],tokens)]['native_style'];matches=[]
    for row, calibration, path, file_sha in calibrations.get((value, style['fontFamily'], face, style['fontWeight'], style['fontSize']), ()):
        if abs(row['lineHeight']['value']-style['leading'])<.001 and abs(row['letterSpacing']['value']-style['letter_spacing'])<.000001:
            matches.append((row,calibration,path,file_sha))
    if len(matches)>1:raise ValueError('Ambiguous actual text calibration: '+text['id'])
    if not matches:return None
    row,calibration,path,file_sha=matches[0]
    if not all(isinstance(row.get(field),(int,float)) and math.isfinite(row[field]) and row[field]>0 for field in ('width','height')):
        raise ValueError('Positive actual native text calibration geometry required.')
    file_digest = calibration.get('fileKeySha256')
    if file_digest is None and isinstance(calibration.get('fileKey'), str):
        file_digest = hashlib.sha256(calibration['fileKey'].encode()).hexdigest()
    if not isinstance(file_digest, str) or not re.fullmatch(r'[0-9a-f]{64}', file_digest):
        raise ValueError('Pinned source file fingerprint required for native text calibration.')
    return {'file':path.name,'sha256':file_sha,'sanitized_getter_sha256':calibration['source_evidence']['artifact_sha256'],'raw_getter_sha256':calibration['source_evidence'].get('raw_getter_sha256'),'file_key_sha256':file_digest,'page_id':calibration['pageId'],'node_id':row['id'],'width':row['width'],'height':row['height'],'scope':'Observed intrinsic TEXT allocation for this exact characters/family/style/weight/size/leading/tracking only; raw CSS box is retained.'}


def authored_controls(data):
    controls=[]
    for original in data['controls']:
        control=dict(original)
        if '\n' in control['label']:
            path=ROOT/'control-line-observation.json'
            if not path.is_file():raise ValueError('Actual one-row control proof required: '+control['id'])
            proof=json.loads(path.read_text());font=proof.get('font',{});style=control['style']
            runs=proof.get('runs',[]);rects=[run['rects'][0] for run in runs if len(run.get('rects',[]))==1]
            actual_html=re.search(r'<a\b[^>]*data-native-key="hero-browse"[^>]*>.*?</a>',data['html'],re.S)
            css=re.findall(r'href="(/static/[^"]+\.css)"',data['html'])
            one_row=len(rects)==len(runs)>1 and max(row['y'] for row in rects)-min(row['y'] for row in rects)<.5 and max(row['y']+row['height'] for row in rects)-min(row['y']+row['height'] for row in rects)<.5
            font_matches=(font.get('family','').split(',')[0].strip()==style['fontFamily'] and float(font.get('weight',0))==style['fontWeight'] and float(font.get('size','0px').removesuffix('px'))==style['fontSize'] and abs(float(font.get('leading','0px').removesuffix('px'))-style['leading'])<.000001 and (0 if font.get('letterSpacing')=='normal' else float(font.get('letterSpacing','0px').removesuffix('px')))==style['letter_spacing'])
            confirmed=(proof.get('schema')=='littlehands-control-line-observation-v1' and proof.get('environment')=='staging' and proof.get('display')=='inline-flex' and proof.get('flexDirection')=='row' and proof.get('alignItems')=='center' and control.get('native_key')=='hero-browse' and control['label']==proof.get('innerText') and actual_html and actual_html[0]==proof.get('html') and not re.search(r'<br\b',actual_html[0],re.I) and css==proof.get('css') and one_row and all(run.get('whiteSpace')=='normal' for run in runs) and ''.join(run['text'] for run in runs)==proof.get('textContent') and font_matches and abs(control['box'][2]-proof['box']['width'])<.001 and abs(control['box'][3]-proof['box']['height'])<.001)
            if not confirmed:raise ValueError('Unproven native control line break: '+control['id'])
            control['raw_label']=control['label'];control['label']=proof['textContent']
            control['label_normalization']={'file':path.name,'sha256':sha(path),'source_css':css,'observed_runs':runs,'scope':'Only this exact observed inline-flex row converts serialized innerText newline to actual textContent; original capture label is preserved.'}
        controls.append(control)
    return controls


ALLOWED_FAMILIES = frozenset({'field', 'input', 'checkbox', 'radio', 'table-row', 'table-cell'})
ALLOWED_TARGET_KINDS = frozenset({'container', 'surface', 'text', 'control_value', 'row'})


def load_family_targets(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('schema') != 'little-hands-family-targets-v1':
        raise ValueError('Unsupported family targets schema')
    targets = data.get('targets')
    if not isinstance(targets, list) or not targets:
        raise ValueError('Family targets require a nonempty targets list')
    seen_selectors = set()
    seen_semantic_ids = set()
    known_states = {'state-' + row[0] for row in STATES}
    for entry in targets:
        if not isinstance(entry, dict):
            raise ValueError('Invalid family target entry')
        state = entry.get('state')
        kind = entry.get('kind')
        selector = entry.get('selector')
        family = entry.get('family')
        role = entry.get('role')
        semantic_id = entry.get('semantic_id')
        occurrence = entry.get('occurrence')
        if state not in known_states or kind not in ALLOWED_TARGET_KINDS or family not in ALLOWED_FAMILIES:
            raise ValueError(f'Invalid family target metadata: {entry}')
        if not all(isinstance(v, str) and v.strip() for v in (selector, role, semantic_id)):
            raise ValueError(f'Family target requires selector, role, and semantic_id: {entry}')
        if 'password' in selector.lower():
            raise ValueError(f'Refusing to map password selector: {selector}')
        if occurrence is not None and (type(occurrence) is not int or occurrence < 0 or kind != 'text'):
            raise ValueError(f'Invalid family target occurrence: {entry}')
        selector_key = (state, kind, selector, occurrence)
        if selector_key in seen_selectors:
            raise ValueError(f'Duplicate family target selector: {selector_key}')
        seen_selectors.add(selector_key)
        if semantic_id in seen_semantic_ids:
            raise ValueError(f'Duplicate semantic_id in family targets: {semantic_id}')
        seen_semantic_ids.add(semantic_id)
    return data


def _apply_family_targets(data, layers, groups, mappings, family_targets):
    state_id = data['state']
    entries = [entry for entry in family_targets['targets'] if entry['state'] == state_id]
    if not entries:
        return
    controls_by_selector = {}
    for control in data.get('controls', []):
        controls_by_selector.setdefault(control['selector'], []).append(control)
    layer_by_id = {layer['id']: layer for layer in layers}
    layer_remap = {}
    container_remap = {}
    for entry in entries:
        kind = entry['kind']
        selector = entry['selector']
        semantic_id = entry['semantic_id']
        family = entry['family']
        role = entry['role']
        if kind == 'container':
            matches = [row for row in mappings if row['kind'] in ('frame', 'auto-layout') and row['selector'] == selector]
            if len(matches) != 1:
                raise ValueError(f'Expected one container match for {state_id} {selector}, got {len(matches)}')
            row = matches[0]
            old_key = row['key']
            container_remap[old_key] = semantic_id
            row.update(original_key=old_key, key=semantic_id, semantic_id=semantic_id, family=family, role=role)
        elif kind == 'surface':
            matches = [row for row in mappings if row['kind'] == 'surface' and row['selector'] == selector]
            if len(matches) != 1:
                raise ValueError(f'Expected one surface match for {state_id} {selector}, got {len(matches)}')
            row = matches[0]
            if family in ('input', 'checkbox', 'radio') and role == 'surface':
                ctrls = controls_by_selector.get(selector, [])
                if len(ctrls) != 1 or ctrls[0]['tag'] in ('a', 'button'):
                    raise ValueError(f'Family {family} surface must map to one form control: {state_id} {selector}')
                ctrl = ctrls[0]
                label_for = ctrl['id'].removeprefix(state_id + '-') if ctrl.get('id', '').startswith(state_id + '-') else None
                row['control_state'] = {
                    'tag': ctrl['tag'],
                    'type': ctrl.get('type'),
                    'disabled': bool(ctrl.get('disabled', False)),
                    'checked': ctrl.get('checked'),
                }
                row['dom_source'] = {
                    'selector': selector,
                    'tag': ctrl['tag'],
                    'input_type': ctrl.get('type'),
                    'label_for': label_for,
                    'disabled': bool(ctrl.get('disabled', False)),
                }
            elif any(ctrl['tag'] in ('a', 'button') for ctrl in controls_by_selector.get(selector, [])):
                raise ValueError(f'Surface target may not remap action button/link: {state_id} {selector}')
            old_key = row['key']
            layer_remap[old_key] = semantic_id
            for layer in layers:
                if layer['id'].startswith(old_key + '-edge-'):
                    layer_remap[layer['id']] = semantic_id + layer['id'][len(old_key):]
            row.update(original_key=old_key, key=semantic_id, semantic_id=semantic_id, family=family, role=role)
        elif kind == 'text':
            matches = [row for row in mappings if row['kind'] == 'text' and row['selector'] == selector]
            if not matches:
                raise ValueError(f'Missing text match for {state_id} {selector}')
            occurrence = entry.get('occurrence')
            if occurrence is not None:
                if occurrence >= len(matches):
                    raise ValueError(f'Occurrence {occurrence} out of range for {state_id} {selector}')
                selected = [(matches[occurrence], semantic_id)]
            else:
                selected = [(row, semantic_id if i == 0 else f'{semantic_id}.line-{i}') for i, row in enumerate(matches)]
            text_ctx = next((t.get('text_context') for t in data.get('texts', []) if t.get('selector') == selector), None)
            for row, target_id in selected:
                old_key = row['key']
                layer_remap[old_key] = target_id
                row.update(original_key=old_key, key=target_id, semantic_id=target_id, family=family, role=role)
                if family == 'table-cell' and text_ctx and text_ctx.get('tag') == 'th':
                    row['dom_source'] = {'selector': selector, 'tag': 'th', 'th_scope': 'col'}
        elif kind == 'row':
            rows = [surface for surface in data.get('surfaces', []) if surface['selector'] == selector and surface['tag'] == 'tr']
            if len(rows) != 1:
                raise ValueError(f'Expected one TableRow match for {state_id} {selector}, got {len(rows)}')
            row_surface = rows[0]
            mappings.append({
                'key': semantic_id,
                'original_key': row_surface['id'],
                'selector': selector,
                'kind': 'table_row',
                'semantic_id': semantic_id,
                'family': family,
                'role': role,
                'box': list(row_surface['box']),
                'dom_source': {'selector': selector, 'tag': 'tr'},
            })
        elif kind == 'control_value':
            ctrls = controls_by_selector.get(selector, [])
            if len(ctrls) != 1 or ctrls[0]['tag'] in ('a', 'button'):
                raise ValueError(f'control_value requires one non-action control: {state_id} {selector}')
            ctrl = ctrls[0]
            old_key = ctrl['id'] + '-value'
            if old_key not in layer_by_id:
                raise ValueError(f'Missing control value layer for {state_id} {selector}')
            layer_remap[old_key] = semantic_id
            mappings.append({
                'key': semantic_id,
                'original_key': old_key,
                'selector': selector,
                'kind': 'control_value',
                'semantic_id': semantic_id,
                'family': family,
                'role': role,
                'control_state': {
                    'tag': ctrl['tag'],
                    'type': ctrl.get('type'),
                    'disabled': bool(ctrl.get('disabled', False)),
                },
            })
    for layer in layers:
        layer['id'] = layer_remap.get(layer['id'], layer['id'])
    layer_ids = [layer['id'] for layer in layers]
    if len(set(layer_ids)) != len(layer_ids):
        raise ValueError(f'Semantic ID collision in layers for {state_id}')
    for group in groups:
        group['key'] = container_remap.get(group['key'], group['key'])
        if 'parent' in group:
            group['parent'] = container_remap.get(group['parent'], group['parent'])
        group['children'] = [layer_remap.get(child, container_remap.get(child, child)) for child in group['children']]
    group_keys = [group['key'] for group in groups]
    if len(set(group_keys)) != len(group_keys) or set(group_keys) & set(layer_ids):
        raise ValueError(f'Semantic ID collision in containers for {state_id}')


def build_family_design(root=ROOT, family_targets=None):
    """Build canonical draftmaru-component-families-v1 JSON from captured Little Hands sources."""
    root = Path(root)
    targets = load_family_targets(root / 'family-targets.json') if family_targets is None else family_targets
    raw_tokens = json.loads((root / 'tokens.json').read_text(encoding='utf-8'))
    colors = raw_tokens['colors']
    spacing = raw_tokens['spacing_px']
    font_family = raw_tokens['fonts']['body']['family']
    control_size = raw_tokens['font_sizes_px']['control']
    radius_px = raw_tokens['controls']['radius']

    def load_cap(name):
        return json.loads((root / 'captures' / f'{name}-desktop.json').read_text(encoding='utf-8'))

    caps = {
        'state-sessionavailable': load_cap('sessionavailable'),
        'state-reschedule': load_cap('reschedule'),
        'state-staffedit': load_cap('staffedit'),
        'state-staffsessions': load_cap('staffsessions'),
    }

    def text_of(state_id, selector, occ=0):
        rows = [t for t in caps[state_id]['texts'] if t['selector'] == selector]
        if occ >= len(rows):
            raise ValueError(f'Missing capture text {state_id} {selector}[{occ}]')
        return rows[occ]['value']

    def ctrl_of(state_id, selector):
        rows = [c for c in caps[state_id]['controls'] if c['selector'] == selector]
        if len(rows) != 1:
            raise ValueError(f'Expected one control {state_id} {selector}')
        return rows[0]

    def has_target(semantic_id):
        if not any(entry['semantic_id'] == semantic_id for entry in targets['targets']):
            raise ValueError(f'Missing declared family target: {semantic_id}')
        return semantic_id

    tokens = {
        'color': {
            'ink': {'$type': 'color', '$value': colors['ink']},
            'muted': {'$type': 'color', '$value': colors['muted']},
            'surface': {'$type': 'color', '$value': colors['cream']},
            'border': {'$type': 'color', '$value': colors['line']},
            'tint': {'$type': 'color', '$value': colors['tint']},
            'accent': {'$type': 'color', '$value': colors['rust']},
            'danger': {'$type': 'color', '$value': colors['rust']},
        },
        'space': {
            'xs': {'$type': 'dimension', '$value': f'{spacing[0]}px'},
            'sm': {'$type': 'dimension', '$value': f'{spacing[1]}px'},
            'md': {'$type': 'dimension', '$value': f'{spacing[2]}px'},
        },
        'radius': {
            'sm': {'$type': 'dimension', '$value': f'{radius_px}px'},
        },
        'font': {
            'body': {'$type': 'fontFamily', '$value': font_family},
            'size': {'$type': 'dimension', '$value': f'{control_size}px'},
        },
    }

    qty_ctrl = ctrl_of('state-sessionavailable', '#id_quantity')
    waitlist_ctrl = ctrl_of('state-sessionavailable', '#id_allow_waitlist')
    course_ctrl = ctrl_of('state-staffedit', '#id_course')
    price_ctrl = ctrl_of('state-staffedit', '#id_price_krw')
    radio_ctrls = [
        ctrl_of('state-reschedule', f'#id_target_session_id_{i}')
        for i in range(3)
    ]

    radio_labels = [
        text_of(
            'state-reschedule',
            f'body>main:nth-child(3)>div:nth-child(1)>div:nth-child(4)>section:nth-child(2)>form:nth-child(3)>div:nth-child(4)>div:nth-child(2)>div:nth-child({i + 1})>label:nth-child(1)',
        )
        for i in range(3)
    ]
    th_course = text_of('state-staffsessions', '[data-native-key="staff-session_table-th-1-0"]')
    row9_date = text_of('state-staffsessions', '[data-native-key="staff-session_table-td-9-1"]', 0)
    row9_course = text_of('state-staffsessions', 'body>main:nth-child(3)>div:nth-child(1)>div:nth-child(3)>table:nth-child(1)>tbody:nth-child(3)>tr:nth-child(1)>td:nth-child(1)>strong:nth-child(1)')

    component_families = [
        {
            'id': 'input',
            'version': 1,
            'component': 'input',
            'layout': 'HORIZONTAL',
            'axes': {'state': ['default', 'focus', 'error', 'disabled']},
            'properties': [
                {'id': 'value', 'name': 'Value', 'type': 'TEXT', 'targetKey': 'label', 'default_value': str(qty_ctrl.get('value') or '1')},
            ],
        },
        {
            'id': 'checkbox',
            'version': 1,
            'component': 'checkbox',
            'layout': 'HORIZONTAL',
            'axes': {'state': ['unchecked', 'checked', 'disabled']},
            'properties': [
                {'id': 'optionLabel', 'name': 'Label', 'type': 'TEXT', 'targetKey': 'label', 'default_value': text_of('state-sessionavailable', '[data-native-key="includes-form-label-3-4"]')},
            ],
        },
        {
            'id': 'radio',
            'version': 1,
            'component': 'radio',
            'layout': 'HORIZONTAL',
            'axes': {'state': ['unselected', 'selected', 'disabled']},
            'properties': [
                {'id': 'choiceLabel', 'name': 'Label', 'type': 'TEXT', 'targetKey': 'label', 'default_value': radio_labels[0]},
            ],
        },
        {
            'id': 'field',
            'version': 1,
            'component': 'field',
            'layout': 'VERTICAL',
            'axes': {'state': ['default', 'error', 'disabled']},
            'properties': [
                {'id': 'label', 'name': 'Label', 'type': 'TEXT', 'targetKey': 'field-label', 'default_value': text_of('state-sessionavailable', '[data-native-key="includes-form-label-4-3"]')},
                {'id': 'helpText', 'name': 'Help', 'type': 'TEXT', 'targetKey': 'field-help', 'default_value': text_of('state-staffedit', '#id_price_krw_helptext')},
                {'id': 'showHelp', 'name': 'Show help', 'type': 'BOOLEAN', 'targetKey': 'field-help', 'default_value': True},
                {
                    'id': 'control',
                    'name': 'Control',
                    'type': 'INSTANCE_SWAP',
                    'targetKey': 'field-control',
                    'allowedFamilyIds': ['input', 'checkbox', 'radio'],
                    'default_value': {'component': 'input', 'variant': 'default'},
                    'preferred_values': [
                        {'component': 'input', 'variant': 'default'},
                        {'component': 'checkbox', 'variant': 'unchecked'},
                        {'component': 'radio', 'variant': 'unselected'},
                    ],
                },
            ],
        },
        {
            'id': 'table-cell',
            'version': 1,
            'component': 'table-cell',
            'layout': 'HORIZONTAL',
            'axes': {'state': ['default', 'header']},
            'properties': [
                {'id': 'cellText', 'name': 'Cell text', 'type': 'TEXT', 'targetKey': 'label', 'default_value': th_course},
            ],
        },
        {
            'id': 'table-row',
            'version': 1,
            'component': 'table-row',
            'layout': 'HORIZONTAL',
            'axes': {'state': ['default', 'selected']},
            'properties': [
                {'id': 'firstCell', 'name': 'Cell', 'type': 'INSTANCE_SWAP', 'targetKey': 'cell-0', 'allowedFamilyIds': ['table-cell'], 'default_value': {'component': 'table-cell', 'variant': 'default'}},
                {'id': 'secondCell', 'name': 'Cell', 'type': 'INSTANCE_SWAP', 'targetKey': 'cell-1', 'allowedFamilyIds': ['table-cell'], 'default_value': {'component': 'table-cell', 'variant': 'default'}},
                {'id': 'showSecondCell', 'name': 'Show optional column', 'type': 'BOOLEAN', 'targetKey': 'cell-1', 'default_value': True},
            ],
        },
    ]

    components = {
        'input': {
            'usage': 'Single-line form input and select visual states from Little Hands.',
            'variants': {
                'default': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.muted', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                'focus': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.accent', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                'error': {'color': 'color.danger', 'background': 'color.surface', 'border-color': 'color.danger', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                'disabled': {'color': 'color.muted', 'background': 'color.tint', 'border-color': 'color.muted', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
            },
        },
        'checkbox': {
            'usage': 'Checkbox indicator and option row.',
            'variants': {
                'unchecked': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.muted', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                'checked': {'color': 'color.accent', 'background': 'color.surface', 'border-color': 'color.accent', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                'disabled': {'color': 'color.muted', 'background': 'color.surface', 'border-color': 'color.muted', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
            },
        },
        'radio': {
            'usage': 'Radio option row.',
            'variants': {
                'unselected': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.muted', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                'selected': {'color': 'color.accent', 'background': 'color.surface', 'border-color': 'color.accent', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                'disabled': {'color': 'color.muted', 'background': 'color.surface', 'border-color': 'color.muted', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
            },
        },
        'field': {
            'usage': 'Form field composing label, control slot, and help copy.',
            'variants': {
                'default': {'color': 'color.ink', 'background': 'color.surface', 'padding': 'space.sm', 'gap': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
                'error': {'color': 'color.danger', 'background': 'color.surface', 'padding': 'space.sm', 'gap': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
                'disabled': {'color': 'color.muted', 'background': 'color.surface', 'padding': 'space.sm', 'gap': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
            },
        },
        'table-cell': {
            'usage': 'Table cell holding text data.',
            'variants': {
                'default': {'color': 'color.ink', 'background': 'color.surface', 'padding': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                'header': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.border', 'padding': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
            },
        },
        'table-row': {
            'usage': 'Table row composing swappable table-cell instances.',
            'variants': {
                'default': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.border', 'gap': 'space.sm', 'padding': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
                'selected': {'color': 'color.accent', 'background': 'color.surface', 'border-color': 'color.accent', 'gap': 'space.sm', 'padding': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
            },
        },
    }

    def dom_source_for(selector, ctrl, label_for, *, required=None):
        ds = {
            'selector': selector,
            'control_selector': ctrl['selector'],
            'tag': ctrl['tag'],
            'label_for': label_for,
            'disabled': bool(ctrl.get('disabled', False)),
        }
        if isinstance(ctrl.get('type'), str) and ctrl['type'].strip():
            ds['input_type'] = ctrl['type']
        if required is not None:
            ds['required'] = bool(required)
        return ds

    screens = [
        {
            'id': 'state-sessionavailable',
            'title': caps['state-sessionavailable']['title'],
            'trace': ['REQ-003', 'REQ-004'],
            'elements': [
                {
                    'id': has_target('littlehands.form.reserve.field.quantity'),
                    'kind': 'component',
                    'component': 'field',
                    'variant': 'default',
                    'text': text_of('state-sessionavailable', '[data-native-key="includes-form-label-4-3"]'),
                    'property_values': {
                        'label': text_of('state-sessionavailable', '[data-native-key="includes-form-label-4-3"]'),
                        'showHelp': False,
                        'control': {'component': 'input', 'variant': 'default'},
                    },
                    'dom_source': dom_source_for('[data-native-key="field-quantity"]', qty_ctrl, 'id_quantity', required=True),
                },
                {
                    'id': has_target('littlehands.form.reserve.field.allow_waitlist'),
                    'kind': 'component',
                    'component': 'field',
                    'variant': 'default',
                    'text': text_of('state-sessionavailable', '[data-native-key="includes-form-label-3-4"]'),
                    'property_values': {
                        'label': text_of('state-sessionavailable', '[data-native-key="includes-form-label-3-4"]'),
                        'showHelp': False,
                        'control': {
                            'component': 'checkbox',
                            'variant': 'checked' if waitlist_ctrl.get('checked') else 'unchecked',
                        },
                    },
                    'dom_source': dom_source_for('[data-native-key="field-allow_waitlist"]', waitlist_ctrl, 'id_allow_waitlist', required=False),
                },
            ],
        },
        {
            'id': 'state-reschedule',
            'title': caps['state-reschedule']['title'],
            'trace': ['REQ-005'],
            'elements': [
                {
                    'id': has_target(f'littlehands.form.reschedule.radio.option_{i}'),
                    'kind': 'component',
                    'component': 'radio',
                    'variant': 'selected' if radio_ctrls[i].get('checked') else 'unselected',
                    'text': radio_labels[i],
                    'property_values': {'choiceLabel': radio_labels[i]},
                    'dom_source': dom_source_for(radio_ctrls[i]['selector'], radio_ctrls[i], f'id_target_session_id_{i}'),
                }
                for i in range(3)
            ],
        },
        {
            'id': 'state-staffedit',
            'title': caps['state-staffedit']['title'],
            'trace': ['REQ-009'],
            'elements': [
                {
                    'id': has_target('littlehands.form.session_edit.field.course'),
                    'kind': 'component',
                    'component': 'field',
                    'variant': 'disabled' if course_ctrl.get('disabled') else 'default',
                    'text': text_of('state-staffedit', '[data-native-key="includes-form-label-4-1"]'),
                    'property_values': {
                        'label': text_of('state-staffedit', '[data-native-key="includes-form-label-4-1"]'),
                        'showHelp': False,
                        'control': {'component': 'input', 'variant': 'disabled' if course_ctrl.get('disabled') else 'default'},
                    },
                    'dom_source': dom_source_for('[data-native-key="field-course"]', course_ctrl, 'id_course'),
                },
                {
                    'id': has_target('littlehands.form.session_edit.field.price_krw'),
                    'kind': 'component',
                    'component': 'field',
                    'variant': 'default',
                    'text': text_of('state-staffedit', '[data-native-key="includes-form-label-4-5"]'),
                    'property_values': {
                        'label': text_of('state-staffedit', '[data-native-key="includes-form-label-4-5"]'),
                        'helpText': text_of('state-staffedit', '#id_price_krw_helptext'),
                        'showHelp': True,
                        'control': {'component': 'input', 'variant': 'default'},
                    },
                    'dom_source': dom_source_for('[data-native-key="field-price_krw"]', price_ctrl, 'id_price_krw'),
                },
            ],
        },
        {
            'id': 'state-staffsessions',
            'title': caps['state-staffsessions']['title'],
            'trace': ['REQ-009'],
            'elements': [
                {
                    'id': 'littlehands.table.staff_sessions.header_row',
                    'kind': 'component',
                    'component': 'table-row',
                    'variant': 'default',
                    'text': th_course,
                    'property_values': {
                        'firstCell': {'component': 'table-cell', 'variant': 'header'},
                        'secondCell': {'component': 'table-cell', 'variant': 'header'},
                        'showSecondCell': True,
                    },
                    'dom_source': {
                        'selector': '[data-native-key="staff-session_table-th-1-0"]',
                        'tag': 'tr',
                        'th_scope': 'col',
                    },
                },
                {
                    'id': has_target('littlehands.table.sessions.row.9'),
                    'kind': 'component',
                    'component': 'table-row',
                    'variant': 'default',
                    'text': f'{row9_course} / {row9_date}',
                    'property_values': {
                        'firstCell': {'component': 'table-cell', 'variant': 'default'},
                        'secondCell': {'component': 'table-cell', 'variant': 'default'},
                        'showSecondCell': True,
                    },
                    'dom_source': {
                        'selector': '[data-native-key="staff-session-9"]',
                        'tag': 'tr',
                    },
                },
            ],
        },
    ]

    return {
        'version': 1,
        'tokens': tokens,
        'componentFamilies': component_families,
        'components': components,
        'screens': screens,
    }


def _member_keys(key):
    keys = [key]
    if key.endswith('-value'):
        keys.append(key[:-6])
    if key.endswith('-current-underline'):
        keys.append(key[:-18])
    pos = key.find('-edge-')
    while pos != -1:
        keys.append(key[:pos])
        pos = key.find('-edge-', pos + 6)
    return keys


def layout_for(data, palette, styles, assets, mappings, output=ROOT, family_targets=None, tokens=None, *, calibrations=None):
    if tokens is None:
        tokens = json.loads((ROOT / 'tokens.json').read_bytes())
    if calibrations is None:
        calibrations = _load_native_calibrations(tokens)
    layers, products = [], {}
    for surface in data['surfaces']:
        x,y,w,h = surface['box']
        if w <= 0 or h <= 0:
            continue
        s = surface['style']
        fill = color(s['fill'],palette)
        borders=s.get('borders',[{'width':s['stroke_width'],'color':s['stroke']}] * 4)
        uniform=len({(row['width'],row['color']) for row in borders})==1
        stroke = color(s['stroke'],palette) if s['stroke_width'] and uniform else None
        if not fill and not stroke and not any(row['width'] for row in borders):
            continue
        layer = dict(id=surface['id'],kind='rect',x=x,y=y,w=w,h=h,fill=fill or 'paper',radius=min(s['radius'],w/2,h/2),role='surface')
        if stroke:
            layer.update(stroke=stroke,stroke_width=s['stroke_width'])
        if s.get('boxShadow','none') != 'none':
            raise ValueError('Measured box-shadow requires explicit mapping: '+surface['id'])
        if fill or stroke:layers.append(layer)
        if not uniform:
            for side,border in enumerate(borders):
                bw=border['width']
                if not bw:continue
                edgebox=([x,y,w,bw],[x+w-bw,y,bw,h],[x,y+h-bw,w,bw],[x,y,bw,h])[side]
                layers.append(dict(id=surface['id']+'-edge-'+str(side),kind='rect',**dict(zip(('x','y','w','h'),edgebox)),fill=color(border['color'],palette),role='divider'))
        mappings.append({'key':layer['id'],'selector':surface['selector'],'kind':'surface','semantic':surface.get('semantic')})
    for image in data['images']:
        x,y,w,h = image['box']
        source = copy_static(image['src'], output)
        if image['style']['objectFit']=='cover' and image['style']['objectPosition'] not in ('50% 50%','center','center center'):
            raise ValueError('Measured noncenter image crop needs explicit authoring: '+image['id'])
        if image['style']['radius'] != 0:
            raise ValueError('Image radius needs supported authoring: '+image['id'])
        asset = 'image-'+sha(source)[:16]
        assets[asset] = {'path':source.relative_to(output).as_posix(),'sha256':sha(source),'reference':False}
        layers.append(dict(id=image['id'],kind='image',x=x,y=y,w=w,h=h,asset=asset,fit='FILL' if image['style']['objectFit']=='cover' else 'FIT',role='image'))
        mappings.append({'key':image['id'],'selector':image['selector'],'kind':'image','alt':image['alt'],'original_src':image['src'],'object_position':image['style']['objectPosition']})
    for text in used_line_records(data):
        x,y,w,h = text['box']; s = text['style']
        value=text.get('raw_value',text['value'])
        if text.get('text_context',{}).get('block_content'):w=math.ceil(w)
        calibration=observed_native_text(text,tokens,calibrations=calibrations)
        if calibration:w=max(w,calibration['width']);h=max(h,calibration['height'])
        if not text['value'].strip() or w <= 0 or h <= 0:
            continue
        if s['fontFamily'] != tokens['fonts'][font_role(s['fontWeight'],tokens)]['family']:
            raise ValueError('Measured fallback font needs review: '+text['id']+' '+s['fontFamily'])
        layers.append(dict(id=text['id'],kind='text',x=x,y=y,w=w,h=h,value=value,size=s['fontSize'],leading=s['leading'],letter_spacing=s['letter_spacing'],max_lines=1,ink=color(s['ink'],palette),font=font_role(s['fontWeight'],tokens),align=s['align'] if s['align'] in ('left','center','right','justified') else 'left'))
        mappings.append({'key':text['id'],'selector':text['selector'],'kind':'text','literal':value,'allocation':text.get('text_context',{}).get('allocation','legacy observed fragment'),'actual_content_box':text.get('content_box'),'merged_fragments':text.get('merged_fragments',[]),'native_line_metrics':text.get('native_line_metrics'),'native_text_calibration':calibration})
    for control in authored_controls(data):
        if control['tag'] not in ('a','button'):
            if control['label'] and control['type'] not in ('checkbox','radio'):
                x,y,w,h=control['box']; s=control['style']; t,r,b,l=s['padding']
                layers.append(dict(id=control['id']+'-value',kind='text',x=x+l,y=y+(h-s['leading'])/2,w=max(1,w-l-r),h=s['leading'],value=control['label'],size=s['fontSize'],leading=s['leading'],letter_spacing=s['letter_spacing'],max_lines=1,ink=color(s['ink'],palette),font='body',align='left'))
            continue
        s = control['style']; x,y,w,h=control['box']
        fields=('fontFamily','fontWeight','fontSize','ink')
        if any(any(run[field]!=s[field] for field in fields) for run in control.get('label_styles',[])):
            raise ValueError('Mixed-style label needs explicit native component authoring: '+control['id'])
        if not control['label']:
            raise ValueError('Visible action without label: '+control['id'])
        if s['fontFamily'] != tokens['fonts'][font_role(s['fontWeight'],tokens)]['family']:
            raise ValueError('Measured control fallback font needs review: '+control['id'])
        calibration=observed_native_text({'id':control['id'],'value':control['label'],'style':s},tokens,calibrations=calibrations)
        native_box=list(control['box'])
        if control.get('native_key')=='brand' and calibration:
            border=s.get('borders',[{'width':s['stroke_width']}] * 4)
            native_box[2]=max(w,calibration['width']+s['padding'][1]+s['padding'][3]+border[1]['width']+border[3]['width'])
        fill = color(s['fill'],palette)
        t,r,b,l = s['padding']
        style = {'fill':fill,'ink':color(s['ink'],palette),'radius':s['radius'],'fontSize':s['fontSize'],'font':font_role(s['fontWeight'],tokens),'leading':s['leading'],'letter_spacing':s['letter_spacing'],'paddingX':l,'paddingY':t,'minHeight':h,'maxWidth':native_box[2]}
        if s['stroke_width']:
            style.update(stroke=color(s['stroke'],palette),stroke_width=s['stroke_width'])
        shadow=s.get('boxShadow','none')
        if shadow!='none':
            match=re.fullmatch(r'(rgba?\([^)]+\)) 0px -([\d.]+)px 0px 0px inset',shadow)
            if not match:raise ValueError('Measured control shadow requires explicit mapping: '+control['id']+' '+shadow)
            thickness=float(match[2])
            layers.append(dict(id=control['id']+'-current-underline',kind='rect',x=x,y=y+h-thickness,w=w,h=thickness,fill=color(match[1],palette),role='divider'))
        variant = 'Control-'+safe(control['id'])
        styles[variant] = style
        products[control['id']] = {'box':native_box,'variant':variant,'label':control['label']}
        mappings.append({'key':control['id'],'selector':control['selector'],'kind':'control','native_key':control.get('native_key'),'label':control['label'],'disabled':control.get('disabled',False),'raw_label':control.get('raw_label',control['label']),'raw_css_box':control['box'],'native_box':native_box,'native_allocation_delta':{'width':native_box[2]-w,'height':0},'native_text_calibration':calibration,'label_normalization':control.get('label_normalization')})
    targets = {layer['id']:layer for layer in layers}
    targets.update({key:dict(zip(('x','y','w','h'),button['box'])) for key,button in products.items()})
    groups=[]
    measured=data.get('containers',[])
    by_selector={row['selector']:row for row in measured}
    declarations={}
    owners={}
    member_owner={}
    for idx, row in enumerate(measured):
        selector=row['selector']
        for member in row.get('members', ()):
            member_owner[member]=(idx, selector)
    for key in targets:
        best=None
        for base in _member_keys(key):
            found=member_owner.get(base)
            if found is not None and (best is None or found[0] > best[0]):
                best=found
        if best is not None:
            owners[key]=best[1]
    active=set(owners.values())
    for selector in list(active):
        row=by_selector[selector]
        while row.get('parent_selector') in by_selector:
            active.add(row['parent_selector']);row=by_selector[row['parent_selector']]
    targets_by_member=None
    for row in measured:
        if row['selector'] not in active:continue
        parent=by_selector.get(row.get('parent_selector'))
        while parent and parent['selector'] not in active:parent=by_selector.get(parent.get('parent_selector'))
        x,y,w,h=row['box']
        declarations[row['selector']]={'key':row['id'],'kind':'frame','box':[x-(parent['box'][0] if parent else 0),y-(parent['box'][1] if parent else 0),w,h],'clip':row.get('css',{}).get('overflow_x') in ('auto','scroll','hidden') or row.get('css',{}).get('overflow_y') in ('auto','scroll','hidden'),'children':[]}
        if declarations[row['selector']]['clip']:
            if targets_by_member is None:
                targets_by_member={}
                for key, layer in targets.items():
                    for base in _member_keys(key):
                        targets_by_member.setdefault(base, []).append(layer)
            descendants=[layer for member in row.get('members', ()) for layer in targets_by_member.get(member, ())]
            horizontal=row.get('css',{}).get('overflow_x') in ('auto','scroll') and any(layer['x']<x-.5 or layer['x']+layer['w']>x+w+.5 for layer in descendants)
            vertical=row.get('css',{}).get('overflow_y') in ('auto','scroll') and any(layer['y']<y-.5 or layer['y']+layer['h']>y+h+.5 for layer in descendants)
            declarations[row['selector']]['scroll']='both' if horizontal and vertical else 'horizontal' if horizontal else 'vertical' if vertical else 'none'
        if parent:declarations[row['selector']]['parent']=parent['id']
    for key,selector in owners.items():declarations[selector]['children'].append(key)
    for row in measured:
        if row['selector'] not in declarations:continue
        parent=row.get('parent_selector')
        if parent in declarations:declarations[parent]['children'].append(row['id'])
    absolute_boxes={**{key:[layer[field] for field in ('x','y','w','h')] for key,layer in targets.items()},**{row['id']:row['box'] for row in measured}}
    for row in measured:
        declaration=declarations.get(row['selector'])
        if not declaration or not declaration['children']:continue
        css=row.get('css',{})
        if 'actions' in str(row.get('classes','')).split() and css.get('display')=='flex' and css.get('flex_direction') in ('row','column'):
            vertical=css['flex_direction']=='column'
            children=sorted(declaration['children'],key=lambda key:absolute_boxes[key][1 if vertical else 0])
            boxes=[absolute_boxes[key] for key in children]
            same_cross=all(abs(box[0 if vertical else 1]-boxes[0][0 if vertical else 1])<=.5 for box in boxes)
            gaps=[boxes[i+1][1 if vertical else 0]-boxes[i][1 if vertical else 0]-boxes[i][3 if vertical else 2] for i in range(len(boxes)-1)]
            linear=same_cross and all(abs(gap-css['gap'])<=.5 for gap in gaps) and not any(key in {item['id'] for item in measured} for key in children)
            if linear:
                declaration.update(kind='auto-layout',children=children,layout={'direction':'VERTICAL' if vertical else 'HORIZONTAL','padding':[0,0,0,0],'gap':css['gap'],'width':'hug','height':'hug'})
                declaration.pop('box');declaration.pop('clip');declaration.pop('scroll',None)
            mappings.append({'key':row['id'],'selector':row['selector'],'kind':declaration['kind'],'css_box':row['box'],'flow':'actual child geometry is a linear flex sequence' if linear else 'Frame retained because wrapped, aligned, or spaced geometry is not a supported linear flow'})
        else:mappings.append({'key':row['id'],'selector':row['selector'],'kind':'frame','css_box':row['box']})
        groups.append(declaration)
    if family_targets is not None:
        _apply_family_targets(data, layers, groups, mappings, family_targets)
    return {'width':data['viewport']['width'],'height':data['document']['height'],'bg':color(data['body_background'],palette,'paper'),'layers':layers,'control_boxes':{},'product_buttons':products,'containers':groups}


def share_control_styles(styles, state_layouts, nodes, palette_options):
    shared={viewport:{} for viewport in styles};renamed={};identities={}
    for old in sorted({variant for variants in styles.values() for variant in variants}):
        profiles={viewport:{key:value for key,value in variants[old].items() if key!='maxWidth'} if old in variants else None for viewport,variants in sorted(styles.items())}
        identity=json.dumps(profiles,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
        representative=next(profile for profile in profiles.values() if profile is not None)
        family='Solid' if representative.get('fill') is not None else 'Outline' if representative.get('stroke') and representative.get('stroke_width',0)>0 else 'Text'
        variant=family+'-'+hashlib.sha256(identity.encode('utf-8')).hexdigest()[:12]
        if variant in identities and identities[variant]!=identity:raise ValueError('Shared control style hash collision.')
        identities[variant]=identity;renamed[old]=variant
        for viewport,variants in styles.items():
            if old not in variants:continue
            current=variants[old]
            if variant not in shared[viewport]:shared[viewport][variant]=_clone_json(current)
            else:shared[viewport][variant]['maxWidth']=max(shared[viewport][variant]['maxWidth'],current['maxWidth'])
    for viewport,states in state_layouts.items():
        for layout in states.values():
            for button in layout['product_buttons'].values():button['variant']=renamed[button['variant']]
    for node in nodes:
        if node['type']=='action':
            node['annotation']['visual_variant']=renamed[node['annotation']['visual_variant']]
            node['component_id']='component-'+node['annotation']['visual_variant']
    for sample in palette_options:
        sample['variant']=renamed[sample['variant']]
        sample['component']='component-'+sample['variant']
    return shared,renamed


def snapshot_html(captured_html):
    content=captured_html.replace('="/static/','="../source_assets/')
    content=re.sub(r'<meta\b(?=[^>]*\bcharset\s*=)[^>]*>','',content,flags=re.I)
    content,count=re.subn(r'<head\b[^>]*>',lambda match:match[0]+'<meta charset="utf-8">',content,count=1,flags=re.I)
    if count!=1 or content.encode('utf-8').find(b'<meta charset="utf-8">')>=1024:
        raise ValueError('Actual captured head must permit an early UTF-8 declaration.')
    if not re.search(r'<meta\b[^>]*name=[\"\']viewport[\"\']',content,re.I):
        content=content.replace('<meta charset="utf-8">','<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',1)
    return content


def destination_notes(sid, web_action, target_sid):
    """The parts of an action annotation that follow from its destination."""
    return {
        'behavior': WEB_BEHAVIOR.get(web_action, '웹은 표시된 실제 링크의 GET 경로 또는 문서 앵커로 이동한다.') + ' '
                    + ('Figma는 관측된 다음 시각 상태로만 이동한다.' if target_sid else 'Figma에서는 실제 컴포넌트와 설명을 유지하고 reaction은 없다.'),
        'result': ('Figma에서는 ' + target_sid.removeprefix('state-') + ' 화면 예시를 표시한다. 실제 결과는 서버 응답으로 결정한다.'
                   if target_sid else '웹에서만 해당 동작을 실행한다.'),
        'functional_states': [sid] + ([target_sid] if target_sid else []),
    }


def choose_destinations(graph, proposal, targeted):
    """Give the actions in prototype-targets.json exactly the destination of that file."""
    proposed = {node['id']: node for node in proposal['nodes']}
    nodes = {node['id']: node for node in graph['nodes'] if node['id'] in targeted}
    for aid, node in nodes.items():
        new, target = proposed[aid], next(iter(node.get('target_ids') or ()), None)
        note = node.get('annotation', {})
        for field, text in destination_notes(node.get('source_state'), node.get('web_action'), target).items():
            if note.get(field) == text:
                note[field] = new['annotation'][field]
        node['target_ids'] = new['target_ids']

    def replaced(current, wanted, fields, belongs):
        key = lambda row: tuple(row[field] for field in fields)
        wanted = {key(row): row for row in wanted if belongs(row)}
        kept = [row for row in current if not belongs(row) or key(row) in wanted]
        present = {key(row) for row in kept}
        return kept + [row for identity, row in wanted.items() if identity not in present]

    graph['edges'] = replaced(graph['edges'], proposal['edges'], ('from', 'to', 'type'),
                              lambda row: row['type'] == 'navigates to' and row['from'] in nodes)
    prototype = graph.get('draft_prototype', {})
    if 'bindings' in prototype:
        prototype['bindings'] = replaced(prototype['bindings'], proposal['draft_prototype']['bindings'], BINDING_IDENTITY,
                                         lambda row: row['action'] in nodes)
    palette = graph.get('design_foundations', {}).get('palette', {})
    if any(row['action'] in nodes and [row['state']] != nodes[row['action']]['target_ids'] for row in palette.get('samples', [])):
        palette['samples'] = proposal['design_foundations']['palette']['samples']


def follow_family_ids(graph, mappings):
    """Bind the design roles to the layers that family-targets.json renamed."""
    renamed = {f"littlehands.{row['viewport']}.{row['state']}.{row['original_key']}": f"littlehands.{row['viewport']}.{row['state']}.{row['key']}"
               for row in mappings if 'original_key' in row}
    if not graph or not renamed:
        return graph
    graph = _clone_json(graph)
    for role in graph.get('design_foundations', {}).get('roles', []):
        for binding in role.get('native', {}).get('bindings', []):
            binding['key'] = renamed.get(binding['key'], binding['key'])
    return graph


_MISSING = object()
BINDING_IDENTITY = ('action', 'source_state', 'target_state', 'viewport', 'control_id')


def reconcile(current, proposal, baseline, *, prior_orphans=None, targeted=()):
    """Match graph rows by identity. On legacy input, existing values take priority."""
    review = {
        'retained_without_source': [],
        'authored_without_source': [],
        'orphan_candidates': [],
        'retained_legacy_edits': [],
    }

    def keyed(rows, fields):
        result = {}
        for row in rows:
            identity = tuple(row[field] for field in fields)
            if identity in result:
                raise ValueError(f'Duplicate graph identity: {identity}')
            result[identity] = row
        return result

    def rekey_nested(trees, parent_key, list_key, fields):
        present = [
            tree[parent_key] for tree in trees
            if isinstance(tree.get(parent_key), dict) and list_key in tree[parent_key]
        ]
        if not present:
            return False
        converted = []
        for section in present:
            items = section[list_key]
            if not isinstance(items, list) or not all(isinstance(row, dict) and all(f in row for f in fields) for row in items):
                return False
            converted.append((section, keyed(items, fields)))
        for section, mapping in converted:
            section[list_key] = mapping
        return True

    adopted_role_paths = set()
    if isinstance(current, dict) and isinstance(current.get('design_system'), dict):
        design = current['design_system']
        tokens = design.get('tokens')
        roles = current.get('design_foundations', {}).get('roles', [])
        if isinstance(tokens, dict) and isinstance(roles, list):
            namespace = design.get('foundationNamespace')
            for role in roles:
                if not isinstance(role, dict):
                    continue
                token_name = role.get('token')
                resolved_name = token_name
                if namespace and token_name not in tokens:
                    resolved_name = str(namespace).rstrip('/') + '/' + str(token_name)
                if resolved_name in tokens:
                    prefix = f"graph/design_foundations/roles/{(token_name,)!r}"
                    for suffix in ('/value', '/source_values', '/alias', '/native/type', '/native/value'):
                        adopted_role_paths.add(prefix + suffix)

    def merge(old, new, base, path):
        if path in adopted_role_paths:
            return old
        if old == new:
            return old
        if path.endswith('/type') and old is not _MISSING and new is not _MISSING:
            raise ValueError('Graph identity type conflicts at ' + path)
        if baseline is not None:
            if new == base:
                return old
            if old == base and new is not _MISSING and not isinstance(old, dict):
                return new
        if new is _MISSING:
            return old
        if old is _MISSING:
            if base is not _MISSING:
                raise ValueError('Graph edit conflicts with source at ' + path)
            return new
        if isinstance(old, dict) and isinstance(new, dict):
            ancestor = base if isinstance(base, dict) else {}
            merged = {}
            for key in dict.fromkeys([*old, *new]):
                value = merge(old.get(key, _MISSING), new.get(key, _MISSING),
                              ancestor.get(key, _MISSING), path + '/' + str(key))
                if value is not _MISSING:
                    merged[key] = value
            return merged
        if baseline is None:
            review['retained_legacy_edits'].append(path)
            return old
        raise ValueError('Graph edit conflicts with source at ' + path)

    if current is not None and (not isinstance(current, dict) or
                                not all(isinstance(current.get(k), list) for k in ('nodes', 'edges'))):
        raise ValueError('Expected an existing graph with nodes and edges arrays')
    current = _clone_json(current) if current is not None else {}
    proposal = _clone_json(proposal)
    if current and targeted:
        choose_destinations(current, proposal, targeted)
    base = _clone_json(baseline) if baseline is not None else {}
    prior_orphan_nodes = {
        item['id'] for item in (prior_orphans or ())
        if isinstance(item, dict) and item.get('kind') == 'node' and isinstance(item.get('id'), str)
    }
    prior_orphan_edges = {
        (item['from'], item['to'], item['type']) for item in (prior_orphans or ())
        if isinstance(item, dict) and item.get('kind') == 'edge'
        and all(isinstance(item.get(f), str) for f in ('from', 'to', 'type'))
    }
    identities = {'nodes': ('id',), 'edges': ('from', 'to', 'type')}
    orphan_identities = {'nodes': [], 'edges': []}
    for key, fields in identities.items():
        current[key] = keyed(current.get(key, []), fields)
        proposal[key] = keyed(proposal[key], fields)
        base[key] = keyed(base.get(key, []), fields)
    nested_specs = (
        ('design_foundations', 'roles', ('token',)),
        ('draft_prototype', 'states', ('id',)),
        ('draft_prototype', 'bindings', BINDING_IDENTITY),
    )
    active_nested = [
        (parent_key, list_key)
        for parent_key, list_key, fields in nested_specs
        if rekey_nested((current, proposal, base), parent_key, list_key, fields)
    ]
    merged = merge(current, proposal, base, 'graph')
    # The merged action names its destination and its component. Drop the generated relations that lead elsewhere.
    replaced = set()

    def drop_replaced(section, before, ancestor, path, relation):
        for identity in [identity for identity in section if relation(identity) in replaced]:
            if identity in ancestor and before.get(identity, ancestor[identity]) != ancestor[identity]:
                raise ValueError(f'Graph edit conflicts with source at {path}/{identity}')
            del section[identity]

    for identity in merged['edges']:
        action, target, kind = identity
        if (action,) not in proposal['nodes'] or kind not in ('navigates to', 'uses component'):
            continue
        node = merged['nodes'].get((action,), {})
        named = node.get('target_ids') or [] if kind == 'navigates to' else [node.get('component_id')]
        generated = identity in proposal['edges'] or identity in base['edges'] or identity in prior_orphan_edges
        if target not in named and generated and not (identity in current['edges'] and identity in proposal['edges']):
            replaced.add(identity)
    merged['edges'] = dict(merged['edges'])
    drop_replaced(merged['edges'], current['edges'], base['edges'], 'graph/edges', lambda identity: identity)
    if ('draft_prototype', 'bindings') in active_nested:
        prototype = merged['draft_prototype'] = dict(merged['draft_prototype'])
        prototype['bindings'] = dict(prototype['bindings'])
        drop_replaced(prototype['bindings'], *(tree.get('draft_prototype', {}).get('bindings', {}) for tree in (current, base)),
                      'graph/draft_prototype/bindings', lambda identity: (identity[0], identity[2], 'navigates to'))
    for key in identities:
        for identity in sorted(current[key].keys() - proposal[key].keys() - replaced):
            review['retained_without_source'].append(f'{key}/{identity}')
            is_prior_orphan = (
                (key == 'nodes' and identity[0] in prior_orphan_nodes)
                or (key == 'edges' and identity in prior_orphan_edges)
            )
            if identity in base[key] or is_prior_orphan:
                orphan_identities[key].append(identity)
            elif baseline is not None:
                review['authored_without_source'].append(f'{key}/{identity}')
    for key in identities:
        merged[key] = list(merged[key].values())
    for parent_key, list_key in active_nested:
        section = merged.get(parent_key)
        if isinstance(section, dict) and isinstance(section.get(list_key), dict):
            section[list_key] = list(section[list_key].values())
    ids = {node['id'] for node in merged['nodes']}
    if any(edge[field] not in ids for edge in merged['edges'] for field in ('from', 'to')):
        raise ValueError('Merged graph has a relationship with a missing endpoint')
    merged_nodes_by_id = {node['id']: node for node in merged['nodes']}
    for identity in orphan_identities['nodes']:
        node = merged_nodes_by_id[identity[0]]
        entry = {
            'kind': 'node',
            'id': node['id'],
            'type': node.get('type'),
            'title': node.get('title'),
            'status': node.get('status'),
        }
        for field in ('source', 'detail', 'review_note'):
            if field in node:
                entry[field] = node[field]
        extra = {
            k: v for k, v in node.items()
            if k not in ('id', 'type', 'title', 'status', 'source', 'detail', 'review_note')
        }
        if extra:
            entry['extra_fields'] = extra
        entry['related_edges'] = [
            dict(edge) for edge in merged['edges']
            if edge['from'] == node['id'] or edge['to'] == node['id']
        ]
        review['orphan_candidates'].append(entry)
    merged_edges_by_key = {(edge['from'], edge['to'], edge['type']): edge for edge in merged['edges']}
    for identity in orphan_identities['edges']:
        edge = merged_edges_by_key[identity]
        review['orphan_candidates'].append({'kind': 'edge', **edge})
    return merged, review


def build(base_graph=None, proposal_out=None, expected_sha256=None, family_targets_path=None):
    family_targets = load_family_targets(family_targets_path) if family_targets_path else None
    path = ROOT / 'graph.json'
    cached = ROOT / '.draftmaru' / 'last-source-proposal.json'
    baseline_path = base_graph or cached
    if proposal_out and (proposal_out.resolve().is_relative_to(ROOT) or proposal_out.exists()):
        raise ValueError('Use a new proposal output path outside the design directory')
    with _locked_graph(path):
        initial = sha(path) if path.exists() else None
        if expected_sha256 is not None and initial != expected_sha256:
            raise ValueError('Stale graph SHA256')
        current = json.loads(path.read_bytes()) if initial else None
        baseline = (json.loads(baseline_path.read_bytes())
                    if current is not None and (base_graph or cached.is_file()) else None)
        status_path = ROOT / 'source-status.json'
        prior_orphans = (json.loads(status_path.read_bytes()).get('orphan_candidates', [])
                         if current is not None and status_path.is_file() else [])
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / 'app').mkdir()
            try:
                proposal, review, summary = generate(output, current, baseline, prior_orphans=prior_orphans, family_targets=family_targets)
            except ValueError:
                blocked = output / 'source-status.json'
                if blocked.exists() and json.loads(blocked.read_bytes()).get('status') == 'blocked-final-source-epoch':
                    _atomic_write(ROOT / blocked.name, blocked.read_bytes())
                raise
            if (sha(path) if path.exists() else None) != initial:
                raise ValueError('Graph changed during source generation')
            for staged in sorted(output.rglob('*')):
                if staged.is_file():
                    target = ROOT / staged.relative_to(output)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    raw = staged.read_bytes()
                    if not target.exists() or target.read_bytes() != raw:
                        _atomic_write(target, raw)
            cached.parent.mkdir(exist_ok=True)
            raw = (json.dumps(proposal, ensure_ascii=False, indent=2) + '\n').encode()
            _atomic_write(cached, raw)
            if proposal_out:
                with proposal_out.open('xb') as stream:
                    stream.write(raw)
            print(json.dumps({**summary, **review}, ensure_ascii=False))


def generate(output, canonical, baseline, *, prior_orphans=None, family_targets=None):
    captures=load_captures()
    unverified_ua_internals=[{'state':sid,'viewport':vp,'selector':control['selector'],'type':control['type'],'checked':control.get('checked'),'box':control['box'],'reason':'UA-native mark paint is not exposed by measured CSS; no mark is invented by the adapter.'} for (sid,vp),(data,path) in captures.items() for control in data['controls'] if control.get('type') in ('checkbox','radio') and control['style']['fill'] in ('rgba(0, 0, 0, 0)','transparent') and not control['style']['stroke_width']]
    stylesheet_epochs=sorted({route for data,path in captures.values() for route in _CSS_HREF_RE.findall(data['html'])})
    metadata_pending=[{'state':sid,'viewport':vp,'capture':path.name} for (sid,vp),(data,path) in captures.items() if any(not {'element_box','content_box','glyph_box','raw_value','text_context'}<=set(text) for text in data['texts'])]
    manifest_path=STATIC_ROOT/'staticfiles.json'
    current_stylesheet=None
    if manifest_path.is_file():
        manifest=json.loads(manifest_path.read_text())
        name=manifest.get('paths',{}).get('littlehands/app.css')
        if name:current_stylesheet='/static/'+name
    stylesheet_current=len(stylesheet_epochs)==1 and (current_stylesheet is None or stylesheet_epochs==[current_stylesheet])
    if len(captures)==len(STATES)*2 and (metadata_pending or not stylesheet_current):
        write_json(output/'source-status.json',{'schema':'little-hands-design-source-status-v1','status':'blocked-final-source-epoch','actual_captures':len(captures),'unverified_ua_internals':unverified_ua_internals,'metadata_pending':metadata_pending,'stylesheet_epochs':stylesheet_epochs,'current_manifest_stylesheet':current_stylesheet,'orphan_candidates':list(prior_orphans or []),'native_handoff':'pending','visual_quality':'unverified','approval':'not-recorded'})
        raise ValueError('Final source requires fresh measured content boxes and one actual current stylesheet epoch; preserve old captures as business observations and refresh design captures.')
    stylesheet='../../static/littlehands/app.css'
    for data,path in captures.values():
        for route in re.findall(r'href="(/static/[^"]+\.css)"',data['html']):
            stylesheet='../'+copy_static(route, output).relative_to(output).as_posix()
        if stylesheet!='../../static/littlehands/app.css':break
    snapshot_dir=output/'snapshots';snapshot_dir.mkdir(exist_ok=True)
    snapshots=[]
    for (sid,vp),(data,path) in captures.items():
        name=sid.removeprefix('state-')+'-'+vp+'.html'
        content=snapshot_html(data['html'])
        destination=snapshot_dir/name
        if not destination.is_file() or destination.read_text(encoding='utf-8')!=content:destination.write_text(content,encoding='utf-8')
        snapshots.append({'state':sid,'viewport':vp,'css_viewport':data['viewport'],'route':data['route'],'path':'snapshots/'+name,'capture':path.relative_to(ROOT).as_posix(),'capture_sha256':sha(path),'html_sha256':sha(destination),'scope':'The actual captured sanitized DOM with only local static URL rewriting and the original UTF-8 and viewport metadata restored; forms are inert. Visual review source only, not a new business action or acceptance observation.'})
    write_json(snapshot_dir/'index.json',{'schema':'little-hands-actual-visual-snapshots-v1','snapshots':snapshots})
    (output/'visual-review.html').write_text('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>작은손 실제 화면별 시각 검토</title><link rel="stylesheet" href="'+stylesheet.removeprefix('../')+'"></head><body><main class="page"><div class="wrap"><h1>실제 화면별 시각 검토</h1><p>각 링크는 해당 상태·뷰포트의 실제 캡처 DOM 하나를 엽니다. 폼은 inert이며 데이터 변경을 실행하지 않습니다. 실제 업무 흐름의 실행 증거와 구분합니다.</p><table class="data-table"><thead><tr><th scope="col">상태</th><th scope="col">데스크톱1200×900 CSS</th><th scope="col">모바일390×960 CSS</th></tr></thead><tbody>'+''.join('<tr><th scope="row">'+html.escape(title)+'</th>'+''.join('<td><a href="snapshots/'+name+'-'+vp+'.html">'+vp+'</a></td>' for vp in ('desktop','mobile'))+'</tr>' for name,title,template,requirements,route in STATES)+'</tbody></table></div></main></body></html>')
    overrides_path=ROOT/'prototype-targets.json'
    overrides=json.loads(overrides_path.read_text()) if overrides_path.exists() else {}
    product = json.loads((APP/'booking/product.json').read_bytes())
    brand = html.escape(product['serviceName'])
    tokens = json.loads((ROOT / 'tokens.json').read_bytes())
    calibrations = _load_native_calibrations(tokens)
    palette = dict(tokens['colors'])
    body_size = tokens['font_sizes_px']['body']
    body_family = tokens['fonts']['body']['family']
    control_radius = tokens['controls']['radius']
    control_padding = tokens['controls']['horizontal_padding']
    nodes=[]; edges=[]
    def node(nid,kind,title,**extra):
        nodes.append(dict(id=nid,type=kind,title=title,status='observed' if kind in ('requirement','screen','code') else 'unverified',**extra))
    def edge(a,b,kind):
        row={'from':a,'to':b,'type':kind}
        if row not in edges:edges.append(row)
    test_by_requirement = {}
    for rid, title, test in REQS:
        if not re.fullmatch(r'REQ-[0-9]+', rid) or rid in test_by_requirement:
            raise ValueError('Invalid or duplicate requirement ID: ' + rid)
        suffix = rid.removeprefix('REQ-')
        aid, tid = 'AC-' + suffix, 'TEST-' + suffix
        test_by_requirement[rid] = tid
        node(rid,'requirement',title,source='brief.md#요구사항-열-가지',detail='에이전트 제품 해석. 현재 구현 사실과 실제 인수 결과를 구분한다.')
        node(aid,'acceptance',title+' 인수',source='../ARCHITECTURE.md',detail='실제 DB/브라우저/Figma 근거를 부모가 연결하기 전까지 미검증.')
        node(tid,'test',test or '실제 데스크톱·모바일·키보드·Figma 직접 조작과 getter 검증',source='../booking/tests/test_booking.py#'+test if test else 'README.md#실제-검증',detail='소스에 존재하는 검사 또는 계획된 실제 검증. 실행 결과는 여기서 생성하지 않는다.')
        edge(rid,aid,'accepted by'); edge(aid,tid,'checked by')
    if (ROOT/'native-font-calibration.json').is_file():
        node('reference-native-font-calibration','reference','실제 Hahmlet 네이티브 여섯 문자열의 할당 측정',source='native-font-calibration.json',detail='부모가 실제 Figma에서 만든 TEXT 여섯 개를 일반 인증 getter로 읽은 보정 근거다. 정확히 일치하는 문자열·서체·크기·행간·자간의 할당에만 쓰며 앱 전체 네이티브 전달이나 글꼴 바이너리 동일성을 증명하지 않는다.')
        edge('reference-native-font-calibration','REQ-010','informs')
    for ref,filename,title in [('reference-native-font-calibration-v2','native-font-calibration-v2.json','추가 일곱 네이티브 문자열의 실제 할당 측정'),('reference-control-line-observation','control-line-observation.json','실제 한 줄 flex 조작 문구의 DOM 관측')]:
        if (ROOT/filename).is_file():
            node(ref,'reference',title,source=filename,detail='정확히 일치하는 원문·서체·레이아웃 증거에만 쓰는 제한된 보정 근거다. 원본 CSS 상자와 캡처를 보존하며 전체 네이티브 인수 성공을 의미하지 않는다.')
            edge(ref,'REQ-010','informs')
    state_layouts={'desktop':{},'mobile':{}}; styles={'desktop':{},'mobile':{}}; assets={}; mappings=[]; bindings=[]; seen_actions={}; palette_options=[]
    prototype_states=[]
    gallery=['<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+brand+' 실제 화면 소스</title><link rel="stylesheet" href="'+stylesheet+'"></head><body><aside class="wrap"><h1>'+brand+' 실제 화면 소스</h1><p>실제 Django 응답의 읽기 전용 디자인 소스입니다. 폼 제출과 업무 처리는 실제 서비스에서만 실행합니다.</p></aside>']
    seen_states = set(); targeted = set()
    for name,title,template,requirements,route in STATES:
        if name in seen_states:
            raise ValueError('Duplicate state ID: ' + name)
        seen_states.add(name)
        sid='state-'+name; screen='screen-'+name; code='code-'+name
        purpose, journey = SCREEN_MEANING.get(name, (title+' 화면의 목적과 동작', title+' 화면 흐름'))
        node(screen,'screen',title,source='../templates/'+template,annotation={'summary':title+' 화면의 목적과 동작','purpose':purpose,'journey':journey,'failure':'폼 오류·권한·409는 서버가 결정한다. Figma는 관측한 상태만 보여 준다.','platform_scope':'웹: '+PLATFORM['web']+' Figma: '+PLATFORM['figma']})
        node(sid,'state',title+' 표시',source='../templates/'+template)
        node(code,'code',template,source='../templates/'+template,detail='현재 소스 읽기만 확인. 실제 실행 인수는 별도 근거가 필요하다.')
        edge(screen,sid,'has state'); edge(screen,code,'implemented by')
        for req in requirements:
            if req not in test_by_requirement:
                raise ValueError(f'Unknown requirement ID in state {name}: {req}')
            edge(req,screen,'appears on'); edge(code,test_by_requirement[req],'checked by')
        prototype_states.append({'id':sid,'screen':screen,'view':name,'title':title,'body':PLATFORM['figma']})
        desktop=captures.get((sid,'desktop'))
        if desktop:
            parser=GalleryParser(sid); parser.feed(desktop[0]['html'])
            gallery.append('<section id="'+screen+'" data-source-state="'+sid+'"><h2>'+html.escape(title)+'</h2>'+''.join(parser.output)+'</section>')
        for vp in ('desktop','mobile'):
            if (sid,vp) not in captures:continue
            data,path=captures[sid,vp]
            local_mappings=[]
            layout=layout_for(data,palette,styles[vp],assets,local_mappings,output,family_targets=family_targets,tokens=tokens,calibrations=calibrations)
            state_layouts[vp][sid]=layout
            mappings.extend({'state':sid,'viewport':vp,'measurement':path.relative_to(ROOT).as_posix(),**row} for row in local_mappings)
            for control in authored_controls(data):
                if control['tag'] not in ('a','button'):continue
                aid='action-'+control['id']; target=resolve_target(sid,control,captures,overrides)
                target_sid='state-'+target if target else None
                if target_sid==sid:target_sid=None
                if target_sid and target_sid not in {'state-'+row[0] for row in STATES}:
                    raise ValueError('Unknown prototype target: '+target_sid)
                if sid+'/'+control['id'] in overrides:targeted.add(aid)
                if aid not in seen_actions:
                    node(aid,'action',control['label'],source='../templates/'+template,source_screen=screen,source_state=sid,web_action=control.get('action') or 'navigate',target_ids=[target_sid] if target_sid else [],annotation={'control_id':control['id'],'summary':control['label']+' 조작과 결과','purpose':title+'에서 다음 행동을 선택하는 조작',**destination_notes(sid,control.get('action'),target_sid),'failure':'권한·입력·정원·revision 검증은 웹 서버가 담당한다.','visual_variant':layout['product_buttons'][control['id']]['variant'],'platform_scope':'웹: '+PLATFORM['web']+' Figma: '+PLATFORM['figma'],'web_method':control.get('method') or 'GET','web_href':control.get('href') or control.get('form_action') or data['route'],'source_selector':control['selector']})
                    seen_actions[aid]=target_sid
                    if vp=='desktop' and target_sid:palette_options.append({'label':control['label'],'component':'component-'+control['id'],'variant':layout['product_buttons'][control['id']]['variant'],'action':aid,'state':target_sid,'useCases':[control['label']+'의 실제 화면 조작']})
                    edge(screen,aid,'triggers'); edge(aid,code,'implemented by')
                    if target_sid:edge(aid,target_sid,'navigates to')
                elif seen_actions[aid]!=target_sid:raise ValueError('Viewport action target differs: '+aid)
                if target_sid:
                    layout['control_boxes'][control['id']]=layout['product_buttons'].pop(control['id'])['box']
                    bindings.append({'action':aid,'source_state':sid,'target_state':target_sid,'viewport':vp,'control_id':control['id']})
                else:
                    layout['product_buttons'][control['id']]['specification_id']=aid
    # A color role that names a control in its bindings paints it, so the control cannot share the style of the others.
    painted={binding['key']:role['token'].split('/')[-1] for role in (canonical or {}).get('design_foundations',{}).get('roles',[]) if role['kind']=='color' for binding in role.get('native',{}).get('bindings',[]) if binding['field']=='fills'}
    for vp,states in state_layouts.items():
        for sid,layout in states.items():
            for control_id in (*layout['control_boxes'],*layout['product_buttons']):
                name=painted.get(f'littlehands.{vp}.{sid}.{control_id}')
                if name:styles[vp]['Control-'+safe(control_id)]['fill']=name
    previous_styles={viewport:len(variants) for viewport,variants in styles.items()}
    styles,variant_families=share_control_styles(styles,state_layouts,nodes,palette_options)
    for variant in sorted(set(variant_families.values())):
        node('component-'+variant,'component','공유 조작 스타일 '+variant,source='native-layout.json#control_styles/'+variant,detail='문구·행동·목적지·상태 ID와 무관한 데스크톱/모바일 시각 스타일 쌍이다. 각 인스턴스의 실제 상자와 TEXT 문구·명세·연결은 별도로 보존한다.')
    for current in nodes:
        if current['type']=='action':edge(current['id'],current['component_id'],'uses component')
    for mapping in mappings:
        if mapping.get('kind')=='control':mapping['shared_variant']=variant_families['Control-'+safe(mapping['key'])]
    write_json(output/'control-reuse.json',{'schema':'little-hands-shared-control-profiles-v1','scope':'Authored main declarations from exact paired visual profiles, not an actual Figma main/instance readback. Only maxWidth is excluded from identity; each main cap is the maximum observed width in that profile/viewport.','previous_styles':previous_styles,'shared_styles':{viewport:len(variants) for viewport,variants in styles.items()},'shared_component_definitions':len(set(variant_families.values())),'instance_families':variant_families})
    gallery.append('</body></html>')
    (output/'app/index.html').write_text('\n'.join(gallery))
    samples=[]
    for option in palette_options:
        if option['label'] not in {row['label'] for row in samples}:samples.append(option)
        if len(samples)==2:break
    used_colors=set()
    for vp,states in state_layouts.items():
        for sid,layout in states.items():
            used_colors.add(layout['bg'])
            for layer in layout['layers']:
                used_colors.update(layer[key] for key in ('fill','ink','stroke') if key in layer)
        for style in styles[vp].values():used_colors.update(style[key] for key in ('fill','ink','stroke') if key in style and style[key] is not None)
    colors={key:value for key,value in palette.items() if key in used_colors}
    type_bindings=[]; family_bindings=[]; radius_bindings=[]; padding_bindings=[]
    for vp,states in state_layouts.items():
        for sid,layout in states.items():
            for layer in layout['layers']:
                if layer['kind']=='text' and layer['size']==body_size:
                    type_bindings.append({'key':f'littlehands.{vp}.{sid}.'+layer['id'],'field':'fontSize'})
                    family_bindings.append({'key':f'littlehands.{vp}.{sid}.'+layer['id'],'field':'fontFamily'})
            for cid,button in layout['product_buttons'].items():
                st=styles[vp][button['variant']]
                if st['radius']==control_radius:radius_bindings.append({'key':f'littlehands.{vp}.{sid}.'+cid,'field':'cornerRadius'})
                if st['paddingX']==control_padding:padding_bindings.extend({'key':f'littlehands.{vp}.{sid}.'+cid,'field':field} for field in ('paddingLeft','paddingRight'))
    for vp,variants in styles.items():
        for variant,style in variants.items():
            if style['radius']==control_radius:radius_bindings.append({'key':f'littlehands.{vp}.component.'+variant,'field':'cornerRadius'})
            if style['paddingX']==control_padding:padding_bindings.extend({'key':f'littlehands.{vp}.component.'+variant,'field':field} for field in ('paddingLeft','paddingRight'))
    foundations={'version':1,'roles':[{'name':key+' color','kind':'color','token':'color/'+key,'alias':'palette/'+key,'value':value} for key,value in colors.items()],'palette':{'samples':samples}}
    for name, kind, token, alias, native_value, native_bindings in (
        ('Reading size','typography','type/body','size/body',body_size,type_bindings),
        ('Reading family','typography','type/family/body','font/family/body',body_family,family_bindings),
        ('Primary horizontal padding','spacing','space/control','padding/control',control_padding,padding_bindings),
        ('Control radius','radius','radius/control','radius/base',control_radius,radius_bindings),
    ):
        is_text = isinstance(native_value, str)
        value = native_value if is_text else f'{native_value}px'
        foundations['roles'].append({'name':name,'kind':kind,'token':token,'alias':alias,'value':value,
            'source_values':[value],'native':{'type':'STRING' if is_text else 'FLOAT','value':native_value,'bindings':native_bindings}})
    primary={'publichome':'browse-classes','memberhome':'browse-classes','login':'login-submit','signup':'signup-submit','sessionavailable':'reserve-preview','review':'reserve','confirmed':'reschedule','waitlisted':'bookings','mybookings':'booking-detail','cancelconfirm':'confirm-cancel','cancelled':'sessions','reschedule':'confirm-reschedule','conflict':'conflict-recover','notifications':'notification-read','staffdashboard':'session-create','staffsessions':'session-create','staffcreate':'session-save','staffroster':'session-edit','staffedit':'session-save','staffaudit':'staff-dashboard','403':'sessions','404':'sessions'}
    for current in nodes:
        if current['type']=='screen':
            actions=[n for n in nodes if n['type']=='action' and n.get('source_screen')==current['id']]
            chosen=next((n for n in actions if n.get('web_action')==primary.get(current['id'].removeprefix('screen-'))),actions[0] if actions else None)
            if chosen:current['annotation']['first_action']=chosen['id']
    graph={'version':1,'stage':'draft','scope':'Real Django production application; actual captured SSR geometry, acceptance/native execution pending.','nodes':nodes,'edges':edges,'design_foundations':foundations,'draft_prototype':{'entry_state':'state-publichome','entry_states':['state-publichome','state-mybookings','state-staffdashboard','state-conflict','state-waitlisted','state-403','state-404'],'viewports':[{'id':'desktop','width':1200,'height':900},{'id':'mobile','width':390,'height':960}],'states':prototype_states,'bindings':bindings}}
    proposal = graph
    graph, review = reconcile(follow_family_ids(canonical, mappings), proposal, follow_family_ids(baseline, mappings), prior_orphans=prior_orphans, targeted=targeted)
    if 'design_system' in graph:
        resolved = resolve_design_system(graph)
        if 'design_foundations' in graph:
            graph['design_foundations'] = resolved['designFoundations']
    nodes = graph['nodes']
    foundations = graph['design_foundations']
    samples = foundations['palette']['samples']
    if graph == canonical:
        # Keep the exact bytes pinned by existing consumers, including their formatting.
        shutil.copyfile(ROOT/'graph.json', output/'graph.json')
    else:
        write_json(output/'graph.json', graph)
    digest = sha(output/'graph.json')
    candidate={'id':'littlehands','graph':{'path':'graph.json','sha256':digest},'colors':{role['token'].split('/')[-1]:role['value'] for role in foundations['roles'] if role['kind']=='color'},'fonts':{role:{'family':face['family'],'style':face['native_style']} for role,face in tokens['fonts'].items()},'layouts':{vp:states['state-publichome'] for vp,states in state_layouts.items() if 'state-publichome' in states},'state_layouts':state_layouts,'control_styles':styles}
    for vp in ('desktop','mobile'):
        preview=ROOT/'previews'/('littlehands-'+vp+'.jpg')
        if preview.is_file():assets['reference-'+vp]={'path':preview.relative_to(ROOT).as_posix(),'sha256':sha(preview),'reference':True}
    write_json(output/'input-pins.json',{'schema':'little-hands-design-input-pins-v1','source':[{'path':'../'+path.relative_to(APP).as_posix(),'sha256':sha(path)} for path in [APP/'ARCHITECTURE.md',APP/'booking/views.py',APP/'booking/services.py',APP/'booking/policy.json',APP/'booking/policy.py',APP/'booking/product.json',APP/'booking/templatetags/product_copy.py',APP/'booking/models.py',APP/'booking/forms.py',ROOT/'tokens.json',ROOT/'stylesheet.json',ROOT/'session-detail.html.in',ROOT/'publish_copy.py',ROOT/'capture-plan.json',APP/'static/littlehands/app.css',APP/'static/littlehands/app.js',*sorted((APP/'templates').rglob('*.html'))]],'captures':[{'path':path.relative_to(ROOT).as_posix(),'sha256':sha(path)} for data,path in captures.values()]})
    write_json(output/'native-layout.json',{'schema':'draftmaru-authored-native-layout-v1','scope':'exploratory-only','production_admitted':False,'content':{'path':'content.json','sha256':sha(ROOT/'content.json')},'assets':assets,'candidates':[candidate]})
    write_json(output/'dom-map.json',{'schema':'little-hands-source-dom-map-v1','controls_and_layers':mappings,'transport_alias_resolutions':[row for data,path in captures.values() for row in data.get('_transport_alias_resolutions',[])],'scope':'Original actual DOM selectors map to state-prefixed source/native keys. No runtime/native verification claim.'})
    missing=[{'state':'state-'+row[0],'viewport':vp} for row in STATES for vp in ('desktop','mobile') if ('state-'+row[0],vp) not in captures]
    write_json(output/'source-status.json',{'schema':'little-hands-design-source-status-v1','actual_captures':len(captures),'unverified_ua_internals':unverified_ua_internals,'metadata_pending':metadata_pending,'stylesheet_epochs':stylesheet_epochs,'current_manifest_stylesheet':current_stylesheet,'source_epoch_current':stylesheet_current,'pending_measurements':missing,'pending_previews':[p for p in ('previews/littlehands-desktop.jpg','previews/littlehands-mobile.jpg') if not (ROOT/p).is_file()],'orphan_candidates':review['orphan_candidates'],'native_handoff':'pending','visual_quality':'unverified','approval':'not-recorded','graph_acceptance':'unverified'})
    specs = derive_specifications(graph, source_graph_sha256=digest)
    write_json(output/'specifications.json',{'schema':'draftmaru-specification-export-v1','source_graph':{'path':'graph.json','sha256':digest},'specifications':specs})
    (output/'screen-spec.md').write_text(render_screen_spec(graph,source_graph_sha256=digest,specifications=specs))
    notes_html=[]
    for current in nodes:
        if current['type'] not in ('screen','action'):continue
        meaning=current.get('annotation',{}); target=meaning.get('control_id',current['id'])
        notes_html.append('<article><a href="index.html#'+target+'">'+html.escape(current['title'])+'</a>'+''.join('<p>'+html.escape(field+': '+value)+'</p>' for field,value in meaning.items() if isinstance(value,str))+'</article>')
    foundation_html=''.join('<p>'+html.escape(' · '.join(str(role[key]) for key in ('name','kind','token','value')))+'</p>' for role in foundations['roles'])+''.join('<p>'+html.escape(' · '.join(str(sample[key]) for key in ('label','component','variant','action','state'))+' · '+' · '.join(sample['useCases']))+'</p>' for sample in samples)
    face_labels = {role: html.escape(f"{f['family']} {f['native_style']}{f['weight']}") for role, f in tokens['fonts'].items()}
    (output/'app/inspect.html').write_text('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>작은손 단일안 검토</title><link rel="stylesheet" href="'+stylesheet+'"></head><body><main class="page"><div class="wrap"><h1>'+brand+'</h1><p>실제 Django 화면을 전달하는 단일 제안입니다. 사용자의 아트 선택·실제 시각 비평·네이티브 인수는 아직 기록하지 않았습니다.</p><p><a href="index.html">실제 화면 소스</a> · <a href="../screen-spec.md">화면 명세</a> · <a href="../source-status.json">누락된 실제 근거</a></p><h2>서체와 색상</h2><p>'+face_labels['body']+' · 본문과 조작</p><h2>'+face_labels['display']+' · 제목</h2>'+''.join('<p style="border-left:24px solid '+value+';padding-left:16px">'+html.escape(key+' '+value)+'</p>' for key,value in colors.items())+'<h2>조작 표본</h2>'+''.join('<p>'+html.escape(sample['label'])+' · '+html.escape(sample['variant'])+'</p>' for sample in samples)+'<p>계획된 디자인 소스와 주석이며 네이티브 검증 결과가 아님.</p>'+''.join(notes_html)+foundation_html+'<h2>실제 캡처</h2><img src="../previews/littlehands-desktop.jpg" alt="실제 데스크톱 화면"><img src="../previews/littlehands-mobile.jpg" alt="실제 모바일 화면"><p>사진은 붉은 바탕 위 흰 커피잔과 긴 그림자입니다. 통계·일정·이름·예약 상태는 실제 SSR 데이터에서만 가져옵니다.</p></div></main></body></html>')
    return proposal, review, {'actual_captures':len(captures),'pending_measurements':len(missing),'actions':len(seen_actions),'geometry':'actual DOM only','design_completion':'not-claimed'}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--static-root',type=Path,help='Actual Django collected static root; referenced bytes are copied with their hashed tree.')
    parser.add_argument('--base-graph', type=Path, help='Previous unedited generator proposal for a three-way merge.')
    parser.add_argument('--proposal-out', type=Path, help='Save this generated proposal for a later source update.')
    parser.add_argument('--expected-sha256', help='Reject an outdated canonical graph before publishing.')
    parser.add_argument('--family-targets', type=Path, help='Optional explicit DOM-to-semantic-ID family targets JSON.')
    parser.add_argument('--family-design-out', type=Path, help='Write canonical NF-01 componentFamilies design JSON without altering checked-in graph.json.')
    args=parser.parse_args()
    if args.static_root:STATIC_ROOT=args.static_root.resolve()
    if args.family_design_out:
        targets = load_family_targets(args.family_targets or (ROOT / 'family-targets.json'))
        write_json(args.family_design_out, build_family_design(ROOT, targets))
    else:
        build(args.base_graph, args.proposal_out, args.expected_sha256, args.family_targets)
