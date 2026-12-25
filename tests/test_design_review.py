"""Synthetic local evidence validates the gate, never proves a real visual review/generation."""
import base64
import copy
import hashlib
import importlib.util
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
import design_review
import asset_batch
import check_project
import prepare_design_review
import skill_dependencies


def png(width, height, color):
    def chunk(kind, raw):
        return struct.pack('>I', len(raw)) + kind + raw + struct.pack('>I', zlib.crc32(kind + raw) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress((b'\0' + bytes(color) * width) * height)) + chunk(b'IEND', b''))


GENERATED_ROOT = design_review.generated_artifact_root


class DesignReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.paths = {identity: skill_dependencies.resolve_skill(identity) for identity in design_review.SKILLS}
        managed = patch.object(design_review, 'generated_artifact_root', return_value=self.base / 'generated')
        managed.start()
        self.addCleanup(managed.stop)
        (self.base / 'app.html').write_text('<main id="hero"><h1 id="title">Real target text with specific hierarchy</h1></main>')
        (self.base / 'font-first.md').write_text('Compared two rendered font candidates before the target UI authoring stage.')
        self.artifacts = [self.pin('app.html')]
        self.hashes = {p['path']: p['sha256'] for p in self.artifacts}
        for name, width, color in [('font-desktop', 1200, (1, 2, 3)), ('font-mobile', 390, (2, 3, 4)),
                                   ('before', 1200, (5, 6, 7)), ('final-desktop', 1200, (8, 9, 10)), ('final-mobile', 390, (11, 12, 13))]:
            (self.base / (name + '.png')).write_bytes(png(width, 600, color))
        self.sample = 'Actual title and body specimen uses the selected target language.'
        desktop, mobile = self.capture('final-desktop', 1200, final=True), self.capture('final-mobile', 390, final=True)
        self.receipt = {'schema': 'draftmaru-design-review-v1', 'artifacts': self.artifacts,
            'skills': [{'id': identity, **design_review.skill_dependencies.source_record(identity), 'source_scope': 'plugin',
                        'application': {'target': 'app.html', 'decision': 'Use the actual target hierarchy and type rhythm to govern the final responsive composition.',
                                        'phases': ['before-authoring', 'after-critique']}} for identity, path in self.paths.items()],
            'font_selection': {'sequence': 1, 'sample_text': self.sample,
                'candidates': [{'family': 'Candidate A', 'script': 'latin'}, {'family': 'Candidate B', 'script': 'latin'}],
                'chosen': [{'role': 'heading', 'family': 'Candidate A', 'reason': 'The open counters and width support the actual title at mobile width.'}],
                'decision': self.pin('font-first.md'), 'specimens': [self.capture('font-desktop', 1200), self.capture('font-mobile', 390)]},
            'authoring': {'sequence': 2}, 'critique': {'sequence': 3, 'reviewer': 'explicit synthetic test reviewer',
                'findings': [{'id': 'type', 'dimension': 'typography', 'target': 'app.html', 'locator': '#title',
                              'observation': '#title has crowded lines in the recorded initial desktop composition.',
                              'fix': 'Reduce title scale and increase line-height to preserve the actual title rhythm.',
                              'before_value': '64px/1', 'after_value': '52px/1.12', 'status': 'fixed',
                              'before': self.pin('before.png'), 'after': self.pin('final-desktop.png')},
                             {'id': 'layout', 'dimension': 'composition', 'target': 'app.html', 'locator': '#hero',
                              'observation': '#hero leaves the action disconnected from the principal reading path.',
                              'fix': 'Align the action with the title baseline and reduce the excessive opening gap.',
                              'before_value': 120, 'after_value': 64, 'status': 'fixed',
                              'before': self.pin('before.png'), 'after': self.pin('final-desktop.png')}],
                'confirmation': {'sequence': 4, 'captures': [desktop, mobile]}}}
        self.declaration = {'operation': 'create', 'target_kind': 'website', 'receipt': 'review.json'}

    def pin(self, name):
        path = Path(name) if Path(name).is_absolute() else self.base / name
        return {'path': str(name), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}

    def capture(self, name, width, final=False):
        item = dict(self.pin(name + '.png'), viewport='desktop' if width >= 1000 else 'mobile', width=width, height=600,
                    tool='stagehand', target='http://127.0.0.1:1234/specimen' if not final else 'http://127.0.0.1:1234/',
                    observed_at='2026-11-09T02:00:00Z')
        if final:
            item['artifact_hashes'] = self.hashes
        else:
            item.update(text=self.sample, fonts=[{'family': 'Candidate A', 'loaded': True}, {'family': 'Candidate B', 'loaded': True}])
        return item

    def evaluate(self, receipt=None, declaration=None, request=''):
        (self.base / 'review.json').write_text(json.dumps(receipt if receipt is not None else self.receipt))
        return design_review.evaluate(self.base, declaration if declaration is not None else self.declaration, request_text=request, inspection=True)

    def test_current_concrete_evidence_passes_but_never_claims_skill_or_platform_attestation(self):
        result = self.evaluate()
        self.assertTrue(result['passed'], result['errors'])
        self.assertIn('do not prove', result['evidence_boundary'])
        self.assertIn(str((self.base / 'app.html').resolve()), result['pinned_files'])

    def test_missing_font_only_fake_generic_and_stale_evidence_fail(self):
        mutations = [lambda r: r.clear(), lambda r: r.pop('critique'),
                     lambda r: r['font_selection'].pop('specimens'),
                     lambda r: r['skills'].clear(),
                     lambda r: r['critique']['findings'][0].update(observation='Looks good.'),
                     lambda r: r['critique']['findings'][0].update(locator='#invented'),
                     lambda r: r['critique']['findings'][0].update(after_value='64px/1'),
                     lambda r: r['critique']['confirmation']['captures'][0].update(artifact_hashes={})]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                receipt = copy.deepcopy(self.receipt)
                mutation(receipt)
                self.assertFalse(self.evaluate(receipt)['passed'])
        self.assertFalse(design_review.evaluate(self.base, None, inspection=True)['passed'])
        (self.base / 'app.html').write_text('changed current artifact')
        self.assertFalse(self.evaluate()['passed'])

    def test_managed_skill_receipts_reject_forgery_and_do_not_infer_music_skill(self):
        result = self.evaluate(declaration=dict(self.declaration, music_directed=True),
                               request='A 128 BPM rhythm game with dance motion')
        self.assertTrue(result['passed'], result['errors'])
        for change in (
            lambda skill: skill.update(source='../../.agents/skills/impeccable/SKILL.md'),
            lambda skill: skill.update(source_scope='global'),
            lambda skill: skill.update(sha256='0' * 64),
        ):
            receipt = copy.deepcopy(self.receipt)
            change(receipt['skills'][0])
            self.assertFalse(self.evaluate(receipt, request='A 128 BPM rhythm game with dance motion')['passed'])
        receipt = copy.deepcopy(self.receipt)
        receipt['skills'] = [skill for skill in receipt['skills'] if skill['id'] != 'impeccable']
        result = self.evaluate(receipt, declaration=dict(self.declaration, target_kind='game-campaign'),
                               request='A 128 BPM rhythm game with dance motion')
        self.assertTrue(any('actual Impeccable and design-taste-frontend' in error for error in result['errors']))
        self.assertFalse(any('taste' in error.lower() and 'skill' in error.lower() for error in result['errors']))

    def test_korean_requires_target_script_specimens_not_latin_only(self):
        self.assertFalse(self.evaluate(request='한국어 캠페인을 처음부터 제작한다.')['passed'])
        receipt = copy.deepcopy(self.receipt)
        receipt['font_selection']['sample_text'] = '오늘의 이야기를 실제 한국어 제목과 본문으로 비교합니다.'
        for specimen in receipt['font_selection']['specimens']:
            specimen['text'] = receipt['font_selection']['sample_text']
        self.assertTrue(self.evaluate(receipt, request='한국어 웹을 제작한다.')['passed'])

    def clean_checks(self, game=False):
        criteria = ['typography', 'composition', 'desktop', 'mobile', 'click_area']
        if game:
            criteria += ['focal_crop', 'heading_treatment', 'control_treatment']
        return [{'criterion': criterion, 'target': 'app.html', 'locator': '#title',
                 'observation': '#title keeps the recorded type measure and visible reading hierarchy.',
                 'observed_value': {'line_count': 2, 'clipping': False}, 'status': 'pass',
                 'capture': 'final-mobile.png' if criterion == 'mobile' else 'final-desktop.png'} for criterion in criteria]

    def test_substantiated_clean_review_and_explicit_project_root(self):
        receipt = copy.deepcopy(self.receipt)
        receipt['critique']['findings'] = []
        receipt['critique']['checks'] = self.clean_checks()
        self.assertTrue(self.evaluate(receipt)['passed'])
        receipt['critique']['checks'][0]['observation'] = 'All checks passed'
        self.assertFalse(self.evaluate(receipt)['passed'])
        (self.base / 'handoff').mkdir()
        (self.base / 'review.json').write_text(json.dumps(self.receipt))
        declaration = dict(self.declaration, project_root='..', receipt='../review.json')
        result = design_review.evaluate(self.base / 'handoff', declaration, inspection=True)
        self.assertTrue(result['passed'], result['errors'])

    def test_default_frontend_creation_blocks_missing_entire_review_and_inspection_never_claims_design(self):
        import shutil
        project = self.base / 'project'
        shutil.copytree(ROOT / 'tests/fixtures/local_project', project)
        output = self.base / 'creation'
        import design_directions
        with self.assertRaises(design_directions.SelectionRequired):
            check_project.init_project(project / 'brief.md', project / 'graph.json', project / 'bindings.json', output)
        self.assertFalse(output.exists())
        output = self.base / 'inspection'
        status = check_project.init_project(project / 'brief.md', project / 'graph.json', project / 'bindings.json', output, intent='inspect')
        self.assertEqual(status, 0)
        self.assertEqual(json.loads((output / 'summary.json').read_text())['design_completion'], 'not-claimed')
        data = {'nodes': [{'type': 'code', 'source': 'api.py'}]}
        self.assertFalse(design_review.frontend(data, {'authorities': {'implementation': 'api.py'}}))

    def add_asset(self):
        (self.base / 'concept.md').write_text('One frozen original game concept shared by every production role.')
        (self.base / 'reference.png').write_bytes(png(40, 40, (90, 80, 70)))
        (self.base / 'original.png').write_bytes(png(80, 80, (20, 30, 40)))
        (self.base / 'generated').mkdir()
        (self.base / 'generated/explicit-synthetic-fixture.png').write_bytes((self.base / 'original.png').read_bytes())
        (self.base / 'logo.png').write_bytes((self.base / 'original.png').read_bytes())
        batch = {'schema': 'draftmaru-asset-batch-v1', 'batch_id': 'fixture-v1', 'game_id': 'fixture',
                 'concept': dict(self.pin('concept.md'), id='fixture', version='1'),
                 'references': [self.pin('reference.png')], 'roles': [{'id': 'brand', 'kind': 'logo'}]}
        (self.base / 'batch.json').write_text(json.dumps(batch))
        self.receipt['asset_batch'] = self.pin('batch.json')
        self.receipt['assets'] = [{'role_id': 'brand', 'batch_id': 'fixture-v1', 'source': self.pin('original.png'),
            'generation': {'tool': 'image_gen.imagegen', 'tool_call_id': 'explicit-synthetic-fixture', 'evidence': {}},
            'derivative': dict(self.pin('logo.png'), operations=[]),
            'usage': [{'target': 'app.html', 'locator': '#logo', 'visible': True, 'capture': 'final-desktop.png', 'bounds': [0, 0, 80, 80], 'semantic_role': 'brand_mark', 'purpose': 'Identify the project brand in the page header.', 'observation': 'brand is visibly displayed as the generated mark in the final state.', 'source_sha256': self.pin('logo.png')['sha256']}]}]
        html = self.base / 'app.html'
        html.write_text(html.read_text() + '<img id="logo" src="logo.png" alt="Generated brand">')
        self.receipt['artifacts'] = [self.pin('app.html')]
        hashes = {p['path']: p['sha256'] for p in self.receipt['artifacts']}
        for capture in self.receipt['critique']['confirmation']['captures']:
            capture['artifact_hashes'] = hashes
        context = (self.base / 'concept.md').read_text()
        event = {'tool': 'image_gen.imagegen', 'tool_call_id': 'explicit-synthetic-fixture',
                 'input': {'role_ids': ['brand'], 'prompt': context + ' ' + batch['concept']['sha256'] + ' ' + batch['references'][0]['sha256'],
                           'batch_id': 'fixture-v1', 'batch_sha256': self.pin('batch.json')['sha256'],
                           'context_sha256': batch['concept']['sha256'], 'context_text': context,
                           'reference_sha256': [batch['references'][0]['sha256']], 'referenced_image_paths': ['reference.png']},
                 'output': {'image_path': str(self.base / 'generated/explicit-synthetic-fixture.png'), 'sha256': self.pin('original.png')['sha256'], 'mime_type': 'image/png'}}
        (self.base / 'generation.json').write_text(json.dumps(event))
        self.receipt['assets'][0]['generation']['evidence'] = self.pin('generation.json')

    def test_generated_raster_chain_passes_manual_svg_bare_manifest_unused_and_mixed_batch_fail(self):
        self.add_asset()
        self.assertTrue(self.evaluate()['passed'])
        for mutate in (lambda r: r['assets'][0].update(batch_id='other-game'),
                       lambda r: r['assets'][0].update(usage=[]),
                       lambda r: r['assets'][0]['generation'].update(evidence=self.pin('batch.json')),
                       lambda r: r['assets'][0]['usage'][0].update(source_sha256='0' * 64),
                       lambda r: r['assets'].clear()):
            receipt = copy.deepcopy(self.receipt)
            mutate(receipt)
            self.assertFalse(self.evaluate(receipt)['passed'])
        (self.base / 'manual.svg').write_text('<svg><path d="M0 0h20v20z"/></svg>')
        receipt = copy.deepcopy(self.receipt)
        receipt['assets'][0]['source'] = self.pin('manual.svg')
        self.assertFalse(self.evaluate(receipt)['passed'])
        self.assertFalse(self.evaluate(declaration=dict(self.declaration, target_kind='game-campaign', game_id='fixture'))['passed'])

    def test_icons_are_vectors_and_logos_are_generated(self):
        page = (self.base / 'app.html').read_text()
        for mark, refused in (('<button><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 12h16"/></svg>Close icon</button>', None),
                              ('<i class="icon">★</i>', 'font/emoji icon'), ('<svg class="logo"><path d="M0 0h9"/></svg>', 'hand-coded logo')):
            with self.subTest(mark=mark):
                (self.base / 'app.html').write_text(page + mark)
                self.receipt['artifacts'] = [self.pin('app.html')]
                for capture in self.receipt['critique']['confirmation']['captures']:
                    capture['artifact_hashes'] = {'app.html': self.receipt['artifacts'][0]['sha256']}
                result = self.evaluate()
                self.assertEqual(result['passed'], refused is None, result['errors'])
                self.assertIn(refused or '', str(result['errors']))

    @unittest.skipUnless(importlib.util.find_spec('PIL'), 'Pillow required for optional raster transform validation')
    def test_replayed_crop_resize_pixels_and_extra_content_rejection(self):
        from PIL import Image
        self.add_asset()
        image = Image.open(self.base / 'original.png').crop((5, 6, 70, 60)).resize((100, 90), Image.Resampling.LANCZOS).convert('RGBA')
        image.save(self.base / 'logo.png')
        operations = [{'op': 'crop', 'box': [5, 6, 70, 60]}, {'op': 'resize', 'size': [100, 90], 'resample': 'LANCZOS'}, {'op': 'convert', 'mode': 'RGBA'}, {'op': 'format', 'format': 'PNG'}]
        self.receipt['assets'][0]['derivative'] = dict(self.pin('logo.png'), operations=operations)
        self.receipt['assets'][0]['usage'][0]['source_sha256'] = self.pin('logo.png')['sha256']
        self.assertTrue(self.evaluate()['passed'])
        image.putpixel((0, 0), (255, 0, 0, 255))
        image.save(self.base / 'logo.png')
        self.receipt['assets'][0]['derivative'].update(self.pin('logo.png'))
        self.receipt['assets'][0]['usage'][0]['source_sha256'] = self.pin('logo.png')['sha256']
        self.assertFalse(self.evaluate()['passed'])

    def add_game(self):
        """Turn the single logo review into a complete game delivery and return its declaration."""
        self.add_asset()
        kinds = ['logo', 'character', 'key_art', 'section_title', 'button_frame']
        html = self.base / 'app.html'
        html.write_text(html.read_text() + '<div id="chapter-content">Actual content wrapper</div><style>.skin{display:inline-flex;width:max-content;height:auto;border-image:url(logo.png) 8 fill/8px stretch}</style>' +
                        ''.join(f'<div id="slot-{kind}"><img src="logo.png"><span>PLAY</span></div>' for kind in kinds))
        self.receipt['artifacts'] = [self.pin('app.html')]
        hashes = {p['path']: p['sha256'] for p in self.receipt['artifacts']}
        batch = json.loads((self.base / 'batch.json').read_text())
        batch['roles'] = [{'id': kind, 'kind': kind} for kind in kinds]
        (self.base / 'batch.json').write_text(json.dumps(batch))
        self.receipt['asset_batch'] = self.pin('batch.json')
        event = json.loads((self.base / 'generation.json').read_text())
        event['input'].update(batch_sha256=self.pin('batch.json')['sha256'], role_ids=kinds)
        (self.base / 'generation.json').write_text(json.dumps(event))
        original = self.receipt['assets'][0]
        self.receipt['assets'] = []
        for kind in kinds:
            asset = copy.deepcopy(original)
            asset['role_id'] = kind
            asset['generation']['evidence'] = self.pin('generation.json')
            asset['usage'][0].update(semantic_role=kind, purpose='Role-specific generated imagery for its actual semantic function.', locator='#slot-' + kind, observation=kind + ' is actually visible in the recorded product state.', text_mode='live-text', label_text='PLAY')
            self.receipt['assets'].append(asset)
        self.receipt['critique']['findings'] = []
        self.receipt['critique']['checks'] = self.clean_checks(game=True)
        captures = self.receipt['critique']['confirmation']['captures']
        for capture in captures:
            capture['artifact_hashes'] = hashes
        for name, color in [('short-probe', (20, 50, 80)), ('long-probe', (30, 70, 100))]:
            (self.base / (name + '.png')).write_bytes(png(320, 600, color))
            capture = self.capture(name, 320, final=True)
            capture.update(state='responsive-probe', artifact_hashes=hashes)
            captures.append(capture)
        self.receipt['responsive_skins'] = []
        for kind in ('section_title', 'button_frame'):
            observations = []
            for label, width, capture in [('PLAY', 80, 'short-probe.png'), ('PLAY THE NEXT ROUND', 180, 'long-probe.png')]:
                observations.append({'label': label, 'frame': [0, 0, width, 60], 'label_bounds': [10, 10, width - 20, 40],
                    'padding': [10, 10, 10, 10], 'corners': [[8, 8]] * 4, 'viewport_width': 320, 'capture': capture,
                    'source_layout': {'display': 'inline-flex', 'width': 'max-content', 'height': 'auto', 'border_model': 'nine-slice'}})
            evidence = {'surface': 'web', 'locator': '#slot-' + kind, 'observations': observations}
            if kind == 'section_title':
                evidence['title_for'] = '#chapter-content'
                for observation in observations:
                    observation.update(content_bounds=[0, 80, 300, 100], next_bounds=[0, 200, 300, 100])
            (self.base / (kind + '-probe.json')).write_text(json.dumps(evidence))
            self.receipt['responsive_skins'].append(dict(evidence, role_id=kind, target='app.html', model='nine-slice',
                source=self.pin('app.html'), evidence=self.pin(kind + '-probe.json')))
        return dict(self.declaration, target_kind='game-campaign', game_id='fixture')

    def test_game_skins_need_real_text_growth_corners_padding_and_visible_product_usage(self):
        declaration = self.add_game()
        result = self.evaluate(declaration=declaration)
        self.assertTrue(result['passed'], result['errors'])
        for field, value in [('frame', [0, 0, 80, 60]), ('corners', [[12, 12]] * 4), ('label_bounds', [10, 10, 300, 40]),
                             ('source_layout', {'width': '200px'})]:
            receipt = copy.deepcopy(self.receipt)
            skin = receipt['responsive_skins'][0]
            skin['observations'][1][field] = value
            evidence_path = self.base / 'bad-probe.json'
            evidence_path.write_text(json.dumps({k: skin[k] for k in ('surface', 'locator', 'observations', 'title_for') if k in skin}))
            skin['evidence'] = self.pin('bad-probe.json')
            self.assertFalse(self.evaluate(receipt, declaration=declaration)['passed'])
        receipt = copy.deepcopy(self.receipt)
        receipt['assets'][0]['usage'][0]['capture'] = 'long-probe.png'
        self.assertFalse(self.evaluate(receipt, declaration=declaration)['passed'])

    def assertBlocked(self, message, receipt=None, declaration=None, **options):
        result = self.evaluate(receipt, declaration, **options)
        self.assertFalse(result['passed'])
        self.assertEqual(result['status'], 'blocked')
        self.assertIn(message, result['errors'][0])

    def write_skin(self, receipt, index, name, **changes):
        """Save changed measurements with their evidence file, as a new measuring run would."""
        skin = receipt['responsive_skins'][index]
        skin.update(changes)
        (self.base / name).write_text(json.dumps({key: skin[key] for key in ('surface', 'locator', 'observations', 'title_for') if key in skin}))
        skin['evidence'] = self.pin(name)

    def test_project_root_must_contain_the_bindings(self):
        for root in ('absent', 'inner'):
            (self.base / 'inner').mkdir(exist_ok=True)
            result = design_review.evaluate(self.base, dict(self.declaration, project_root=root), inspection=True)
            self.assertEqual((result['status'], result['errors']), ('blocked', ['explicit project_root must contain the bindings directory']))

    def test_product_ui_needs_a_bounded_taste_scope_and_japanese_needs_its_own_specimen(self):
        declaration = dict(self.declaration, target_kind='product-ui')
        self.assertBlocked('record bounded applicability', declaration=declaration)
        for skill in self.receipt['skills']:
            skill['scope'] = 'limited-to-applicable-surfaces'
        result = self.evaluate(declaration=declaration)
        self.assertTrue(result['passed'], result['errors'])
        self.assertBlocked('Japanese target requires', request='ノートのページ')

    def test_saved_receipt_with_a_retired_skill_stays_readable_but_does_not_count(self):
        retired = {'id': 'unslop', 'source': 'vendor/skills/unslop/SKILL.md', 'sha256': '0' * 64, 'source_scope': 'plugin'}
        self.receipt['skills'].append(retired)
        result = self.evaluate()
        self.assertTrue(result['passed'], result['errors'])
        self.receipt['skills'][0] = {**self.receipt['skills'][0], 'id': 'other'}
        self.assertBlocked('actual Impeccable and design-taste-frontend source records required')

    def test_jpeg_evidence_is_measured_and_a_broken_one_is_refused(self):
        from PIL import Image
        photo = self.base / 'photo.jpg'
        Image.new('RGB', (1200, 700), (90, 20, 20)).save(photo, comment=b'camera note')
        finding = self.receipt['critique']['findings'][0]
        finding['before'] = self.pin('photo.jpg')
        self.assertTrue(self.evaluate()['passed'])
        capture = self.receipt['font_selection']['specimens'][0]
        capture.update(self.pin('photo.jpg'), width=1200, height=600)
        self.assertBlocked('capture dimensions differ from raster')
        capture.update(height=700)
        self.assertTrue(self.evaluate()['passed'])
        for raw, message in ((b'GIF89a', 'invalid raster image'), (b'\xff\xd8' + b'\x00' * 20 + b'\xff\xd9', 'JPEG dimensions unavailable')):
            photo.write_bytes(raw)
            finding['before'] = self.pin('photo.jpg')
            capture.update(self.pin('photo.jpg'))
            with self.subTest(raw=raw):
                self.assertBlocked(message)

    def test_a_manifest_can_connect_an_asset_only_when_it_is_a_current_artifact(self):
        self.add_asset()
        html = self.base / 'app.html'
        html.write_text(html.read_text().replace('src="logo.png"', 'data-asset="brand"'))
        (self.base / 'assets.json').write_text(json.dumps({'assets': [{'role_id': 'brand', 'path': 'art/logo.png', 'sha256': self.pin('logo.png')['sha256']}]}))

        def receipt(*artifacts, manifest=None):
            changed = copy.deepcopy(self.receipt)
            changed['artifacts'] = [self.pin(name) for name in artifacts]
            for capture in changed['critique']['confirmation']['captures']:
                capture['artifact_hashes'] = {row['path']: row['sha256'] for row in changed['artifacts']}
            if manifest:
                changed['assets'][0]['usage'][0]['manifest'] = self.pin(manifest)
            return changed
        self.assertBlocked('asset not connected to actual target', receipt('app.html', 'assets.json'))
        self.assertBlocked('must be a pinned current visual artifact', receipt('app.html', manifest='assets.json'))
        self.assertTrue(self.evaluate(receipt('app.html', 'assets.json', manifest='assets.json'))['passed'])
        (self.base / 'assets.json').write_text(json.dumps({'roles': [{'id': 'other', 'path': 'art/logo.png', 'sha256': self.pin('logo.png')['sha256']}]}))
        self.assertBlocked('asset not connected to actual target', receipt('app.html', 'assets.json', manifest='assets.json'))

    def test_a_recorded_tool_payload_must_be_the_original_picture(self):
        self.add_asset()
        event = json.loads((self.base / 'generation.json').read_text())
        original = (self.base / 'original.png').read_bytes()
        for payload, passes in ((original, True), (original + b'x', False)):
            event['output']['image_base64'] = base64.b64encode(payload).decode()
            (self.base / 'generation.json').write_text(json.dumps(event))
            self.receipt['assets'][0]['generation']['evidence'] = self.pin('generation.json')
            with self.subTest(passes=passes):
                self.assertEqual(self.evaluate()['passed'], passes)
        self.assertBlocked('recorded tool payload differs from original')

    def test_game_requests_and_shared_frames_need_their_own_decisions(self):
        declaration = self.add_game()
        for request in ('Add an ornament', 'Add a state stamp'):
            self.assertBlocked('required logo/game roles absent from frozen batch', declaration=declaration, request=request)
        frame = next(asset for asset in self.receipt['assets'] if asset['role_id'] == 'button_frame')
        frame['usage'].append(dict(frame['usage'][0], semantic_role='open_settings'))
        self.assertBlocked('explicit reviewed reuse decision', declaration=declaration)
        decision = {'role_id': 'button_frame', 'semantic_roles': ['button_frame', 'open_settings'], 'review_capture': 'final-desktop.png',
                    'rationale': 'Both commands belong to the same quiet secondary level.', 'observation': 'The frame reads the same at both places.'}
        self.receipt['asset_role_decisions'] = [decision]
        self.assertBlocked('reuse observation must identify the actual frame', declaration=declaration)
        decision['observation'] = 'button_frame keeps its corners and padding at both places.'
        result = self.evaluate(declaration=declaration)
        self.assertTrue(result['passed'], result['errors'])

    def test_a_growing_title_must_push_the_content_below_it(self):
        declaration = self.add_game()
        observations = copy.deepcopy(self.receipt['responsive_skins'][0]['observations'])
        observations[1].update(frame=[0, 0, 180, 80], label_bounds=[10, 10, 160, 60])
        self.write_skin(self.receipt, 0, 'fixed-flow.json', observations=observations)
        self.assertBlocked('content/downstream flow stayed fixed', declaration=declaration)
        observations[1].update(content_bounds=[0, 100, 300, 100], next_bounds=[0, 220, 300, 100])
        self.write_skin(self.receipt, 0, 'moved-flow.json', observations=observations)
        result = self.evaluate(declaration=declaration)
        self.assertTrue(result['passed'], result['errors'])

    def test_a_native_delivery_needs_hugging_native_skins(self):
        declaration = self.add_game()
        web = copy.deepcopy(self.receipt['responsive_skins'])
        arguments = dict(request_text='', native_required=True, inspection=True)

        def evaluate():
            (self.base / 'review.json').write_text(json.dumps(self.receipt))
            return design_review.evaluate(self.base, declaration, **arguments)
        self.assertIn('responsive evidence missing', evaluate()['errors'][0])
        for index, layout in ((2, {'layoutMode': 'HORIZONTAL', 'layoutSizingHorizontal': 'HUG', 'layoutSizingVertical': 'HUG'}),
                              (3, {'layoutMode': 'VERTICAL', 'primaryAxisSizingMode': 'AUTO', 'counterAxisSizingMode': 'AUTO'})):
            self.receipt['responsive_skins'].append(copy.deepcopy(web[index - 2]))
            observations = [dict(row, source_layout=layout) for row in web[index - 2]['observations']]
            self.write_skin(self.receipt, index, f'native-{index}.json', surface='figma', observations=observations)
        result = evaluate()
        self.assertTrue(result['passed'], result['errors'])
        self.assertEqual(result['responsive_skin_surfaces'], ['figma', 'web'])
        observations = [dict(row, source_layout={'layoutMode': 'NONE'}) for row in web[0]['observations']]
        self.write_skin(self.receipt, 2, 'fixed-native.json', surface='figma', observations=observations)
        self.assertIn('content-hug layout in both dimensions', evaluate()['errors'][0])

    def test_production_review_needs_the_exact_selected_candidate(self):
        from direction_fixture import selected_direction
        self.add_asset()
        for capture in [*self.receipt['font_selection']['specimens'], *self.receipt['critique']['confirmation']['captures']]:
            capture['tool'] = 'manual-user-capture'

        def evaluate(selection_path):
            (self.base / 'review.json').write_text(json.dumps(self.receipt))
            return design_review.evaluate(self.base, self.declaration, selection_path=selection_path)
        with selected_direction(self.base) as admitted:
            result = evaluate(admitted.selection_path)
            self.assertIn('lacks the exact admitted human choice', result['errors'][0])
            batch = json.loads((self.base / 'batch.json').read_text())
            batch['design_selection'] = {key: result['direction_selection'][key] for key in ('selection_sha256', 'candidate_sha256')}
            (self.base / 'batch.json').write_text(json.dumps(batch))
            event = json.loads((self.base / 'generation.json').read_text())
            event['input']['batch_sha256'] = self.pin('batch.json')['sha256']
            (self.base / 'generation.json').write_text(json.dumps(event))
            self.receipt['asset_batch'] = self.pin('batch.json')
            self.receipt['assets'][0]['generation']['evidence'] = self.pin('generation.json')
            result = evaluate(admitted.selection_path)
            self.assertTrue(result['passed'], result['errors'])
            self.assertTrue(result['production_admitted'])

    def test_generated_originals_come_from_the_codex_folder(self):
        with patch.object(Path, 'home', return_value=self.base):
            self.assertEqual(GENERATED_ROOT(), self.base / '.codex/generated_images')

    def test_command_writes_the_report_and_blocks_creation_without_a_choice(self):
        (self.base / 'review.json').write_text(json.dumps(self.receipt))
        bindings = self.base / 'bindings.json'
        bindings.write_text(json.dumps({'design_review': self.declaration}))

        def command(out, *options, project=self.base):
            return subprocess.run([sys.executable, '-B', str(ROOT / 'tools/design_review.py'), '--project', project, '--bindings', bindings,
                                   '--out', self.base / out, *options], capture_output=True, text=True)
        passed = command('report', '--intent', 'inspect')
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(json.loads(passed.stdout), {'status': 'passed', 'passed': True, 'errors': []})
        self.assertTrue(json.loads((self.base / 'report/design-review.json').read_text())['passed'])
        (self.base / 'other').mkdir()
        for name, options, project, reason in (('created', (), self.base, ''), ('other-report', ('--intent', 'inspect'), self.base / 'other', '--project must contain')):
            with self.subTest(name):
                blocked = command(name, *options, project=project)
                self.assertEqual((blocked.returncode, blocked.stdout), (1, ''))
                self.assertIn(reason, json.loads(blocked.stderr)['blocked_reason'])
                self.assertFalse((self.base / name).exists())
        (self.base / 'app.html').write_text('changed')
        failed = command('stale', '--intent', 'inspect')
        self.assertEqual((failed.returncode, json.loads(failed.stdout)['passed']), (1, False))
        self.assertIn('hash mismatch', json.loads((self.base / 'stale/design-review.json').read_text())['errors'][0])

    def test_prepare_profile_pins_actual_observations_and_preserves_missing_evidence_as_blocked(self):
        (self.base / 'applications.json').write_text(json.dumps({s['id']: s['application'] for s in self.receipt['skills']}))
        (self.base / 'font.json').write_text(json.dumps(self.receipt['font_selection']))
        (self.base / 'critique.json').write_text(json.dumps(self.receipt['critique']))
        prepared = prepare_design_review.prepare(self.base, self.base / 'prepared', ['app.html'],
            applications=self.base / 'applications.json', font=self.base / 'font.json', critique=self.base / 'critique.json')
        declaration = json.loads(Path(prepared['declaration']).read_text())['design_review']
        result = design_review.evaluate(self.base, declaration, inspection=True)
        self.assertTrue(result['passed'], result['errors'])
        prepared_skills = json.loads(Path(prepared['receipt']).read_text())['skills']
        self.assertEqual({skill['id'] for skill in prepared_skills}, design_review.SKILLS)
        for skill in prepared_skills:
            self.assertEqual(skill['source_scope'], 'plugin')
            self.assertFalse(Path(skill['source']).is_absolute())
        with patch.object(Path, 'write_text', side_effect=OSError(28, 'No space left on device')), self.assertRaisesRegex(OSError, 'No space left'):
            prepare_design_review.prepare(self.base, self.base / 'pending', ['app.html'])
        pending = prepare_design_review.prepare(self.base, self.base / 'pending', ['app.html'])
        declaration = json.loads(Path(pending['declaration']).read_text())['design_review']
        self.assertFalse(design_review.evaluate(self.base, declaration, inspection=True)['passed'])
        self.assertEqual(pending['status'], 'prepared-not-reviewed')
        bad = copy.deepcopy(self.receipt['font_selection'])
        bad['decision']['sha256'] = '0' * 64
        (self.base / 'bad-font.json').write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, 'mismatched original'):
            prepare_design_review.prepare(self.base, self.base / 'bad-prepared', ['app.html'], font=self.base / 'bad-font.json')

    def test_game_prepare_has_only_required_bundled_skills(self):
        prepared = prepare_design_review.prepare(self.base, self.base / 'game-prepared', ['app.html'],
            target_kind='game-campaign', game_id='synthetic-game')
        receipt = json.loads(Path(prepared['receipt']).read_text())
        self.assertEqual({skill['id'] for skill in receipt['skills']}, design_review.SKILLS)
        self.assertNotIn('music_directed', json.loads(Path(prepared['declaration']).read_text())['design_review'])

    def test_prepare_refuses_evidence_it_cannot_pin(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            foreign = Path(elsewhere) / 'foreign.html'
            foreign.write_text('<main>Other project</main>')
            for name, message, call in (
                    ('game', 'actual --game-id', dict(target_kind='game-campaign')),
                    ('no-artifact', 'Select actual current', dict(artifacts=[])),
                    ('missing', 'existing file inside project', dict(artifacts=['absent.html'])),
                    ('foreign', 'existing file inside project', dict(artifacts=[str(foreign)]))):
                with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                    options = {'artifacts': ['app.html'], **call}
                    prepare_design_review.prepare(self.base, self.base / name, **options)
                self.assertFalse((self.base / name).exists())
            with self.assertRaisesRegex(ValueError, 'inside the selected project'):
                prepare_design_review.prepare(self.base, Path(elsewhere) / 'out', ['app.html'])

    def test_prepare_measures_captures_and_rebases_assets_from_their_own_folder(self):
        from PIL import Image
        delivery = self.base / 'delivery'
        delivery.mkdir()
        Image.new('RGB', (30, 40), 'red').save(delivery / 'phone.jpg')
        (delivery / 'logo.png').write_bytes(png(8, 8, (1, 2, 3)))
        (self.base / 'one.json').write_text(json.dumps({'path': 'delivery/phone.jpg', 'viewport': 'mobile', 'width': 1}))
        (self.base / 'many.json').write_text(json.dumps([{'path': 'app.html', 'note': ['kept']}]))
        (delivery / 'assets.json').write_text(json.dumps({'batch': {'path': 'logo.png'},
            'assets': [{'role': 'logo:logo', 'file': {'path': 'logo.png'}, 'generation': {'tool': 'image_gen.imagegen'}}]}))
        prepared = prepare_design_review.prepare(self.base, self.base / 'prepared', ['app.html'], target_kind='product-ui',
            skins=[self.base / 'one.json', self.base / 'many.json'], assets=delivery / 'assets.json', batch_path_base=delivery)
        receipt = json.loads(Path(prepared['receipt']).read_text())
        phone, listed = receipt['responsive_skins']
        self.assertEqual((phone['width'], phone['height'], phone['sha256']), (30, 40, self.pin('delivery/phone.jpg')['sha256']))
        self.assertEqual(listed, {**self.pin('app.html'), 'note': ['kept']})
        self.assertEqual(receipt['asset_batch'], {**self.pin('delivery/logo.png'), 'path_base': 'delivery'})
        self.assertEqual(receipt['assets'][0]['file'], self.pin('delivery/logo.png'))
        self.assertEqual(receipt['assets'][0]['generation']['path_base'], 'delivery')
        self.assertEqual({skill['id'] for skill in receipt['skills'] if skill.get('scope') == 'limited-to-applicable-surfaces'},
                         {'design-taste-frontend'})
        self.assertEqual(json.loads(Path(prepared['declaration']).read_text())['design_review']['target_kind'], 'product-ui')

    def test_prepare_command_reports_one_line(self):
        command = [sys.executable, '-B', str(ROOT / 'tools/prepare_design_review.py'), '--project', self.base, '--artifact', 'app.html',
                   '--out', self.base / 'cli']
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'prepared-not-reviewed')
        again = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual((again.returncode, again.stdout, again.stderr.count('\n')), (1, '', 1))
        self.assertIn('File exists', again.stderr)

    def test_asset_batch_freezes_context_and_complete_inventory_before_generation(self):
        (self.base / 'concept.md').write_text('Exact common game context before any role production.')
        (self.base / 'reference.png').write_bytes(png(20, 20, (1, 2, 3)))
        roles = [kind + ':' + kind for kind in ('logo', 'character', 'key_art', 'section_title', 'button_frame')]
        out = self.base / 'production'
        from direction_fixture import selected_direction
        from workflow import State
        with selected_direction(self.base) as admitted:
            result = asset_batch.freeze(self.base / 'concept.md', [self.base / 'reference.png'], roles, out,
                                        batch_id='v1', game_id='game', concept_id='concept', version='1', selection_path=admitted.selection_path)
            self.assertEqual(result['workflow_state'], State.BATCH_FROZEN.value)
            packet = json.loads((out / 'generation-requests.json').read_text())
            self.assertEqual(len(packet['requests']), len(roles))
            for request in packet['requests']:
                self.assertEqual(request['tool'], 'image_gen.imagegen')
                self.assertEqual(request['evidence_input']['batch_sha256'], result['batch_sha256'])
            with self.assertRaisesRegex(ValueError, 'editable vectors'):
                asset_batch.freeze(self.base / 'concept.md', [self.base / 'reference.png'], [*roles, 'navigate:icon'], self.base / 'with-icon',
                                   batch_id='v2', game_id='game', concept_id='concept', version='1', selection_path=admitted.selection_path)
                self.assertIn((self.base / 'concept.md').read_text(), request['args']['prompt'])
            self.assertIn((self.base / 'concept.md').read_text(), (out / 'shared-prompt.txt').read_text())
            with self.assertRaises(FileExistsError):
                asset_batch.freeze(self.base / 'concept.md', [self.base / 'reference.png'], roles, out,
                                   batch_id='v1', game_id='game', concept_id='concept', version='1', selection_path=admitted.selection_path)


if __name__ == '__main__':
    unittest.main()
