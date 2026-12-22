const fs = require('node:fs');
const path = require('node:path');

function mitTerms(name, license) {
  if (license !== 'MIT') throw new Error(`${name} ships no licence file; add its ${license} text by hand`);
  const own = fs.readFileSync(path.join(__dirname, '../../LICENSE'), 'utf8');
  return own.slice(own.indexOf('Permission is hereby granted')).trim();
}

// Writes LICENSES.txt beside the site: one entry for every npm package whose code reached the browser bundle.
module.exports = () => {
  const roots = new Set();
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
      const entries = [...roots].map((root) => {
        const {name, version, license, author} = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
        if (!license) throw new Error(`No licence declared by ${name}@${version}`);
        const file = fs.readdirSync(root).find((entry) => /^licen[sc]e(?:\.(?:md|txt))?$/i.test(entry));
        const holder = author?.name ?? author ?? 'the package authors';
        const text = file
          ? fs.readFileSync(path.join(root, file), 'utf8').trim()
          : `Copyright (c) ${holder} (the package ships no licence file)\n\n${mitTerms(name, license)}`;
        return `${name} ${version} (${license})\n\n${text}\n`;
      });
      if (!entries.length) throw new Error('No bundled packages were found for LICENSES.txt');
      fs.writeFileSync(path.join(outDir, 'LICENSES.txt'), [...new Set(entries)].sort().join(`\n${'-'.repeat(72)}\n\n`));
    },
  };
};
