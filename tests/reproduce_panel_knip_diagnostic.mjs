import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { copyFile, mkdir, mkdtemp, realpath, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';

const root = await realpath(await mkdtemp(join(tmpdir(), 'figma-flow-knip-diagnostic-')));
const fixtureBin = 'panel-ui/node_modules/knip/bin/knip.cjs';
const diagnostic = "Unknown option '--fixture-invalid-knip-option'";

async function write(path, content) {
  const target = join(root, path);
  await mkdir(dirname(target), { recursive: true });
  await writeFile(target, typeof content === 'string' ? content : JSON.stringify(content));
}

async function run(binSource) {
  await write(fixtureBin, binSource);
  const result = spawnSync(process.execPath, [join(root, 'panel-ui/knip.config.mjs'), '--json'], { encoding: 'utf8' });
  if (result.error) throw result.error;
  assert.equal(result.status, 1);
  assert.equal(result.stdout, '');
  return result.stderr;
}

try {
  await write('panel-ui/package.json', { name: 'knip-diagnostic-fixture', private: true });
  await write('panel-ui/src/app.jsx', 'export default function App() { return null; }');
  await write('tools/maintenance-contract.json', {
    panelBoundaries: { entry: 'app.jsx', externalImports: {} },
  });
  await write('library/panel-design/governance.json', {
    nodes: [], contractTests: {}, externalConsumers: [], exportDispositions: [],
  });
  await write('library/panel-design/views.json', {
    schema: 'figma-flow-panel-view-graph-v1',
    version: 1,
    nodes: [
      { id: 'home', type: 'screen', role: 'registered-home', lifecycle: 'active', locale: 'en' },
      { id: 'app', type: 'code', source: '../../panel-ui/src/app.jsx' },
    ],
    edges: [{ from: 'home', to: 'app', type: 'implemented by' }],
  });
  // Git archives omit npm packages. Supply only the CLI outcome consumed by the wrapper.
  await write('panel-ui/node_modules/esbuild/index.js', 'exports.transformSync = () => { throw new Error("Unexpected transform"); };');
  await write('panel-ui/node_modules/knip/package.json', { main: 'bin/knip.cjs', bin: { knip: 'bin/knip.cjs' } });
  for (const path of ['panel-ui/knip.config.mjs', 'panel-ui/observed-graph.cjs', 'panel-ui/view-registry.mjs', 'vendor/acorn/acorn.js']) {
    const target = join(root, path);
    await mkdir(dirname(target), { recursive: true });
    await copyFile(new URL('../' + path, import.meta.url), target);
  }

  const stderr = await run('console.error(' + JSON.stringify(diagnostic) + '); process.exitCode = 1;');
  assert.ok(stderr.includes(diagnostic), 'Knip status 1 must preserve its diagnostic when the JSON report is missing');

  const missingReport = await run('process.exitCode = 1;');
  assert.match(missingReport, /ENOENT: .*knip-production-report\.json/);

  const incompleteReport = await run('require("node:fs").writeFileSync("knip-production-report.json", "{}");');
  assert.match(incompleteReport, /Knip omitted its findings/);
} finally {
  await rm(root, { recursive: true, force: true });
}
