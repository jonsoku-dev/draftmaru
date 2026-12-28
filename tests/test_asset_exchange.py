"""Exercise the local CLI through the real workspace control store with synthetic native bytes."""
import base64
from concurrent.futures import ThreadPoolExecutor
import contextlib
import copy
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import asset_exchange
import asset_exchange_io as asset_io
import figma_control as control
import figma_workspace as workspace
import schema_ids
import web_design_media
from web_design_source import bind_screens

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60" viewBox="0 0 80 60"><path d="M0 0H80V60H0Z" fill="#123456"/></svg>'
OTHER = SVG.replace(b'#123456', b'#345678')


def png():
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    header = struct.pack('>IIBBBBB', 3, 2, 8, 0, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(b'\0' * 8)) + chunk(b'IEND', b''))


def pdf(page=b'/MediaBox [10 5 90 65]', pages=b''):
    raw = b'%PDF-1.4\n'
    offsets = [0]
    for index, obj in enumerate((b'<< /Type /Catalog /Pages 2 0 R >>',
                b'<< /Type /Pages /Count 1 /Kids [3 0 R] ' + pages + b' >>',
                b'<< /Type /Page /Parent 2 0 R ' + page + b' >>'), 1):
        offsets.append(len(raw))
        raw += f'{index} 0 obj\n'.encode() + obj + b'\nendobj\n'
    xref = len(raw)
    raw += b'xref\n0 4\n0000000000 65535 f \n'
    for offset in offsets[1:]:
        raw += f'{offset:010d} 00000 n \n'.encode()
    return raw + f'trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()


class AssetBytes(unittest.TestCase):
    def test_dimensions_come_from_the_output_formats(self):
        jpeg = (ROOT / 'tests/fixtures/photo.jpg').read_bytes()
        for label, data, expected in [
            ('SVG', SVG, (80, 60, 'px')), ('PNG', png(), (3, 2, 'px')),
            ('JPG', jpeg, (40, 30, 'px')), ('PDF', pdf(), (80, 60, 'pt')),
        ]:
            with self.subTest(label=label):
                self.assertEqual(tuple(asset_io.measure(data, label).values()), expected)
                with self.assertRaises(ValueError):
                    asset_io.measure(data[:len(data)//2], label)

    def test_a_pdf_page_takes_its_boxes_and_rotation_from_the_page_tree(self):
        for page, pages, expected in ((b'', b'/MediaBox [0 0 30 20]', (30, 20, 'pt')), (b'/MediaBox [0 0 30 20]', b'/CropBox [0 0 10 5]', (10, 5, 'pt')),
                                      (b'/MediaBox [0 0 30 20]', b'/MediaBox [0 0 1 1] /Rotate 0', (30, 20, 'pt'))):
            with self.subTest(page=page, pages=pages):
                self.assertEqual(tuple(asset_io.measure(pdf(page, pages), 'PDF').values()), expected)
        for page, pages in ((b'/MediaBox [0 0 30 20]', b'/Rotate 90'), (b'', b'')):
            with self.subTest(page=page, pages=pages), self.assertRaisesRegex(ValueError, 'Unsupported PDF'):
                asset_io.measure(pdf(page, pages), 'PDF')

    def test_native_style_svg_preserves_local_clip_gradient_mask_and_blur(self):
        raw = b'''<?xml version="1.0" encoding="UTF-8"?>
<svg viewBox="0 0 80 60" xmlns="http://www.w3.org/2000/svg" fill="none">
  <g clip-path="url(#clip0)" filter="url(#filter0)" mask="url(#mask0)">
    <path d="M0 0H80V60H0Z" fill="url(#paint0)" stroke-linejoin="round"/>
  </g>
  <defs>
    <clipPath id="clip0"><rect width="80" height="60" fill="white"/></clipPath>
    <mask id="mask0" style="mask-type:alpha" maskUnits="userSpaceOnUse" x="0" y="0" width="80" height="60">
      <path d="M0 0H80V60H0Z" fill="#D9D9D9"/>
    </mask>
    <linearGradient id="paint0" x1="0" y1="0" x2="80" y2="60" gradientUnits="userSpaceOnUse">
      <stop stop-color="#123456"/><stop offset="1" stop-color="#654321"/>
    </linearGradient>
    <filter id="filter0" x="0" y="0" width="80" height="60" color-interpolation-filters="sRGB">
      <feGaussianBlur stdDeviation="2"/>
    </filter>
  </defs>
</svg>'''
        self.assertEqual(asset_io.measure(raw, 'SVG'), {'width': 80, 'height': 60, 'unit': 'px'})
        for unsafe in [
            raw.replace(b'url(#paint0)', b'url(https://example.test/image)'),
            raw.replace(b'#paint0', b'#mask0'),
            raw.replace(b'mask-type:alpha', b'mask-type:alpha;fill:red'),
            raw.replace(b'<feGaussianBlur', b'<feImage href="https://example.test/image"'),
            raw.replace(b'<g clip-path=', b'<g onload="alert(1)" clip-path='),
            raw.replace(b'<g clip-path=', b'<script/><g clip-path='),
            b'<!DOCTYPE svg [<!ENTITY nested "1">]>' + SVG,
            b'<?xml-stylesheet type="text/css" href="external.css"?>' + SVG,
        ]:
            with self.subTest(unsafe=unsafe[:100]), self.assertRaises(ValueError):
                asset_io.measure(unsafe, 'SVG')


class AssetExchangeCLI(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.workspace = self.directory / 'workspace'
        self.addCleanup(self.close_metrics_hub)
        assigned = self.directory / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.workspace, assigned)
        self.items = [
            {'node_id': '2:1', 'filename': 'hero.svg', 'format': 'SVG'},
            {'node_id': '2:2', 'filename': 'second.svg', 'format': 'SVG'},
        ]
        self.plan_path = self.directory / 'plan.json'
        self.plan = {'schema': schema_ids.ID['nativeEditPlan'], 'file_key': 'fixturefile', 'page_id': '12:1',
                     'asset_exchange': {'mode': 'export', 'selection': 'current', 'items': self.items}}
        self.plan_path.write_bytes(workspace.encode(self.plan))
        self.plan_sha = workspace.digest(self.plan_path.read_bytes())
        self.task = 'assets'
        self.revision = workspace.prepare(self.workspace, self.task, 'Export fixture assets', 'native-edit',
                                          ['--plan', str(self.plan_path)], project='cards', infer_thread=False)['revision']
        control.enable(self.workspace, 49198)
        self.project = self.directory / 'two-cards'
        (self.project / 'assets').mkdir(parents=True)
        self.a = self.project / 'assets/a.svg'
        self.b = self.project / 'assets/b.svg'
        self.a.write_bytes(OTHER)
        self.b.write_bytes(OTHER)
        self.mapping = {'schema': asset_exchange.CONSUMER_SCHEMA, 'consumers': [
            {'id': 'card-a', 'filename': 'hero.svg', 'path': 'assets/a.svg',
             'baseline_sha256': workspace.digest(OTHER), 'screen': 'card-a', 'license': 'fixture-owned'},
            {'id': 'card-b', 'filename': 'second.svg', 'path': 'assets/b.svg',
             'baseline_sha256': workspace.digest(OTHER), 'reference': 'card-b'},
        ]}
        self.write_mapping()

    def close_metrics_hub(self):
        with control.METRICS_HUBS_LOCK:
            hub = control.METRICS_HUBS.pop(str(self.workspace.resolve()), None)
        if hub is not None:
            try:
                hub.flush_all()
            finally:
                hub.close()

    def write_mapping(self):
        (self.project / 'cards.json').write_bytes(workspace.encode(self.mapping))

    def readback(self):
        rows = [{**item, 'status': 'ok', 'bytes_base64': base64.b64encode(SVG).decode(),
                 'layer_size': {'width': 25, 'height': 35},
                 'metadata': {'main_component': {'id': '9:8'}, 'image_refs': []}} for item in self.items]
        return {'schema': schema_ids.ID['assetReadback'], 'mode': 'export', 'fileKey': 'fixturefile', 'pageId': '12:1',
                'plan_sha256': self.plan_sha, 'items': rows,
                'native_edit': {'applied': False, 'operation': 'read', 'plan_sha256': self.plan_sha}}

    def finish(self, readback=None, fenced=False):
        request = control.enqueue(self.workspace, self.task, 'read', 'fixturefile', '12:1', self.revision, 60)
        claim = control.poll(self.workspace, {'session_id': 'test-session', 'file_key': 'fixturefile',
                                               'page_id': '12:1',
                                     'runtime': workspace.current(self.workspace)['runtime']})['operation']
        payload = {field: claim[field] for field in asset_exchange.CLAIM_FIELDS}
        payload.update(status='ok', readback_json=json.dumps(readback or self.readback()) + '\n')
        if fenced:
            generation = workspace.current(self.workspace)['runtime']['generation']
            payload['change_fence'] = {'scope': {'file_key': 'fixturefile', 'page_id': '12:1',
                                                 'session_id': 'test-session', 'generation': generation},
                                       'cursor': {'epoch': 'a' * 32, 'seq': 7}}
        self.assertTrue(control.result(self.workspace, payload)['accepted'])
        return request['id']

    def cli(self, command, operation_id, *args, page_id='12:1'):
        return subprocess.run(
            [sys.executable, '-B', str(ROOT / 'tools/asset_exchange.py'), command,
             '--workspace', str(self.workspace), '--operation-id', operation_id, '--task', self.task,
             '--file-key', 'fixturefile', '--page-id', page_id, '--expected-revision', self.revision, *args],
            capture_output=True, text=True, check=False, timeout=20)

    def selections(self, *keys):
        return ['--project', str(self.project), '--mapping', 'cards.json',
                *(arg for key in keys for arg in ('--select', key))]

    def capture_inputs(self):
        capture_dir = self.project / 'prior'
        capture_dir.mkdir()
        index = capture_dir / 'media-index.json'
        graph = capture_dir / 'graph.json'
        capture = capture_dir / 'capture.json'
        raw = png()
        digest = workspace.digest(raw)
        target = 'https://cdn.example.test/secret-path/pixel.png?signature=secret-token'
        capture.write_bytes(workspace.encode({
            'origin': 'https://example.test', 'pathname': '/', 'observedAt': '2026-11-30T00:00:00Z',
            'extent': 'document', 'viewport': {'width': 300, 'height': 200},
            'screen': {'id': 'WEB-card', 'type': 'screen', 'title': 'Card', 'status': 'observed',
                       'layout': {'width': 300, 'height': 200}, 'elements': []},
            'images': [{'id': 'photo', 'path': [], 'requestTarget': target, 'position': 0, 'paint': {},
                        'box': {'x': 0, 'y': 0, 'width': 20, 'height': 20}}],
        }))
        with patch.object(web_design_media, '_fetch', return_value={
            'status': 'available', 'fetchUrl': target, 'fetchStatus': 200, 'mimeType': 'image/png',
            'sha256': digest, 'sourceSha256': digest, 'sourceBytes': None, 'bytes': raw, 'filename': digest + '.png',
        }):
            web_design_media.collect([], capture_dir / 'media', index, captures=[capture])
        bind_screens([capture], 'fixture', 'Fixture', graph, index)
        self.mapping['capture_index'] = {
            'path': 'prior/media-index.json', 'sha256': workspace.digest(index.read_bytes()),
        }
        self.mapping['graph'] = {'path': 'prior/graph.json', 'sha256': workspace.digest(graph.read_bytes())}
        path = f'prior/media/{digest}.png'
        self.mapping['consumers'][0].update(screen='WEB-card', reference='OBS-WEB-card',
                                           source_asset={'path': path, 'sha256': digest})
        self.mapping['consumers'][1].pop('reference')
        self.write_mapping()
        return index, self.project / path

    def test_capture_source_evidence_in_index_diff_and_preview(self):
        index, media = self.capture_inputs()
        record = json.loads(index.read_bytes())
        record['assets'][0]['license'] = 'unverified claim'
        record['assets'][0]['origin'] = 'https://secret-user:secret-password@example.test/private?secret-query'
        record['assets'].append({'origin': 'https://example.test', 'status': 'unavailable',
                                 'requestTarget': 'https://cdn.example.test/secret-unavailable',
                                 'reason': 'secret-failure'})
        index.write_bytes(workspace.encode(record))
        self.mapping['capture_index']['sha256'] = workspace.digest(index.read_bytes())
        self.write_mapping()
        previous, current = self.finish(), self.finish()
        evidence = {**self.mapping['consumers'][0]['source_asset'],
                    'mimeType': 'image/png', 'mediaKind': 'image', 'license_status': 'unverified',
                    'origins': ['https://cdn.example.test', 'https://example.test'],
                    'screens': ['WEB-card'], 'references': ['OBS-WEB-card']}
        for command, flags in (
            ('index', self.selections()),
            ('diff', [*self.selections(), '--previous-operation-id', previous]),
            ('preview', self.selections('card-a')),
        ):
            with self.subTest(command=command):
                result = self.cli(command, current, *flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn('secret-', result.stdout + result.stderr)
                self.assertNotIn('unverified claim', result.stdout)
                report = json.loads(result.stdout)
                self.assertEqual(report['capture_index'], self.mapping['capture_index'])
                self.assertEqual(report['consumers'][0]['source_evidence'], evidence)
                self.assertNotIn('source_evidence', report['consumers'][1])
                if command != 'index':
                    self.assertEqual(report['comparison'][0]['consumers'][0]['source_evidence'], evidence)
                if command == 'preview':
                    self.assertEqual(report['targets'][0]['source_evidence'], evidence)
        for removed, expected in (
            ('capture_index', evidence),
            ('graph', {**evidence, 'screens': [], 'references': []}),
        ):
            saved = self.mapping.pop(removed)
            self.write_mapping()
            result = self.cli('index', current, *self.selections())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['consumers'][0]['source_evidence'], expected)
            self.mapping[removed] = saved
        self.assertEqual(workspace.digest(media.read_bytes()), evidence['sha256'])
        self.assertEqual((self.a.read_bytes(), self.b.read_bytes()), (OTHER, OTHER))

    def test_capture_sources_reject_tampering_conflicts_and_path_escape(self):
        index, media = self.capture_inputs()
        operation = self.finish()
        selected = self.selections('card-a')
        preview = self.cli('preview', operation, *selected)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        reviewed = json.loads(preview.stdout)['reviewed_sha256']
        original = index.read_bytes()
        index.write_bytes(original + b' ')
        rejected = self.cli('apply', operation, *selected, '--reviewed-sha256', reviewed)
        self.assertIn('Capture index changed', rejected.stderr)
        self.assertEqual((self.a.read_bytes(), self.b.read_bytes()), (OTHER, OTHER))
        asset = json.loads(original)['assets'][0]
        for update, error in (
            ({'status': 'unavailable'}, 'must match pinned capture media'),
            ({'path': '../outside.png'}, 'without traversal'),
            ({'path': str(self.directory / 'outside.png')}, 'without traversal'),
            ({'sha256': '0' * 64}, 'Conflicting media pins'),
            ({'fetchUrl': 'https://cdn.example.test/a?signature=secret-redirect'}, 'exact successful media request'),
        ):
            with self.subTest(update=update):
                graph_pin = self.mapping.pop('graph') if update.get('status') == 'unavailable' else None
                index.write_bytes(workspace.encode({'schema': 'draftmaru-pinned-media-v1',
                                                    'assets': [{**asset, **update}]}))
                self.mapping['capture_index']['sha256'] = workspace.digest(index.read_bytes())
                self.write_mapping()
                rejected = self.cli('index', operation, *self.selections())
                self.assertEqual(rejected.returncode, 2, rejected.stdout)
                self.assertIn(error, rejected.stderr)
                self.assertNotIn('secret-', rejected.stdout + rejected.stderr)
                if graph_pin:
                    self.mapping['graph'] = graph_pin
        index.write_bytes(original)
        self.mapping['capture_index']['sha256'] = workspace.digest(original)
        self.write_mapping()
        raw = media.read_bytes()
        media.write_bytes(raw + b'changed')
        rejected = self.cli('preview', operation, *selected)
        self.assertIn('differ from their SHA-256 pin', rejected.stderr)
        outside = self.directory / 'outside.png'
        outside.write_bytes(raw)
        media.unlink()
        media.symlink_to(outside)
        rejected = self.cli('preview', operation, *selected)
        self.assertEqual(rejected.returncode, 2, rejected.stdout)
        self.assertEqual(outside.read_bytes(), raw)

    def test_comparison_detects_boolean_value_change_with_same_override_fields(self):
        before = self.readback()
        metadata = before['items'][0]['metadata']
        metadata.update(component_properties={'Show Icon#1:1': {'type': 'BOOLEAN', 'value': False}},
                        overrides=[{'id': '2:1', 'overriddenFields': ['componentProperties']}])
        previous = self.finish(before)
        metadata['component_properties']['Show Icon#1:1']['value'] = True
        diff = self.cli('diff', self.finish(before), *self.selections(), '--previous-operation-id', previous)
        self.assertEqual(diff.returncode, 0, diff.stderr)
        hero, neighbor = json.loads(diff.stdout)['comparison']
        self.assertEqual(hero['status'], 'changed')
        self.assertEqual([key for key, changed in hero['changed'].items() if changed], ['component_properties'])
        self.assertIs(hero['changed']['overrides'], False)
        self.assertIs(hero['changed']['visual_bytes'], False)
        self.assertEqual([row['metadata']['component_properties']['Show Icon#1:1']['value']
                          for row in (hero['old'], hero['new'])], [False, True])
        self.assertEqual(neighbor['status'], 'unchanged')
        self.assertEqual(neighbor['old'], neighbor['new'])

    def test_cli_saves_previews_selectively_applies_retries_and_serializes_writers(self):
        operation = self.finish()
        output = self.directory / 'saved'
        output.mkdir()
        for expected in ('written', 'unchanged'):
            saved = self.cli('save', operation, '--out', str(output))
            self.assertEqual(saved.returncode, 0, saved.stderr)
            self.assertEqual(json.loads(saved.stdout)['targets'][0]['status'], expected)
            self.assertEqual((output / 'hero.svg').read_bytes(), SVG)
        selected = self.selections('card-a')
        diff = self.cli('diff', self.finish(), *selected, '--previous-operation-id', operation)
        self.assertEqual(diff.returncode, 0, diff.stderr)
        preview = self.cli('preview', operation, *selected)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        report = json.loads(preview.stdout)
        self.assertEqual(report['targets'][0]['status'], 'ready')
        self.assertEqual(report['items'][0]['output_size'], {'width': 80, 'height': 60, 'unit': 'px'})
        self.assertEqual(report['items'][0]['layer_size'], {'width': 25, 'height': 35})
        self.assertEqual(self.a.read_bytes(), OTHER)
        self.assertEqual(self.b.read_bytes(), OTHER)
        self.assertEqual(json.loads(diff.stdout)['targets'][0]['desired_sha256'], workspace.digest(SVG))
        reviewed = ['--reviewed-sha256', report['reviewed_sha256']]
        refused = self.cli('apply', operation, *self.selections('card-b'), *reviewed)
        self.assertEqual(refused.returncode, 2, refused.stdout)
        self.assertEqual(self.b.read_bytes(), OTHER)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(self.cli, 'apply', operation, *selected, *reviewed) for _ in range(2)]
            outputs = [result.result() for result in results]
        self.assertEqual([process.returncode for process in outputs], [0, 0],
                         [process.stderr for process in outputs])
        self.assertEqual({json.loads(process.stdout)['targets'][0]['status'] for process in outputs},
                         {'written', 'unchanged'})
        self.assertEqual(self.a.read_bytes(), SVG)
        self.assertEqual(self.b.read_bytes(), OTHER)

    def test_two_signed_revisions_compare_replacements_and_rebaseline_selected_cards(self):
        before = self.readback()
        metadata = before['items'][0]['metadata']
        metadata.update(main_component={'id': '9:8', 'key': 'old-key'},
                        variant_properties={'Size': 'Small'}, overrides=[],
                        explicit_variable_modes={}, resolved_variable_modes={'theme': 'light'},
                        image_refs=[{'node_id': '2:1', 'field': 'fills', 'index': 0, 'image_hash': 'old'}],
                        image_refs_complete=True)
        previous = self.finish(before)
        previous_flags = ['--previous-operation-id', previous, '--previous-task', self.task,
                          '--previous-revision', self.revision]
        selected = self.selections('card-a')
        initial = self.cli('preview', previous, *selected)
        self.assertEqual(initial.returncode, 0, initial.stderr)
        applied = self.cli('apply', previous, *selected,
                           '--reviewed-sha256', json.loads(initial.stdout)['reviewed_sha256'])
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(self.a.read_bytes(), SVG)
        self.assertEqual(self.b.read_bytes(), OTHER)

        self.task = 'assets-next'
        self.items = [
            {'node_id': '3:1', 'filename': 'hero.svg', 'format': 'SVG'},
            {'node_id': '2:2', 'filename': 'replacement.svg', 'format': 'SVG'},
        ]
        next_plan = self.directory / 'next-plan.json'
        self.plan['asset_exchange']['items'] = self.items
        next_plan.write_bytes(workspace.encode(self.plan))
        self.plan_sha = workspace.digest(next_plan.read_bytes())
        self.revision = workspace.prepare(self.workspace, self.task, 'Export updated assets', 'native-edit',
                                          ['--plan', str(next_plan)], project='cards', infer_thread=False)['revision']
        after = self.readback()
        after['items'][0]['bytes_base64'] = base64.b64encode(OTHER.replace(b'#345678', b'#abcdef')).decode()
        after['items'][0]['metadata'] = {
            **metadata, 'main_component': {'id': '9:8', 'key': 'new-key'},
            'variant_properties': {'Size': 'Large'}, 'overrides': [{'id': '3:1', 'overriddenFields': ['fills']}],
            'explicit_variable_modes': {'theme': 'dark'}, 'resolved_variable_modes': {'theme': 'dark'},
            'image_refs': [], 'unavailable_fields': ['resolved_variable_modes'],
        }
        current = self.finish(after)
        same_receipt = self.cli('diff', current, *self.selections(), '--previous-operation-id', current)
        self.assertIn('distinct operation IDs', same_receipt.stderr)
        diff = self.cli('diff', current, *self.selections(), *previous_flags)
        self.assertEqual(diff.returncode, 0, diff.stderr)
        report = json.loads(diff.stdout)
        self.assertEqual(report['previous_source']['operation_id'], previous)
        rows = {row['filename']: row for row in report['comparison']}
        hero = rows['hero.svg']
        self.assertEqual(hero['status'], 'changed')
        self.assertEqual([hero['old']['node_id'], hero['new']['node_id']], ['2:1', '3:1'])
        for field in ('node_id', 'main_component_key', 'visual_bytes', 'image_refs',
                      'variant_properties', 'overrides', 'explicit_variable_modes'):
            self.assertIs(hero['changed'][field], True, field)
        self.assertIsNone(hero['changed']['resolved_variable_modes'])
        self.assertIn('resolved_variable_modes', hero['unavailable']['new'])
        self.assertEqual(hero['consumers'], self.mapping['consumers'][:1])
        self.assertEqual(rows['second.svg']['status'], 'removed')
        self.assertEqual(rows['second.svg']['consumers'], self.mapping['consumers'][1:])
        self.assertIsNone(rows['second.svg']['new'])
        self.assertEqual(rows['replacement.svg']['status'], 'new')
        self.assertIsNone(rows['replacement.svg']['old'])

        mismatch = self.cli('preview', current, *selected, *previous_flags)
        self.assertEqual(mismatch.returncode, 2, mismatch.stderr)
        self.assertEqual(json.loads(mismatch.stdout)['targets'][0]['status'], 'conflict')
        update = [*selected, *previous_flags, '--rebaseline', 'card-a']
        preview = self.cli('preview', current, *update)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        target = json.loads(preview.stdout)['targets'][0]
        self.assertEqual(target['baseline_sha256'], workspace.digest(SVG))
        reviewed = ['--reviewed-sha256', json.loads(preview.stdout)['reviewed_sha256']]
        # The unchanged mapping still names second.svg, which this export lacks; only the review SHA may refuse.
        wrong_review = self.cli('apply', current, *selected, *reviewed)
        self.assertEqual(wrong_review.returncode, 2, wrong_review.stdout)
        self.assertIn('Apply requires the preview SHA', wrong_review.stderr)
        self.assertEqual(self.a.read_bytes(), SVG)
        self.a.write_bytes(b'custom edit')
        conflict = self.cli('apply', current, *update, *reviewed)
        self.assertEqual(conflict.returncode, 2, conflict.stderr)
        refused = json.loads(conflict.stdout)['targets'][0]
        self.assertEqual((refused['status'], refused['reason'], refused['after_sha256']),
                         ('conflict', 'Target bytes differ from the reviewed baseline', workspace.digest(b'custom edit')))
        self.assertEqual(self.a.read_bytes(), b'custom edit')
        self.a.write_bytes(SVG)
        applied = self.cli('apply', current, *update, *reviewed)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        written = json.loads(applied.stdout)['targets'][0]
        self.assertEqual((written['before_sha256'], written['after_sha256'], written['current_sha256']),
                         (workspace.digest(SVG), target['desired_sha256'], target['desired_sha256']))
        self.assertEqual(workspace.digest(self.a.read_bytes()), target['desired_sha256'])
        self.assertEqual(self.b.read_bytes(), OTHER)

        old_readback = self.workspace / '.control/readbacks' / (previous + '.json')
        old_readback.write_bytes(old_readback.read_bytes() + b' ')
        rejected = self.cli('preview', current, *update)
        self.assertIn('accepted control result', rejected.stderr)

    def test_comparison_rejects_different_signed_project_in_same_file_and_page(self):
        previous_task, previous_revision, previous = self.task, self.revision, self.finish()
        self.task = 'another-project'
        self.revision = workspace.prepare(self.workspace, self.task, 'Export another project', 'native-edit',
                                          ['--plan', str(self.plan_path)], project='other', infer_thread=False)['revision']
        result = self.cli('diff', self.finish(), *self.selections(), '--previous-operation-id', previous,
                          '--previous-task', previous_task, '--previous-revision', previous_revision)
        self.assertIn('outside the signed project scope', result.stderr)

    def test_export_of_a_page_that_the_plugin_watches_is_accepted(self):
        result = self.cli('index', self.finish(fenced=True))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_partial_failure_preserves_manual_changes_and_gates_bad_native_bytes(self):
        native = self.readback()
        native['items'][1]['bytes_base64'] = base64.b64encode(SVG.replace(b'<path', b'<script')).decode()
        operation = self.finish(native)
        selected = self.selections('card-a', 'card-b')
        preview = self.cli('preview', operation, *selected)
        report = json.loads(preview.stdout)
        self.assertEqual(preview.returncode, 2, preview.stderr)
        self.assertEqual(report['items'][1]['stage'], 'validate-bytes')
        self.assertEqual([row['status'] for row in report['targets']], ['ready', 'error'])
        self.assertEqual({key: report['targets'][1][key] for key in ('stage', 'reason')},
                         {key: report['items'][1][key] for key in ('stage', 'reason')})
        self.assertEqual(report['summary']['targets'],
                         {'total': 2, 'succeeded': 1, 'conflict': 0, 'error': 1, 'outcome': 'partial'})
        self.assertEqual(report['summary']['items']['outcome'], 'partial')
        indexed = self.cli('index', operation)
        self.assertEqual(indexed.returncode, 0, indexed.stderr)
        self.assertEqual(json.loads(indexed.stdout)['summary']['items'],
                         {'total': 2, 'ok': 1, 'error': 1, 'outcome': 'partial'})
        self.a.write_bytes(b'manual edit')
        applied = self.cli('apply', operation, *selected, '--reviewed-sha256', report['reviewed_sha256'])
        self.assertEqual(applied.returncode, 2, applied.stderr)
        self.assertEqual([row['status'] for row in json.loads(applied.stdout)['targets']], ['conflict', 'error'])
        self.assertEqual(self.a.read_bytes(), b'manual edit')
        self.assertEqual(self.b.read_bytes(), OTHER)
        self.a.write_bytes(OTHER)
        applied = self.cli('apply', operation, *selected, '--reviewed-sha256', report['reviewed_sha256'])
        self.assertEqual(applied.returncode, 2, applied.stderr)
        self.assertEqual([row['status'] for row in json.loads(applied.stdout)['targets']], ['written', 'error'])
        self.assertEqual(self.a.read_bytes(), SVG)

    def test_subset_export_keeps_the_full_mapping_checked_and_only_needs_selected_input(self):
        self.task, self.items = 'hero-only', self.items[:1]
        self.plan['asset_exchange']['items'] = self.items
        plan = self.directory / 'hero-only.json'
        plan.write_bytes(workspace.encode(self.plan))
        self.plan_sha = workspace.digest(plan.read_bytes())
        self.revision = workspace.prepare(self.workspace, self.task, 'Export one asset', 'native-edit',
                                          ['--plan', str(plan)], project='cards', infer_thread=False)['revision']
        operation = self.finish()
        preview = self.cli('preview', operation, *self.selections('card-a'))
        self.assertEqual(preview.returncode, 0, preview.stderr)
        report = json.loads(preview.stdout)
        self.assertEqual(report['summary']['inputs'], {'total': 2, 'available': 1, 'error': 0, 'absent': 1})
        absent = self.cli('preview', operation, *self.selections('card-a', 'card-b'))
        self.assertEqual(absent.returncode, 2, absent.stderr)
        missing = json.loads(absent.stdout)['targets'][1]
        self.assertEqual((missing['status'], missing['stage']), ('error', 'select-input'))
        for update, error in (({'path': '../b.svg'}, 'without traversal'),
                              ({'path': 'assets/b.png'}, 'matching its format'),
                              ({'filename': 'second'}, 'matching its format')):
            with self.subTest(update=update):
                self.mapping['consumers'][1].update(update)
                self.write_mapping()
                rejected = self.cli('preview', operation, *self.selections('card-a'))
                self.assertEqual(rejected.returncode, 2, rejected.stdout)
                self.assertIn(error, rejected.stderr)
                self.mapping['consumers'][1].update(filename='second.svg', path='assets/b.svg')
        self.assertEqual((self.a.read_bytes(), self.b.read_bytes()), (OTHER, OTHER))

    def test_hard_linked_target_conflicts_with_its_reason(self):
        operation = self.finish()
        linked = self.project / 'linked.svg'
        linked.hardlink_to(self.a)
        preview = self.cli('preview', operation, *self.selections('card-a'))
        self.assertEqual(preview.returncode, 2, preview.stderr)
        target = json.loads(preview.stdout)['targets'][0]
        self.assertEqual(target['status'], 'conflict')
        self.assertIn('2 hard links', target['reason'])
        self.assertEqual((linked.read_bytes(), self.a.read_bytes()), (OTHER, OTHER))

    def test_rejects_forged_scope_readback_and_changed_plan(self):
        operation = self.finish()
        self.assertEqual(self.cli('index', operation, page_id='12:2').returncode, 2)
        self.assertEqual(self.cli('index', '0' * 32).returncode, 2)
        directory = self.workspace / '.control'
        receipt = directory / 'receipts' / (operation + '.json')
        moved = directory / 'receipt.saved'
        receipt.rename(moved)
        self.assertEqual(self.cli('index', operation).returncode, 2)
        moved.rename(receipt)
        raw_path = directory / 'readbacks' / (operation + '.json')
        original = raw_path.read_bytes()
        raw_path.write_bytes(original + b' ')
        tampered = self.cli('index', operation)
        self.assertEqual(tampered.returncode, 2)
        self.assertIn('accepted control result', tampered.stderr)
        raw_path.write_bytes(original)
        bad = self.readback()
        bad['items'][0]['node_id'] = '5:5'
        mismatched = self.cli('index', self.finish(bad))
        self.assertIn('signed item', mismatched.stderr)
        self.plan_path.write_bytes(self.plan_path.read_bytes() + b' ')
        stale = self.cli('index', operation)
        self.assertIn('changed', stale.stderr)

    def test_rejects_path_escape_symlink_directory_and_changed_mapping(self):
        operation = self.finish()
        selected = self.selections('card-a')
        preview = self.cli('preview', operation, *selected)
        reviewed = ['--reviewed-sha256', json.loads(preview.stdout)['reviewed_sha256']]
        self.mapping['consumers'][0]['path'] = '../outside.svg'
        self.write_mapping()
        self.assertEqual(self.cli('apply', operation, *selected, *reviewed).returncode, 2)
        self.mapping['consumers'][0]['path'] = 'assets/a.svg'
        self.mapping['consumers'][0]['license'] = 'changed mapping'
        self.write_mapping()
        self.assertIn('exact receipt', self.cli('apply', operation, *selected, *reviewed).stderr)
        outside = self.directory / 'outside.svg'
        outside.write_bytes(OTHER)
        self.a.unlink()
        self.a.symlink_to(outside)
        symlink = self.cli('preview', operation, *selected)
        self.assertEqual(symlink.returncode, 2, symlink.stderr)
        self.assertEqual(json.loads(symlink.stdout)['targets'][0]['status'], 'error')
        self.assertEqual(outside.read_bytes(), OTHER)
        link = self.directory / 'linked-project'
        link.symlink_to(self.project, target_is_directory=True)
        self.assertEqual(self.cli('save', operation, '--out', str(link)).returncode, 2)

    def test_pinned_graph_inventory_and_absent_baseline(self):
        operation = self.finish()
        graph = self.project / 'graph.json'
        graph.write_bytes(workspace.encode({'version': 1, 'nodes': [
            {'type': 'screen', 'id': 'card-a', 'title': 'Card A', 'status': 'planned'},
            {'type': 'reference', 'id': 'card-b', 'title': 'Card B reference', 'status': 'planned'},
        ], 'edges': []}))
        self.mapping['graph'] = {'path': 'graph.json', 'sha256': workspace.digest(graph.read_bytes())}
        self.mapping['consumers'][0]['baseline_sha256'] = None
        self.write_mapping()
        self.a.unlink()
        index = self.cli('index', operation, '--project', str(self.project), '--mapping', 'cards.json')
        self.assertEqual(index.returncode, 0, index.stderr)
        self.assertEqual(json.loads(index.stdout)['graph'], self.mapping['graph'])
        self.assertEqual(json.loads(index.stdout)['consumers'][0]['license'], 'fixture-owned')
        self.mapping['consumers'][0]['screen'] = 'card-b'
        self.write_mapping()
        invalid = self.cli('index', operation, '--project', str(self.project), '--mapping', 'cards.json')
        self.assertIn('must name a graph screen node', invalid.stderr)
        self.mapping['consumers'][0]['screen'] = 'card-a'
        self.write_mapping()
        selected = self.selections('card-a')
        preview = self.cli('preview', operation, *selected)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        reviewed = ['--reviewed-sha256', json.loads(preview.stdout)['reviewed_sha256']]
        self.a.write_bytes(b'manually added')
        blocked = self.cli('apply', operation, *selected, *reviewed)
        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        self.assertEqual(json.loads(blocked.stdout)['targets'][0]['status'], 'conflict')
        self.a.unlink()
        written = self.cli('apply', operation, *selected, *reviewed)
        self.assertEqual(written.returncode, 0, written.stderr)
        self.assertEqual(self.a.read_bytes(), SVG)
        graph.write_bytes(graph.read_bytes() + b' ')
        broken = self.cli('apply', operation, *selected, *reviewed)
        self.assertIn('Canonical graph changed', broken.stderr)

    def run_main(self, command, operation_id, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = asset_exchange.main([command, '--workspace', str(self.workspace), '--operation-id', operation_id, '--task', self.task, '--file-key', 'fixturefile',
                                            '--page-id', '12:1', '--expected-revision', self.revision, *args])
            except SystemExit as exit_:
                code = exit_.code
        return code, stdout.getvalue(), stderr.getvalue()

    def assert_mapping_refused(self, operation, cases, repin=()):
        """Change one input, expect the refusal, and restore the project files."""
        saved = copy.deepcopy(self.mapping), {path: path.read_bytes() for path in self.project.rglob('*') if path.is_file()}
        for message, change in cases:
            with self.subTest(message=message):
                change(self.mapping)
                for name in repin:
                    if isinstance(self.mapping.get(name), dict):
                        self.mapping[name]['sha256'] = workspace.digest((self.project / self.mapping[name]['path']).read_bytes())
                self.write_mapping()
                code, _, stderr = self.run_main('index', operation, *self.selections())
                self.assertEqual(code, 2)
                self.assertIn(message, stderr)
                self.mapping = copy.deepcopy(saved[0])
                for path, raw in saved[1].items():
                    path.write_bytes(raw)

    def test_mapping_rows_need_unique_bounded_destinations(self):
        operation = self.finish()

        def row(**fields):
            return lambda mapping: mapping['consumers'][0].update(fields)

        def graph(raw):
            def change(mapping):
                (self.project / 'graph.json').write_bytes(raw)
                mapping['graph'] = {'path': 'graph.json', 'sha256': workspace.digest(raw)}
            return change
        self.assert_mapping_refused(operation, (
            ('bounded asset consumer mapping', lambda m: m.update(consumers=[])), ('Consumer rows require', row(extra=1)), ('Invalid consumer identity', row(id='../a')), ('Invalid consumer identity', row(baseline_sha256='x')),
            ('destinations must be unique', row(path='assets/B.svg')), ('require bounded text', row(license='')), ('Expected a project-relative path and SHA-256 pin', lambda m: m.update(graph={'path': 'graph.json'})),
            ('capture index pin', lambda m: m.update(capture_index=None)), ('Invalid canonical graph JSON', graph(b'{')), ('Invalid canonical graph', graph(b'{"version": 1, "nodes": {}, "edges": []}'))))
        for args, message in ((('--project', str(self.project)), '--project and --mapping are required together'),):
            self.assertIn(message, self.run_main('index', operation, *args)[2])
        self.assertIn('distinct known consumer IDs', self.run_main('preview', operation, *self.selections('card-a', 'card-a'))[2])
        self.assertIn('--rebaseline require --previous-operation-id', self.run_main('preview', operation, *self.selections('card-a'), '--rebaseline', 'card-a')[2])
        previous = self.finish()
        compare = (*self.selections('card-a'), '--previous-operation-id', previous)
        self.assertIn('distinct selected consumer IDs', self.run_main('preview', operation, *compare, '--rebaseline', 'card-b')[2])
        failed = self.readback()
        failed['items'][0] = {**self.items[0], 'status': 'error', 'stage': 'export', 'reason': 'hidden layer'}
        self.assertIn('validated bytes in both exports for hero.svg', self.run_main('preview', self.finish(failed), *compare, '--rebaseline', 'card-a')[2])

    def test_captured_media_needs_a_consistent_index_and_graph(self):
        index, media = self.capture_inputs()
        operation = self.finish()
        graph = self.project / 'prior/graph.json'

        def assets(change):
            def apply(_mapping):
                data = json.loads(index.read_bytes())
                replaced = change(data['assets'])
                index.write_bytes(workspace.encode({**data, **({'assets': replaced} if replaced is not None else {})}))
            return apply

        def asset(**fields):
            return assets(lambda rows: rows[0].update(fields))

        def node(kind, **fields):
            def apply(_mapping):
                data = json.loads(graph.read_bytes())
                next(row for row in data['nodes'] if row['type'] == kind).update(fields)
                graph.write_bytes(workspace.encode(data))
            return apply
        pin = {'path': f'media/{media.name}', 'sha256': media.stem, 'mimeType': 'image/png'}
        self.assert_mapping_refused(operation, (
            ('Expected a draftmaru-pinned-media-v1 index', assets(lambda rows: {})), ('Invalid capture index record', asset(status='pending')), ('Invalid capture URL', asset(origin='https://example.test/a b')),
            ('Invalid capture URL', asset(origin='https://[example.test')), ('HTTP(S) origin', asset(origin='file:///x')), ('Invalid capture origin port', asset(origin='https://example.test:99999')),
            ('requires a request target', asset(requestTarget='')), ('Duplicate capture index request', assets(lambda rows: rows + rows)), ('local path and SHA-256', asset(sha256='x')),
            ('inconsistent capture media type', asset(mimeType='text/html')), ('Invalid capture media request', asset(requestTarget='https://user@example.test/a.png', fetchUrl='https://user@example.test/a.png')),
            ('Invalid graph capture SHA-256', node('reference', capture_sha256='x')), ('bound_media must be a list', node('reference', bound_media={})), ('media requires a request target', node('reference', bound_media=[{}])),
            ('elements must be a list of objects', node('screen', elements=['x']))), repin=('capture_index', 'graph'))
        self.assert_mapping_refused(operation, (
            ('overlap captured media', lambda m: m['consumers'][1].update(path='prior/media/' + media.name, filename='second.png')),
            ('Conflicting media pins for one local path', node('reference', bound_media=[{**pin, 'mimeType': 'image/jpeg', 'requestTarget': 'https://cdn.example.test/other.jpg'}]))), repin=('graph',))

        def replace_media(mime, raw):
            def apply(mapping):
                media.write_bytes(raw)
                digest = workspace.digest(raw)
                kind = 'video' if mime.startswith('video/') else 'image'
                asset(mimeType=mime, mediaKind=kind, sha256=digest)(mapping)
                mapping.pop('graph')
                mapping['consumers'][0]['source_asset']['sha256'] = digest
            return apply
        self.assert_mapping_refused(operation, (('does not match its SVG type', replace_media('image/svg+xml', b'<p/>')), ('does not match its declared type', replace_media('video/mp4', b'x' * 20)),
                                                ('does not match its declared type', replace_media('image/png', b'text'))), repin=('capture_index',))
        for mime, raw in (('image/svg+xml', SVG), ('video/mp4', b'\0\0\0\x18ftypisom')):
            with self.subTest(mime=mime):
                replace_media(mime, raw)(self.mapping)
                self.mapping['capture_index']['sha256'] = workspace.digest(index.read_bytes())
                self.write_mapping()
                code, stdout, stderr = self.run_main('index', operation, *self.selections())
                self.assertEqual(code, 0, stderr)
                self.assertEqual(json.loads(stdout)['consumers'][0]['source_evidence']['mimeType'], mime)
                self.mapping['graph'] = {}

    def test_native_rows_that_do_not_match_the_signed_export_are_refused(self):
        for message, change in (('scope, operation or plan hash differs', lambda r: r['native_edit'].update(applied=True)), ('rows differ from the signed item sequence', lambda r: r['items'].pop()),
                                ('aggregate base64 bound or has no bytes', lambda r: r['items'][0].pop('bytes_base64'))):
            with self.subTest(message):
                readback = self.readback()
                change(readback)
                self.assertIn(message, self.run_main('index', self.finish(readback))[2])
        operation = self.finish()
        for args, message in (((operation[:-1] + 'G',), 'Exact native control operation ID'), ((operation,), 'without traversal')):
            with self.subTest(message):
                root = self.workspace / '..' / 'workspace' if message == 'without traversal' else self.workspace
                with self.assertRaisesRegex(ValueError, message):
                    asset_exchange.accepted_export(root, args[0], self.task, 'fixturefile', '12:1', self.revision)

    def test_one_malformed_native_row_is_an_error_beside_a_valid_neighbour(self):
        for reason, change in (('Malformed native item failure', lambda row: row.update(status='error', stage='')), ('Noncanonical export byte encoding', lambda row: row.update(bytes_base64='Zh==')),
                               ('Native layer dimensions and metadata required', lambda row: row.update(layer_size={'width': -1, 'height': 1}))):
            with self.subTest(reason):
                readback = self.readback()
                change(readback['items'][0])
                code, stdout, stderr = self.run_main('index', self.finish(readback))
                self.assertEqual(code, 0, stderr)
                report = json.loads(stdout)
                self.assertEqual((report['items'][0]['status'], report['items'][0]['stage'], report['items'][0]['reason']), ('error', 'validate-bytes', reason))
                self.assertEqual((report['items'][1]['status'], report['summary']['items']['outcome']), ('ok', 'partial'))

    def test_comparison_separates_unknown_images_from_detached_components(self):
        before, after = self.readback(), self.readback()
        for readback in (before, after):
            readback['items'][1] = {**self.items[1], 'status': 'error', 'stage': 'export', 'reason': 'hidden layer'}
        after['items'][0]['metadata']['main_component'] = None
        before['items'][0]['metadata']['main_component'] = {'id': '9:8', 'key': 'published'}
        code, stdout, stderr = self.run_main('diff', self.finish(after), *self.selections(), '--previous-operation-id', self.finish(before))
        self.assertEqual(code, 0, stderr)
        hero, second = json.loads(stdout)['comparison']
        self.assertEqual((hero['status'], hero['changed']['main_component_key']), ('changed', True))
        self.assertEqual(second['status'], 'unavailable')
