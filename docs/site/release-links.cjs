const fs = require('node:fs');
const path = require('node:path');

// The newest release in the change log, so a renamed or re-versioned copy keeps links to tags that exist.
// Unreleased pages can name files that no tag has yet, so they link to main.
const changelog = fs.readFileSync(path.join(__dirname, '../../CHANGELOG.md'), 'utf8');
const version = 'v' + /^## (\S+) ·/m.exec(changelog)[1];
const target = /^## Unreleased$/m.test(changelog) ? 'main' : version;

const repository = 'https://github.com/jonsoku-dev/figma-flow/blob/';

function pinReleaseLinks(markdown) {
  return markdown
    .replaceAll('](' + repository + 'main/', '](' + repository + target + '/')
    .replaceAll('v{{PLUGIN_VERSION}}', target === version ? version : version + ' and the changes after it');
}

function stripHeadingIds(markdown) {
  return markdown.replace(/^(#{1,6}\s+.*?)\s*\{#[\w-]+\}\s*$/gm, '$1');
}

pinReleaseLinks.stripHeadingIds = stripHeadingIds;

module.exports = pinReleaseLinks;
