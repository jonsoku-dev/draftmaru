"""Inspect the emitted page at a real mobile browser viewport."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tools'))
import platform_report


with tempfile.TemporaryDirectory() as folder:
    path = Path(folder)/'gallery.html'
    platform_report.render([],path)
    result = subprocess.run(['node','--input-type=module','-e',"""
        import {chromiumBinary, withChromiumPage} from './tools/chromium_pipe.mjs';
        await withChromiumPage(chromiumBinary(),async ({command,evaluate}) => {
          await command('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
          const frameId=(await command('Page.getFrameTree')).frameTree.frame.id;
          await command('Page.setDocumentContent',{frameId,html:(await import('node:fs')).readFileSync(0,'utf8')});
          console.log(JSON.stringify(await evaluate(`[innerWidth,document.documentElement.scrollWidth,
            document.querySelectorAll("section")[1].getBoundingClientRect().top > document.querySelector("section").getBoundingClientRect().top]`)));
        });
    """],input=path.read_text(),capture_output=True,text=True,check=True,cwd=root)
    measured = json.loads(result.stdout)
    assert measured == [390,390,True], f'wide report on mobile {measured}'
