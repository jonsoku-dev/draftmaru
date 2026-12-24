const fs = require('node:fs');
const path = require('node:path');

const separator = `\n${'-'.repeat(72)}\n\n`;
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
SOFTWARE.`;
// Packages without a license file. infima: LICENSE of github.com/facebookincubator/infima. isarray: the end of its README.
const notices = {
  infima: `MIT License\n\nCopyright (c) Facebook, Inc. and its affiliates.\n\n${mitTerms}`,
  isarray: `(MIT)\n\nCopyright (c) 2013 Julian Gruber <julian@juliangruber.com>\n\n${mitTerms}`,
};

function licenseEntry(root) {
  const {name, version, license} = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
  if (!license) throw new Error(`No license declared by ${name}@${version}`);
  const file = fs.readdirSync(root).find((entry) => /^licen[sc]e(?:\.(?:md|txt))?$/i.test(entry));
  const text = file ? fs.readFileSync(path.join(root, file), 'utf8').trim() : Object.hasOwn(notices, name) && notices[name];
  if (!text) throw new Error(`${name}@${version} has no license file; add its exact notice to licenses-plugin.cjs`);
  return `${name} ${version} (${license})\n\n${text}\n`;
}

// Writes LICENSES.txt beside the site: one entry for every npm package whose code reached the browser bundle.
module.exports = () => {
  // webpack writes its own runtime code into the bundle, but that code is not a module that it reports.
  const roots = new Set([path.dirname(require.resolve('webpack/package.json'))]);
  const collect = (module) => {
    const file = module.nameForCondition?.();
    const match = file && /^(.*[\\/]node_modules[\\/](?:@[^\\/]+[\\/])?[^\\/]+)[\\/]/.exec(file);
    if (match) roots.add(match[1]);
    for (const inner of module.modules ?? []) collect(inner);
  };
  return {
    name: 'figma-flow-licenses',
    configureWebpack: (_config, isServer) => isServer ? {} : {
      cache: false, // modules restored from the cache lose css-loader, so LICENSES.txt would depend on earlier builds
      plugins: [{
        apply: (compiler) => compiler.hooks.done.tap('figma-flow-licenses', ({compilation}) => {
          for (const module of compilation.modules) collect(module);
        }),
      }],
    },
    postBuild({outDir}) {
      if (roots.size < 2) throw new Error('No bundled packages were found for LICENSES.txt');
      fs.writeFileSync(path.join(outDir, 'LICENSES.txt'), [...new Set([...roots].map(licenseEntry))].sort().join(separator));
    },
  };
};
module.exports.licenseEntry = licenseEntry;
