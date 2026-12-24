"""Drive the local review page through the isolated Draftmaru Playwright MCP."""
import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import select
import subprocess
import tempfile
import threading

import browser_access
import local_endpoint
from graph_document import read_json
from platform_verify import SAMPLE, sha

PAGE = SAMPLE / 'web/index.html'
CONFIG = Path('.figma-flow/playwright-mcp.json')


def identity():
    return dict(build=sha(PAGE.read_bytes()), config=sha(CONFIG.read_bytes()),
                browser='chrome', protocol='isolated-playwright-mcp')


class SamplePage(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.split('?')[0] != '/' or self.headers.get('Host') != local_endpoint.bind_header(self.server.server_port):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(self.server.content)


@contextmanager
def browser(directory):
    config = read_json(CONFIG)
    if (config.get('browser') != {'isolated':True, 'contextOptions':{'serviceWorkers':'block'}} or
            config.get('network', {}).get('allowedOrigins') != [] or
            config.get('server', {}).get('host') != local_endpoint.BIND_HOST or
            set(config) != {'browser','network','server','capabilities'} or config['capabilities'] != ['config']):
        raise ValueError('Use the project browser_access.py --auto-allow configuration')
    server = browser_access.configure_auto_allow(CONFIG)['mcp_server']
    process = subprocess.Popen([server['command'], *server['args'], '--headless', '--output-dir', directory],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    request_id = 0
    received = b''

    def reply_line():
        # Read the pipe itself: a buffered reader hides the lines it already holds from select().
        nonlocal received
        while b'\n' not in received:
            if not select.select([process.stdout], [], [], server['tool_timeout_sec'])[0]:
                raise TimeoutError('Verification browser did not respond')
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                raise ValueError('Verification browser stopped')
            received += chunk
        line, received = received.split(b'\n', 1)
        return json.loads(line)

    def rpc(method, params):
        nonlocal request_id
        request_id += 1
        message = dict(jsonrpc='2.0', method=method, params=params)
        if method != 'notifications/initialized':
            message['id'] = request_id
        process.stdin.write(json.dumps(message).encode() + b'\n')
        process.stdin.flush()
        if 'id' not in message:
            return
        while True:
            reply = reply_line()
            if reply.get('id') == request_id:
                if 'error' in reply or reply.get('result', {}).get('isError'):
                    raise ValueError('Browser command failed: ' + params.get('name', method))
                return reply['result']

    def call(name, **arguments):
        return rpc('tools/call', dict(name=name, arguments=arguments))['content']

    try:
        rpc('initialize', dict(protocolVersion='2025-06-18', capabilities={},
                              clientInfo=dict(name='figma-flow', version='1')))
        rpc('notifications/initialized', {})
        settings = json.loads(call('browser_get_config')[0]['text'].split('### Result\n')[1])
        if (settings['browser']['isolated'] is not True or settings['network'] != config['network']
                or settings['server'] != config['server'] or settings['browser']['launchOptions']['channel'] != 'chrome'):
            raise ValueError('Browser access settings differ')
        yield call
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=10)
        process.stdout.close()


def run(steps, fault, large, capture):
    with local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, 0), SamplePage) as server:
        server.content = PAGE.read_bytes()
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory, browser(directory) as call:
                url = local_endpoint.bind_origin(server.server_port) + '/?fault=' + fault + ('&large' if large else '')
                call('browser_resize', width=640, height=960)
                call('browser_navigate', url=url)
                for index, step in enumerate(steps):
                    if index:
                        snapshot = call('browser_snapshot')[0]['text']
                        match = re.search('button "' + re.escape(step['action']) + r'"[^\n]*?\[ref=(\w+)\]', snapshot)
                        if not match:
                            raise ValueError('Expected action absent: ' + step['action'])
                        call('browser_click', target=match[1], element=step['action'])
                    result = call('browser_evaluate', function="""() => {
                      const total = document.querySelector('#total'), box = total.getBoundingClientRect();
                      return {state:document.querySelector('#state').textContent, dates:document.querySelector('#dates').textContent,
                        amount:total.textContent, bounds:[box.left,box.top,box.right,box.bottom],
                        visible:box.width > 0 && box.height > 0 && total.scrollWidth <= total.clientWidth &&
                          total.scrollHeight <= total.clientHeight && box.right <= innerWidth && box.bottom <= innerHeight &&
                          box.left >= 0 && box.top >= 0 && total.checkVisibility({opacityProperty:true,visibilityProperty:true}),
                        browser:navigator.userAgent, font:getComputedStyle(total).fontSize, url:location.href};
                    }""")[0]['text']
                    actual = json.JSONDecoder().raw_decode(result.split('### Result\n')[1])[0]
                    if actual.pop('url') != url:
                        raise ValueError('Browser target changed')
                    screen = call('browser_take_screenshot', type='png')
                    capture(actual, base64.b64decode(next(item['data'] for item in screen if item['type'] == 'image')))
        finally:
            server.shutdown()
            thread.join()
