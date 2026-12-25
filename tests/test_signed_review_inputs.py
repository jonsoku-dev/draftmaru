import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import figma_workspace as workspace
import platform_target


class ProjectBindings(unittest.TestCase):
    def test_external_compiler_keeps_reviewed_apk_without_overriding_selection(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.dict(os.environ,{},clear=True):
            plan = Path.cwd()/'plan.json'
            plan.write_text(json.dumps({'platform_review':{'runs':[{'path':'example'}]}}))
            platform_target.remember('android',{'DRAFTMARU_BOOKING_APK':'/selected/booking.apk'})
            with patch.object(subprocess,'run',return_value=subprocess.CompletedProcess([],1,b'',b'')) as run:
                for explicit in (None,'/chosen/booking.apk'):
                    if explicit:
                        os.environ['DRAFTMARU_BOOKING_APK'] = explicit
                    with self.assertRaisesRegex(ValueError,'generator rejected'):
                        workspace.generate('native-edit',['--plan',str(plan)],{'--plan':str(plan)},Path(tmp)/'output','12345')
                    selected = (run.call_args.kwargs['env'] or os.environ)['DRAFTMARU_BOOKING_APK']
                    self.assertEqual(selected,explicit or '/selected/booking.apk')
