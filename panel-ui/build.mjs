import { build } from 'esbuild';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { panelViewRegistry, panelViewRegistryModule } from './view-registry.mjs';
import { checkPanel } from './architecture.cjs';
import { panelTokenCss } from './build-tokens.mjs';
import maintenance from '../tools/maintenance-contract.json' with { type: 'json' };

const [flag, destination, ...unexpected] = process.argv.slice(2);
if (flag !== undefined && (flag !== '--output-root' || !destination || unexpected.length)) {
  throw new Error('Usage: node panel-ui/build.mjs [--output-root <directory>]');
}
const outputRoot = destination ? resolve(destination) : fileURLToPath(new URL('../', import.meta.url));
const panelSource = fileURLToPath(new URL('src/', import.meta.url));
const sourceTokenCss = join(panelSource, 'styles/tokens.css');
const generatedTokenCss = join(outputRoot, 'panel-ui/src/styles/tokens.css');
const out = join(outputRoot, 'figma-bridge/assets');
const artifacts = maintenance.panelArtifacts;
for (const [role, extension] of [['script', 'js'], ['shellStyle', 'css'], ['licenses', 'txt']]) {
  if (typeof artifacts?.[role] !== 'string' || !new RegExp(`^[A-Za-z0-9][A-Za-z0-9_.-]*\\.${extension}$`).test(artifacts[role])) {
    throw new Error(`Invalid panel artifact filename for ${role}`);
  }
}

const boundaryFailures = checkPanel();
if (boundaryFailures.length) throw new Error(boundaryFailures.join('\n'));

const [pluginRaw, readLimitsRaw, paletteGraphRaw, localesRaw] = await Promise.all([
  readFile(new URL('../plugin.json', import.meta.url), 'utf8'),
  readFile(new URL('../library/figma-profile/read-limits.json', import.meta.url), 'utf8'),
  readFile(new URL('../library/panel-design/tokens.json', import.meta.url), 'utf8'),
  readFile(new URL('../figma-bridge/locales/workspace.json', import.meta.url), 'utf8'),
]);
const plugin = JSON.parse(pluginRaw);
const viewRegistrySource = await panelViewRegistryModule();
const viewRegistryFilter = new RegExp('^' + panelViewRegistry.specifier.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$');
await Promise.all([
  mkdir(dirname(generatedTokenCss), { recursive: true }).then(() => writeFile(generatedTokenCss, panelTokenCss, 'utf8')),
  mkdir(out, { recursive: true }),
]);
const readLimits = JSON.parse(readLimitsRaw);
if (!Number.isSafeInteger(readLimits.maxNodes) || readLimits.maxNodes < 1) {
  throw new Error('Panel selection limit must be a positive safe integer');
}
const paletteGraph = JSON.parse(paletteGraphRaw);
const tokensById = new Map(paletteGraph.tokens.map((token) => [token.id, token]));
const resolvePanelTokens = {
  name: 'resolve-panel-media-tokens',
  setup(build) {
    build.onResolve({ filter: /^\.\/tokens\.css$/ }, (args) => {
      if (resolve(args.resolveDir, args.path) === sourceTokenCss) return { path: generatedTokenCss };
      return null;
    });
    build.onLoad({ filter: /\.css$/ }, async (args) => {
      const source = await readFile(args.path, 'utf8');
      const used = [...source.matchAll(/__PANEL_TOKEN_([a-z][a-z0-9-]*)__/g)];
      if (args.path.endsWith('/relay.css') &&
          source.split('__PANEL_TOKEN_relay-mobile-breakpoint__').length !== 2) {
        throw new Error('Relay breakpoint token marker must occur exactly once');
      }
      let contents = source;
      for (const [, id] of used) {
        const token = tokensById.get(id);
        if (!token || token.kind !== 'breakpoint') throw new Error(`Unknown panel breakpoint token: ${id}`);
        contents = contents.replaceAll(`__PANEL_TOKEN_${id}__`, token.light);
      }
      return contents === source ? null : { contents, loader: 'css' };
    });
  },
};
const mitTerms = `Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
`;
// These two packages are not installed. TanStack copied their code, and its own LICENSE files do not name them.
// The capital letter keeps tools/oss_packages.py from reading a heading as an installed package.
const embedded = [
  ['alien-signals', '@tanstack/store', 'MIT License', 'Copyright (c) 2024-present Johnson Chu'],
  ['is-plain-object', '@tanstack/query-core', 'The MIT License (MIT)', 'Copyright (c) 2014-2017, Jon Schlinkert.'],
].map(([source, holder, title, copyright]) => `Code from ${source}, included in ${holder}\n${title}\n\n${copyright}\n\n${mitTerms}`);
const displayName = plugin.extensions['com.openai'].interface.displayName;
const localeCodes = Object.keys(JSON.parse(localesRaw)['workspace.language']);
const shellStyles = fileURLToPath(new URL('src/styles/panel-shell.css', import.meta.url));
const [, , licenses] = await Promise.all([
  build({
    entryPoints: [join(panelSource, maintenance.panelBoundaries.entry)],
    bundle: true,
    outfile: join(out, artifacts.script),
    minify: true,
    format: 'iife',
    target: 'chrome109',
    charset: 'utf8',
    jsx: 'automatic',
    plugins: [{
      name: 'panel-view-graph',
      setup(build) {
        build.onResolve({ filter: viewRegistryFilter }, () => ({
          path: 'panel-view-registry', namespace: 'panel-view-graph',
        }));
        build.onLoad({ filter: /.*/, namespace: 'panel-view-graph' }, () => ({
          contents: viewRegistrySource, loader: 'js', resolveDir: panelSource,
        }));
      },
    }, resolvePanelTokens],
    define: {
      'process.env.NODE_ENV': '"production"',
      __FLOW_DISPLAY_NAME__: JSON.stringify(displayName),
      __FLOW_LOCALES__: JSON.stringify(localeCodes),
      __FLOW_MAX_NODES__: String(readLimits.maxNodes),
    },
    legalComments: 'external',
    logLevel: 'info',
  }),
  build({
    entryPoints: [shellStyles],
    bundle: true,
    outfile: join(out, artifacts.shellStyle),
    minify: true,
    target: 'chrome109',
    charset: 'utf8',
    plugins: [resolvePanelTokens],
    logLevel: 'info',
  }),
  Promise.all(
    ['react', 'react-dom', 'scheduler', 'lucide-react', 'use-sync-external-store', '@tanstack/react-query',
      '@tanstack/query-core', '@tanstack/react-table', '@tanstack/table-core', '@tanstack/react-store', '@tanstack/store'].map(
      async (name) =>
        name +
        '\n' +
        (await readFile(new URL('node_modules/' + name + '/LICENSE', import.meta.url), 'utf8')),
    ),
  ),
]);
await writeFile(join(out, artifacts.licenses), [...licenses, ...embedded].join('\n\n'));
