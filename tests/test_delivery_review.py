"""Behavior witnesses for the release configuration as installed from a source ZIP."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import delivery_config as delivery


def run(cwd, *args, **options):
    if args and args[0] == 'git' and 'env' not in options:
        options = {**options, 'env': {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}}
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, **options)


def block(source, marker):
    """Read a literal run/env block without evaluating GitHub expression syntax."""
    lines = source.splitlines()
    index = next(i for i, line in enumerate(lines) if line.strip() == marker)
    indent = len(lines[index]) - len(lines[index].lstrip())
    result = []
    for line in lines[index + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        result.append(line[indent + 2:])
    return '\n'.join(result)


class DeliveryReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.graph = json.loads((ROOT/delivery.GRAPH).read_bytes())

    def copy_graph(self):
        for name in ('library/delivery', '.github/workflows', '.agents/plugins'):
            shutil.copytree(ROOT/name, self.tmp/name)
        for name in ('plugin.json', self.graph['inputs']['typescript']['source'],
                     self.graph['inputs']['appCi']['deploymentSource']):
            target = self.tmp/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/name,target)

    def test_marketplace_uses_local_product_identity_and_preserves_fork_policy(self):
        self.copy_graph()
        path, original = delivery.marketplace(self.tmp)
        self.assertEqual(json.loads(path.read_bytes()), original)
        original['name'] = 'company-market'
        original['plugins'][0]['policy']['installation'] = 'CUSTOM'
        path.write_text(json.dumps(original))
        product_path = self.tmp/'plugin.json'
        product = json.loads(product_path.read_bytes())
        product['name'] = 'new-flow'
        product['extensions']['com.openai']['interface']['category'] = 'Design'
        product_path.write_text(json.dumps(product))
        self.assertIn('.agents/plugins/marketplace.json', delivery.check(self.tmp))
        _, synchronized = delivery.marketplace(self.tmp)
        self.assertEqual(synchronized['name'],'company-market')
        updated = synchronized['plugins'][0]
        self.assertEqual((updated['name'],updated['category']),('new-flow','Design'))
        self.assertEqual(updated['source'],{'source':'local','path':'./'})
        self.assertEqual(updated['policy'], original['plugins'][0]['policy'])

    def test_unsafe_or_incomplete_ci_inputs_are_refused(self):
        self.copy_graph()
        template = self.tmp/self.graph['workflows']['test']['source']
        original = template.read_text()

        def inputs(**changes):
            return lambda graph: graph['inputs'].update(changes)

        def artifact(graph):
            graph['inputs']['sandboxCli']['artifacts']['arm64']['sha256'] = 'latest'
        for change, text, message in (
                (lambda graph: graph.update(schema='v0'), original, 'Unsupported delivery graph'),
                (inputs(actions={'checkout': 'v5'}), original, 'actions require exact Git SHAs'),
                (artifact, original, 'archives require SHA-256'),
                (lambda graph: graph['workflows']['test'].update(output='.github/workflows/other.yml'), original, 'Unexpected workflow source'),
                (inputs(python='3.13\nrun: x'), original, 'Invalid scalar CI input: python'),
                (inputs(python=313), original, 'Invalid scalar CI input: python'),
                (inputs(), original + '{{delivery.a b}}\n', 'Unresolved workflow reference in test'),
                (inputs(), original + '      - uses: actions/checkout@v5\n', 'exact Git SHAs: actions/checkout@v5'),
                (lambda graph: graph['workflows'].pop('little-hands'), original, 'Unregistered delivery template')):
            graph = json.loads(json.dumps(self.graph))
            change(graph)
            (self.tmp/delivery.GRAPH).write_text(json.dumps(graph))
            template.write_text(text)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                delivery.templates(self.tmp)

    def test_write_repairs_workflows_and_marketplace_and_check_only_reports(self):
        self.copy_graph()
        workflow = self.tmp/self.graph['workflows']['test']['output']
        market = self.tmp/self.graph['native']['marketplace']['source']
        name = json.loads((ROOT/'plugin.json').read_text())['name']
        workflow.unlink()
        extra = workflow.with_name('extra.yaml')
        extra.write_text('on: push\n')
        market.write_text(market.read_text().replace(json.dumps(name), '"old-name"'))

        def run_main(*argv):
            err = io.StringIO()
            with patch.object(delivery, 'ROOT', self.tmp), patch.object(sys, 'argv', ['delivery_config.py', *argv]), contextlib.redirect_stderr(err):
                return delivery.main(), err.getvalue()
        code, message = run_main()
        self.assertEqual(1, code)
        for path in (workflow, market, extra):
            self.assertIn(str(path.relative_to(self.tmp)), message)
        self.assertFalse(workflow.exists())
        self.assertEqual((1, 'Workflow projection differs: .github/workflows/extra.yaml\n'), run_main('--write'))
        extra.unlink()
        self.assertEqual((0, ''), run_main())
        self.assertEqual((ROOT/workflow.relative_to(self.tmp)).read_bytes(), workflow.read_bytes())
        self.assertEqual(name, json.loads(market.read_bytes())['plugins'][0]['name'])
        catalog = json.loads(market.read_bytes())
        catalog['plugins'] *= 2
        market.write_text(json.dumps(catalog))
        with self.assertRaisesRegex(ValueError, 'exactly one local root plugin'):
            run_main()

    def test_git_checkout_preserves_upstream_bytes_and_normalizes_ordinary_text(self):
        shutil.copyfile(ROOT/'.gitattributes',self.tmp/'.gitattributes')
        run(self.tmp,'git','init','-q',check=True)
        data = b'first line\r\nsecond line\r\n'
        for name in ('upstream.txt','library/figma-api/plugin-api.d.ts','vendor/skills/impeccable/SKILL.md',
                     'library/figma-widget/api.d.ts','library/figma-rest/LICENSE'):
            path=self.tmp/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
            run(self.tmp,'git','-c','core.autocrlf=input','add','--',name,check=True)
            actual=subprocess.check_output(['git','show',':'+name],cwd=self.tmp)
            self.assertEqual(actual, data.replace(b'\r\n',b'\n') if name=='upstream.txt' else data)
        for name in ('library/figma-api/plugin-api.d.ts','vendor/skills/impeccable/SKILL.md',
                     'vendor/skills/design-taste-frontend/SKILL.md','library/figma-widget/api.d.ts'):
            attr=run(self.tmp,'git','check-attr','whitespace','--',name,check=True)
            self.assertTrue(attr.stdout.rstrip().endswith('unset'),name)
        for name in ('library/figma-api/upstream-package.json','library/figma-widget/upstream-package.json',
                     'library/figma-api/LICENSE','library/figma-widget/LICENSE','library/figma-rest/LICENSE'):
            self.assertTrue(run(self.tmp,'git','check-attr','text','--',name,check=True).stdout.rstrip().endswith('unset'),name)

    def test_git_keeps_local_state_and_other_lock_file_formats_out_of_distribution(self):
        shutil.copyfile(ROOT/'.gitignore',self.tmp/'.gitignore')
        run(self.tmp,'git','init','-q',check=True)
        for path in ('.figma-flow/workspace/control.json','.codex/config.toml','app/.env.production',
                     'node_modules/p/index.js','.references/input.zip',
                     'evidence/raw.json','figma-flow-plugin-1.0.0.zip','tmp/scratch',
                     'pkg/__pycache__/cache','pkg/a.pyc','.DS_Store','env/.venv/bin/tool',
                     'pkg/npm-shrinkwrap.json','pkg/pnpm-lock.yaml','pkg/yarn.lock','pkg/bun.lock','pkg/bun.lockb',
                     '.env','.herdr/a','.private/a','private/a','.local/a','_references/a','reference-zips/a',
                     'local-reference/a','scratch/a','.tmp/a','captures/a','receipts/a','a.tmp','a.bak','a.orig',
                     'a.sha256'):
            self.assertEqual(run(self.tmp,'git','check-ignore','-q','--no-index',path).returncode,0,path)
        for path in ('app/.env.example','tools/plugin_startup.py','specs/codex-relay/graph.json',
                     'panel-ui/package-lock.json','docs/site/package-lock.json'):
            self.assertEqual(run(self.tmp,'git','check-ignore','-q','--no-index',path).returncode,1,path)

    def test_npm_lock_files_match_their_manifest_and_name_only_the_public_registry(self):
        for project in ('panel-ui','docs/site'):
            manifest=json.loads((ROOT/project/'package.json').read_bytes())
            root,*installed=json.loads((ROOT/project/'package-lock.json').read_bytes())['packages'].values()
            for section in ('dependencies','devDependencies'):
                self.assertEqual(root.get(section),manifest.get(section),project)
            for row in installed:
                self.assertRegex(row['resolved'],r'^https://registry\.npmjs\.org/')
                self.assertRegex(row['integrity'],r'^sha512-')

    def test_optional_requirements_resolve_compatible_packages_without_network(self):
        requirements = ROOT/'requirements-optional.txt'
        wheels = self.tmp/'wheels'
        wheels.mkdir()
        versions = {}
        declarations = {}
        old_versions = {'pillow': '12.2.0', 'fonttools': '4.59.1', 'brotli': '1.2.0'}

        def make_wheel(package, version, extra):
            dist = package.replace('-', '_')
            meta = f'{dist}-{version}.dist-info'
            path = wheels/f'{dist}-{version}-py3-none-any.whl'
            with zipfile.ZipFile(path, 'w') as z:
                info = f'Metadata-Version: 2.1\nName: {package}\nVersion: {version}\n'
                z.writestr(meta+'/METADATA', info+(f'Provides-Extra: {extra}\n' if extra else ''))
                z.writestr(meta+'/WHEEL', 'Wheel-Version: 1.0\nGenerator: delivery-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
                z.writestr(meta+'/RECORD','')
            return path

        for line in requirements.read_text().splitlines():
            match = re.fullmatch(r'([A-Za-z0-9-]+)(?:\[([a-z]+)\])?>=([0-9.]+),<(\d+)'
                                 r'(?:; implementation_name == "([a-z]+)")?', line)
            self.assertIsNotNone(match, line)
            package, extra, low, high, implementation = match.groups()
            name = package.lower()
            declarations[name] = package, extra, low
            if implementation is None or implementation == sys.implementation.name:
                versions[name] = low
            make_wheel(package, low, extra)
            make_wheel(package, high+'.0', extra)
            if name in old_versions:
                make_wheel(package, old_versions[name], extra)
        self.assertEqual(set(declarations), {'networkx', 'pillow', 'fonttools', 'tinycss2', 'brotli'})
        self.assertEqual('brotli' in versions, sys.implementation.name == 'cpython')

        def resolve(dest):
            return run(self.tmp,sys.executable,'-m','pip','--isolated','--disable-pip-version-check','download',
                       '--no-index','--no-deps','--no-cache-dir','--find-links',str(wheels),
                       '--dest',str(dest),'-r',str(requirements))
        dest = self.tmp/'allowed'
        resolved = resolve(dest)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        self.assertEqual({p.name.lower().split('-')[0]:p.name.split('-')[1] for p in dest.iterdir()}, versions)
        for name in ['networkx', *(name for name in old_versions if name in versions)]:
            with self.subTest(package=name):
                package, extra, low = declarations[name]
                wheel = make_wheel(package, low, extra)
                wheel.unlink()
                try:
                    self.assertNotEqual(resolve(self.tmp/f'rejected-{name}').returncode, 0)
                finally:
                    make_wheel(package, low, extra)

    def test_ci_pins_and_node_selection_follow_their_declared_sources(self):
        self.copy_graph()
        self.assertFalse(delivery.check(self.tmp))
        self.assertRegex(self.graph['inputs']['node'],r'^\d+\.\d+\.\d+$')
        self.assertEqual((ROOT/'.nvmrc').read_text().strip(),self.graph['inputs']['node'].split('.')[0])
        config_path=self.tmp/delivery.GRAPH
        self.graph['inputs']['actions']['checkout']='1'*40
        self.graph['inputs']['python']='3.99'
        self.graph['inputs']['nativeValidationRunner']='fixture-native-runner'
        config_path.write_text(json.dumps(self.graph))
        ts=self.tmp/self.graph['inputs']['typescript']['source']
        package=json.loads(ts.read_bytes())
        package['devDependencies']['typescript']='99.9.9'
        ts.write_text(json.dumps(package))
        rendered=delivery.templates(self.tmp)
        self.assertEqual(set(delivery.check(self.tmp)),set(str(p) for p in rendered))
        for content in rendered.values():
            self.assertIn('actions/checkout@'+'1'*40,content)
            if 'actions/setup-python@' in content:
                self.assertIn("python-version: '3.99'",content)
            if 'actions/setup-node@' in content:
                self.assertEqual(content.count("node-version: '"+self.graph['inputs']['node']+"'"),content.count('actions/setup-node@'))
        self.assertIn('runs-on: fixture-native-runner',rendered[Path('.github/workflows/test.yml')])
        ci=rendered[Path('.github/workflows/test.yml')]
        self.assertEqual(ci.count('typescript@99.9.9'),1)
        for artifact in self.graph['inputs']['sandboxCli']['artifacts'].values():
            self.assertIn('target='+artifact['target']+'; digest='+artifact['sha256'],ci)

    def test_every_workflow_is_valid_yaml_with_a_command_in_each_run_step(self):
        try:
            import yaml
        except ImportError:
            self.skipTest('PyYAML is not installed')
        for path in sorted((ROOT/'.github/workflows').glob('*.y*ml')):
            with self.subTest(path=path.name):
                for job in yaml.safe_load(path.read_text(encoding='utf-8'))['jobs'].values():
                    for step in job.get('steps', []):
                        self.assertIsInstance(step.get('run', ''), str)

    def test_app_workflow_projects_service_credentials_into_actual_staging_settings(self):
        self.copy_graph()
        self.graph['inputs']['appCi'].update(disposablePassword='test-fixture')
        contract_path = self.tmp/self.graph['inputs']['appCi']['deploymentSource']
        contract = json.loads(contract_path.read_bytes())
        contract['database'].update(name='probe_db', port=15432)
        contract_path.write_text(json.dumps(contract))
        (self.tmp/delivery.GRAPH).write_text(json.dumps(self.graph))
        job=delivery.templates(self.tmp)[Path('.github/workflows/little-hands.yml')]
        settings_env=dict(re.findall(r"^      (LH_\w+): ['\"]?([^'\"\n]+)['\"]?$",job,re.M))
        with patch.dict(os.environ,settings_env,clear=True):
            settings=runpy.run_path(str(ROOT/'apps/little-hands/config/settings.py'))
        db=settings['DATABASES']['default']
        self.assertEqual((db['NAME'],db['USER'],str(db['PORT']),db['PASSWORD']),('probe_db','root','15432','test-fixture'))
        self.assertEqual(db['ENGINE'],'django.db.backends.mysql')
        self.assertIn('image: '+contract['database']['image'],job)
        self.assertIn('MYSQL_DATABASE: '+db['NAME'],job)
        self.assertIn('MYSQL_ROOT_PASSWORD: '+db['PASSWORD'],job)
        self.assertIn('15432:15432',job)
        self.assertFalse(settings['PRODUCTION'])
        self.assertIn('python -m pip install --require-hashes',job)
        self.assertIn('python -B manage.py test booking.tests config.tests',job)

    def test_test_job_packages_the_tagged_tree_with_its_manifest_version(self):
        graph_dir = self.tmp/'repo'
        graph_dir.mkdir()
        binary_dir = self.tmp/'bin'
        binary_dir.mkdir()
        (binary_dir/'python').symlink_to(sys.executable)
        # Invoke the real packager against an isolated Git repository, as on a runner.
        tools = graph_dir/'tools'
        tools.mkdir()
        (tools/'release_archive.py').write_text(
            "import os,sys\n"
            f"args=[sys.executable,'-B',{str(ROOT/'tools/release_archive.py')!r},'--repo',os.getcwd(),*sys.argv[1:]]\n"
            "os.execv(sys.executable,args)\n")
        def git(*args):
            return run(graph_dir,'git','-c','core.hooksPath=/dev/null','-c','user.name=Fixture',
                       '-c','user.email=ci@example.invalid',*args,check=True).stdout.strip()
        git('init','-q')
        git('remote','add','origin','https://github.com/jonsoku-dev/figma-flow.git')
        (graph_dir/'.codex-plugin').mkdir()
        for name in ('plugin.json','.codex-plugin/plugin.json'):
            (graph_dir/name).write_text(json.dumps({'version':'1.13.0'}))
        git('add','.');git('commit','-qm','package');git('tag','v1.13.0')
        workflow = (ROOT/'.github/workflows/test.yml').read_text()
        command = block(workflow.split('name: Package the release archive from this Git tree',1)[1],'run: |')
        env = {**os.environ,'PATH':str(binary_dir)+os.pathsep+os.environ['PATH'],
               'GITHUB_ACTIONS':'false','RUNNER_TEMP':str(self.tmp)}
        packaged = run(graph_dir,'bash','-e','-c',command.replace('rm -f','ls'),env=env)
        self.assertEqual(packaged.returncode,0,packaged.stdout+packaged.stderr)
        with zipfile.ZipFile(self.tmp/'dist-check.zip') as z:
            self.assertEqual(json.loads(z.read('figma-flow-plugin/plugin.json'))['version'],'1.13.0')
        (graph_dir/'plugin.json').write_text(json.dumps({'version':'1.13.1'}))
        git('commit','-qam','drift')
        (self.tmp/'dist-check.zip').unlink()
        blocked = run(graph_dir,'bash','-e','-c',command,env=env)
        self.assertNotEqual(blocked.returncode,0)
        self.assertIn('Manifest versions differ',blocked.stdout)
        self.assertFalse((self.tmp/'dist-check.zip').exists())

    def test_sandbox_job_refuses_an_archive_with_the_wrong_digest(self):
        ci=(ROOT/'.github/workflows/test.yml').read_text()
        command=block(ci.split('name: Install native Codex CLI for the OS sandbox tests',1)[1],'run: |')
        mock=self.tmp/'curl'
        mock.write_text('#!/bin/sh\nprintf bad-archive > codex.tar.gz\n')
        mock.chmod(0o755)
        env={**os.environ,'PATH':str(self.tmp)+os.pathsep+os.environ['PATH'],'GITHUB_PATH':str(self.tmp/'env-path')}
        result=run(self.tmp,'bash','-e','-c',command,env=env)
        self.assertNotEqual(result.returncode,0)
        self.assertTrue((self.tmp/'codex.tar.gz').is_file())
        self.assertFalse((self.tmp/'figma-flow-cli').exists())
        self.assertFalse((self.tmp/'env-path').exists())


if __name__ == '__main__':
    unittest.main()
