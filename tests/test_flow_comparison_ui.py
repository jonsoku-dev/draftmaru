"""Offline review of two synthetic screen observations."""
from html import unescape
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from review_reports import render_flow


def visible(html):
    return ' '.join(unescape(re.sub(r'<[^>]+>', ' ', html)).split())


def report():
    screens = [
        dict(id=key, title=title, status='current', issues=[], links=[], masters=0, instances=0,
             comparison=dict(status='current', opened=[], resolved=[], remaining=[],
                             geometry='full', changes=[], notes=[], omitted=0))
        for key, title in [('start', '시작'), ('order', '주문 & 확인')]
    ]
    comparison = dict(observed_at='2026-01-02T10:00:00Z', entry='start', changed=['order'],
                      opened=0, resolved=0, remaining=0)
    comparison['global'] = dict(opened=[], resolved=[], remaining=[])
    return dict(title='주문 흐름', observed_at='2026-01-03T10:00:00Z', entry='start', graph_sha256='a' * 64,
                screens=screens, issues=[], comparison=comparison)


class FlowComparisonUI(unittest.TestCase):
    def test_summary_links_to_changed_screen_and_separates_manual_notes(self):
        data = report()
        layer = dict(element='internal-identifier', label='결제 <script>')
        data['screens'][1]['comparison'].update(
            changes=[dict(layer, field='x', before=12, after=18.5)],
            notes=[dict(layer, delta_x=-7)], omitted=2, geometry='partial')
        html = render_flow(data)
        summary = html.split('<nav')[0].split('<body>')[-1]
        self.assertIn('href="#screen-2"', summary)
        self.assertNotIn('href="#screen-1"', summary)
        self.assertIn('주문 &amp; 확인', summary)
        self.assertIn('2026-01-02', summary)
        self.assertIn('2026-01-03', summary)
        self.assertIn('id="screen-2"', html)
        table = html.split('<table', 1)[1].split('</table>')[0]
        self.assertIn('이전', table)
        self.assertIn('현재', table)
        self.assertIn('결제 &lt;script&gt;', table)
        self.assertRegex(visible(table), r'12\s*px 18\.5\s*px')
        self.assertNotIn('-7', table)
        self.assertRegex(visible(html), r'수동 기록.*-7\s*px')
        self.assertIn('2건 생략', html)
        self.assertIn('일부 레이어', html)
        for forbidden in ('<script', 'internal-identifier', 'https://', '<form'):
            self.assertNotIn(forbidden, html)

    def test_current_link_and_hotspot_survive_resolved_issue(self):
        data = report()
        data['comparison'].update(resolved=1)
        screen = data['screens'][1]
        screen['comparison']['resolved'] = ['edge_missing']
        screen.update(preview='AAAA', links=[dict(id='go', label='처음으로', target='start',
                                                 previous_status='missing', status='current', area=[0, 0, 10, 10])])
        html = render_flow(data)
        article = html.split('id="screen-2"')[1].split('</article>')[0]
        self.assertIn('해결', article)
        self.assertIn('누락', article)
        self.assertNotIn('예정된 연결이 없습니다', article)
        self.assertIn('class="hotspot"', article)
        self.assertEqual(article.count('href="#screen-1"'), 2)

    def test_new_and_persistent_problems_keep_their_explanation(self):
        data = report()
        data['comparison'].update(opened=1, remaining=1)
        data['comparison']['global']['remaining'] = ['node_scope']
        data['issues'] = ['node_scope']
        screen = data['screens'][1]
        screen.update(issues=['geometry_invalid'], status='unverified')
        screen['comparison']['opened'] = ['geometry_invalid']
        text = visible(render_flow(data))
        self.assertIn('계속', text)
        self.assertIn('조회한 노드', text)
        self.assertIn('새로', text)
        self.assertIn('좌표', text)
        self.assertNotIn('geometry_invalid', text)

    def test_no_observed_difference_does_not_certify_missing_positions(self):
        data = report()
        data['comparison']['changed'] = []
        data['screens'][1]['comparison']['geometry'] = 'unavailable'
        text = visible(render_flow(data))
        self.assertIn('확인된 변경이 없습니다', text)
        self.assertIn('위치를 비교할 수 없습니다', text)
        data.pop('comparison')
        for screen in data['screens']:
            screen.pop('comparison')
        single = visible(render_flow(data))
        self.assertNotIn('확인된 변경이 없습니다', single)
        self.assertNotIn('위치를 비교할 수 없습니다', single)
        self.assertIn('화면 일치', single)
