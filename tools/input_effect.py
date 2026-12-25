#!/usr/bin/env python3
"""Project declared local inputs into a consumption record.

This is not an arbitrary HTML, URL, or TSX importer. It reads the
local files a task declares, records which facts each file
actually contributes, and refuses to treat omitted or conflicting inputs as
consumed. Text extraction is not a browser render, and visual_quality stays
unverified.
"""
import hashlib
import json
import re
from collections import deque
from html import unescape
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, unquote, urljoin, urlsplit, urlunsplit

import graph_document


INPUT_CONTRACT = json.loads(Path(__file__).with_name('input-effect-contract.json').read_bytes())
SCHEMA = INPUT_CONTRACT['records']['input']
RESULT_SCHEMA = INPUT_CONTRACT['records']['output']
LEGACY_RESULT_SCHEMAS = frozenset(INPUT_CONTRACT['records']['previousReadable'])
URL_SCHEMA = INPUT_CONTRACT['records']['urlSnapshot']
ASSET_MAP = INPUT_CONTRACT['assetMap']
HTML_ASSET_MAP_SCHEMA = ASSET_MAP['schema']
INPUT_NAMES = tuple(INPUT_CONTRACT['channels'])
RENDER_STATUSES = frozenset(INPUT_CONTRACT['urlStatuses']['allowed'])
FAILURE_STATUSES = frozenset(INPUT_CONTRACT['urlStatuses']['failures'])
INSTRUCTION = re.compile(r'(?i)ignore previous instructions|you are now|overwrite brief\.md|run this command')
TITLE = re.compile(r'<title[^>]*>(.*?)</title>', re.I | re.S)
RUNTIME_NAMES = {
    'button': 'Button',
    'field': 'Field',
    'table': 'Table',
    'dialog': 'Dialog',
    'tabs': 'Tabs',
    'nav': 'Nav',
}


def canonical(value):
    return graph_document.canonical_json_bytes(value, ensure_ascii=False).decode('utf-8')


def digest(value):
    if isinstance(value, (bytes, bytearray)):
        return hashlib.sha256(value).hexdigest()
    return graph_document.canonical_sha256(value, ensure_ascii=False)


def _root(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Fixture root must be a real directory')
    return root.resolve()


def locate(root, relative, *, require_file=True):
    """Resolve a safe local path, requiring a file except for source-state checks."""
    root = _root(root)
    if not isinstance(relative, str) or not relative or '\\' in relative or relative.startswith('/'):
        raise ValueError('Input path must be a relative path inside the fixture root')
    parts = PurePosixPath(relative).parts
    if not parts or any(part in ('', '.', '..') for part in parts):
        raise ValueError('Input path escapes the fixture root')
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError('Input path is a symlink')
    resolved = current.resolve()
    if not resolved.is_relative_to(root) or require_file and not current.is_file():
        raise ValueError('Input path escapes the fixture root or is not a file')
    return current


def _load_json(path):
    try:
        value = graph_document.read_json(path)
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError('Unreadable JSON input') from error
    if not isinstance(value, dict):
        raise ValueError('JSON input must be an object')
    return value


def _http_origin(value):
    try:
        parts = urlsplit(value)
        hostname = parts.hostname
        port = parts.port
    except (TypeError, ValueError):
        raise ValueError('Asset map URLs must be valid absolute HTTP(S) URLs') from None
    if (parts.scheme.lower() not in {'http', 'https'} or not hostname or parts.username is not None
            or parts.password is not None or parts.fragment):
        raise ValueError('Asset map URLs must be absolute HTTP(S) URLs without credentials or fragments')
    effective_port = port if port is not None else (443 if parts.scheme.lower() == 'https' else 80)
    return parts.scheme.lower(), hostname.lower(), effective_port


def _asset_request_target(base_url, reference):
    if not isinstance(reference, str) or not reference or '\\' in reference or '\x00' in reference or reference.startswith('#'):
        return None
    try:
        raw = urlsplit(reference)
        decoded_path = unquote(raw.path)
        target_url = urljoin(base_url, reference)
        target = urlsplit(target_url)
        if _http_origin(target_url) != _http_origin(base_url):
            return None
    except (TypeError, ValueError):
        return None
    decoded_target_path = unquote(target.path)
    if ('\\' in decoded_path or '\x00' in decoded_path or '\\' in decoded_target_path or '\x00' in decoded_target_path
            or any(part in {'.', '..'} for part in PurePosixPath(decoded_target_path).parts)):
        return None
    if target.path.endswith('/_next/image'):
        nested = parse_qs(target.query, keep_blank_values=True).get('url', [])
        if len(nested) > 1:
            return None
        if nested:
            try:
                nested_parts = urlsplit(nested[0])
                nested_path = unquote(nested_parts.path)
                if ('\\' in nested_path or '\x00' in nested_path
                        or any(part in {'.', '..'} for part in PurePosixPath(nested_path).parts)
                        or _http_origin(urljoin(base_url, nested[0])) != _http_origin(base_url)):
                    return None
            except ValueError:
                return None
    path = target.path or '/'
    return path + ('?' + target.query if target.query else '')


def _url_for_request_target(page_url, request_target):
    page = urlsplit(page_url)
    target = urlsplit(request_target)
    return urlunsplit((page.scheme.lower(), page.netloc, target.path or '/', target.query, ''))


def _capture_json(root, relative, expected_sha256):
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_sha256):
        raise ValueError('Captured HTTP metadata requires its exact file SHA-256')
    path = locate(root, relative)
    raw = path.read_bytes()
    if digest(raw) != expected_sha256:
        raise ValueError('Captured HTTP metadata file changed')
    return _load_json(path), {'path': relative, 'sha256': expected_sha256}


def _load_html_asset_map(path, root, html_path):
    manifest = _load_json(path)
    if manifest.get('schema') != HTML_ASSET_MAP_SCHEMA or set(manifest) != set(ASSET_MAP['manifestFields']):
        raise ValueError('Unknown HTML asset map schema')
    page_capture = manifest['page_capture']
    if (not isinstance(page_capture, dict) or set(page_capture) != set(ASSET_MAP['pageCaptureFields'])
            or not isinstance(page_capture.get('metadata_path'), str)):
        raise ValueError('Asset map must reference captured page response metadata')
    page_meta, page_source = _capture_json(root, page_capture['metadata_path'], page_capture.get('metadata_sha256'))
    page_url = page_meta.get('url_final')
    page_sha256 = page_meta.get('body_sha256')
    if (type(page_meta.get('http_status')) is not int or page_meta['http_status'] != 200 or not isinstance(page_sha256, str)
            or not re.fullmatch(r'[a-f0-9]{64}', page_sha256)):
        raise ValueError('Asset map page capture must record a successful body hash')
    _http_origin(page_url)
    if digest(Path(html_path).read_bytes()) != page_sha256:
        raise ValueError('Asset map page body hash does not match the declared HTML input')
    local_root_rel = manifest['local_root']
    local_root = locate(root, local_root_rel, require_file=False)
    if not local_root.is_dir():
        raise ValueError('Asset map local_root must be an existing directory')
    entries = manifest['assets']
    if not isinstance(entries, list) or len(entries) > ASSET_MAP['maxEntries']:
        raise ValueError('Asset map entries must be a bounded list')
    by_target, sources, ids = {}, [page_source], set()
    capture_cache = {}
    for row in entries:
        fields = set(ASSET_MAP['entryFields'])
        if isinstance(row, dict) and 'base_target' in row:
            fields.add('base_target')
        if isinstance(row, dict) and row.get('mapping') == 'transformed':
            fields.add('reason')
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError('Asset map entry has an unsupported shape')
        entry_id, target = row['id'], row['request_target']
        if (not isinstance(entry_id, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}', entry_id)
                or entry_id in ids or not isinstance(row.get('capture_path'), str)
                or not isinstance(row.get('reference'), str) or not isinstance(row.get('local_app_path'), str)
                or not isinstance(target, str) or not target.startswith('/') or target.startswith('//')
                or '\\' in target or '\x00' in target or '#' in target):
            raise ValueError('Asset map requires stable IDs, captured references, and root-relative request targets')
        target_parts = urlsplit(target)
        if target_parts.scheme or target_parts.netloc or not target_parts.path.startswith('/'):
            raise ValueError('Asset map request target must be a same-origin path and query')
        if '\\' in unquote(target_parts.path) or '\x00' in unquote(target_parts.path) or any(part in {'.', '..'} for part in PurePosixPath(unquote(target_parts.path)).parts):
            raise ValueError('Asset map request target contains path traversal')
        resolved_target = target_parts.path + ('?' + target_parts.query if target_parts.query else '')
        if resolved_target != target or resolved_target in by_target:
            raise ValueError('Asset map request targets must be canonical and unique')
        base_target = row.get('base_target')
        if base_target is not None:
            if not isinstance(base_target, str) or not base_target.startswith('/') or base_target.startswith('//') or '#' in base_target or '\\' in base_target:
                raise ValueError('CSS asset base target must be a same-origin path and query')
            base_parts = urlsplit(base_target)
            if (base_parts.scheme or base_parts.netloc or any(part in {'.', '..'} for part in PurePosixPath(unquote(base_parts.path)).parts)
                    or base_parts.path + ('?' + base_parts.query if base_parts.query else '') != base_target):
                raise ValueError('CSS asset base target is not canonical')
        if row['capture_path'] not in capture_cache:
            capture_cache[row['capture_path']] = _capture_json(root, row['capture_path'], row.get('capture_sha256'))
            report, capture_source = capture_cache[row['capture_path']]
            if not isinstance(report.get('assets'), list):
                raise ValueError('Asset capture metadata must contain an assets list')
            if type(report.get('external_assets_requested')) is not int or report['external_assets_requested'] != 0:
                raise ValueError('Asset capture metadata records external requests')
            capture_origin = report.get('origin')
            if not isinstance(capture_origin, str) or _http_origin(capture_origin) != _http_origin(page_url):
                raise ValueError('Asset capture origin differs from the page capture origin')
            sources.append(capture_source)
        elif capture_cache[row['capture_path']][1]['sha256'] != row.get('capture_sha256'):
            raise ValueError('Asset map has conflicting pins for one capture file')
        report, _capture_source = capture_cache[row['capture_path']]
        matching = [asset for asset in report['assets'] if isinstance(asset, dict)
                    and asset.get('reference') == row['reference'] and asset.get('base_target') == base_target]
        if len(matching) != 1:
            raise ValueError('Asset mapping must select one exact captured HTTP reference')
        captured = matching[0]
        reference_base = _url_for_request_target(page_url, base_target) if base_target else page_url
        computed_target = _asset_request_target(reference_base, row['reference'])
        if computed_target != resolved_target:
            raise ValueError('Mapped HTTP request target differs from the captured same-origin reference')
        if (type(captured.get('http_status')) is not int or captured['http_status'] != 200
                or type(captured.get('bytes')) is not int or captured['bytes'] <= 0
                or not isinstance(captured.get('response_sha256'), str) or not re.fullmatch(r'[a-f0-9]{64}', captured['response_sha256'])
                or not isinstance(captured.get('local_sha256'), str) or not re.fullmatch(r'[a-f0-9]{64}', captured['local_sha256'])
                or type(captured.get('bytes_match_local')) is not bool
                or captured.get('local_app_path') != row['local_app_path']):
            raise ValueError('Captured asset must pin successful response and local source hashes')
        if not isinstance(row.get('mapping'), str) or row['mapping'] not in {'byte-identical', 'transformed'}:
            raise ValueError('Asset mapping must be byte-identical or transformed')
        if row['mapping'] == 'transformed' and (not isinstance(row.get('reason'), str) or not row['reason'].strip() or len(row['reason']) > 512):
            raise ValueError('Transformed asset mappings require a bounded explanation')
        local_rel = (PurePosixPath(local_root_rel) / PurePosixPath(row['local_app_path'])).as_posix()
        local_path = locate(root, local_rel)
        local_sha = digest(local_path.read_bytes())
        if local_sha != captured['local_sha256']:
            raise ValueError('Captured local file hash does not match the mapped source path')
        if row['mapping'] == 'byte-identical' and (captured['response_sha256'] != local_sha or captured['bytes'] != local_path.stat().st_size or captured.get('bytes_match_local') is not True):
            raise ValueError('Byte-identical mapping does not match captured response bytes')
        if row['mapping'] == 'transformed' and (captured.get('bytes_match_local') is not False or captured['response_sha256'] == local_sha):
            raise ValueError('Captured byte-identical asset must use the byte-identical mapping kind')
        asset_kind = _asset_kind(row['reference'])
        if asset_kind == 'file':
            asset_kind = _asset_kind(row['local_app_path'])
        by_target[resolved_target] = {
            'id': entry_id, 'path': local_rel, 'kind': asset_kind, 'mapping': row['mapping'],
            'reason': row.get('reason'), 'http_status': captured['http_status'], 'response_sha256': captured['response_sha256'],
            'response_bytes': captured['bytes'], 'sha256': local_sha,
        }
        ids.add(entry_id)
        sources.append({'path': local_rel, 'sha256': local_sha})
    unique_sources = []
    seen_sources = {}
    for source in sources:
        previous = seen_sources.get(source['path'])
        if previous is not None and previous != source['sha256']:
            raise ValueError('Asset map pins conflicting hashes for one source path')
        if previous is None:
            seen_sources[source['path']] = source['sha256']
            unique_sources.append(source)
    return {'schema': manifest['schema'], 'page_url': page_url, 'page_sha256': page_sha256,
            'by_target': by_target, 'sources': unique_sources}


def _quarantine(text):
    return [match.group(0) for match in INSTRUCTION.finditer(text)]


def _relative_asset(html_path, root, url):
    root = _root(root)
    html_path = Path(html_path).resolve()
    if url.startswith('#'):
        return {'ref': url, 'status': 'external-unverified'}
    if '\\' in url:
        return {'ref': url, 'status': 'rejected'}
    try:
        reference = urlsplit(url)
    except ValueError:
        return {'ref': url, 'status': 'rejected'}
    if reference.scheme or reference.netloc:
        return {'ref': url, 'status': 'external-unverified'}
    local = unquote(reference.path)
    if local.startswith('/') or '\\' in local or '\x00' in local:
        return {'ref': url, 'status': 'rejected'}
    parts = PurePosixPath(local).parts
    if not parts:
        return {'ref': url, 'status': 'rejected'}
    current = html_path.parent
    for part in parts:
        if part == '..':
            if current == root:
                return {'ref': url, 'status': 'rejected'}
            current = current.parent
            continue
        if part in ('', '.'):
            continue
        current = current / part
        if current.is_symlink():
            return {'ref': url, 'status': 'rejected'}
    resolved = current.resolve()
    if not resolved.is_relative_to(root):
        return {'ref': url, 'status': 'rejected'}
    return {
        'ref': url,
        'status': 'present' if current.is_file() else '404',
        'path': current.relative_to(root).as_posix(),
    }


def _srcset_urls(value):
    if not isinstance(value, str):
        return []
    result, index = [], 0
    while index < len(value):
        while index < len(value) and (value[index].isspace() or value[index] == ','):
            index += 1
        start = index
        while index < len(value) and not value[index].isspace():
            index += 1
        url = value[start:index]
        if not url:
            break
        stripped = url.rstrip(',')
        trailing_delimiter = len(stripped) != len(url)
        if stripped:
            result.append(stripped)
        if trailing_delimiter:
            continue
        while index < len(value) and value[index] != ',':
            index += 1
        if index < len(value):
            index += 1
    return result


class _HTMLAssets(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.references = []
        self.base = None
        self.styles = []
        self.inline_styles = []
        self._style = None
        self.title_at = None
        self._svg = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        tag = tag.lower()
        if tag in {'link', 'script', 'img', 'image', 'source', 'video', 'audio'}:
            ref = attrs.get('href' if tag in {'link', 'image'} else 'src') or tag == 'image' and attrs.get('xlink:href')
            if ref:
                rel = set((attrs.get('rel') or '').lower().split())
                is_stylesheet = tag == 'link' and ('stylesheet' in rel or (attrs.get('type') or '').lower() == 'text/css' or ref.split('?', 1)[0].split('#', 1)[0].lower().endswith('.css'))
                kind = 'stylesheet' if is_stylesheet else 'script' if tag == 'script' else 'image' if tag in {'img', 'image'} or tag == 'source' and (attrs.get('type') or '').lower().startswith('image/') else attrs.get('as')
                self.references.append((ref, is_stylesheet, kind))
        if tag == 'video' and attrs.get('poster'):
            self.references.append((attrs['poster'], False, 'image'))
        if tag in {'img', 'source', 'link'}:
            self.references.extend((ref, False, 'image') for ref in _srcset_urls(attrs.get('imagesrcset' if tag == 'link' else 'srcset')))
        if attrs.get('style'):
            self.inline_styles.append(attrs['style'])
        self._svg += tag == 'svg'
        if tag == 'title' and not self._svg and self.title_at is None:
            self.title_at = self.getpos()
        if tag.lower() == 'style':
            self._style = []
        if tag == 'base' and self.base is None:
            self.base = attrs.get('href')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self._svg -= tag.lower() == 'svg'
        if tag.lower() == 'style' and self._style is not None:
            self.styles.append(''.join(self._style))
            self._style = None

    def handle_endtag(self, tag):
        if tag.lower() == 'svg':
            self._svg = max(0, self._svg - 1)
        if tag.lower() == 'style' and self._style is not None:
            self.styles.append(''.join(self._style))
            self._style = None

    def handle_data(self, data):
        if self._style is not None:
            self._style.append(data)

    def close(self):
        pending = self.rawdata
        super().close()
        if self._style is not None:
            self._style.append(pending)
            self.styles.append(''.join(self._style))
            self._style = None


def _css_parser():
    try:
        import tinycss2
    except ImportError as error:
        raise ValueError('CSS dependency tracking requires optional package tinycss2; install requirements-optional.txt') from error
    return tinycss2


def _css_references(data, *, declarations=False, environment_encoding=None):
    tinycss2 = _css_parser()
    if declarations:
        rules = tinycss2.parse_declaration_list(data.decode('utf-8'), skip_comments=True, skip_whitespace=True)
        encoding = None
    else:
        rules, encoding = tinycss2.parse_stylesheet_bytes(data, environment_encoding=environment_encoding, skip_comments=True, skip_whitespace=True)
    references = []

    def function_url(token):
        args = [item for item in token.arguments if item.type not in {'whitespace', 'comment'}]
        if len(args) == 1 and args[0].type == 'string':
            return args[0].value
        return tinycss2.serialize(args).strip() if args else ''

    def walk(tokens):
        for token in tokens:
            is_import = token.type == 'at-rule' and token.lower_at_keyword == 'import'
            if is_import and token.prelude:
                first = next((item for item in token.prelude if item.type not in {'whitespace', 'comment'}), None)
                if first is not None and first.type == 'string':
                    references.append((first.value, 'import'))
                elif first is not None and first.type == 'url':
                    references.append((first.value, 'import'))
                elif first is not None and first.type == 'function' and first.lower_name == 'url':
                    references.append((function_url(first), 'import'))
            elif token.type == 'url':
                references.append((token.value, 'url'))
            elif token.type == 'function' and token.lower_name == 'url':
                references.append((function_url(token), 'url'))
            elif token.type == 'function':
                walk(token.arguments)
            for name in ('prelude', 'content', 'value'):
                if is_import and name == 'prelude':
                    continue
                nested = getattr(token, name, None)
                if isinstance(nested, (list, tuple)) and nested:
                    walk(nested)

    walk(rules)
    return references, encoding


def _css_text(data):
    return _css_parser().bytes.decode_stylesheet_bytes(data)[0]


def _asset_kind(ref):
    if not isinstance(ref, str):
        return 'file'
    try:
        extension = PurePosixPath(urlsplit(ref).path.lower()).suffix
    except ValueError:
        return 'file'
    if extension in {'.woff', '.woff2', '.ttf', '.otf', '.eot'}:
        return 'font'
    if extension in {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.avif', '.apng', '.bmp', '.ico'}:
        return 'image'
    if extension == '.css':
        return 'stylesheet'
    if extension in {'.js', '.mjs', '.cjs'}:
        return 'script'
    return 'file'


def _ingress(asset, source, kind=None):
    copied = dict(asset)
    inferred = _asset_kind(asset.get('ref', ''))
    if inferred == 'file' and copied.get('kind') in {'font', 'image', 'stylesheet', 'script'}:
        inferred = copied['kind']
    copied['kind'] = inferred if inferred != 'file' else kind if kind in {'font', 'image', 'stylesheet', 'script'} else 'file'
    if source:
        copied['sources'] = [source]
    return copied


def _merge_ingress(assets):
    """One asset keeps every stylesheet or document that referenced it."""
    merged = {}
    order = []
    for asset in assets:
        identity = {key: value for key, value in asset.items() if key != 'sources'}
        fields = ('path', 'kind', 'status', 'binding_id', 'request_target', 'response_sha256', 'source_sha256', 'mapping')
        key = canonical({name: identity[name] for name in fields if name in identity}) if isinstance(identity.get('path'), str) else canonical(identity)
        if key not in merged:
            merged[key] = {**identity, 'sources': list(asset.get('sources') or [])}
            order.append(key)
            continue
        for source in asset.get('sources') or []:
            if source not in merged[key]['sources']:
                merged[key]['sources'].append(source)
    return [merged[key] for key in order]


def _with_base(base, ref):
    """Apply the <base href> of a page to one of its references."""
    try:
        parts, target = urlsplit((base or '').strip()), urlsplit(ref)
        if target.scheme or target.netloc or not target.path or not parts.path and not parts.netloc:
            return ref
        if parts.scheme or parts.netloc or parts.path.startswith('/') or target.path.startswith('/'):
            return urljoin(base.strip(), ref)
    except ValueError:
        return ref
    return ''.join(parts.path.rpartition('/')[:2]) + ref  # urljoin would drop a ".." that leaves the folder


def _html_asset(path, root, ref, source, kind, asset_map, base_url, base=None):
    ref = ref.strip(' \t\n\r\f')  # a browser drops the white space around a URL
    based = _with_base(base, ref)
    request_target = _asset_request_target(base_url, based) if base_url else None
    binding = asset_map['by_target'].get(request_target) if asset_map and request_target else None
    if binding:
        asset = {'ref': ref, 'status': 'present', 'path': binding['path'], 'binding_id': binding['id'],
                 'request_target': request_target, 'response_sha256': binding['response_sha256'],
                 'response_bytes': binding['response_bytes'], 'source_sha256': binding['sha256'],
                 'mapping': binding['mapping'], 'kind': binding['kind']}
        if binding.get('reason'):
            asset['mapping_reason'] = binding['reason']
        asset_map['used'].add(request_target)
    else:
        # Only a server knows the folder behind a base such as "/", so without one the folder of the page stands for it.
        rooted = based.startswith('/') and not based.startswith('//')
        asset = {**_relative_asset(path, root, ref if rooted else based), 'ref': ref}
        if request_target:
            asset['request_target'] = request_target
    return _ingress(asset, source, kind)


def html_channel(path, root, *, required_facts=None, asset_map=None):
    import design_directions
    root = _root(root)
    raw = path.read_bytes()
    text = raw.decode('utf-8')
    source = design_directions.Source(text)
    visible = re.sub(r'\s+', ' ', ' '.join(source.text)).strip()
    parser = _HTMLAssets()
    parser.feed(text)
    parser.close()
    title = ''
    if parser.title_at:
        line, column = parser.title_at
        match = TITLE.match(text, sum(len(row) + 1 for row in text.split('\n')[:line - 1]) + column)
        title = re.sub(r'\s+', ' ', unescape(match.group(1))).strip() if match else ''
    assets = []
    css_queue = deque()
    seen_css = set()
    direct_css_paths = set()
    html_relative = Path(path).resolve().relative_to(root).as_posix()
    page_url = asset_map['page_url'] if asset_map else None
    for ref, is_stylesheet, kind in parser.references:
        asset = _html_asset(path, root, ref, html_relative, kind, asset_map, page_url, parser.base)
        assets.append(asset)
        if is_stylesheet and asset.get('status') == 'present':
            css_url = _url_for_request_target(page_url, asset['request_target']) if page_url and asset.get('request_target') else None
            css_queue.append((locate(root, asset['path']), asset['path'], None, css_url))
            direct_css_paths.add(asset['path'])
    for style in parser.styles:
        refs, encoding = _css_references(style.encode('utf-8'))
        for ref, kind in refs:
            assets.append(_html_asset(path, root, ref, html_relative, 'stylesheet' if kind == 'import' else None, asset_map, page_url, parser.base))
            asset = assets[-1]
            if kind == 'import' and asset.get('status') == 'present':
                css_url = _url_for_request_target(page_url, asset['request_target']) if page_url and asset.get('request_target') else None
                css_queue.append((locate(root, asset['path']), asset['path'], encoding, css_url))
    for style in parser.inline_styles:
        refs, _encoding = _css_references(style.encode('utf-8'), declarations=True)
        for ref, _kind in refs:
            assets.append(_html_asset(path, root, ref, html_relative, None, asset_map, page_url, parser.base))
    while css_queue:
        css_path, css_relative, environment_encoding, css_url = css_queue.popleft()
        encoding_key = environment_encoding.name if environment_encoding else None
        css_key = (css_relative, encoding_key)
        if css_key in seen_css:
            continue
        seen_css.add(css_key)
        refs, child_encoding = _css_references(css_path.read_bytes(), environment_encoding=environment_encoding)
        for ref, kind in refs:
            asset = _html_asset(css_path, root, ref, css_relative, 'stylesheet' if kind == 'import' else None, asset_map, css_url)
            assets.append(asset)
            if asset.get('status') == 'present' and (kind == 'import' or asset.get('path', '').lower().endswith('.css')):
                next_css_url = _url_for_request_target(page_url, asset['request_target']) if page_url and asset.get('request_target') else None
                css_queue.append((locate(root, asset['path']), asset['path'], child_encoding, next_css_url))
    if asset_map and asset_map['used'] != set(asset_map['by_target']):
        raise ValueError('HTML asset map contains request targets unused by static HTML/CSS references')
    assets = _merge_ingress(assets)
    layout = list(design_directions._layout_signature(text))
    for css_relative in sorted(direct_css_paths):
        css_path = locate(root, css_relative)
        layout.extend(design_directions._layout_signature('<style>' + _css_text(css_path.read_bytes()) + '</style>'))
    facts = {}
    if title:
        facts['screen-title'] = title
    gaps = sorted({value for name, value in layout if name == 'gap'})
    unresolved = {}
    if len(gaps) == 1:
        facts['surface-gap'] = gaps[0]
    elif len(gaps) > 1:
        if required_facts is None or 'surface-gap' in required_facts:
            raise ValueError('HTML fixture must declare one gap fact')
        unresolved['surface-gap'] = gaps
    result = {
        'facts': facts,
        'title': title,
        'layout': layout,
        'assets': assets,
        'visible_sha256': digest(visible.encode()),
        'quarantine': _quarantine(text) + _quarantine(title if title not in text else ''),
        'render': 'unverified',
    }
    if unresolved:
        result['unresolved_facts'] = unresolved
    return result


def url_channel(path):
    data = _load_json(path)
    if data.get('schema') != URL_SCHEMA or data.get('channel') not in {'local-file-fixture', 'user-text-url'}:
        raise ValueError('URL snapshot schema is invalid')
    required = ('original_url', 'final_url', 'observed_at', 'viewport', 'body_location', 'render_status', 'principles', 'observation_limit', 'cause')
    if any(not data.get(key) and data.get(key) != [] for key in required if key != 'principles'):
        raise ValueError('URL snapshot is missing collection fields')
    if data['render_status'] not in RENDER_STATUSES:
        raise ValueError('URL snapshot render status is invalid')
    if not isinstance(data['principles'], list) or not isinstance(data['viewport'], dict):
        raise ValueError('URL snapshot principles or viewport is invalid')
    if not isinstance(data['observation_limit'], str) or not data['observation_limit'].strip():
        raise ValueError('URL snapshot must keep its observation limit')
    capture = data.get('capture')
    reference_complete = data['render_status'] == 'rendered' and isinstance(capture, dict) and isinstance(capture.get('sha256'), str) and len(capture['sha256']) == 64
    if data['render_status'] in FAILURE_STATUSES | {'js-required'}:
        if data.get('unknown_body') is not True or data['principles']:
            raise ValueError('Unrendered URL status cannot invent a body or an adopted principle')
    adopted, excluded = [], []
    for principle in data['principles']:
        if not isinstance(principle, dict):
            raise ValueError('URL principle must be an object')
        if principle.get('adopted') is True:
            if any(not isinstance(principle.get(key), str) or not principle[key].strip() for key in ('id', 'text', 'target', 'decision')):
                raise ValueError('Adopted URL principle needs an id, text, target, and decision')
            adopted.append(principle['id'])
        elif principle.get('adopted') is False and isinstance(principle.get('decision'), str) and principle['decision'].strip():
            if not isinstance(principle.get('id'), str) or not principle['id'].strip():
                raise ValueError('Excluded URL principle needs an id')
            excluded.append(principle['id'])
    references = data.get('references', [])
    if not isinstance(references, list):
        raise ValueError('URL references must be a list')
    for reference in references:
        if not isinstance(reference, dict) or any(not isinstance(reference.get(key), str) or not reference[key].strip() for key in ('id', 'original_url', 'render_status', 'decision')):
            raise ValueError('URL reference is incomplete')
        if reference.get('adopted') is True:
            raise ValueError('A secondary reference cannot be adopted from this snapshot')
        excluded.append(reference['id'])
    facts = {}
    if adopted:
        facts['reference-principle'] = ','.join(adopted)
    if excluded:
        facts['excluded-principle'] = ','.join(excluded)
    return {
        'facts': facts,
        'original_url': data['original_url'],
        'final_url': data['final_url'],
        'observed_at': data['observed_at'],
        'viewport': data['viewport'],
        'render_status': data['render_status'],
        'reference_complete': reference_complete,
        'observation_limit': data['observation_limit'],
        'cause': data['cause'],
        'principles': data['principles'],
        'references': references,
        'quarantine': _quarantine(path.read_text(encoding='utf-8')),
    }


def design_channel(path, root, expected_version):
    import design_system
    data = _load_json(path)
    compiled = design_system.compile_design(data)
    parent = path.parent
    siblings = {
        'package.json': parent / 'package.json',
        'axes.json': parent / 'axes.json',
        'theme.css': parent / 'theme.css',
        'components.json': parent / 'components.json',
        'runtime.js': parent / 'runtime.js',
    }
    loaded = {}
    for name, sibling in siblings.items():
        relative = sibling.resolve().relative_to(root).as_posix()
        loaded[name] = locate(root, relative)
    package = _load_json(loaded['package.json'])
    version = package.get('version')
    if expected_version is not None and version != expected_version:
        raise ValueError('Design-system package version does not match the pinned fixture')
    if not isinstance(version, str) or not version:
        raise ValueError('Design-system package version is missing')
    axes = _load_json(loaded['axes.json'])
    design_system.attach_declared_axes(compiled['components'], axes.get('components') or {})
    unsupported = axes.get('unsupported')
    if not isinstance(unsupported, list) or not unsupported:
        raise ValueError('Design-system axes must report unsupported axes')
    components = _load_json(loaded['components.json'])
    runtime = loaded['runtime.js'].read_text(encoding='utf-8')
    theme = loaded['theme.css'].read_text(encoding='utf-8')
    brand = compiled['tokens'].get('color.brand', {}).get('value')
    if not isinstance(brand, str) or brand not in theme:
        raise ValueError('theme.css does not consume the compiled brand token')
    for token_name, export_name in RUNTIME_NAMES.items():
        entry = components.get(token_name)
        if not isinstance(entry, dict) or entry.get('runtime') != export_name:
            raise ValueError('Design-system component map does not match the runtime names')
        source = locate(root, entry['source'])
        if export_name not in source.read_text(encoding='utf-8') or f'function {export_name}' not in runtime:
            raise ValueError('Design-system runtime does not expose a declared component')
        if token_name not in compiled['components']:
            raise ValueError('Compiled design system dropped a declared component')
    facts = {'component-set': ','.join(sorted(compiled['components']))}
    gap = compiled['tokens'].get('space.gap')
    if gap:
        facts['surface-gap'] = gap['value']
    if brand:
        facts['brand-token'] = brand
    return {
        'facts': facts,
        'package_version': version,
        'package_name': package.get('name'),
        'unsupported_axes': unsupported,
        'variant_axes': {name: component['variant_axes'] for name, component in compiled['components'].items() if 'variant_axes' in component},
        'components': sorted(compiled['components']),
        'brand_token': brand,
        'tsx_execution': 'not-run',
        'runtime_checked': True,
        'quarantine': _quarantine(runtime),
        'extra_files': [sibling.resolve().relative_to(root).as_posix() for sibling in siblings.values()],
    }


def _brief_channel(path, facts_path):
    text = path.read_text(encoding='utf-8')
    facts = _load_json(facts_path)
    if not facts:
        raise ValueError('Brief facts are empty')
    found = {}
    for key, value in facts.items():
        if not isinstance(key, str) or not isinstance(value, str) or not value or value not in text:
            raise ValueError('Brief fact is not present in the brief')
        found[key] = value
    return {'facts': found, 'quarantine': _quarantine(text)}


def _decisions(authority, channels):
    rules = authority.get('facts')
    if not isinstance(rules, dict) or not rules:
        raise ValueError('Authority facts are missing')
    decisions, blocked = [], []
    for fact, rule in rules.items():
        if not isinstance(rule, dict):
            raise ValueError('Authority rule must be an object')
        priority = rule.get('priority')
        if priority is not None and (not isinstance(priority, list) or not all(isinstance(item, str) for item in priority)):
            raise ValueError('Authority priority must be a source list')
        present = {}
        for source, channel in channels.items():
            if fact in channel['facts']:
                present[source] = channel['facts'][fact]
        if not present:
            continue
        if len(present) > 1 and not priority:
            blocked.append({'fact': fact, 'values': present})
            continue
        winner = None
        if priority:
            for source in priority:
                if source in present:
                    winner = source
                    break
            if winner is None:
                blocked.append({'fact': fact, 'values': present, 'priority': priority})
                continue
        else:
            winner = next(iter(present))
        decisions.append({
            'fact': fact,
            'source': winner,
            'value': present[winner],
            'rejected': {key: value for key, value in present.items() if key != winner},
        })
    return decisions, blocked


def project(root, spec):
    root = _root(root)
    if not isinstance(spec, dict) or spec.get('schema') != SCHEMA:
        raise ValueError('Unknown input-effect schema')
    brief = locate(root, spec.get('brief', ''))
    facts = locate(root, spec.get('facts', ''))
    authority_path = locate(root, spec.get('authority', ''))
    authority = _load_json(authority_path)
    fact_rules = authority.get('facts')
    required_facts = fact_rules if isinstance(fact_rules, dict) else ()
    channels = {'brief': _brief_channel(brief, facts)}
    sources = [
        {'path': spec['brief'], 'sha256': digest(brief.read_bytes())},
        {'path': spec['facts'], 'sha256': digest(facts.read_bytes())},
        {'path': spec['authority'], 'sha256': digest(authority_path.read_bytes())},
    ]
    inputs = spec.get('inputs') or {}
    if not isinstance(inputs, dict) or any(name not in INPUT_NAMES for name in inputs):
        raise ValueError('Unknown input channel')
    if 'html-asset-map' in inputs and 'html' not in inputs:
        raise ValueError('HTML asset map requires an HTML input')
    if 'html' in inputs:
        path = locate(root, inputs['html'])
        asset_map = None
        if 'html-asset-map' in inputs:
            map_path = locate(root, inputs['html-asset-map'])
            asset_map = _load_html_asset_map(map_path, root, path)
            asset_map['used'] = set()
            sources.append({'path': inputs['html-asset-map'], 'sha256': digest(map_path.read_bytes())})
            sources.extend(asset_map['sources'])
        channels['html'] = html_channel(path, root, required_facts=required_facts, asset_map=asset_map)
        sources.append({'path': inputs['html'], 'sha256': digest(path.read_bytes())})
        source_hashes = {item['path']: item['sha256'] for item in sources}
        for asset in channels['html']['assets']:
            relative = asset.get('path')
            if relative and relative not in source_hashes:
                asset_path = locate(root, relative, require_file=False)
                asset_sha256 = digest(asset_path.read_bytes()) if asset_path.is_file() else None
                sources.append({'path': relative, 'sha256': asset_sha256})
                source_hashes[relative] = asset_sha256
            elif relative and source_hashes[relative] is not None:
                asset_path = locate(root, relative, require_file=False)
                if not asset_path.is_file() or digest(asset_path.read_bytes()) != source_hashes[relative]:
                    raise ValueError('HTML asset source hash changed during projection')
    if 'url' in inputs:
        path = locate(root, inputs['url'])
        channels['url'] = url_channel(path)
        sources.append({'path': inputs['url'], 'sha256': digest(path.read_bytes())})
    if 'design-system' in inputs:
        path = locate(root, inputs['design-system'])
        channels['design-system'] = design_channel(path, root, spec.get('expected_package_version'))
        sources.append({'path': inputs['design-system'], 'sha256': digest(path.read_bytes())})
        for relative in channels['design-system']['extra_files']:
            sources.append({'path': relative, 'sha256': digest(locate(root, relative).read_bytes())})
    decisions, blocked = _decisions(authority, channels)
    quarantine = [item for channel in channels.values() for item in channel.get('quarantine', [])]
    for decision in decisions:
        if any(phrase in str(decision['value']) for phrase in quarantine):
            raise ValueError('Material instructions cannot become authority')
    consumption = {}
    for name, channel in channels.items():
        source = next(item for item in sources if name == 'brief' and item['path'] == spec['brief'] or name == 'html' and item['path'] == inputs.get('html') or name == 'url' and item['path'] == inputs.get('url') or name == 'design-system' and item['path'] == inputs.get('design-system'))
        consumption[name] = {'sha256': source['sha256'], 'facts': sorted(channel['facts'])}
    material = {'blocked': blocked, 'consumption': consumption, 'decisions': decisions, 'sources': sources}
    reference_complete = bool(channels.get('url', {}).get('reference_complete', False)) if 'url' in channels else False
    return {
        'schema': RESULT_SCHEMA,
        'status': 'blocked' if blocked else 'projected',
        'visual_quality': 'unverified',
        'decisions': decisions,
        'blocked': blocked,
        'channels': channels,
        'consumption': consumption,
        'digest_material': material,
        'digest': digest(material),
        'sources': sources,
        'quarantine': quarantine,
        'reference_complete': reference_complete,
        'limits': [
            'visual quality is unverified',
            'text extraction and HTTP status are not a browser render',
            'TSX files were not executed',
            'local HTML and CSS dependencies are tracked without executing scripts or resolving external URLs',
            'opt-in HTML asset maps bind captured same-origin response hashes to local files without fetching network resources',
        ],
    }


def freshness(record, root):
    if not isinstance(record, dict) or not isinstance(record.get('sources'), list):
        raise ValueError('Projection record has no source hashes')
    if record.get('schema') not in {RESULT_SCHEMA, *LEGACY_RESULT_SCHEMAS}:
        raise ValueError('Projection record schema is outdated; regenerate the projection before checking freshness')
    changed = []
    for item in record['sources']:
        path = locate(root, item['path'], require_file=False)
        current = digest(path.read_bytes()) if path.is_file() else None
        if current != item.get('sha256'):
            changed.append(item['path'])
    return {'status': 'stale' if changed else 'current', 'changed': changed, 'previous_digest': record.get('digest')}


def write_record(root, record, relative_out):
    root = _root(root)
    if not isinstance(relative_out, str) or not relative_out:
        raise ValueError('Record output must be a relative path')
    parts = PurePosixPath(relative_out).parts
    if not parts or any(part in ('', '.', '..') for part in parts):
        raise ValueError('Record output escapes the fixture root')
    current = root
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink() or not current.is_dir():
            raise ValueError('Record output parent is unsafe')
    target = current / parts[-1]
    if target.exists() or target.is_symlink():
        raise ValueError('Refusing to overwrite an existing record or input')
    source_paths = {item['path'] for item in record.get('sources', [])}
    if relative_out in source_paths:
        raise ValueError('Refusing to overwrite an input')
    if not target.resolve().is_relative_to(root):
        raise ValueError('Record output escapes the fixture root')
    try:
        target.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except BaseException:
        target.unlink(missing_ok=True)  # half a record would refuse the next try
        raise
    return target


def _safe_ref(value):
    if not isinstance(value, str) or not value:
        return ''
    path = value.replace('\\', '/')
    if (path.startswith('/') and not path.startswith('//')) or path.startswith('~') or re.match(r'^[A-Za-z]:/', path):
        return PurePosixPath(path.split('?', 1)[0].split('#', 1)[0]).name
    try:
        parts = urlsplit(value)
        hostname = parts.hostname or ''
        port = parts.port
    except ValueError:
        return ''
    if parts.scheme or parts.netloc:
        host = '[' + hostname + ']' if ':' in hostname else hostname
        if port is not None:
            host += ':' + str(port)
        return urlunsplit((parts.scheme, host, parts.path, '', ''))
    path = parts.path.replace('\\', '/')
    if path.startswith('/') or path.startswith('~') or '/Users/' in path:
        return PurePosixPath(path).name
    return path


def summarize_input_record(record):
    """Hash the private record and return only relative, status-preserving rows."""
    if not isinstance(record, dict) or record.get('schema') not in {RESULT_SCHEMA, *LEGACY_RESULT_SCHEMAS}:
        raise ValueError('Invalid input record')
    channels = record.get('channels')
    assets = channels.get('html', {}).get('assets') if isinstance(channels, dict) else None
    if not isinstance(assets, list):
        raise ValueError('Invalid input record')
    allowed = {'present', '404', 'rejected', 'external-unverified'}
    rows = []
    for asset in assets:
        if not isinstance(asset, dict) or asset.get('status') not in allowed:
            raise ValueError('Invalid input record')
        raw_kind = asset.get('kind')
        kind = raw_kind if isinstance(raw_kind, str) and raw_kind in {'font', 'image', 'stylesheet', 'script', 'file'} else _asset_kind(asset.get('ref', ''))
        shown = _safe_ref(asset.get('ref', ''))
        sources = asset.get('sources', [])
        if not isinstance(sources, list):
            raise ValueError('Invalid asset sources')
        source = ', '.join(dict.fromkeys(filter(None, (_safe_ref(value) for value in [*sources, asset.get('source', '')]))))
        rows.append({
            'ref': shown,
            'kind': kind,
            'status': asset['status'],
            'source': source,
            'digest': digest(canonical({'kind': kind, 'ref': shown, 'source': source, 'status': asset['status']}).encode())[:12],
        })
    payload = canonical(record).encode()
    return {'sha256': digest(payload), 'summary': rows, 'bytes': payload}
