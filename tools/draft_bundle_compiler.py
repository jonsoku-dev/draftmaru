"""Compile draft review plugin bundles, HTML UI, thumbnails, and receiver handler."""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys

import local_endpoint
import private_io
import schema_ids


def _facade():
    mod = sys.modules.get('figma_draft')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'figma_draft.py':
            return main
    import figma_draft as mod
    return mod


def _build_draft_receiver():
    from http.server import BaseHTTPRequestHandler
    from threading import Lock
    one_at_a_time = Lock()  # latest.json must name the newest readback

    class DraftReceiver(BaseHTTPRequestHandler):
        def do_OPTIONS(self):
            self.send_response(204);self.send_header('Access-Control-Allow-Origin','*');self.send_header('Access-Control-Allow-Headers','Authorization,Content-Type');self.send_header('Access-Control-Allow-Methods','POST,OPTIONS');self.end_headers()
        def do_POST(self):
            import hmac
            try:
                if self.path!='/draft-readback'or self.headers.get('Host')!=local_endpoint.host_header(self.server.server_port)or not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+self.server.capability):raise ValueError('Exact paired local draft endpoint required')
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<_facade().MAX_DRAFT_BODY_BYTES or self.headers.get('Transfer-Encoding'):raise ValueError('Bounded draft JSON required')
                raw=json.loads(self.rfile.read(length));packet=json.loads(self.server.packet.read_text())
                if not raw.get('fileKey')or packet['fileKey']and raw.get('fileKey')!=packet['fileKey']or raw.get('instance_sha256')!=packet['instance_sha256'] or raw.get('packet_sha256')!=packet['packet_sha256']:raise ValueError('Exact prepared direction-review packet required')
                with one_at_a_time:
                    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');folder=self.server.output/stamp;_facade().write_json(folder/'readback.json',raw)
                    report=_facade().verify_native_review(packet['manifest'],folder/'readback.json');_facade().write_json(folder/'receipt.json',report)
                    _facade().write_json(self.server.output/'latest.json',{'folder':str(folder),'passed':report['passed'],'packet_sha256':packet['packet_sha256']})
                status=200 if report['passed']else 409
            except(ValueError,OSError,TypeError,KeyError)as error:report={'passed':False,'errors':[str(error)]};status=409
            body=json.dumps(report,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Access-Control-Allow-Origin','*');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

    return DraftReceiver



def review_renderer_sources(review_source):
    sources = (*_facade().HELPERS, 'direction_review.js')
    return (*sources, _facade().REVIEW_CATALOG) if 'FLOW_REVIEW_NATIVE_MESSAGES' in review_source else sources


def read_review_renderer_sources():
    bridge = _facade().PLUGIN / 'figma-bridge'
    renderer = (bridge / 'direction_review.js').read_bytes()
    return {name: renderer if name == 'direction_review.js' else (bridge / name).read_bytes()
            for name in review_renderer_sources(renderer.decode())}


def review_renderer_hash(sources):
    return _facade().canonical_sha({name: _facade().sha(value) for name, value in sources.items()})


def review_locale(packet):
    section_titles = _facade()._lazy('SECTION_TITLES')
    locales = set()
    for candidate in packet.get('candidates', []):
        locale = candidate.get('graph', {}).get('specification_locale')
        locales.add(locale if isinstance(locale, str) and locale in section_titles else 'ko')
    return next(iter(locales)) if len(locales) == 1 else 'ko'


def review_text(catalog, key, locale, **params):
    return re.sub(r'\{(\w+)\}', lambda match: str(params.get(match[1], match[0])), catalog[key][locale])


def review_page_name(packet, catalog=None):
    if catalog is None:
        catalog = json.loads((_facade().PLUGIN / 'figma-bridge' / _facade().REVIEW_CATALOG).read_bytes())
    locale = review_locale(packet)
    mode = 'pageProduction' if packet.get('scope') == 'selected-production' else 'pageDraft'
    prefix = review_text(catalog, 'review.native.' + mode, locale)
    candidates = packet['candidates']
    title = candidates[0]['title'] if len(candidates) == 1 else review_text(catalog, 'review.native.pageCompare', locale)
    return ' · '.join((prefix, title, packet['packet_sha256'][:8]))



def review_plugin_code(packet_json, helpers, review_source, *, catalog=None):
    """Keep const DRAFT first: workspace publication identifies a prepared review by it."""
    production = ('var FLOW_PRODUCTION_SCHEMA = ' + json.dumps(_facade().PRODUCTION_SCHEMA) + ';\n'
                  'var FLOW_PRODUCTION_READBACK = ' + json.dumps(_facade().PRODUCTION_READBACK) + ';\n')
    localization = ''
    if _facade().REVIEW_CATALOG in review_renderer_sources(review_source):
        if catalog is None:
            catalog = json.loads((_facade().PLUGIN / 'figma-bridge' / _facade().REVIEW_CATALOG).read_bytes())
        native = {key: values for key, values in catalog.items() if key.startswith('review.native.')}
        localization = 'var FLOW_REVIEW_NATIVE_MESSAGES = ' + json.dumps(native, ensure_ascii=True, separators=(',', ':')) + ';\n'
    return 'const DRAFT=' + packet_json + ';\n' + _facade()._lazy('spec_label_prelude')() + production + localization + helpers + '\n' + review_source



def _attested_review_packet(manifest_path, raw):
    packet = _facade().make_packet(manifest_path, raw.get('layout_pin', {}).get('path'), raw.get('prepared_target', {}).get('file_key'))
    # The sidecar preserves the actual selected manifest bytes and its original human hash.
    sidecar = Path(manifest_path).resolve().parent / 'renderer-snapshot.json'
    if not sidecar.exists():
        return packet
    directions = _facade()._lazy('design_directions')
    snapshot = json.loads(directions.current(directions.pin(sidecar)).read_text())
    source_records = snapshot.get('sources', {})
    if (snapshot.get('schema') != schema_ids.ID['nativeRendererSnapshot']
            or not isinstance(source_records, dict) or 'direction_review.js' not in source_records):
        raise ValueError('Exact historical renderer source set required')
    renderer = directions.current(source_records['direction_review.js']).read_bytes()
    names = review_renderer_sources(renderer.decode())
    if set(source_records) != set(names):
        raise ValueError('Exact historical renderer source set required')
    sources = {name: directions.current(source_records[name]).read_bytes() for name in names}
    original = json.loads(directions.current(snapshot['packet']).read_text())
    if original.get('schema') != schema_ids.ID['nativeDirectionReview'] or original.get('scope') != 'exploratory-only' or original.get('production_admitted') is not False:
        raise ValueError('Historical snapshot must be an original exploratory review packet')
    if original['importer_sha256'] != review_renderer_hash(sources):
        raise ValueError('Historical renderer implementation digest differs from exact archived sources')
    catalog = json.loads(sources[_facade().REVIEW_CATALOG]) if _facade().REVIEW_CATALOG in sources else None
    code = review_plugin_code(json.dumps(original, ensure_ascii=False), '\n'.join(sources[name].decode() for name in _facade().HELPERS), renderer.decode(), catalog=catalog)
    if directions.current(snapshot['code']).read_bytes() != code.encode():
        raise ValueError('Historical generated code does not exactly contain its attested packet and sources')
    instance = _facade().canonical_sha({'packet':original['packet_sha256'],'layout':original['layout_sha256'],'fileKey':original['fileKey'],'importer':original['importer_sha256']})
    if original['instance_sha256'] != instance:
        raise ValueError('Historical renderer instance digest is invalid')
    packet['prepared_at'] = original['prepared_at']
    ignored = {'importer_sha256', 'instance_sha256'}
    if {k:v for k,v in packet.items() if k not in ignored} != {k:v for k,v in original.items() if k not in ignored}:
        raise ValueError('Historical renderer logical candidate/layout/font/art/graph contract differs from current reviewed inputs')
    if raw.get('instance_sha256') != instance:
        raise ValueError('Actual readback does not belong to the attested original renderer')
    return original



def prepare(manifest,out,register=False,port=local_endpoint.DEFAULT_PORTS['draftReview'],layout_path=None,file_key=None,plugin_id=None,night_demo=False,*,selection_path=None,product_graph=None,change_request=None):
    if register and not night_demo:raise ValueError('No implicit NIGHT registration: use an explicit task demo or the normal portable local plugin package.')
    if register:
        allowed_file = os.environ.get('FIGMA_FLOW_NIGHT_FILE_KEY')
        assigned_id = os.environ.get('FIGMA_FLOW_NIGHT_PLUGIN_ID')
        if not allowed_file or not assigned_id:
            raise ValueError('Set the owned NIGHT demo file key and plugin ID before private registration')
        if file_key not in (None, allowed_file) or plugin_id not in (None, assigned_id):
            raise ValueError('Task-owned NIGHT registration cannot target another file or plugin')
        file_key, plugin_id = allowed_file, assigned_id
    if selection_path and register: raise ValueError('Selected production cannot use exploratory demo registration')
    packet=_facade().make_packet(manifest,layout_path,file_key,selection_path=selection_path,product_graph=product_graph,change_request=change_request)
    sources = read_review_renderer_sources()
    if packet['importer_sha256'] != review_renderer_hash(sources):
        raise ValueError('Review renderer sources changed during preparation')
    if not selection_path:
        admission=_facade()._lazy('design_directions').admit_native_draft(Path(manifest))
        if admission['packet_sha256']!=packet['packet_sha256']:raise ValueError('Draft admission packet mismatch')
    if not isinstance(plugin_id,str) or not re.fullmatch(r'[0-9]+',plugin_id):raise ValueError('Supply the numeric local plugin ID assigned by Figma; a demo plugin identity cannot be used implicitly')
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
    _facade().write_json(out/'packet.json',packet)
    helpers = '\n'.join(sources[name].decode() for name in _facade().HELPERS)
    payload_json = json.dumps(packet, ensure_ascii=False)
    warnings = _facade()._lazy('embedded_asset_warnings')(payload_json, packet['assets'].values())
    catalog = json.loads(sources[_facade().REVIEW_CATALOG])
    code = review_plugin_code(payload_json, helpers, sources['direction_review.js'].decode(), catalog=catalog)
    portable=out/'plugin';portable.mkdir(exist_ok=True)
    locale = review_locale(packet)
    plugin_label = 'review.native.pluginProduction' if selection_path else 'review.native.pluginReview'
    plugin_name = ('NIGHT' if register else 'Figma Flow') + ' · ' + review_text(catalog, plugin_label, locale)
    manifest_data={'name':plugin_name,'id':plugin_id,'api':'1.0.0','editorType':['figma'],'main':'code.js','ui':'ui.html','documentAccess':'dynamic-page','enablePrivatePluginApi':True,'networkAccess':{'allowedDomains':['none']}}
    for name,value in{'code.js':code,'ui.html':_facade().ui_html(night_demo=night_demo,review=packet),'manifest.json':json.dumps(manifest_data,ensure_ascii=False,indent=2)}.items():(portable/name).write_text(value)
    zip_name='Figma-Selected-Production.zip'if selection_path else'NIGHT-Figma-Draft-Review.zip'if night_demo else'Figma-Direction-Review.zip'
    import zipfile
    with zipfile.ZipFile(out/zip_name,'w',zipfile.ZIP_DEFLATED)as z:
        for path in portable.iterdir():z.write(path,path.name)
    if register:
        import secrets
        import shutil
        pair=_facade().PRIVATE/'draft-pair';pair.mkdir(parents=True,exist_ok=True,mode=0o700);token_path=pair/'capability'
        if not token_path.exists():private_io.write_private_new(token_path, secrets.token_hex(32))
        private=_facade().PRIVATE/'plugin';private.mkdir(parents=True,exist_ok=True,mode=0o700)
        for path in portable.iterdir():private_io.atomic_write(private/path.name, path.read_bytes())
        manifest_data['networkAccess']['devAllowedDomains']=[local_endpoint.origin(port)]
        private_io.atomic_write(private/'manifest.json', json.dumps(manifest_data,ensure_ascii=False,indent=2).encode('utf-8'))
        private_io.atomic_write(private/'ui.html', _facade().ui_html({'url':local_endpoint.origin(port)+'/draft-readback','capability':token_path.read_text().strip()},night_demo=True,review=packet).encode('utf-8'))
    instructions = out / review_text(catalog, 'review.native.guideFile', locale)
    guide_key = 'review.native.guideProduction' if selection_path else 'review.native.guideReview'
    instructions.write_text(review_text(catalog, guide_key, locale,
        make=review_text(catalog, 'review.make', locale),
        notes=review_text(catalog, 'review.native.noteTitle', locale),
        save=review_text(catalog, 'review.save', locale)) + '\n', encoding='utf-8')
    _facade().write_json(out/'prepared.json',{'status':'prepared-not-executed','packet_sha256':packet['packet_sha256'],'fileKey':packet['fileKey'],'production_admitted':packet['production_admitted'],'scope':packet['scope'],'manifest':str(portable/'manifest.json'),'registered':register,'warnings':warnings})
    return {'manifest':str((_facade().PRIVATE/'plugin/manifest.json')if register else portable/'manifest.json'),'packet':str(out/'packet.json'),'zip':str(out/zip_name),'status':'prepared-not-executed','warnings':warnings}


def review_thumbnails(review, candidate):
    """Only decode the packet's raster references; never read paths or fetch URLs."""
    from io import BytesIO
    try:
        from PIL import Image
    except ImportError:
        return []
    if not review or review.get('schema') not in (schema_ids.ID['nativeDirectionReview'], _facade().PRODUCTION_SCHEMA):
        return []
    thumbnails = []
    for viewport in ('desktop', 'mobile'):
        name = candidate.get('references', {}).get(viewport)
        encoded = review.get('assets', {}).get(name)
        if not isinstance(encoded, str) or len(encoded) > _facade().MAX_REFERENCE_BASE64:
            continue
        try:
            raw = base64.b64decode(encoded, validate=True)
            with Image.open(BytesIO(raw)) as image:
                if image.format != 'PNG' or image.width * image.height > _facade().MAX_REFERENCE_PIXELS:
                    continue
                image.thumbnail((640, 360), Image.Resampling.LANCZOS)
                output = BytesIO()
                image.convert('RGBA').save(output, format='PNG', optimize=True)
            if output.tell() <= _facade().MAX_THUMBNAIL_BYTES:
                thumbnails.append((viewport, base64.b64encode(output.getvalue()).decode('ascii')))
        except (ValueError, OSError, Image.DecompressionBombError):
            continue
    return thumbnails



