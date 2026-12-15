#!/usr/bin/env python3
"""Open the documentation shipped with Figma Flow."""

import argparse
from http.server import BaseHTTPRequestHandler
import mimetypes
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import shutil
import subprocess
import sys
from threading import Thread
from time import monotonic
from urllib.parse import unquote

import local_endpoint


ROOT = Path(__file__).resolve().parents[1] / 'library' / 'docs-site'
LOCALES = {'ko': '', 'ja': '/ja'}
AUDIENCES = {'home': '/', 'user': '/user/', 'dev': '/dev/'}
IDLE_SECONDS = 900
START_TIMEOUT = 5


def bundled_file(root, request_path):
    try:
        path = unquote(request_path.partition('?')[0], errors='strict')
        if not path.startswith('/') or any(char in path for char in ('\\', '\x00', '%', ':')):
            return None
        if path.endswith('/'):
            path += 'index.html'
        parts = path[1:].split('/')
        if any(not part or part.startswith('.') for part in parts):
            return None
        target = root.joinpath(*parts)
        if target.resolve(strict=True) == target and target.is_file():
            return target
    except (OSError, RuntimeError, UnicodeError):
        pass
    return None


def check_bundle():
    for prefix in LOCALES.values():
        for page in AUDIENCES.values():
            if bundled_file(ROOT, prefix + page) is None:
                raise ValueError(f'Bundled documentation is incomplete at {prefix + page}. '
                                 'Use an install containing the prebuilt library/docs-site/ directory.')


class DocsHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(START_TIMEOUT)

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.do_HEAD(send_body=True)

    def do_HEAD(self, send_body=False):
        if self.headers.get_all('Host') != [self.server.host]:
            return self.send_error(400)
        target = bundled_file(ROOT, self.path)
        if target is None:
            return self.send_error(404)
        try:
            source = target.open('rb')
        except OSError:
            return self.send_error(404)
        with source:
            try:
                self.server.last_activity = monotonic()
                content_type = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
                if content_type.startswith('text/'):
                    content_type += '; charset=utf-8'
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(os.fstat(source.fileno()).st_size))
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                if send_body:
                    shutil.copyfileobj(source, self.wfile)
            except OSError:
                self.close_connection = True


def serve(route):
    with local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, 0), DocsHandler) as server:
        server.host = local_endpoint.bind_header(server.server_port)
        server.timeout = 1
        server.last_activity = monotonic()
        print(local_endpoint.bind_origin(server.server_port) + route, flush=True)
        while monotonic() - server.last_activity < IDLE_SECONDS:
            server.handle_request()


def start_detached():
    child = subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve()),
                              *sys.argv[1:], '--no-open'],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True,
                             start_new_session=os.name == 'posix',
                             creationflags=subprocess.DETACHED_PROCESS if os.name == 'nt' else 0)
    ready = SimpleQueue()
    reader = Thread(target=lambda: ready.put(child.stdout.readline()), daemon=True)
    reader.start()
    try:
        url = ready.get(timeout=START_TIMEOUT).strip()
        if not url:
            child.wait()
            raise OSError('The documentation server exited before it was ready.')
        return url
    except (Empty, KeyboardInterrupt) as error:
        child.kill()
        child.wait()
        if isinstance(error, Empty):
            raise OSError('The documentation server did not start in time.') from error
        raise
    finally:
        reader.join()
        child.stdout.close()


def open_browser(url):
    if os.name == 'nt':
        os.startfile(url)
    else:
        browser_opener = 'open' if sys.platform == 'darwin' else 'xdg-open'
        subprocess.run([browser_opener, url], check=True, timeout=START_TIMEOUT,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--locale', choices=LOCALES, default='ko')
    parser.add_argument('--audience', choices=('user', 'dev'), default='home')
    parser.add_argument('--no-open', action='store_true', help='print the URL and serve in the foreground')
    args = parser.parse_args()
    try:
        check_bundle()
        if args.no_open:
            serve(LOCALES[args.locale] + AUDIENCES[args.audience])
            return 0
        url = start_detached()
        print(url, flush=True)
        open_browser(url)
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f'Figma Flow docs: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
