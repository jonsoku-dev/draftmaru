"""The web driver of the device farm on a real page in Chrome."""
from contextlib import contextmanager
import http.server
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_device_diff
import design_preview
import device_farm
import local_endpoint
import prototype_journey
import schema_ids


@contextmanager
def browser():
    """The DevTools port and page path of a new Chrome with a window of 500 pixels."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        chrome = subprocess.Popen([design_preview.find_chrome(), '--headless=new', '--remote-debugging-port=0', f'--user-data-dir={profile}', '--no-first-run',
                                   '--use-mock-keychain', '--hide-scrollbars', '--window-size=500,800', '--force-device-scale-factor=2', 'about:blank'],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            limit = time.monotonic() + design_preview.CHROME_SECONDS
            while True:
                try:
                    port = int((Path(profile) / 'DevToolsActivePort').read_text().split()[0])
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/json', timeout=5) as answer:
                        page = next(row for row in json.load(answer) if row['type'] == 'page')
                    break
                except (OSError, IndexError, StopIteration):
                    if time.monotonic() > limit:
                        raise
                    time.sleep(0.1)
            yield port, urllib.parse.urlsplit(page['webSocketDebuggerUrl']).path
        finally:
            chrome.kill()
            chrome.wait()


@unittest.skipUnless(design_preview.find_chrome(), 'needs Chrome')
class WebPageTest(unittest.TestCase):
    def issues(self, port, path, html, *steps):
        manifest = {'schema': schema_ids.ID['deviceMatrix'], 'targets': [{'platform': 'web', 'cdp_port': port, 'ws_path': path, 'density': 2}],
                    'steps': [{'action': 'open_url', 'url': 'data:text/html,' + urllib.parse.quote(html)}, *steps]}
        report = device_farm.run_matrix_sync(None, manifest, approval_sha256=device_farm.plan_matrix(manifest)['approval_sha256'])
        return report['runs'][0]['steps'][-1]['issues']

    def test_every_text_that_the_user_sees_is_read(self):
        html = """<!doctype html><body>Hello<button id=buy onclick="this.lastChild.data=' Bought'"><svg width=9 height=9><title>Cart</title></svg> Buy now</button><p>Total
            <b>12 EUR</b><i hidden>Gone</i></p><h1>Pay<br>today</h1><ul><li>Free returns</li></ul><table><tr><td>Payment failed</td></tr></table>
            <p>I agree to the <a id=terms href="#x">terms</a></p><canvas>No canvas</canvas><p>Pick <select><option>One<option>Two</select></p><details><summary>More</summary>Answer</details>"""
        seen = ['Hello', 'Buy now', 'Total 12 EUR', '12 EUR', 'Pay today', 'Free returns', 'Payment failed', 'I agree to the terms']
        unseen = ['Gone', 'No canvas', 'Two', 'Answer']
        with browser() as (port, path):
            self.assertEqual(self.issues(port, path, html, {'action': 'capture', 'checks': {'expect_text': seen, 'forbid_text': unseen}}), [])
            wrong = self.issues(port, path, html, {'action': 'capture', 'checks': {'forbid_text': ['Payment failed']}})
            self.assertEqual([row['code'] for row in wrong], ['forbidden-text:Payment failed'])
            self.assertEqual(self.issues(port, path, html, {'action': 'tap', 'target': {'text': 'Buy now'}, 'checks': {'expect_text': ['Bought']}}), [])

    def test_a_prototype_runs_on_a_page_that_shows_a_text_twice(self):
        def button(name, text, to, how='NAVIGATE'):
            return {'id': name, 'type': 'FRAME', 'name': 'Button', 'reactions': [{'action': {'navigation': how, 'destinationId': to}}], 'children': [{'id': name + 't', 'characters': text}]}

        def screen(name, *children):
            return {'id': name, 'type': 'FRAME', 'name': name, 'children': list(children)}
        done = screen('done', {'id': 'w', 'characters': 'Welcome'})
        go = 'style="height:44px" onclick="document.body.innerHTML=\'<p>Welcome</p>\'"'
        sign_in = [screen('a', {'id': 't', 'characters': 'Sign in'}, button('go', 'Sign in', 'done')), done]
        delete = [screen('a', button('del', 'Delete', 'ask', 'OVERLAY')), screen('ask', {'id': 'q', 'characters': 'Sure?'}, button('yes', 'Delete', 'done')), done]
        with browser() as (port, path):
            for roots, html in ((sign_in, f'<h1>Sign in</h1><button {go}>Sign in</button>'), (sign_in, f'<h1>Sign in</h1><button {go}><svg width=9 height=9></svg> Sign in</button>'),
                                (delete, f'<button style="height:44px" onclick="ask.hidden=false">Delete</button><div id=ask hidden><p>Sure?</p><button {go}>Delete</button></div>')):
                with self.subTest(html):
                    app = {'url': 'data:text/html,' + urllib.parse.quote('<!doctype html><body>' + html)}
                    manifest = prototype_journey.export_platform_spec(prototype_journey.compile_journey({'roots': roots}), platform='web', target_id='w', device='chrome', app=app, agent_port=port)
                    manifest['targets'][0]['ws_path'] = path
                    report = device_farm.run_matrix_sync(None, manifest, approval_sha256=device_farm.plan_matrix(manifest)['approval_sha256'])
                    self.assertEqual((report['status'], [step['failures'] for step in report['runs'][0]['steps']]), ('passed', [[]] * len(manifest['steps'])))

    def test_the_page_says_how_dense_its_screen_is(self):
        html = '<!doctype html><body style="margin:0;overflow:hidden"><button id=buy style="position:absolute;left:600px;width:30px;height:30px">Buy</button><button id=small style="width:30px;height:30px">OK</button>'
        with browser() as (port, path):
            manifest = {'schema': schema_ids.ID['deviceMatrix'], 'targets': [{'platform': 'web', 'cdp_port': port, 'ws_path': path}],
                        'steps': [{'action': 'open_url', 'url': 'data:text/html,' + urllib.parse.quote(html), 'checks': {'check_touch_targets': True}}]}
            run = device_farm.run_matrix_sync(None, manifest, approval_sha256=device_farm.plan_matrix(manifest)['approval_sha256'])['runs'][0]
        self.assertEqual(run['density'], 2)
        self.assertLessEqual({('offscreen', 'buy', None), ('small-touch-target', 'small', 30)}, {(row['code'], row['id'], row.get('width_pt')) for row in run['steps'][0]['issues']})

    def test_a_step_of_the_report_is_the_observation_to_compare(self):
        html = '<!doctype html><body style="margin:0"><button id=buy style="position:absolute;left:20px;top:20px;width:200px;height:48px">Buy</button>'
        with browser() as (port, path):
            manifest = {'schema': schema_ids.ID['deviceMatrix'], 'targets': [{'platform': 'web', 'cdp_port': port, 'ws_path': path}], 'axes': {'themes': ['dark']},
                        'steps': [{'action': 'open_url', 'url': 'data:text/html,' + urllib.parse.quote(html)}]}
            report = device_farm.run_matrix_sync(None, manifest, approval_sha256=device_farm.plan_matrix(manifest)['approval_sha256'])
        run = report['runs'][0]
        width, height = (side / run['density'] for side in run['steps'][0]['screen'])
        frame = {'id': '1:2', 'width': width, 'height': height, 'nodes': [{'id': '1:3', 'type': 'FRAME', 'name': 'id:buy', 'bounds': [20, 20, 220, 68]}]}
        found = design_device_diff.compare_design_and_device(None, figma_frame=frame, device_observation=run['steps'][0])
        self.assertEqual((found['status'], found['run_id'], found['platform'], found['axis'], found['issues']), ('passed', run['run_id'], 'web', {'theme': 'dark'}, []))
        with self.assertRaisesRegex(ValueError, r'runs\[0\].steps\[0\]'):
            design_device_diff.compare_design_and_device(None, figma_frame=frame, device_observation=report)

    def test_empty_elements_do_not_use_up_the_limit(self):
        html = '<!doctype html><body>' + '<div></div>' * 5000 + '<div style="height:1px"></div>' * 600 + '<p>After them</p>'
        with browser() as (port, path):
            self.assertEqual(self.issues(port, path, html, {'action': 'capture', 'checks': {'expect_text': ['After them']}}), [])

    def test_only_content_that_nobody_can_scroll_to_is_offscreen(self):
        fixed = '<div style="position:fixed;bottom:-20px;height:60px" id=cut><p id=cut-text style="margin:30px 0 0">Buy</p></div>'
        long = '<div id=app style="height:3000px"><h1 id=title>Shop</h1></div><p id=below>Terms</p>'
        page = '<!doctype html><body>' + long + fixed + '<p id=left style="position:absolute;left:-40px;top:300px">Menu</p>'
        area = '<!doctype html><body style="margin:0;overflow:hidden"><main style="height:100vh;overflow:auto">' + long + '</main>' + fixed
        rows = '<div style="height:2000px"></div><button id=pay>Pay</button>'
        shell = '<!doctype html><html style="height:100%"><body style="margin:0;height:100%;overflow:hidden"><header style="height:80px"></header><main style="height:100vh;overflow:auto">'
        end = shell + rows + '</main><script>document.querySelector("main").scrollTop=9999</script>'
        sheet = '<!doctype html><body><div style="position:fixed;bottom:%dpx;height:300px;overflow:auto"><p id=first>Size</p>' + rows + '</div>'
        nested = '<!doctype html><body><div style="height:1500px"></div><div style="height:300px;overflow:auto"><div style="height:200px;overflow:auto">' + rows + '</div>' + rows + '</div>'
        with browser() as (port, path):
            for name, html, steps, expected in (
                    ('area below a header', shell + rows, [], {'pay'}), ('area below a header, at its end', end, [], {'pay'}),
                    ('sheet that is cut', sheet % -100, [], {'pay'}), ('sheet below the window', sheet % -300, [], {'first', 'pay'}),
                    ('sheet', sheet % 0, [], set()), ('area in an area', nested, [], set()),
                    ('page', page, [], {'cut', 'cut-text', 'left'}), ('scrolled page', page, [{'action': 'scroll', 'delta_y': 500}], {'cut', 'cut-text', 'left'}),
                    ('scroll area', area, [], {'cut', 'cut-text'}), ('locked page', '<!doctype html><body style="overflow:hidden">' + long, [], {'app', 'below'})):
                issues = self.issues(port, path, html, *steps)
                with self.subTest(name):
                    self.assertEqual({code: {row['id'] for row in issues if row['code'] == code} for code in ('offscreen', 'clipped')},
                                     {'offscreen': expected, 'clipped': expected})

    def test_a_table_or_code_that_scrolls_sideways_is_not_offscreen(self):
        cells = '<tr><th>Order<th>Status<th>Total</tr>' + '<tr><td>A1<td>Paid<td>12 EUR</tr>' * 30
        table = '<div style="%s"><table style="width:900px">' + cells + '</table></div>'
        code = '<pre style="%s"><code>' + 'a long line ' * 30 + '</code></pre>'
        tabs = '<div style="overflow-x:auto;overflow-y:hidden;height:20px;white-space:nowrap"><span style="display:inline-block;width:450px;height:40px">Home</span><span>Help</span></div>'
        wide = '<main style="height:300px;overflow-y:auto"><p id=wide style="width:900px">Terms</p><div style="height:900px"></div></main>'
        side = '<div style="overflow-x:auto"><p id=wide style="width:900px">Terms</p></div>'
        with browser() as (port, path):
            for html, expected in ((table % 'overflow-x:auto', set()), (table % 'overflow:auto;max-height:200px', set()), ('<div dir=rtl>' + table % 'overflow-x:auto' + '</div>', set()),
                                   (table % 'overflow-x:auto' + '<script>document.querySelector("div").scrollLeft=9999</script>', set()),
                                   ('<div style="overflow:auto;height:300px"><p>40 orders</p><div style="height:1500px"><table style="width:900px">' + cells + '</table></div></div>', set()),
                                   ('<table style="display:block;overflow:auto;max-height:300px">' + cells.replace('<th>', '<th style="min-width:400px">') + '</table>', set()),
                                   (code % 'overflow-x:auto', set()), (code % 'overflow:auto;height:10px', set()), (tabs, set()), (side, set()), (wide, {'wide'}),
                                   ('<div style="position:fixed;left:200px;width:400px">' + side + '</div>', {'wide'}), ('<p id=wide style="width:900px">Terms</p>', {'wide'})):
                with self.subTest(html[:120]):
                    rows = self.issues(port, path, '<!doctype html><body>' + html)
                    self.assertEqual({row['id'] or row['text'] for row in rows if row['code'] in ('offscreen', 'clipped')}, expected)

    def test_a_dialog_that_blocks_the_page_is_named(self):
        ask = '<!doctype html><body><h1>Shop</h1><button id=del onclick="confirm(\'Delete this item?\')">Delete</button>'
        tap = {'action': 'tap', 'target': {'id': 'del'}}
        with browser() as (port, path):
            with patch.object(local_endpoint, 'timeout_seconds', lambda kind: 2):
                with self.assertRaisesRegex(RuntimeError, 'alert dialog: Sale today'):
                    self.issues(port, path, '<!doctype html><script>alert("Sale today")</script>')
                with self.assertRaisesRegex(RuntimeError, 'confirm dialog: Delete this item'):
                    self.issues(port, path, ask, tap)
                self.issues(port, path, ask)
                manifest = {'schema': schema_ids.ID['deviceMatrix'], 'targets': [{'platform': 'web', 'cdp_port': port, 'ws_path': path, 'density': 2}], 'steps': [tap]}
                with self.assertRaisesRegex(RuntimeError, 'confirm dialog: Delete this item'):
                    device_farm.run_matrix_sync(None, manifest, approval_sha256=device_farm.plan_matrix(manifest)['approval_sha256'])

    def test_a_form_with_an_input_named_id_is_read(self):
        html = """<!doctype html><body><form>Delete this? <input type=hidden name=id value=3><button>Delete</button></form>
            <script>var input=document.querySelector('input');input.__reactFiber$x={stateNode:input};input.__reactFiber$x.self=input.__reactFiber$x</script>"""
        with browser() as (port, path):
            self.assertEqual(self.issues(port, path, html, {'action': 'capture', 'checks': {'expect_text': ['Delete this? Delete']}}), [])

    def test_a_swipe_scrolls_what_is_under_the_finger(self):
        page = '<!doctype html><html style="scroll-behavior:smooth"><body style="margin:0"><p id=at style="position:fixed">%s</p><div style="width:900px;height:3000px"></div><script>scrollTo({top:1000,behavior:"instant"})</script>'
        area = '<!doctype html><body style="margin:0;overflow:hidden"><p id=at style="position:fixed">%s</p><main style="height:100vh;overflow:auto"><div style="height:3000px"></div></main>'
        shown = '<script>onscroll=()=>at.textContent=[scrollX,scrollY];addEventListener("scroll",e=>{if(e.target.scrollTop)at.textContent=e.target.scrollTop},true)</script>'
        swipe = {'action': 'swipe', 'from_coords': [200, 200], 'to_coords': [200, 700]}
        with browser() as (port, path):
            for html, step, expected in ((page, swipe, '0,500'), (page, {**swipe, 'to_coords': [100, 100]}, '100,1100'), (page, {'action': 'scroll', 'delta_y': 90}, '0,1090'),
                                         (page, {**swipe, 'from_coords': [540, 1800], 'to_coords': [540, 1200]}, '0,1600'), (area, {'action': 'scroll'}, '400')):
                with self.subTest(step=step):
                    self.assertEqual(self.issues(port, path, html.replace('%s', '-') + shown, {**step, 'wait_sec': 0.1, 'checks': {'expect_text': [expected]}}), [])

    def test_a_touch_that_does_not_reach_its_target_does_not_pass(self):
        form = '<button id=buy onclick="at.textContent=\'Bought\'"><span>Buy</span></button><input id=mail oninput="at.textContent=value">'
        page = '<!doctype html><body><h1 id=at>Form</h1>%s<div style="height:2000px"></div>' + form
        area = '<!doctype html><body style="margin:0"><h1 id=at style="margin:0;height:50px">Form</h1><main style="height:300px;overflow:auto"><div style="height:900px"></div>' + form + '</main>'
        tap = {'action': 'tap', 'target': {'text': 'Buy'}, 'checks': {'expect_text': ['Bought']}}
        type_text = {'action': 'input_text', 'target': {'id': 'mail'}, 'text': 'me', 'checks': {'expect_text': ['me']}}
        with browser() as (port, path):
            for html, scroll in ((page % '', {'action': 'scroll', 'delta_y': 5000}), (area, {'action': 'swipe', 'from_coords': [200, 200], 'to_coords': [200, -800]})):
                for step in (tap, type_text, {**tap, 'action': 'long_press', 'duration_ms': 1}):
                    with self.subTest(html=html, action=step['action']):
                        with self.assertRaisesRegex(RuntimeError, 'scroll to it first'):
                            self.issues(port, path, html, step)
                        self.assertEqual(self.issues(port, path, html, scroll, step), [])
            # A label over a field, words that let the touch through, and a menu that sticks out of its bar.
            for html, step in (('<input id=mail oninput="at.textContent=value" style="position:absolute;top:100px;left:0"><label for=mail style="position:absolute;top:100px;left:0;width:300px;height:30px">', type_text),
                               ('<button onclick="at.textContent=\'Bought\'"><span style="pointer-events:none">Buy</span></button>', tap),
                               ('<nav style="overflow:hidden;height:20px"><div style="position:absolute;top:200px" onclick="at.textContent=\'Bought\'">Buy</div></nav>', tap)):
                with self.subTest(html):
                    self.assertEqual(self.issues(port, path, '<!doctype html><body><h1 id=at>Form</h1>' + html, step), [])
            # The middle is between two lines of the text, or on the label of a field that only a screen reader sees.
            hidden = 'style="position:absolute;width:1px;height:1px;margin:-1px;overflow:hidden;clip:rect(0,0,0,0)"'
            field = f'<input type=%s id=pick onclick="at.textContent=\'Bought\'" {hidden}>'
            wrapped = '<%s style="width:120px;font:16px/1.5 sans-serif;padding:12px" onclick="at.textContent=\'Bought\'">%s</%s>'
            two_lines = {**tap, 'target': {'text': 'Continue to payment'}}
            pick = {**tap, 'target': {'id': 'pick'}}
            # A box that shortens a text or hides it from the eye does not take the touch away from the button around it.
            cut = f'<div style="display:flex;width:300px" onclick="at.textContent=\'Bought\'"><div style="width:100px;flex:none;overflow:hidden;white-space:nowrap;text-overflow:ellipsis"><span>{"A long name of a product " * 2}</span></div><b>12 EUR</b></div>'
            icon = f'<button style="width:200px;height:44px;text-align:left" onclick="at.textContent=\'Bought\'"><svg width=20 height=20></svg><span {hidden}><span>Close</span></span></button>'
            for html, step in ((cut, {**tap, 'target': {'text': ("A long name of a product " * 2).strip()}}), (icon, {**tap, 'target': {'text': 'Close'}}),
                               (wrapped % ('button', '<span>Continue to payment</span>', 'button'), two_lines),
                               (wrapped % ('div', '<span>Continue to payment</span>', 'div'), two_lines),
                               (wrapped % ('button', '<span>New <span>Continue to payment</span></span>', 'button'), two_lines),
                               *((f'<label style="display:block;padding:12px">{inside}Card</label>', pick)
                                 for inside in (field % 'radio', field % 'checkbox', f'<span {hidden}>{field % "radio"}</span>'))):
                with self.subTest(html):
                    self.assertEqual(self.issues(port, path, '<!doctype html><body><h1 id=at>Form</h1>' + html, step), [])
                    with self.assertRaisesRegex(RuntimeError, 'scroll to it first'):
                        self.issues(port, path, '<!doctype html><body><h1 id=at>Form</h1><main style="height:300px;overflow:auto"><div style="height:500px"></div>' + html + '</main>', step)

    def test_only_a_page_that_really_answered_and_a_touch_that_did_something_pass(self):
        class Shop(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                status = {'/': 200, '/late': 200, '/moved': 302}.get(self.path, 500 if self.path == '/broken' else 404)
                body = b'<!doctype html><h1 id=at>Shop</h1><a id=gone href="/gone">More</a><button id=late onclick="setTimeout(()=>at.textContent=1,600)">Pay</button>'
                self.send_response(status)
                self.send_header('Content-Type', 'text/html')
                self.send_header('Content-Length', str(len(body)))
                if status == 302:
                    self.send_header('Location', '/')
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Shop)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close), self.addCleanup(server.shutdown)
        site = f'http://127.0.0.1:{server.server_port}'
        with browser() as (port, path):
            def run(*steps):
                manifest = {'schema': schema_ids.ID['deviceMatrix'], 'targets': [{'platform': 'web', 'cdp_port': port, 'ws_path': path, 'density': 2}], 'steps': list(steps)}
                report = device_farm.run_matrix_sync(None, manifest, approval_sha256=device_farm.plan_matrix(manifest)['approval_sha256'])
                last = report['runs'][0]['steps'][-1]
                return report['status'], last['failures'] + [item['code'] for item in last['unobserved']]
            opened = {'action': 'open_url', 'url': site + '/'}
            for steps, expected in (
                    ([opened], ('passed', [])), ([{**opened, 'url': site + '/moved'}], ('passed', [])),
                    ([{**opened, 'url': site + '/gone'}], ('failed', ['page-error:404'])), ([{**opened, 'url': site + '/broken'}], ('failed', ['page-error:500'])),
                    ([{**opened, 'url': site + '/gone', 'checks': {'page_status': 404}}], ('passed', [])),
                    ([opened, {'action': 'tap', 'target': {'id': 'gone'}, 'wait_sec': 0.5}], ('failed', ['page-error:404'])),
                    ([opened, {'action': 'tap', 'coords': [400, 500]}], ('unverified', ['touch-effect'])),
                    ([opened, {'action': 'tap', 'target': {'id': 'late'}}], ('passed', []))):
                with self.subTest(steps=steps):
                    self.assertEqual(run(*steps), expected)
            with self.assertRaisesRegex(RuntimeError, 'outside the screen of 500 x'):
                run(opened, {'action': 'tap', 'coords': [100, 900]})

    def test_a_layer_that_hides_text_is_an_overlap(self):
        bar = '<!doctype html><body style="margin:0"><div style="position:fixed;top:0;left:0;right:0;height:60px;background:#fff">Sale today</div><h1 style="margin:10px 0">Welcome</h1>'
        banner = '<!doctype html><body style="margin:0"><button style="margin-top:20px">Pay now</button><div style="position:fixed;top:0;left:0;right:0;height:120px">Cookies</div>'
        notice = '<!doctype html><body style="margin:0"><main style="height:300px;overflow:auto"><p>Article</p></main><div style="position:absolute;top:0;left:0;right:0;height:90px">Notice</div>'
        with browser() as (port, path):
            for html in (bar, bar + '<div style="height:3000px"></div>', banner, notice):
                with self.subTest(html):
                    self.assertEqual([row['code'] for row in self.issues(port, path, html)], ['overlap'])


if __name__ == '__main__':
    unittest.main()
