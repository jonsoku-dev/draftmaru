"""The compiled review, its human instructions, and historical renderer pins."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_draft as draft
from direction_review_surface import REVIEW_SURFACE_VERSION, render_surface
from tests.direction_fixture import selected_direction


class DirectionReviewLocalizationTests(unittest.TestCase):
    def packet(self, locale):
        candidate = {'title': '原文の名前 {title}', 'graph': {'specification_locale': locale}}
        return {'schema': 'figma-flow-native-direction-review-v1', 'scope': 'exploratory-only',
                'production_admitted': False, 'packet_sha256': 'a' * 64, 'layout_sha256': 'b' * 64,
                'prepared_at': 'fixture', 'fileKey': 'fixture', 'assets': {}, 'candidates': [candidate]}

    def test_portable_package_uses_graph_locale_for_page_plugin_name_and_instructions(self):
        for locale, name, guide, button, page in (
                ('en', 'Design direction review', 'Instructions.txt', 'Create review drafts', 'DRAFT'),
                ('ja', 'デザイン案のレビュー', '使い方.txt', 'レビュー用の案を作成', '下書き'),
                (None, '디자인 방향 검토', '사용방법.txt', '검토 시안 만들기', 'DRAFT')):
            with self.subTest(locale=locale), tempfile.TemporaryDirectory() as folder:
                output = Path(folder)
                packet = self.packet(locale)
                packet['importer_sha256'] = draft.review_renderer_hash(draft.read_review_renderer_sources())
                with patch.object(draft, 'make_packet', return_value=packet), patch.object(
                        draft.design_directions, 'admit_native_draft',
                        return_value={'packet_sha256': packet['packet_sha256']}):
                    result = draft.prepare(output / 'directions.json', output, plugin_id='12345')
                manifest = json.loads(Path(result['manifest']).read_bytes())
                self.assertEqual(manifest['name'], 'Figma Flow · ' + name)
                self.assertIn(button, (output / guide).read_text())
                self.assertIn(page + ' · 原文の名前 {title} · aaaaaaaa', (output / 'plugin/ui.html').read_text())
                self.assertEqual(json.loads(Path(result['packet']).read_bytes()), packet)

    def test_compare_page_uses_shared_document_language_with_legacy_fallback_for_mixed_candidates(self):
        packet = self.packet('ja')
        packet['candidates'].append({'title': 'Second', 'graph': {'specification_locale': 'ja'}})
        self.assertEqual(draft.review_page_name(packet), '下書き · デザイン案のレビュー · aaaaaaaa')
        self.assertEqual(draft.review_page_name(packet, localized=False), 'DRAFT · A/B/C 방향 검토 · aaaaaaaa')
        packet['candidates'][1]['graph']['specification_locale'] = 'en'
        self.assertEqual(draft.review_page_name(packet), 'DRAFT · A/B/C 방향 검토 · aaaaaaaa')

    def test_new_portable_review_localizes_fixed_copy_without_changing_author_text_or_packet_hash(self):
        for locale, title, tokens in (('en', 'Compare design directions', 'Proposed tokens'),
                                      ('ja', 'デザイン案を比較', 'トークン案')):
            with self.subTest(locale=locale), tempfile.TemporaryDirectory() as folder:
                graph = {'version': 1, 'specification_locale': locale,
                         'nodes': [{'id': 'S', 'type': 'screen', 'title': '사용자 화면'}], 'edges': []}
                with selected_direction(Path(folder), graph=graph) as review:
                    manifest = json.loads(review.manifest.read_bytes())
                    surface = Path(manifest['review_surface']['path'])
                    html = surface.read_text()
                    self.assertEqual(manifest['review_surface_version'], REVIEW_SURFACE_VERSION)
                    self.assertIn(f'<html lang="{locale}">', html)
                    self.assertIn(f'<h1>{title}</h1>', html)
                    self.assertIn(f'<h3>{tokens}</h3>', html)
                    self.assertIn('An asymmetric reading poster.', html)
                    self.assertEqual(html.count('src="data:image/jpeg;base64,'), 4)
                    self.assertEqual(draft.design_directions.require_selected(review.selection_path)['candidate_id'], 'A')

                    legacy = dict(manifest)
                    del legacy['review_surface_version']
                    older_html = render_surface(legacy, surface.parent)
                    self.assertIn('<html lang="ko">', older_html)
                    self.assertIn('<h1>디자인 시안 비교</h1>', older_html)
                    self.assertEqual(draft.design_directions.review_packet_sha256(legacy),
                                     draft.design_directions.review_packet_sha256(manifest))

    def test_localized_historical_renderer_requires_and_replays_its_exact_catalogue(self):
        bridge = ROOT / 'figma-bridge'
        renderer = (bridge / 'direction_review.js').read_text()
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder)
            sources = {}
            for name in draft.review_renderer_sources(renderer):
                source = archive / name
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_bytes((bridge / name).read_bytes())
                sources[name] = draft.design_directions.pin(source)
            current = self.packet('ja')
            current['importer_sha256'] = draft.canonical_sha({name: pin['sha256'] for name, pin in sources.items()})
            current['instance_sha256'] = draft.canonical_sha({
                'packet': current['packet_sha256'], 'layout': current['layout_sha256'],
                'fileKey': current['fileKey'], 'importer': current['importer_sha256']})
            packet_path = archive / 'packet.json'
            draft.write_json(packet_path, current)
            code_path = archive / 'code.js'
            helpers = '\n'.join((bridge / name).read_text() for name in draft.HELPERS)
            catalog_path = archive / draft.REVIEW_CATALOG
            code_path.write_text(draft.review_plugin_code(json.dumps(current, ensure_ascii=False),
                helpers, renderer, catalog=json.loads(catalog_path.read_bytes())))
            snapshot = {'schema': 'figma-flow-native-renderer-snapshot-v1', 'sources': sources,
                        'packet': draft.design_directions.pin(packet_path), 'code': draft.design_directions.pin(code_path)}
            snapshot_path = archive / 'renderer-snapshot.json'
            draft.write_json(snapshot_path, snapshot)
            fresh = {**copy.deepcopy(current), 'importer_sha256': 'f' * 64, 'instance_sha256': 'e' * 64}
            readback = {'instance_sha256': current['instance_sha256']}
            with patch.object(draft, 'make_packet', return_value=fresh):
                self.assertEqual(draft._attested_review_packet(archive / 'directions.json', readback), current)
                del sources[draft.REVIEW_CATALOG]
                draft.write_json(snapshot_path, snapshot)
                with self.assertRaisesRegex(ValueError, 'Exact historical renderer source set required'):
                    draft._attested_review_packet(archive / 'directions.json', readback)
                catalog_path.write_text(catalog_path.read_text().replace('Design notes', 'Changed in archive'))
                sources[draft.REVIEW_CATALOG] = draft.design_directions.pin(catalog_path)
                draft.write_json(snapshot_path, snapshot)
                with self.assertRaisesRegex(ValueError, 'implementation digest'):
                    draft._attested_review_packet(archive / 'directions.json', readback)


if __name__ == '__main__':
    unittest.main()
