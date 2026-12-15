"""Offline views of computed review status. No actions or transcript contents."""
from datetime import datetime, timezone
from html import escape
import re

from report_appearance import report_css


STATE = {
    'current': '일치', 'stale': '변경됨', 'changed': '변경됨', 'missing': '누락',
    'invalid': '확인 불가', 'unverified': '미확인', 'verified': '확정 기록 확인',
    'not-admitted': '재검토 필요',
}
ROLE = {
    'brief': '요청서', 'research': '조사 자료', 'content': '화면 문구',
    'agent_review': '디자인 검토', 'review_surface': '검토 화면', 'comparison_image': '비교 이미지',
    'product_graph': '화면 그래프', 'source': '시안 원본', 'review': '검토 자료',
    'preview-mobile': '모바일 미리보기', 'preview-desktop': '데스크톱 미리보기',
    'native_layout': 'Figma 레이아웃', 'native_readback': 'Figma 읽기 결과', 'layout-content': '레이아웃 문구',
    'layout-asset': '이미지 자료', 'layout-graph': '시안 그래프', 'reference': '참고 자료',
    'renderer-source': '렌더러 소스', 'renderer-packet': '실행 입력', 'renderer-code': '렌더러 코드',
}
ISSUES = {
    'screen_scope': '그래프와 읽은 화면 목록이 다릅니다. 전체 범위를 다시 읽으세요.',
    'interaction_scope': '화면 전환 범위가 일치하지 않습니다.',
    'interaction_changed': '전환 설정이 달라졌습니다. 아래 이동 대상을 확인하세요.',
    'entry_missing': '프로토타입 시작점과 첫 화면을 확인하세요.',
    'node_scope': '조회한 노드가 화면 범위와 일치하지 않습니다.',
    'frame_changed': '편집 내용을 보존하고 원본과 비교하세요.',
    'frame_missing': '해당 프레임을 찾지 못했습니다.',
    'frame_mapping': '화면과 프레임의 연결을 확인하세요.',
    'component_mapping': '인스턴스와 공용 원본의 연결을 확인하세요.',
    'text_overflow': '텍스트가 부모 영역을 벗어났습니다. 줄 높이와 좌우 여백을 확인하세요.',
    'text_misaligned': '텍스트 정렬이 원본과 다릅니다. 부모 기준 위치를 확인하세요.',
    'text_overlap': '원본에서 떨어져 있던 텍스트 상자가 겹칩니다. 글자 너비와 줄 높이를 확인하세요.',
    'text_geometry_unverified': '텍스트 위치를 확인할 수 없습니다. 좌표가 포함된 화면을 다시 읽으세요.',
    'geometry_invalid': '레이어 좌표가 잘못됐거나 한쪽 값이 빠졌습니다. 위치를 다시 읽으세요.',
    'evidence_conflict': '두 기록 모두 화면이 일치한다고 표시하지만 레이어가 달라졌습니다. 변경 내용을 확인하세요.',
    'comparison_scope': '두 기록에서 비교할 레이어를 충분히 확인할 수 없습니다.',
    'state_mapping': '화면과 상태의 연결을 확인하세요.',
    'state_changed': '상태 또는 이동 설정이 바뀌었습니다.',
    'edge_unverified': '이 동작을 실제로 관찰한 자료가 부족합니다.',
    'edge_missing': '예정된 연결이 없습니다.',
    'edge_changed': '클릭 영역이나 이동 설정을 확인하세요.',
    'edge_duplicate': '같은 동작에 연결이 중복됐습니다.',
    'edge_unexpected': '계획에 없는 이동이 있습니다.',
    'unreachable': '시작 화면에서 이곳까지 가는 경로가 없습니다.',
    'no_return': '시작 화면으로 돌아가는 경로가 없습니다.',
    'missing-input': '필요한 자료가 없습니다. 아래 목록에서 누락된 항목을 확인하세요.',
    'invalid-input': '읽을 수 없거나 검토 범위를 벗어난 자료가 있습니다.',
    'stale-input': '고정된 검토 이후 자료가 수정됐습니다.',
    'graph-drift': '현재 워크플로와 다른 검토 기록입니다.',
    'invalid-review': '시안 원본과 검토 근거를 다시 확인하세요.',
    'invalid-native-review': '저장된 Figma 읽기 결과가 검증을 통과하지 못했습니다.',
    'missing-native-review': 'Figma 전체 읽기 결과를 확인하세요.',
    'selection-mismatch': '다른 시안의 결정입니다. 이 검토 폴더의 기록을 확인하세요.',
    'invalid-selection': '결정이 철회되었거나 현재 시안에 적용할 수 없습니다.',
}
ISSUE_NAMES = {
    'screen_scope': '화면 범위 불일치', 'interaction_scope': '전환 범위 불일치',
    'interaction_changed': '전환 설정 변경', 'entry_missing': '시작점 누락', 'node_scope': '노드 범위 불일치',
    'frame_changed': '프레임 변경', 'frame_missing': '프레임 누락', 'frame_mapping': '프레임 연결 오류',
    'component_mapping': '공용 원본 연결 오류', 'state_mapping': '상태 연결 오류', 'state_changed': '상태 변경',
    'text_overflow': '텍스트 넘침', 'text_misaligned': '텍스트 정렬 오류',
    'text_overlap': '텍스트 상자 겹침',
    'text_geometry_unverified': '텍스트 위치 미확인',
    'geometry_invalid': '레이어 좌표 오류', 'evidence_conflict': '화면과 레이어 기록 불일치',
    'comparison_scope': '레이어 비교 자료 부족', 'edge_unverified': '이동 미확인', 'edge_missing': '이동 누락',
    'edge_changed': '이동 변경', 'edge_duplicate': '중복 연결', 'edge_unexpected': '예정에 없는 이동',
    'unreachable': '진입 경로 없음', 'no_return': '복귀 경로 없음',
}
MEASURES = {'x': '가로 위치', 'y': '세로 위치', 'width': '너비', 'height': '높이', 'fontSize': '글자 크기'}
PROPERTIES = {'type': '종류', 'fillTypes': '채우기', 'effectTypes': '효과', 'isMask': '마스크'}
STRUCTURE = {'added': '추가', 'removed': '삭제', 'reparented': '상위 레이어 변경',
             'replaced': '교체', 'main': '공용 원본 변경'}
LAYER_TYPES = {
    'FRAME': '프레임', 'TEXT': '텍스트', 'RECTANGLE': '사각형', 'GROUP': '그룹', 'VECTOR': '벡터',
    'COMPONENT': '컴포넌트', 'INSTANCE': '인스턴스', 'IMAGE': '이미지', 'SOLID': '단색',
    'GRADIENT_LINEAR': '선형 그라디언트', 'GRADIENT_RADIAL': '방사형 그라디언트',
    'DROP_SHADOW': '그림자', 'INNER_SHADOW': '내부 그림자', 'LAYER_BLUR': '레이어 흐림',
    'BACKGROUND_BLUR': '배경 흐림',
}


def _state(value):
    tone = 'ok' if value in ('current', 'verified') else 'warn'
    return f'<span class="state {tone}">{STATE.get(value, "미확인")}</span>'


def _issues(codes, comparison=None):
    rows = []
    for code in dict.fromkeys(codes):
        prefix = ''
        if comparison:
            prefix = '<b>새로 발견</b> ' if code in comparison['opened'] else '<b>계속</b> '
        rows.append(f'<li>{prefix}{escape(ISSUES.get(code, code))}</li>')
    result = '<ul class="issues">' + ''.join(rows) + '</ul>' if rows else ''
    if comparison and comparison.get('inconclusive'):
        names = ' · '.join(ISSUE_NAMES[code] for code in comparison['inconclusive'])
        result += f'<p><b>해결 여부 미확인</b> {names}</p>'
    if comparison and comparison['resolved']:
        names = ' · '.join(ISSUE_NAMES.get(code, '이전 문제') for code in comparison['resolved'])
        result += f'<p class="resolved"><b>해결</b> {names}</p>'
    return result


def _page(section, title, lead, body):
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · Figma Flow</title><style>{report_css('reviewStatus')}</style></head>
<body><main id="top"><header><b>Figma Flow</b><span>{section}</span></header>
<h1>{escape(title)}</h1><p class="lead">{escape(lead)}</p>{body}
<footer>저장된 자료를 기준으로 작성한 읽기 전용 보고서입니다. 이 문서는 앱 구현을 승인하지 않습니다.</footer>
</main></body></html>"""


def _metrics(rows):
    return '<dl>' + ''.join(f'<div><dt>{key}</dt><dd>{escape(str(n))}</dd></div>' for key, n in rows) + '</dl>'


def render_status(result):
    review = result['review']
    items = sorted(result['inputs'], key=lambda row: row['status'] == 'current')
    missing = sum(row['status'] != 'current' for row in items)
    body = _metrics([('검토 자료', len(items)), ('변경·누락 자료', missing),
                     ('결정', STATE[review['decision']])])
    body += _issues(review['blockers'])
    body += f'<p class="step">다음 단계 <code>{escape(review["next_action"])}</code></p>'
    if review['native']:
        labels = [('screens', '화면'), ('links', '이동'), ('returns', '복귀'), ('annotations', '주석'),
                  ('boards', '설명 보드'), ('foundations', '디자인 기준')]
        body += '<h2>검증한 Figma 기록</h2>' + _metrics([(label, review['native'][key]) for key, label in labels])
    body += '<h2>검토 자료</h2><ul class="rows">'
    for item in items:
        candidate = escape(str(item.get('candidate_id') or ''))
        name = escape(ROLE.get(item['role'], item['role']))
        body += f'<li><span>{name} <small>{candidate}</small></span>{_state(item["status"])}</li>'
    return _page('검토 상태', review['title'], review['message'], body + '</ul>')


def flow_has_issues(report):
    return bool(report['issues']) or any(
        s['status'] != 'current' or s['issues'] or any(e['status'] != 'current' for e in s['links'])
        for s in report['screens'])


def _preview(screen, index):
    data = screen.get('preview')
    if not data:
        return ''
    if not re.fullmatch(r'[A-Za-z0-9+/]+={0,2}', data):
        raise ValueError('Invalid preview encoding')
    areas = []
    for link in screen['links']:
        target = index.get(link['target'])
        if not target or link['status'] != 'current' or 'area' not in link:
            continue
        x, y, width, height = link['area']
        style = f'left:{x:.5f}%;top:{y:.5f}%;width:{width:.5f}%;height:{height:.5f}%'
        label = escape(f"{link['label']} → {target[1]}")
        areas.append(f'<a class="hotspot" href="#screen-{target[0]}" style="{style}" aria-label="{label}" title="{label}"></a>')
    title = escape(screen['title'])
    return f'<figure><img loading="lazy" alt="{title} 브라우저 캡처" src="data:image/png;base64,{data}">{"".join(areas)}</figure>'


def _stamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')


def _comparison_summary(report, index):
    diff = report['comparison']
    changed = [index[sid] for sid in diff['changed']]
    body = (f'<p class="dates">이전 {_stamp(diff["observed_at"])} <span>현재 {_stamp(report["observed_at"])}</span></p>'
            + _metrics([('변경 화면', f'{len(changed)} / {len(index)}'), ('새 문제 화면', diff['opened']),
                        ('계속 확인할 화면', diff['remaining']), ('해결된 화면', diff['resolved'])]))
    if changed:
        links = ''.join(f'<a href="#screen-{i}">{escape(title)}</a>' for i, title in changed)
        body += f'<div class="jumps"><b>변경 화면 바로가기</b>{links}</div>'
    elif not (diff['opened'] or diff['resolved'] or diff['global']['opened'] or diff['global']['resolved'] or diff['entry'] != report['entry']):
        body += '<p>저장된 기록에서 확인된 변경이 없습니다.</p>'
    if diff['entry'] != report['entry']:
        before, after = (escape(index.get(key, (None, '미확인'))[1]) for key in (diff['entry'], report['entry']))
        body += f'<p>시작점 변경 · {before} → {after}</p>'
    return body + _issues(report['issues'], diff['global'])


def _layer_name(item):
    return escape(item.get('label') or item['element'] or '레이어')


def _layer_value(field, value):
    if value is None:
        return '미확인'
    if field in MEASURES:
        return f'{value} px' if type(value) in (int, float) else '미확인'
    if isinstance(value, bool):
        return '사용' if value else '해제'
    names = value if isinstance(value, list) else [value]
    return escape(', '.join(LAYER_TYPES.get(name, name) for name in names)) or '없음'


def _layer_changes(diff):
    body = ''
    if diff['changes']:
        body = ('<table class="changes"><caption>레이어 변경</caption><thead><tr>'
                '<th scope="col">레이어 · 속성</th><th scope="col">이전</th><th scope="col">현재</th></tr></thead><tbody>')
        for change in diff['changes']:
            field = change['field']
            body += f'<tr><th scope="row">{_layer_name(change)}'
            if field in STRUCTURE:
                body += f'</th><td colspan="2">{STRUCTURE[field]}</td>'
            else:
                prop = MEASURES.get(field) or PROPERTIES[field]
                body += f'<small>{prop}</small></th>'
                body += ''.join(f'<td>{_layer_value(field, change[key])}</td>' for key in ('before', 'after'))
            body += '</tr>'
        body += '</tbody></table>'
    if diff['omitted']:
        body += f'<p>레이어 변경 {int(diff["omitted"])}건 생략</p>'
    if diff['geometry'] == 'partial':
        body += '<p>일부 레이어는 좌표가 부족해 위치를 비교할 수 없습니다.</p>'
    elif diff['geometry'] == 'unavailable':
        body += '<p>저장된 자료로는 레이어 위치를 비교할 수 없습니다.</p>'
    absent = [MEASURES.get(field) or PROPERTIES[field] for field in diff.get('unavailable_fields', []) if field not in ('x', 'y')]
    if absent:
        body += '<p>일부 측정값 없음 · ' + ', '.join(absent) + '</p>'
    if diff['notes']:
        notes = ''.join(f'<li>{_layer_name(note)} · 가로 이동 {note["delta_x"]:+} px</li>' for note in diff['notes'])
        body += f'<aside class="notes"><b>수동 기록</b> · 실측값 아님<ul>{notes}</ul></aside>'
    return body


def _text_geometry(geometry):
    if not geometry or not geometry['expected']:
        return ''
    if geometry['status'] == 'unavailable':
        return '<p>텍스트와 원본 요소의 연결 정보가 없어 위치를 확인할 수 없습니다.</p>'
    body = f'<p>텍스트 위치 측정 {geometry["measured"]} / {geometry["expected"]}개</p>'
    if geometry['findings']:
        rows = []
        for finding in geometry['findings']:
            prefix = '' if finding['issue'] == 'text_overlap' else f'원본 요소 {finding["element"]} · '
            rows.append(f'<li>{prefix}{escape(finding["message"])}</li>')
        omitted = int(geometry.get('overlap_omitted', 0))
        summary = f'텍스트 위치 확인 사항 {len(rows) + omitted}건'
        if omitted:
            summary += f' · 텍스트 상자 겹침 {omitted}쌍의 상세 정보 생략'
        body += f'<details><summary>{summary}</summary><ul>{"".join(rows)}</ul></details>'
    return body


def _status_change(previous, current):
    if not previous or previous == current:
        return _state(current)
    return f'<span class="transition"><small>이전 {STATE[previous]} →</small> {_state(current)}</span>'


def render_flow(report):
    screens = report['screens']
    index = {s['id']: (i, s['title']) for i, s in enumerate(screens, 1)}
    checked = sum(s['status'] == 'current' for s in screens)
    edges = [e for s in screens for e in s['links']]
    working = sum(e['status'] == 'current' for e in edges)
    entry = index.get(report['entry'])
    lead = '화면과 이동 경로를 따로 확인했습니다. '
    if entry:
        lead += f'시작점은 {entry[1]}입니다.'
    elif not edges:
        lead = '정적 화면의 프레임과 컴포넌트 연결을 확인했습니다.'
    if report.get('comparison'):
        lead = '두 시점의 기록을 비교했습니다. 일치 여부는 각 시점의 화면과 이동 경로를 기획도와 대조한 결과입니다.'
    no_positions = report.get('comparison') and all(s['comparison']['geometry'] == 'unavailable' for s in screens)
    if no_positions:
        lead += ' 두 기록에 공통 좌표가 없어 위치를 비교할 수 없습니다.'
    if any(s.get('preview') for s in screens):
        lead += ' 이미지는 Figma로 옮기기 전의 브라우저 캡처입니다.'
        if any('area' in link for link in edges):
            lead += ' 이미지의 버튼이나 이동 목록을 누르면 해당 화면으로 이동합니다.'
    metrics = [('화면 일치', f'{checked} / {len(screens)}'),
               ('이동 일치', f'{working} / {len(edges)}' if edges else '해당 없음'),
               ('공용 원본', sum(s['masters'] for s in screens)),
               ('인스턴스', sum(s['instances'] for s in screens))]
    if report.get('comparison'):
        body = _comparison_summary(report, index)
        body += '<p class="current">현재 · ' + ' · '.join(f'{key} {value}' for key, value in metrics) + '</p>'
    else:
        body = _metrics(metrics) + _issues(report['issues'])
    nav, sections = [], []
    for i, screen in enumerate(screens, 1):
        title = escape(screen['title'])
        key = f'screen-{i}'
        badge = _state(screen['status'])
        nav.append(f'<a href="#{key}"><span>{title}</span>{badge}</a>')
        thumb = _preview(screen, index)
        start = ' · 시작점' if screen['id'] == report['entry'] else ''
        diff = screen.get('comparison')
        status = _status_change(diff['status'], screen['status']) if diff else badge
        info = f'<h2>{title}</h2>{status}<p>원본 {screen["masters"]}개 · 인스턴스 {screen["instances"]}개{start}</p>'
        info += _issues(screen['issues'], diff)
        info += _text_geometry(screen.get('text_geometry'))
        if diff:
            if screen['status'] == 'changed' and not diff['changes']:
                info += '<p>변경은 감지됐지만 원인을 특정할 측정값이 없습니다.</p>'
            if not no_positions or diff['changes'] or diff['notes'] or screen['issues'] or diff['resolved']:
                info += _layer_changes(diff)
        if screen['links']:
            info += '<h3>다음 화면</h3><ul class="rows">'
            for link in screen['links']:
                target = index.get(link['target'])
                label = escape(link['label'] or link['id'])
                text = f'{label} → {escape(target[1])}' if target else f'{label} · 대상 미확인'
                if target and link['label'] == target[1]:
                    text = label
                if target and link['status'] == 'current':
                    text = f'<a href="#screen-{target[0]}">{text}</a>'
                badge = _status_change(link.get('previous_status'), link['status'])
                info += f'<li><span>{text}</span>{badge}</li>'
            info += '</ul>'
        sections.append(f'<article id="{key}" tabindex="-1">{thumb}<div>{info}<a class="back" href="#top">목록으로 ↑</a></div></article>')
    body += '<div class="flow"><nav aria-label="화면 목록">' + ''.join(nav) + '</nav><section>' + ''.join(sections) + '</section></div>'
    body += f'<small>읽은 시각 {escape(str(report["observed_at"]))} · 그래프 {escape(report["graph_sha256"][:12])}</small>'
    return _page('화면 기획도 비교' if report.get('comparison') else '화면 기획도', report['title'], lead, body)
