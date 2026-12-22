// Join the scripts that tsc wrote, in order, into the one file that Figma loads: node join.cjs TARGET SOURCE...
const fs = require('node:fs');
const path = require('node:path');

const [target, ...sources] = process.argv.slice(2);
const strict = '"use strict";\n';
const parts = sources.map(name => {
  const text = fs.readFileSync(name, 'utf8');
  if (!text.startsWith(strict)) throw new Error(`${name} is not a strict script from tsc`);
  return text.slice(strict.length);
});
fs.mkdirSync(path.dirname(target), {recursive: true});
fs.writeFileSync(target, strict + parts.join(''));
