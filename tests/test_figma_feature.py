import contextlib
import io
import json
from pathlib import Path
import shlex
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import figma_feature as feature


class FeatureRoutesTests(unittest.TestCase):
    def test_flow_english_and_korean(self):
        for query, expected in [('discover', 'discover'), ('문서 읽기 하고 싶어', 'discover'),
                                ('컴포넌트 속성 만들기', 'components'), ('component properties', 'components')]:
            result = feature.route(query)
            self.assertEqual(result['status'], 'routed')
            self.assertEqual(result['routes'][0]['id'], expected)
            self.assertTrue(result['routes'][0]['next_steps'])
            self.assertTrue(result['routes'][0]['prerequisites'])
            self.assertEqual(result['execution'], 'not-executed')

    def test_sdk_recipe_commands_match_manifest(self):
        manifest = json.loads((Path(__file__).resolve().parents[1] / 'library/figma-recipes/manifest.json').read_text())
        recipes = {row['id']: row for row in manifest['recipes']}
        for row in feature.ROUTES:
            if row['kind'] not in ('sdk-recipe', 'flow-recipe'):
                continue
            recipe = recipes[row['recipe']]
            self.assertEqual(recipe['editorType'], row['editor'])
            steps = row['sdk_fallback']['next_steps'] if row['kind'] == 'flow-recipe' else row['next_steps']
            recipe_command = next(step for step in steps if '--recipe ' + row['recipe'] in step)
            if recipe.get('workspaceMenu'):
                self.assertEqual(row['kind'], 'flow-recipe')
                self.assertIn('--recipe ' + row['recipe'], ' '.join(row['next_steps']))
            else:
                self.assertEqual(row['kind'], 'sdk-recipe')
                if recipe.get('reviewGraph'):
                    self.assertIn('--review-graph', recipe_command)
                if recipe.get('requiresFileKey'):
                    self.assertIn('design_type_review_graph.py --file-key FILE_KEY --page-id PAGE_ID', steps[0])
                    self.assertIn('.draftmaru/type-review-graph.json', recipe_command)
                    self.assertNotIn('--node', recipe_command)
        for query, expected in [('그리드', 'design-grid'),
                                ('smart animate', 'design-motion'), ('motion', 'motion-timeline')]:
            self.assertEqual(feature.route(query)['routes'][0]['id'], expected)
        for query in ('figjam', '피그잼', 'slides', '슬라이드', 'buzz', 'codegen'):
            result = feature.route(query)
            self.assertFalse([row for row in result.get('routes', [])
                              if row['kind'] in ('sdk-recipe', 'flow-recipe', 'widget-project')])
        self.assertTrue(all(row['editorType'] == 'figma' and row.get('mode', 'default') == 'default'
                            for row in recipes.values()))

    def test_scoped_example_tasks_and_component_demo_are_explicit(self):
        rows = [row for row in feature.ROUTES if row['kind'] == 'flow-recipe']
        self.assertEqual({row['id'] for row in rows},
                         {'design-shapes', 'design-grid', 'design-motion', 'design-component-properties'})
        for row in rows:
            self.assertIn('--kind native-edit -- --recipe ' + row['recipe'], row['next_steps'][0])
            self.assertIn('--operation apply --file-key FILE_KEY --page-id PAGE_ID --expected-revision', row['next_steps'][1])
            self.assertNotIn('new page', ' '.join(row['next_steps']))
            self.assertIn('current file and page', ' '.join(row['prerequisites']))
        for query in ('속성', '불리언', '인스턴스 교체', 'visibility', 'component property demo'):
            result = feature.route(query)
            self.assertEqual(result['status'], 'routed')
            self.assertEqual(result['routes'][0]['id'], 'design-component-properties')
        source = feature.route('components')['routes'][0]
        self.assertIn('Source authoring:', ' '.join(source['prerequisites']))
        self.assertIn('figma_bridge.py --input SOURCE_JSON', ' '.join(source['next_steps']))

    def test_rest_export_steps_are_inert_real_cli(self):
        from figma_rest_inventory import load, request_export
        result = request_export(load(), 'getComments', path_values={'file_key': 'file-key'})
        self.assertIn('api.figma.com', json.dumps(result))
        self.assertEqual(feature.route('comments')['routes'][0]['next_steps'][-1],
                         'python3 -B tools/figma_rest_inventory.py curl getComments --path file_key=FILE_KEY')
        self.assertIn('figma_rest_inventory.py', ' '.join(feature.route('rest')['routes'][0]['next_steps']))

    def test_ambiguous_does_not_choose_a_write(self):
        result = feature.route('discover and native edit')
        self.assertEqual(result['status'], 'ambiguous')
        self.assertEqual({row['id'] for row in result['routes']}, {'discover', 'native-edit'})
        self.assertEqual(result['execution'], 'not-executed')

    def test_api_fallback_and_unknown(self):
        result = feature.route('figma.createFrame')
        self.assertEqual(result['status'], 'api-catalog')
        self.assertTrue(any(row['name'] == 'createFrame' for row in result['catalog']['rows']))
        self.assertIn('declarations only', result['prerequisites'][0])
        unknown = feature.route('no_such_figma_feature_12345')
        self.assertEqual(unknown['status'], 'unknown')
        self.assertEqual(unknown['catalog']['rows'], [])
        self.assertEqual(unknown['catalog']['declarations'], [])

    def test_shell_query_is_only_quoted_data(self):
        query = 'missing; $(touch /tmp/should-not-exist)'
        result = feature.route(query, {'members': [], 'declarations': [], 'evidence': 'fixture', 'source': {}})
        self.assertEqual(shlex.split(result['next_steps'][0])[-1], query)

    def test_local_and_native_product_routes(self):
        for query, kind in [('코드 커넥트', 'official-api'), ('라이브러리 발행', 'interactive')]:
            result = feature.route(query)
            self.assertEqual(result['routes'][0]['kind'], kind)
            self.assertEqual(result['runtime_acceptance'], 'unverified')
            self.assertTrue(result['routes'][0]['prerequisites'])

    def test_widget_route_exposes_local_generator_commands(self):
        result = feature.route('widget')
        self.assertEqual(result['status'], 'routed')
        route = result['routes'][0]
        self.assertEqual(route['id'], 'widget')
        self.assertEqual(route['kind'], 'widget-project')
        self.assertIn('Figma Design', ' '.join(route['prerequisites']))
        self.assertEqual(route['next_steps'], [
            'python3 -B tools/figma_widget_project.py init NEW_WIDGET_DIR',
            'npm --prefix NEW_WIDGET_DIR install --ignore-scripts --no-audit --no-fund',
            'python3 -B tools/figma_widget_project.py check NEW_WIDGET_DIR',
            'python3 -B tools/figma_widget_project.py build NEW_WIDGET_DIR',
        ])
        self.assertIn('docs/figma-widget.md', ' '.join(route['prerequisites']))
        self.assertIn('\n'.join(route['next_steps']), (Path(__file__).resolve().parents[1] / 'docs/guide.md').read_text(encoding='utf-8'))

    def test_every_output_uses_local_or_native_routes(self):
        forbidden = ('mcp', 'get_design_context', 'use_figma', 'send_code_to_figma',
                     'upload_assets', 'weave_list_tools', 'weave_run_tool')
        outputs = [feature.route(row['id']) for row in feature.ROUTES]
        outputs.extend(feature.route(query) for query in ['figma.createFrame', 'no_such_figma_feature_12345',
                                                       'discover and native edit'])
        for argv in (['list'], ['route', 'make'], ['route', 'figma.createFrame'],
                     ['route', 'no_such_figma_feature_12345']):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                feature.main(argv)
            outputs.append(json.loads(output.getvalue()))
        for result in outputs:
            text = json.dumps(result).lower()
            for term in forbidden:
                self.assertNotIn(term, text)
            self.assertEqual(result['execution'], 'not-executed')
        for identity in ['make', 'sites', 'weave']:
            self.assertFalse(feature.route(identity)['routes'])
        self.assertIn('credential', ' '.join(feature.route('comments')['routes'][0]['prerequisites']))

    def test_alignment_intent_routes_to_the_observed_surface(self):
        result = feature.route('이 화면 정렬 검사해 줘')
        route = result['routes'][0]
        self.assertEqual(route['id'], 'alignment-audit')
        self.assertEqual(result['execution'], 'not-executed')
        self.assertIn('relay_alignment.py', ' '.join(route['next_steps']))
        self.assertIn('figma_alignment.py', ' '.join(route['next_steps']))

    def test_cli_prints_only(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.object(feature, 'load', side_effect=AssertionError('No catalog needed')):
            feature.main(['route', 'native', 'edit'])
        self.assertEqual(json.loads(output.getvalue())['routes'][0]['id'], 'native-edit')
        with self.assertRaises(ValueError):
            feature.route('  ')

    def test_v22_senior_quality_scope_and_daemon_routes(self):
        for query, expected in [
            ('design quality', 'design-quality'),
            ('css diff proposal', 'token-code-scope'),
            ('figma daemon', 'figma-daemon'),
        ]:
            routed = feature.route(query)
            self.assertEqual(routed['status'], 'routed')
            self.assertEqual(routed['routes'][0]['id'], expected)

    def test_canvas_and_design_system_requests_route_to_design_ops(self):
        for query, expected in [
            ('design ops', 'design-ops'), ('draw a login screen', 'design-ops'), ('캔버스 편집', 'design-ops'),
            ('로그인 화면 만들어줘', 'design-ops'), ('카드 하나 그려줘', 'design-ops'),
            ('design system', 'design-system'), ('디자인 시스템 만들어줘', 'design-system'),
        ]:
            with self.subTest(query=query):
                result = feature.route(query)
                self.assertEqual([row['id'] for row in result['routes']], [expected])
                steps = ' '.join(result['routes'][0]['next_steps'])
                self.assertIn('design_ops.py look', steps)
                self.assertIn('design_ops.py check', steps)
                self.assertIn('design_ops.py run', steps)
                self.assertNotIn('figma_sdk_project.py', steps)
        # The words a designer uses, without the name of a feature.
        plain = ('create a settings screen', 'Make the title bigger', 'change the button color', 'add a card to this page', 'fix the spacing',
                 'create a button component', 'design a landing page', 'switch it to dark mode and update the text', '버튼 색 바꿔줘', '설정 화면 디자인해줘',
                 '제목 더 크게 해줘', '간격 정리해줘', '이미지 교체해 줘', '컴포넌트 만들어줘', '다크 모드 추가', '카드 그리드로 배치해줘',
                 '設定画面を作って', 'ボタンの色を変えて', '余白を直して', 'カードを追加して')
        for query in plain:
            with self.subTest(query=query):
                self.assertEqual([row['id'] for row in feature.route(query)['routes']], ['design-ops'])
        for query in ('디자인 시스템 컴포넌트', 'design system components and variables'):
            self.assertEqual([row['id'] for row in feature.route(query)['routes']], ['design-system'])
        # A feature that has its own route keeps it, also inside a sentence.
        for query, expected in (('export the image', 'media'), ('컴포넌트 속성', 'components'), ('이 화면 정렬 검사해 줘', 'alignment-audit'),
                                ('웹 화면 변환으로 만들어줘', 'web-design'), ('디자인 품질 개선 화면', 'design-quality'), ('publish library components', 'library-publish')):
            with self.subTest(query=query):
                self.assertIn(expected, [row['id'] for row in feature.route(query)['routes']])
        # Everyday words that also name a feature do not hide the canvas request.
        for query, other in (('Make the rest of the buttons blue', 'rest'), ('Add a metrics card to the dashboard', 'metrics-export'),
                             ('대시보드에 지표 카드 추가해줘', 'metrics-export'), ('Add a weather widget to the home screen', 'widget'),
                             ('홈 화면에 날씨 위젯 추가해줘', 'widget'), ('Merge the two cards into one card', 'branch'), ('카드 두 개를 병합해줘', 'branch'),
                             ('Design a comments section for the article page', 'comments')):
            with self.subTest(query=query):
                result = feature.route(query)
                self.assertEqual((result['status'], {row['id'] for row in result['routes']}), ('ambiguous', {'design-ops', other}))
        for query, expected in (('rest', 'rest'), ('위젯 만들어줘', 'widget'), ('merge the branch of this page', 'branch'), ('reply to a comment', 'comments'),
                                ('add a webhook for this page', 'rest'), ('forward metrics to prometheus', 'metrics-export')):
            with self.subTest(query=query):
                self.assertEqual([row['id'] for row in feature.route(query)['routes']], [expected])
        for query, group in [('layout', 'layout'), ('timeline', 'motion')]:
            self.assertIn(f'design_ops.py catalog --group {group}', feature.route(query)['routes'][0]['next_steps'][0])


if __name__ == '__main__':
    unittest.main()
