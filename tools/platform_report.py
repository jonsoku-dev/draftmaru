#!/usr/bin/env python3
"""Verify a scoped local run and compare its seven observed states side by side."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True

import argparse
import base64
from html import escape
import json
from pathlib import Path
import math
import re
import zlib

from graph_document import read_json
from platform_verify import GRAPH, judgment, sha, steps
from platform_setup import PLATFORMS
from platform_install import ROOT, fingerprint


def validate_screen(image, bounds):
    if not isinstance(bounds, list) or len(bounds) != 4 or not all(
            type(v) in (int,float) and math.isfinite(v) for v in bounds):
        raise ValueError('Missing total bounds')
    if not image.startswith(b'\x89PNG\r\n\x1a\n') or image[12:16] != b'IHDR':
        raise ValueError('Invalid screen')
    width = int.from_bytes(image[16:20])
    height = int.from_bytes(image[20:24])
    if not (0 <= bounds[0] < bounds[2] <= width and 0 <= bounds[1] < bounds[3] <= height):
        raise ValueError('Observed bounds outside screen')
    cursor = 8
    pixels = False
    while cursor + 12 <= len(image):
        size = int.from_bytes(image[cursor:cursor+4])
        chunk = image[cursor+4:cursor+8+size]
        crc = image[cursor+8+size:cursor+12+size]
        if len(crc) != 4 or zlib.crc32(chunk) != int.from_bytes(crc):
            raise ValueError('Damaged screen data')
        cursor += size + 12
        if chunk.startswith(b'IDAT') and size:
            pixels = True
        if chunk == b'IEND' and pixels and cursor == len(image):
            return
    raise ValueError('Incomplete PNG')


def checked(path, graph, digest):
    if path.is_symlink() or not path.is_file():
        raise ValueError('Missing run')
    from graph_document import decode_json
    original = path.read_bytes()
    record = decode_json(original)
    request = record['request']
    platform = request['platform']
    if (request.get('engine') != fingerprint() or platform not in PLATFORMS or request['design'] != digest or request['registered'] != graph['id']
            or request['version'] != graph['version'] or request['plan'] != graph['plan']
            or record['approval'] != sha(json.dumps(request, sort_keys=True).encode())
            or not request['environment'].get('build') or record.get('status') not in ('passed','failed')
            or not 0 < record['started'] <= record['ended'] or not record['steps']):
        raise ValueError('Stale or incomplete verification request')
    expected = steps(graph)
    if len(record['steps']) != len(expected):
        raise ValueError('Missing observation')
    tools = record.get('tools',{})
    if (tools.get('state') != 'ready' or request.get('tools_sha256') != sha(json.dumps(tools,sort_keys=True).encode())
            or not request.get('engine_version') or request.get('fault') not in ('none','price','clip')):
        raise ValueError('Incomplete tool or version evidence')
    installed = ROOT/'verification.json'
    current = read_json(installed if installed.is_file() else ROOT/'plugin.json')
    environment = request['environment']
    if (request['engine_version'] != current['version'] or not re.fullmatch('[0-9a-f]{64}', environment['build'])
            or record.get('failure') or type(request.get('recovery')) is not bool
            or request['recovery'] and request['fault'] != 'none'):
        raise ValueError('Unexpected verifier version or incomplete execution')
    if platform in ('ios','android') and (tools.get('display') != 'responsive' or
            not environment.get('device') or environment['device'] != tools.get('device')):
        raise ValueError('Missing device observation')
    if platform == 'web' and (environment['build'] != sha((GRAPH.parent/'web/index.html').read_bytes())
                              or environment.get('protocol') != 'isolated-playwright-mcp'):
        raise ValueError('Stale web build')
    if platform == 'ios':
        import platform_ios
        if environment['build'] != platform_ios.source_digest() or tools.get('runtime') != environment.get('runtime'):
            raise ValueError('Stale iOS build or runtime')
    if platform == 'android':
        from platform_setup import android_environment
        apk = Path(android_environment().get('FIGMA_FLOW_BOOKING_APK',''))
        if not apk.is_file() or apk.is_symlink() or sha(apk.read_bytes()) != environment['build']:
            raise ValueError('Missing reviewed APK or stale Android build')
    pins = [(path,sha(original))]
    for index, row in enumerate(record['steps']):
        image = path.parent / f'{index:02}.png'
        if image.is_symlink() or not image.is_file():
            raise ValueError('Missing original screenshot')
        raw = image.read_bytes()
        actual = row['actual']
        validate_screen(raw,actual.get('bounds'))
        if (type(actual.get('visible')) is not bool or
                not all(isinstance(actual.get(k),str) and actual[k] for k in ('state','amount','dates')) or
                platform == 'ios' and not re.fullmatch('[a-f0-9]{64}',actual.get('executable','')) or
                platform == 'web' and not actual.get('browser')):
            raise ValueError('Missing displayed values or target application identity')
        if (row['expected'] != expected[index] or row['screenshot'] != image.name
                or sha(raw) != row['sha256']
                or row['failures'] != judgment(expected[index],row['actual'])):
            raise ValueError('Run evidence differs')
        pins.append((image,row['sha256']))
    failed = any(row['failures'] for row in record['steps'])
    if (record['status'] == 'failed') != failed or (request['fault'] != 'none' and not failed):
        raise ValueError('Verdict differs from observations')
    return record, pins


def compare(paths):
    graph = read_json(GRAPH)
    digest = sha(GRAPH.read_bytes())
    runs = {}
    for path in paths:
        record, pins = checked(path,graph,digest)
        key = record['request']['platform']
        if key in runs or record['request']['large'] is not True:
            raise ValueError('One large-text run per platform required')
        runs[key] = record, pins
    summary = {key: runs[key][0]['status'] if key in runs else 'not-run' for key in PLATFORMS}
    return summary, runs


def render(paths, out):
    summary, runs = compare(paths)
    cases = {record['request']['fault'] for record, _ in runs.values()}
    if len(cases) > 1 or len({r['request']['recovery'] for r,_ in runs.values()}) > 1:
        raise ValueError('Compare the same scenario on each platform')
    labels = {'web':'Web', 'ios':'iOS', 'android':'Android'}
    verdict = {'passed':'통과', 'failed':'실패', 'not-run':'미검증'}
    reasons = {'amount':'금액 오류', 'clipped':'총액 잘림', 'state':'상태 불일치', 'dates':'날짜 불일치'}
    scenario = {'price':'1박 금액 오류', 'clip':'총액 잘림', 'none':'정상 동작', 'restore':'복구 후 재검사'}
    case = next(iter(cases), 'none')
    if case == 'none' and runs and all(record['request'].get('recovery') for record,_ in runs.values()):
        case = 'restore'
    page = ['''<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>안뜰 한옥 · 예약 검수</title>
<style>
*{box-sizing:border-box}
body{margin:auto;max-width:1240px;padding:32px 24px 80px;background:#fff;color:#162c28;
font:16px/1.55 system-ui,sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all;overflow-wrap:anywhere}
h1{font-size:clamp(1.6rem,4vw,2.1rem);line-height:1.25;margin:.3rem 0 .65rem}
h2{font-size:1.4rem;margin:0 0 8px}
h3{font-size:1.1rem;margin:0;display:flex;justify-content:space-between;align-items:center;gap:.4rem}
p{margin:.35rem 0}
header{padding-bottom:20px}
header strong{color:#525f5d;font-size:.95rem}
article,nav{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px}
nav{border-block:1px solid #d0d8d5;padding:16px 0}
nav div{display:flex;align-items:center;justify-content:space-between}
section{min-width:0;border-top:3px solid var(--accent);padding:12px 0}
article{margin:18px 0 48px}
[data-result=passed]{--accent:#126049;--bg:#e1f4ec}
[data-result=failed]{--accent:#a1251d;--bg:#ffebe9}
[data-result=not-run]{--accent:#645237;--bg:#f4f0e5}
b{display:inline-block;border-radius:5px;color:var(--accent);background:var(--bg);padding:3px 10px;font-size:.94rem}
.expected{color:#475552}
section strong{font-size:1.25rem}
section small{display:block;color:var(--accent);font-size:1rem;font-weight:650;min-height:1.6em}
img{display:block;width:auto;max-width:100%;height:auto;max-height:640px;margin:12px auto 0}
@media(max-width:760px){body{padding:24px 18px 60px}article,nav{grid-template-columns:minmax(0,1fr)}nav{gap:8px}article{gap:16px;margin-bottom:40px}img{max-height:500px}}
</style></head><body><header><strong>안뜰 한옥 · 큰 글씨 검수</strong>''',
            f'<h1>{scenario[case]}</h1><p>시험용 앱에서 날짜를 바꾸고 취소한 결과입니다.</p></header><nav aria-label="플랫폼별 최종 판정">']
    for key, label in labels.items():
        result = summary[key]
        page.append(f'<div data-result="{result}">{label}<b>{verdict[result]}</b></div>')
    page.append('</nav><main>')
    for index, step in enumerate(steps(read_json(GRAPH))):
        action = '예약 열기' if index == 0 else step['action']
        expected = escape(' · '.join([step['state'],step['dates'],step['amount']]))
        page.append(f'<h2>{index+1}단계 · {escape(action)}</h2><p class="expected">기대값　{expected}</p><article>')
        for key, label in labels.items():
            if key not in runs:
                page.append(f'<section data-result="not-run"><h3>{label}<b>미검증</b></h3></section>')
                continue
            record, pins = runs[key]
            row = record['steps'][index]
            image, checksum = pins[index+1]
            raw = image.read_bytes()
            if sha(raw) != checksum:
                raise ValueError('Screenshot changed during comparison')
            outcome = 'failed' if row['failures'] else 'passed'
            why = ' · '.join(reasons[name] for name in row['failures'])
            actual = row['actual']
            state = escape(' · '.join([actual['state'],actual['dates']]))
            amount = escape(actual['amount'])
            page.extend([f'<section data-result="{outcome}"><h3>{label}<b>{verdict[outcome]}</b></h3>',
                         f'<p>{state}</p><p>실제 총액　<strong>{amount}</strong></p><small>{why}</small>',
                         f'<img alt="{label} {index+1}단계 {amount} {why}" src="data:image/png;base64,{base64.b64encode(raw).decode()}"></section>'])
        page.append('</article>')
    with out.open('xb') as stream:
        stream.write((''.join(page)+'</main></body></html>').encode())
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',nargs='+',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    summary = render(args.runs,args.out)
    print(json.dumps(summary))
    sys.exit(0 if set(summary.values()) == {'passed'} else 1)
