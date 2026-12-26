#!/usr/bin/env python3
"""Interactive Verification Companion Studio & Loopback Bridge for Draftmaru v2."""
from __future__ import annotations

if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import base64
import hmac
import html
import http.server
import json
from pathlib import Path
import re
import secrets
import signal
import sys
import threading

import blob_store
import design_device_diff
import daemon_rpc
import figma_workspace
import local_endpoint
import private_io
import runtime_limits

_SHA256_HEX_RE = re.compile(r'[a-f0-9]{64}')
_TOKEN_BYTES = 32
_STUDIO_CSP = (
    "default-src 'none'; "
    "img-src 'self' data: blob:; "
    "style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; "
    "connect-src 'self'"
)


def _studio_max_body_bytes() -> int:
    return int(runtime_limits.LIMITS['designDeviceDiff']['maxStudioBodyBytes'])


def _embed_json_for_script(data) -> str:
    raw = json.dumps(data, ensure_ascii=False)
    return raw.replace('<', '\\u003c')


def _data_uri_or_route(blob_map: dict[str, bytes] | None, sha: str | None) -> str:
    if not sha:
        return ''
    if blob_map is not None:
        return 'data:image/png;base64,' + base64.b64encode(blob_map[sha]).decode('ascii') if sha in blob_map else ''
    return f'api/blob/{sha}' if _SHA256_HEX_RE.fullmatch(sha) else ''


def _report_diffs(report: dict) -> list[dict]:
    """The rows of a report on several devices, or the report on one device itself."""
    return list(report.get('diffs') or []) or ([report] if report.get('issues') is not None else [])


def _with_verdicts(workspace: Path, report: dict) -> dict:
    return {**report, 'diffs': [design_device_diff.apply_verdicts(workspace, row) for row in _report_diffs(report)]}


def _report_pictures(workspace: Path, report: dict) -> dict[str, bytes]:
    """Stored pictures that a standalone page needs, because it has no server to ask."""
    pictures = {}
    for row in (report, *(report.get('diffs') or [])):
        for sha in (row.get('figma_screenshot_sha256'), row.get('device_screenshot_sha256'), (row.get('visual') or {}).get('heatmap_sha256')):
            if sha:
                try:
                    pictures[sha] = blob_store.get_blob(workspace, sha)
                except FileNotFoundError:
                    pass
    return pictures


def render_studio_html(
    report: dict,
    *,
    api_token: str | None = None,
    blobs: dict[str, bytes] | None = None,
) -> str:
    """Render an offline-safe CSP-hardened HTML Verification Companion Studio."""
    if not isinstance(report, dict):
        raise ValueError('Verification studio requires a report object')
    diffs = _report_diffs(report)

    title = html.escape(str(report.get('name') or 'Draftmaru Verification Companion Studio'), quote=True)
    figma_frame_id = html.escape(str(report.get('figma_frame_id') or (diffs[0].get('figma_frame_id') if diffs else '') or ''), quote=True)
    figma_file_key = html.escape(str(report.get('figma_file_key') or ''), quote=True)
    figma_page_id = html.escape(str(report.get('figma_page_id') or ''), quote=True)

    prepared_diffs = []
    for row in diffs:
        visual = row.get('visual') or {}
        lacks = design_device_diff.unobserved(row)
        prepared_diffs.append({
            'run_id': row.get('run_id', ''),
            'platform': row.get('platform', ''),
            'axis': row.get('axis', {}),
            'figma_frame_id': row.get('figma_frame_id', ''),
            'device_screen': row.get('device_screen') or [],
            'status': 'unverified' if lacks and row.get('status') == 'passed' else row.get('status', 'unverified'),
            'counts': row.get('counts', {}),
            'unobserved': lacks,
            'issues': row.get('issues', []),
            'mean_ssim': visual.get('mean_ssim'),
            'figma_src': _data_uri_or_route(blobs, row.get('figma_screenshot_sha256') or report.get('figma_screenshot_sha256')),
            'device_src': _data_uri_or_route(blobs, row.get('device_screenshot_sha256')),
            'heatmap_src': _data_uri_or_route(blobs, visual.get('heatmap_sha256')),
            'chrome_masks': visual.get('chrome_masks_applied') or [],
        })

    client_state = {
        'title': report.get('name') or 'Draftmaru Verification Companion Studio',
        'figma_file_key': report.get('figma_file_key') or '',
        'figma_page_id': report.get('figma_page_id') or '',
        'figma_revision': report.get('figma_revision') or '',
        'graph_sha256': report.get('graph_sha256') or '',
        'api_token': api_token or '',
        'diffs': prepared_diffs,
    }

    cards_html = []
    for idx, d in enumerate(prepared_diffs):
        run_label = html.escape(str(d['run_id'] or d['platform']), quote=True)
        plat = html.escape(str(d['platform']), quote=True)
        stat = html.escape(str(d['status']), quote=True)
        fix_n = int((d.get('counts') or {}).get('fix-required', 0))
        var_n = int((d.get('counts') or {}).get('platform-variance', 0))
        cards_html.append(
            f'<button class="target-card{" active" if idx == 0 else ""}" data-idx="{idx}">'
            f'<strong>{run_label}</strong>'
            f'<span class="meta">{plat} · {stat} · Fix {fix_n} / Var {var_n}</span>'
            + ''.join(f'<span class="meta" title="{html.escape(item["how"], quote=True)}">Not observed: {html.escape(item["code"], quote=True)}</span>'
                      for item in d['unobserved']) +
            f'</button>'
        )

    state_json = _embed_json_for_script(client_state)
    return (
        '<!DOCTYPE html>\n'
        '<html lang="ko">\n'
        '<head>\n'
        '<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{_STUDIO_CSP}">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>{title}</title>\n'
        '<style>\n'
        'body{margin:0;font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;}\n'
        'header{padding:16px 24px;background:#1e293b;border-bottom:1px solid #334155;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;}\n'
        '.targets{display:flex;gap:8px;padding:12px 24px;overflow-x:auto;background:#111827;}\n'
        '.target-card{background:#1e293b;color:#e2e8f0;border:1px solid #334155;border-radius:8px;padding:8px 12px;cursor:pointer;display:flex;flex-direction:column;text-align:left;}\n'
        '.target-card.active{border-color:#38bdf8;background:#0c4a6e;}\n'
        '.target-card .meta{font-size:12px;color:#94a3b8;}\n'
        '.toolbar{padding:12px 24px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;border-bottom:1px solid #1e293b;}\n'
        '.btn{background:#2563eb;color:#fff;border:none;border-radius:6px;padding:6px 12px;cursor:pointer;font-size:13px;}\n'
        '.btn.secondary{background:#334155;}\n'
        '.stage{padding:16px 24px;display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start;}\n'
        '.pane{background:#1e293b;border-radius:10px;padding:12px;border:1px solid #334155;}\n'
        '.overlay-box{position:relative;overflow:hidden;min-height:180px;background:#020617;border-radius:8px;display:flex;justify-content:center;align-items:center;}\n'
        '.overlay-box img{max-width:100%;display:block;}\n'
        '.beside{display:flex;gap:8px;align-items:flex-start;}\n'
        '.beside img{min-width:0;max-width:calc(50% - 4px);}\n'
        '.over{position:relative;}\n'
        '.over img + img{position:absolute;top:0;left:0;width:100%;height:100%;}\n'
        'table{width:100%;border-collapse:collapse;font-size:13px;}\n'
        'th,td{padding:8px;border-bottom:1px solid #334155;text-align:left;}\n'
        '.badge{padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;}\n'
        '.fix-required{background:#7f1d1d;color:#fecaca;}\n'
        '.platform-variance{background:#78350f;color:#fde68a;}\n'
        '.approved{background:#14532d;color:#bbf7d0;}\n'
        '</style>\n'
        '</head>\n'
        '<body>\n'
        '<header>\n'
        f'<div><h1 style="margin:0;font-size:18px;">{title}</h1>'
        f'<div style="font-size:12px;color:#94a3b8;">Frame: {figma_frame_id} · File: {figma_file_key} · Page: {figma_page_id}</div></div>\n'
        '<div style="display:flex;gap:8px;">\n'
        '<button class="btn secondary" id="btn-place-overlay">Place Canvas Overlay</button>\n'
        '<button class="btn secondary" id="btn-clear-overlay">Clear Canvas Overlay</button>\n'
        '<button class="btn" id="btn-signoff">Generate Sign-Off Receipt</button>\n'
        '</div>\n'
        '</header>\n'
        f'<div class="targets">{"".join(cards_html)}</div>\n'
        '<div class="toolbar">\n'
        '<label>Mode: <select id="view-mode">'
        '<option value="side-by-side">Side-by-Side</option>'
        '<option value="swipe">Swipe Slider</option>'
        '<option value="onion">Onion Skin</option>'
        '<option value="heatmap">Diff Heatmap</option>'
        '</select></label>\n'
        '<label>Blend / Split: <input type="range" id="blend-range" min="0" max="100" value="50"></label>\n'
        '<span id="status-msg" style="font-size:12px;color:#38bdf8;"></span>\n'
        '</div>\n'
        '<div class="stage">\n'
        '<div class="pane"><h3 style="margin-top:0;">Visual Diff Preview</h3>'
        '<div class="overlay-box" id="visual-stage"></div></div>\n'
        '<div class="pane"><h3 style="margin-top:0;">Tri-Layer Issues & Verdicts</h3>'
        '<table><thead><tr><th>Layer</th><th>Code</th><th>Element</th><th>Verdict</th><th>Actions</th></tr></thead>'
        '<tbody id="issues-body"></tbody></table></div>\n'
        '</div>\n'
        f'<script id="studio-state" type="application/json">{state_json}</script>\n'
        '<script>\n'
        '(function(){\n'
        'var state = JSON.parse(document.getElementById("studio-state").textContent);\n'
        'var activeIdx = 0;\n'
        'function postApi(url, body, done){\n'
        '  var headers = {"Content-Type": "application/json"};\n'
        '  if (state.api_token) headers["Authorization"] = "Bearer " + state.api_token;\n'
        '  return fetch(url, {method: "POST", headers: headers, body: JSON.stringify(body)}).then(function(r){\n'
        '    return r.json().then(function(res){ if (!r.ok) throw new Error(res.error || "HTTP " + r.status); return res; });\n'
        '  }).then(function(res){ say(done ? done(res) : "Done"); }).catch(function(error){ say(error.message); });\n'
        '}\n'
        'function say(text){ document.getElementById("status-msg").textContent = text; }\n'
        'function render(){\n'
        '  var cur = state.diffs[activeIdx] || {issues: []};\n'
        '  var stage = document.getElementById("visual-stage");\n'
        '  stage.textContent = "";\n'
        '  var mode = document.getElementById("view-mode").value;\n'
        '  var pct = Number(document.getElementById("blend-range").value) / 100;\n'
        '  if (cur.figma_src || cur.device_src || cur.heatmap_src) {\n'
        '    if (mode === "heatmap" && cur.heatmap_src) {\n'
        '      var im = document.createElement("img"); im.src = cur.heatmap_src; stage.appendChild(im);\n'
        '    } else {\n'
        '      var beside = mode === "side-by-side";\n'
        '      var box = document.createElement("div"); box.className = beside ? "beside" : "over"; stage.appendChild(box);\n'
        '      [[cur.figma_src, "Figma design"], [cur.device_src, "Device screenshot"]].forEach(function(row, n){\n'
        '        if (!row[0]) return;\n'
        '        var im2 = document.createElement("img"); im2.src = row[0]; im2.alt = row[1]; box.appendChild(im2);\n'
        '        if (n && mode === "onion") im2.style.opacity = String(pct);\n'
        '        if (n && mode === "swipe") im2.style.clipPath = "inset(0 " + Math.round(100 - pct * 100) + "% 0 0)";\n'
        '      });\n'
        '    }\n'
        '  } else {\n'
        '    stage.textContent = "Tree-only observation (SSIM: " + String(cur.mean_ssim != null ? cur.mean_ssim : "n/a") + ")";\n'
        '  }\n'
        '  var tbody = document.getElementById("issues-body");\n'
        '  tbody.textContent = "";\n'
        '  (cur.issues || []).forEach(function(issue){\n'
        '    var tr = document.createElement("tr");\n'
        '    [issue.layer || "", issue.code || "", issue.semantic_id || issue.figma_node_id || ""].forEach(function(val){\n'
        '      var td = document.createElement("td"); td.textContent = String(val); tr.appendChild(td);\n'
        '    });\n'
        '    var tdV = document.createElement("td");\n'
        '    var badge = document.createElement("span"); badge.className = "badge " + (issue.verdict || "fix-required"); badge.textContent = issue.verdict || "fix-required";\n'
        '    tdV.appendChild(badge); tr.appendChild(tdV);\n'
        '    var tdA = document.createElement("td");\n'
        '    if (issue.figma_node_id) {\n'
        '      var jb = document.createElement("button"); jb.className = "btn secondary"; jb.textContent = "Jump";\n'
        '      jb.onclick = function(){ postApi("/api/jump", {node_id: issue.figma_node_id, file_key: state.figma_file_key, page_id: state.figma_page_id}); };\n'
        '      tdA.appendChild(jb);\n'
        '    }\n'
        '    ["approved", "platform-variance"].forEach(function(st){\n'
        '      var wb = document.createElement("button"); wb.className = "btn secondary"; wb.style.marginLeft = "4px";\n'
        '      wb.textContent = st === "approved" ? "Approve" : "Waive";\n'
        '      wb.onclick = function(){ postApi("/api/verdict", {fingerprint: issue.fingerprint, status: st, reason: "Studio decision"}, function(){ issue.verdict = st; render(); return "Saved"; }); };\n'
        '      tdA.appendChild(wb);\n'
        '    });\n'
        '    tr.appendChild(tdA);\n'
        '    tbody.appendChild(tr);\n'
        '  });\n'
        '}\n'
        'document.querySelectorAll(".target-card").forEach(function(btn){\n'
        '  btn.onclick = function(){ activeIdx = Number(btn.getAttribute("data-idx")); render(); };\n'
        '});\n'
        'document.getElementById("view-mode").onchange = render;\n'
        'document.getElementById("blend-range").oninput = render;\n'
        'document.getElementById("btn-place-overlay").onclick = function(){\n'
        '  var cur = state.diffs[activeIdx] || {};\n'
        '  var screen = cur.device_screen || [];\n'
        '  postApi("/api/overlay", {action: "place", device_width: screen[0], device_height: screen[1], file_key: state.figma_file_key, page_id: state.figma_page_id, target_frame_id: cur.figma_frame_id, label: cur.run_id, issues: cur.issues || []});\n'
        '};\n'
        'document.getElementById("btn-clear-overlay").onclick = function(){\n'
        '  var cur = state.diffs[activeIdx] || {};\n'
        '  postApi("/api/overlay", {action: "clear", file_key: state.figma_file_key, page_id: state.figma_page_id, target_frame_id: cur.figma_frame_id});\n'
        '};\n'
        'document.getElementById("btn-signoff").onclick = function(){\n'
        '  postApi("/api/signoff", {figma_file_key: state.figma_file_key, figma_page_id: state.figma_page_id, figma_revision: state.figma_revision, graph_sha256: state.graph_sha256},\n'
        '    function(res){ return "Sign-off gate: " + res.release_gate + ". Receipt: signoffs/" + res.payload_sha256.slice(0, 12) + ".json in the workspace"; });\n'
        '};\n'
        'render();\n'
        '})();\n'
        '</script>\n'
        '</body>\n'
        '</html>\n'
    )


def _dispatch_studio_overlay(workspace, daemon_socket: Path | None, *, file_key: str, page_id: str, payload: dict) -> dict:
    sock = daemon_rpc.resolve_socket_path(workspace, daemon_socket)
    if sock.exists():
        try:
            return daemon_rpc.rpc_call(
                sock,
                'overlay.dispatch',
                {'file_key': file_key, 'page_id': page_id, 'payload': payload},
            )
        except (OSError, RuntimeError, ValueError):
            pass
    import figma_control
    res = figma_control.run_dynamic_plan(
        workspace,
        kind='device-overlay',
        file_key=file_key,
        page_id=page_id,
        payload=payload,
    )
    if res.get('state') != 'ok':
        raise RuntimeError(res.get('error') or f"Dynamic plan {res.get('state')}")
    return {
        'plan_id': res['plan_id'],
        'session_id': res.get('session_id'),
        'status': 'ok',
        'transport': 'control-poll',
        'readback': res.get('result'),
    }


class DeviceReviewStudioServer:
    """Loopback Verification Companion Studio bridging Figma WS daemon and workspace verdicts."""

    def __init__(
        self,
        workspace,
        report: dict,
        *,
        port: int = 0,
        token: str | None = None,
        daemon_socket: Path | None = None,
    ) -> None:
        self.workspace = workspace
        self.report = report
        self._token = token or secrets.token_hex(_TOKEN_BYTES)
        # The page holds the token, so only somebody who knows this address may read it.
        self._prefix = f'/{secrets.token_urlsafe(16)}/'
        self._requested_port = port
        self.daemon_socket = daemon_socket
        self._server: http.server.HTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def _design(self, **given) -> dict:
        """The request's own values first, then those of the report."""
        found = {key: value or self.report.get(key) for key, value in given.items()}
        missing = [key for key, value in found.items() if not value]
        if missing:
            raise ValueError(f'The report has no {", ".join(missing)}. Add what is missing to the Figma frame file and run compare again.')
        return found

    def start(self) -> dict:
        studio = self
        max_bytes = _studio_max_body_bytes()

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _valid_host(self) -> bool:
                host = (self.headers.get('Host') or '').strip()
                return host in local_endpoint.accepted_host_headers(studio.port)

            def _valid_auth(self) -> bool:
                auth = self.headers.get('Authorization') or ''
                return auth.startswith('Bearer ') and hmac.compare_digest(auth[7:].strip(), studio._token)

            def _send_html(self, status: int, html_text: str) -> None:
                body = html_text.encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Security-Policy', _STUDIO_CSP)
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Connection', 'close')
                self.end_headers()
                self.wfile.write(body)

            def _send_json(self, status: int, payload: dict) -> None:
                local_endpoint.send_json_reply(self, status, payload, origins=(), ensure_ascii=True, close=True)

            def do_GET(self):
                if not self._valid_host():
                    self._send_json(403, {'error': 'forbidden-host'})
                    return
                name = self.path.removeprefix(studio._prefix)
                if name == self.path:
                    self._send_json(404, {'error': 'not-found'})
                    return
                if not name or name.startswith('?'):
                    try:
                        report = _with_verdicts(studio.workspace, studio.report)
                    except (OSError, ValueError) as exc:
                        self._send_json(500, {'error': str(exc)})
                        return
                    self._send_html(200, render_studio_html(report, api_token=studio._token))
                    return
                if name.startswith('api/blob/'):
                    digest = name[len('api/blob/'):].strip()
                    if not _SHA256_HEX_RE.fullmatch(digest):
                        self._send_json(400, {'error': 'invalid-blob-digest'})
                        return
                    try:
                        raw = blob_store.get_blob(studio.workspace, digest)
                    except (FileNotFoundError, ValueError):
                        self._send_json(404, {'error': 'blob-not-found'})
                        return
                    self.send_response(200)
                    self.send_header('Content-Type', 'image/png')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('Cache-Control', 'private, max-age=300')
                    self.send_header('Content-Length', str(len(raw)))
                    self.send_header('Connection', 'close')
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self._send_json(404, {'error': 'not-found'})

            def do_POST(self):
                if not self._valid_host():
                    self._send_json(403, {'error': 'forbidden-host'})
                    return
                if not self._valid_auth():
                    self._send_json(401, {'error': 'unauthorized'})
                    return
                raw_length = self.headers.get('Content-Length') or '0'
                length = int(raw_length) if raw_length.isdecimal() else 0
                if length > max_bytes:
                    self._send_json(413, {'error': 'payload-too-large'})
                    return
                try:
                    body = json.loads(self.rfile.read(length).decode('utf-8')) if length else {}
                except ValueError:
                    body = None
                if not isinstance(body, dict):
                    self._send_json(400, {'error': 'invalid-json'})
                    return

                try:
                    if self.path == '/api/verdict':
                        entry = design_device_diff.record_verdict(
                            studio.workspace,
                            fingerprint=body['fingerprint'],
                            status=body['status'],
                            reason=body.get('reason', ''),
                            reviewer=body.get('reviewer', 'codex-user'),
                        )
                        self._send_json(200, {'ok': True, 'verdict': entry})
                        return

                    if self.path in ('/api/jump', '/api/overlay'):
                        design = studio._design(figma_file_key=body.get('file_key'), figma_page_id=body.get('page_id'))

                    if self.path == '/api/jump':
                        res = _dispatch_studio_overlay(
                            studio.workspace,
                            studio.daemon_socket,
                            file_key=design['figma_file_key'],
                            page_id=design['figma_page_id'],
                            payload={'action': 'jump', 'nodeId': body['node_id']},
                        )
                        self._send_json(200, {'ok': True, 'daemon': res})
                        return

                    if self.path == '/api/overlay':
                        res = _dispatch_studio_overlay(
                            studio.workspace,
                            studio.daemon_socket,
                            file_key=design['figma_file_key'],
                            page_id=design['figma_page_id'],
                            payload={
                                'action': body.get('action', 'place'),
                                'targetFrameId': body.get('target_frame_id'),
                                'label': body.get('label', 'Device Verify'),
                                'issues': body.get('issues', []),
                                'deviceWidth': body.get('device_width'),
                                'deviceHeight': body.get('device_height'),
                                'visible': body.get('visible', True),
                            },
                        )
                        self._send_json(200, {'ok': True, 'daemon': res})
                        return

                    if self.path == '/api/signoff':
                        receipt = design_device_diff.create_signoff(
                            studio.workspace,
                            **studio._design(**{key: body.get(key) for key in ('figma_file_key', 'figma_page_id', 'figma_revision', 'graph_sha256')}),
                            target_diffs=_report_diffs(studio.report),
                            reviewer=body.get('reviewer', 'codex-user'),
                            notes=body.get('notes', ''),
                        )
                        private_io.atomic_write_json(figma_workspace.private_dir(studio.workspace) / 'signoffs' / f"{receipt['payload_sha256'][:12]}.json", receipt)
                        self._send_json(200, receipt)
                        return
                except (KeyError, ValueError, RuntimeError, OSError) as exc:
                    self._send_json(400, {'error': str(exc)})
                    return

                self._send_json(404, {'error': 'not-found'})

        srv = local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, int(self._requested_port)), Handler)
        self._server = srv
        self.port = int(srv.server_port)
        self._thread = threading.Thread(target=srv.serve_forever, daemon=True)
        self._thread.start()
        return {
            'url': local_endpoint.origin(self.port) + self._prefix,
            'port': self.port,
            'token': self._token,
        }

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    ren = sub.add_parser('render', help='Render standalone Verification Companion Studio HTML')
    ren.add_argument('--report', type=Path, required=True)
    ren.add_argument('--workspace', type=Path, help='Put the stored screenshots of this workspace into the page')
    ren.add_argument('--out', type=Path, required=True)
    srv = sub.add_parser('serve', help='Serve Verification Companion Studio on loopback HTTP')
    srv.add_argument('--workspace', type=Path, required=True)
    srv.add_argument('--report', type=Path, required=True)
    srv.add_argument('--port', type=int, default=0)
    srv.add_argument('--daemon-socket', type=Path)
    args = parser.parse_args(argv)
    try:
        report = json.loads(args.report.read_bytes())
        if args.command == 'render':
            pictures = {}
            if args.workspace and isinstance(report, dict):
                report = _with_verdicts(args.workspace, report)
                pictures = _report_pictures(args.workspace, report)
            html_out = render_studio_html(report, blobs=pictures)
            private_io.atomic_write(args.out, html_out.encode('utf-8'), create_parent=True, mode=private_io.PRIVATE_FILE_MODE)
            print(json.dumps({'status': 'rendered', 'out': str(args.out)}, ensure_ascii=False))
            return 0
        server = DeviceReviewStudioServer(
            args.workspace,
            report,
            port=args.port,
            daemon_socket=args.daemon_socket,
        )
        stop_event = threading.Event()
        # Before the port is announced: a stop request right after it must also end cleanly.
        previous = {number: signal.signal(number, lambda _signum, _frame: stop_event.set()) for number in (signal.SIGINT, signal.SIGTERM)}
        try:
            print(json.dumps(server.start(), ensure_ascii=False), flush=True)
            stop_event.wait()
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)
            server.stop()
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f'device-review-studio: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
