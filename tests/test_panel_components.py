"""Shared panel structure and DOM behavior; no live Figma claim."""
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from panel_components import STATUS, render_components, shell
from plugin_panel import render_panel


class Elements(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids = {}
        self.duplicates = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if 'id' in attributes:
            identity = attributes['id']
            if identity in self.ids:
                self.duplicates.append(identity)
            self.ids[identity] = (tag, attributes)


class PanelComponentTests(unittest.TestCase):
    def test_every_view_consumes_the_same_shell_and_accessible_status(self):
        for view in STATUS:
            with self.subTest(view=view):
                output = render_components('<body><!-- FLOW_SHELL --><main><!-- FLOW_STATUS --></main></body>', view)
                elements = Elements(output)
                self.assertFalse(elements.duplicates)
                self.assertIn(shell(), output)
                self.assertIn('workspace-locale', elements.ids)
                region, title, body = STATUS[view][:3]
                attributes = elements.ids[region][1]
                self.assertEqual(attributes['role'], 'status')
                self.assertEqual(attributes['aria-live'], 'polite')
                self.assertEqual(attributes['aria-atomic'], 'true')
                self.assertIn(title, elements.ids)
                self.assertIn(body, elements.ids)

    def test_missing_and_duplicate_slots_and_foreign_views_fail_closed(self):
        for html, view in [('', 'import'), ('<!-- FLOW_SHELL --><!-- FLOW_SHELL --><!-- FLOW_STATUS -->', 'import'),
                           ('<!-- FLOW_SHELL -->', 'graph'), ('<!-- FLOW_SHELL --><!-- FLOW_STATUS -->', 'relay')]:
            with self.subTest(html=html), self.assertRaises(ValueError):
                render_components(html, view)

    def test_real_child_templates_consume_components_and_preserve_controls(self):
        expected = {'import': ('ui.html', ['import', 'export', 'sync', 'save', 'json']),
                    'graph': ('graph-panel.html', ['read', 'review', 'apply', 'cancel', 'download'])}
        for view, (name, controls) in expected.items():
            with self.subTest(view=view):
                source = (ROOT / 'figma-bridge' / name).read_text()
                output = render_components(source, view)
                elements = Elements(output)
                self.assertFalse(elements.duplicates)
                self.assertNotIn('<!-- FLOW_', output)
                self.assertIn('FlowPanel.status(', output)
                for identity in controls:
                    self.assertIn(identity, elements.ids)
                self.assertLess(output.index('id="workspace-locale"'), output.index('<main'))

    def test_standalone_renderer_injects_real_shared_runtime_and_ids(self):
        sources = [(ROOT / 'figma-bridge' / name).read_text() for name in
                   ('ui.html', 'graph-panel.html')]
        review = (ROOT / 'tools/figma_draft.py').read_text()
        sources.append(re.search(r"html = '''(<!doctype html>.*?)'''", review, re.S)[1])
        for source in sources:
            view = re.search(r'data-flow-view="([^"]+)"', source)[1]
            with self.subTest(view=view):
                output = render_panel(source)
                self.assertNotIn('<!-- FLOW_', output)
                self.assertNotIn('FIGMA_FLOW_PANEL_CSS', output)
                self.assertFalse(Elements(output).duplicates)
                self.assertIn('globalThis.FlowPanel = Object.freeze', output)
                self.assertLess(output.index('globalThis.FlowUI = Object.freeze'), output.index('globalThis.FlowPanel = Object.freeze'))
                self.assertIn(shell(), output)

    def test_review_uses_shared_shell_without_changing_native_protocol(self):
        source = (ROOT / 'tools/figma_draft.py').read_text()
        template = re.search(r"html = '''(<!doctype html>.*?)'''", source, re.S)[1]
        output = render_components(template, 'review')
        elements = Elements(output)
        self.assertFalse(elements.duplicates)
        for identity in ('make', 'save', 'status', 'status-panel', 'status-details'):
            self.assertIn(identity, elements.ids)
        self.assertIn("document.getElementById('workspace-locale')", output)
        self.assertIn('FlowPanel.status(', output)
        self.assertIn("receiptOutcome = response.ok && receipt.passed === true", output)

    @unittest.skipUnless(shutil.which('node'), 'Node required for DOM helper behavior')
    def test_real_runtime_locale_and_safe_status(self):
        script = r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
class Element {
  constructor(){this.hidden=false;this.disabled=false;this.value='preserved form value';this.dataset={};this.attributes={};this.listeners={};this.textContent='';}
  addEventListener(name,handler){this.listeners[name]=handler;}
  setAttribute(name,value){this.attributes[name]=String(value);}
  removeAttribute(name){delete this.attributes[name];}
  set innerHTML(_value){throw Error('Raw HTML mutation is forbidden');}
}
const elements=Object.fromEntries(['workspace-locale','status','status-title','status-body','request'].map(id=>[id,new Element()]));
const listeners={};
const context={document:{getElementById:id=>elements[id]},window:{addEventListener:(name,handler)=>listeners[name]=handler},FlowUI:{locale:'en',setLocale(value){this.locale=value;listeners['flow:locale']();}}};
context.globalThis=context;vm.createContext(context);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),context);
const panel=context.FlowPanel;assert.equal(elements['workspace-locale'].value,'en');
elements['workspace-locale'].value='ja';elements['workspace-locale'].listeners.change();assert.equal(context.FlowUI.locale,'ja');assert.equal(elements.request.value,'preserved form value');
context.FlowUI.setLocale('ko');assert.equal(elements['workspace-locale'].value,'ko');
panel.status({region:'status',title:'status-title',body:'status-body',state:'busy',titleText:'<img src=x onerror=alert(1)>',bodyText:'native error <script>'});
assert.equal(elements['status-title'].textContent,'<img src=x onerror=alert(1)>');assert.equal(elements.status.attributes['aria-busy'],'true');assert.equal(elements['status-body'].hidden,false);
panel.status({region:'status',title:'status-title',body:'status-body',state:'success',titleText:'Saved'});
assert.equal(elements['status-body'].hidden,true);assert.equal(elements.status.attributes['aria-busy'],'false');
assert.throws(()=>panel.status({region:'absent',title:'status-title',body:'status-body',state:'ready',titleText:'x'}),/Missing shared status/);
'''
        result = subprocess.run(['node', '-e', script, str(ROOT / 'figma-bridge/panel_components.js')], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
