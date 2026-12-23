#!/usr/bin/env python3
"""Opt-in Figma REST lookup for published Design assets and SVG diagnostics."""

if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import http.client
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

if __package__:
    from .runtime_limits import LIMITS
else:
    from runtime_limits import LIMITS


LIBRARY_LIMITS = LIMITS['assetExchange']['library']
API = 'https://api.figma.com'
KINDS = {'component': 'components', 'component_set': 'component_sets'}
DOWNLOAD_HOSTS = frozenset({
    'figma-alpha-api.s3.us-west-2.amazonaws.com',
    's3-alpha.figma.com',
    's3-alpha-sig.figma.com',
})
KEY = re.compile(r'[A-Za-z0-9_-]{1,128}')
NODE = re.compile(r'I?\d{1,15}:\d{1,15}(?:;\d{1,15}:\d{1,15}){0,3}', re.ASCII)
MAX_RESPONSE_BYTES = LIBRARY_LIMITS['maxResponseBytes']
TIMEOUT_SECONDS = 10
MAX_LIBRARIES = 8


class Failure(Exception):
    def __init__(self, reason, status=None):
        super().__init__(reason)
        self.report = {'status': status, 'reason': reason}


class Parser(argparse.ArgumentParser):
    def error(self, _message):
        raise Failure('invalid_input')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def file_source(value):
    if KEY.fullmatch(value):
        return value, None
    if len(value) > LIBRARY_LIMITS['maxFileSourceChars'] or any(ord(char) <= 32 or ord(char) == 127 for char in value):
        raise Failure('invalid_source')
    try:
        url = urlsplit(value)
        ids = parse_qs(url.query, keep_blank_values=True, max_num_fields=32).get('node-id', [])
    except ValueError:
        raise Failure('invalid_source') from None
    path = re.fullmatch(r'/(?:design|file)/([A-Za-z0-9_-]{1,128})(?:/[^/]+)?/?', url.path)
    if url.scheme != 'https' or url.netloc not in ('www.figma.com', 'figma.com') or not path or len(ids) > 1:
        raise Failure('invalid_source')
    return path.group(1), node_id(ids[0]) if ids else None


def node_id(value):
    normalized = value.replace('-', ':')
    if not NODE.fullmatch(normalized):
        raise Failure('invalid_node_id')
    return normalized


def http_failure(status):
    if type(status) is not int or not 300 <= status <= 599:
        return Failure('invalid_response')
    if 300 <= status < 400:
        return Failure('redirect_blocked', status)
    reason = {400: 'request_rejected', 401: 'unauthorized', 403: 'forbidden',
              404: 'not_found', 429: 'rate_limited'}.get(status, 'http_error')
    return Failure(reason, status)


def fetch(opener, url, headers):
    try:
        with opener.open(Request(url, headers=headers, method='GET'), timeout=TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise http_failure(response.status)
            content = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        error.close()
        raise http_failure(error.code) from None
    except (URLError, OSError, ValueError, http.client.HTTPException):
        raise Failure('transport_error') from None
    if len(content) > MAX_RESPONSE_BYTES:
        raise Failure('response_too_large', 200)
    return content


def api_json(opener, path, token, auth):
    if not token:
        raise Failure('missing_credential')
    if not re.fullmatch(r'[!-~]{1,4096}', token):
        raise Failure('invalid_credential')
    headers = {'Accept': 'application/json'}
    if auth == 'oauth':
        headers['Authorization'] = f'Bearer {token}'
    else:
        headers['X-Figma-Token'] = token
    content = fetch(opener, API + path, headers)
    try:
        value = json.loads(content)
    except (ValueError, RecursionError):
        raise Failure('invalid_response', 200) from None
    if not isinstance(value, dict):
        raise Failure('invalid_response', 200)
    if value.get('error') or value.get('err'):
        error = http_failure(value.get('status'))
        raise error if error.report['status'] is not None else Failure('invalid_response', 200)
    return value


def published_assets(opener, token, auth, file_key, kind):
    collection = KINDS[kind]
    response = api_json(opener, f'/v1/files/{file_key}/{collection}', token, auth)
    metadata = response.get('meta')
    rows = metadata.get(collection) if isinstance(metadata, dict) else None
    if not isinstance(rows, list):
        raise Failure('invalid_response', 200)
    assets = []
    for row in rows:
        if not isinstance(row, dict):
            raise Failure('invalid_response', 200)
        key, node, name = (row.get(field) for field in ('key', 'node_id', 'name'))
        if (row.get('file_key') != file_key or not isinstance(key, str) or not KEY.fullmatch(key)
                or key == file_key or not isinstance(node, str) or not NODE.fullmatch(node)
                or not isinstance(name, str) or not name.strip()):
            raise Failure('invalid_response', 200)
        assets.append({'kind': kind, 'key': key, 'file_key': file_key, 'node_id': node, 'name': name})
    return assets


def resolve(args, opener, token, sources, explicit_node):
    selected_sources = list(enumerate(sources))
    if args.library:
        library, _ = file_source(args.library)
        selected_sources = [(index, source) for index, source in selected_sources if source[0] == library]
        if not selected_sources:
            raise Failure('library_not_selected')
    file_keys = {file_key for file_key, _ in sources}
    for key in (args.key, args.fallback_key):
        if key is not None and (not KEY.fullmatch(key) or key in file_keys or NODE.fullmatch(key.replace('-', ':'))):
            raise Failure('invalid_published_key')
    if args.key and args.fallback_key and args.key != args.fallback_key:
        raise Failure('conflicting_keys')
    if explicit_node and any(linked and linked != explicit_node for _, (_, linked) in selected_sources):
        raise Failure('conflicting_node_ids')

    kinds = (args.kind,) if args.kind else KINDS
    assets, stages = [], []
    unavailable = {'missing_credential', 'unauthorized', 'forbidden', 'not_found', 'rate_limited', 'transport_error'}
    failed = []
    for source_index, (file_key, linked_node) in selected_sources:
        selected_node = explicit_node or linked_node
        for kind in kinds:
            try:
                candidates = published_assets(opener, token, args.auth, file_key, kind)
                assets.extend(asset for asset in candidates
                              if (args.name is None or asset['name'] == args.name)
                              and (args.key is None or asset['key'] == args.key)
                              and (selected_node is None or asset['node_id'] == selected_node))
                report = {'status': 200, 'reason': 'ok'}
            except Failure as error:
                report = error.report
                failed.append(report['reason'])
            stages.append({'source_index': source_index, 'kind': kind, **report})

    result = {'state': 'incomplete' if failed else 'ok' if assets else 'no_matches', 'assets': assets, 'stages': stages}
    if args.fallback_key and not assets and failed and set(failed) <= unavailable:
        result['fallback'] = {'key': args.fallback_key, 'kind': args.kind, 'verified': False}
    return result, 1 if failed or not assets else 0


def download_svg(opener, value):
    if len(value) > LIBRARY_LIMITS['maxDownloadUrlChars'] or any(ord(char) <= 32 or ord(char) >= 127 for char in value):
        raise Failure('download_url_blocked')
    try:
        url = urlsplit(value)
    except ValueError:
        raise Failure('download_url_blocked') from None
    if url.scheme != 'https' or url.netloc not in DOWNLOAD_HOSTS or not url.path or url.fragment or '\\' in value:
        raise Failure('download_url_blocked')
    content = fetch(opener, value, {'Accept': 'image/svg+xml'})
    if not content:
        raise Failure('empty_download', 200)
    if not re.match(rb'(?:\xef\xbb\xbf)?\s*(?:<\?xml\s+[^?]*\?>\s*)?<svg[\s/>]', content):
        raise Failure('unexpected_download', 200)


def diagnose(args, opener, token, file_key, node):
    if not node:
        raise Failure('invalid_node_id')
    query = urlencode({'ids': node})
    stages = {}
    signed_url = None
    for stage, field, path in (
        ('nodes', 'nodes', f'/v1/files/{file_key}/nodes?{query}&depth=1'),
        ('render_url', 'images', f'/v1/images/{file_key}?{query}&format=svg'),
    ):
        try:
            values = api_json(opener, path, token, args.auth).get(field)
            if not isinstance(values, dict) or node not in values:
                raise Failure('invalid_response', 200)
            target = values[node]
            if target is None:
                raise Failure('node_missing' if stage == 'nodes' else 'render_unavailable', 200)
            if stage == 'nodes':
                document = target.get('document') if isinstance(target, dict) else None
                if not isinstance(document, dict) or document.get('id') != node:
                    raise Failure('invalid_response', 200)
            else:
                if not isinstance(target, str) or not target:
                    raise Failure('invalid_response', 200)
                signed_url = target
            stages[stage] = {'status': 200, 'reason': 'ok'}
        except Failure as error:
            stages[stage] = error.report
    if signed_url is None:
        stages['download'] = {'status': None, 'reason': 'skipped'}
    else:
        try:
            download_svg(opener, signed_url)
            stages['download'] = {'status': 200, 'reason': 'ok'}
        except Failure as error:
            stages['download'] = error.report
    return {'stages': stages}, int(any(report['reason'] != 'ok' for report in stages.values()))


def main(argv=None):
    parser = Parser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    lookup = commands.add_parser('resolve', help='List or filter published assets (library_content:read)')
    lookup.add_argument('source', nargs='+', metavar='FILE_KEY_OR_FIGMA_URL')
    lookup.add_argument('--library', metavar='FILE_KEY_OR_FIGMA_URL', help='Select one of the supplied library files')
    lookup.add_argument('--name', help='Exact, case-sensitive asset name')
    lookup.add_argument('--kind', choices=(*KINDS, 'component-set'))
    lookup.add_argument('--key', help='Exact published asset key')
    lookup.add_argument('--fallback-key', help='Exact operator-provided key to return unverified if lookup is unavailable')
    diagnostic = commands.add_parser('diagnose', help='Check nodes, SVG render issuance and download (file_content:read)')
    diagnostic.add_argument('source', metavar='FILE_KEY_OR_FIGMA_URL')
    for command in (lookup, diagnostic):
        command.add_argument('--node-id', help='Exact node ID, or use node-id from the URL')
        command.add_argument('--auth', choices=('pat', 'oauth'), default='pat', help='FIGMA_TOKEN credential type (default: pat)')

    try:
        args = parser.parse_args(argv)
        explicit_node = node_id(args.node_id) if args.node_id is not None else None
        token = os.environ.get('FIGMA_TOKEN')
        opener = build_opener(ProxyHandler({}), NoRedirect())
        if args.command == 'diagnose':
            file_key, linked_node = file_source(args.source)
            if explicit_node and linked_node and explicit_node != linked_node:
                raise Failure('conflicting_node_ids')
            result, code = diagnose(args, opener, token, file_key, explicit_node or linked_node)
        else:
            if len(args.source) > MAX_LIBRARIES:
                raise Failure('too_many_libraries')
            sources = [file_source(value) for value in args.source]
            if len({file_key for file_key, _ in sources}) != len(sources):
                raise Failure('duplicate_library')
            if args.kind == 'component-set':
                args.kind = 'component_set'
            result, code = resolve(args, opener, token, sources, explicit_node)
    except Failure as error:
        result, code = {'error': error.report}, 2
    print(json.dumps(result))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
