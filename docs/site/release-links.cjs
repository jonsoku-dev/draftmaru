const {version} = require('../../plugin.json');

const repository = 'https://github.com/jonsoku-dev/figma-flow/blob/';

function pinReleaseLinks(markdown) {
  return markdown
    .replaceAll('](' + repository + 'main/', '](' + repository + 'v' + version + '/')
    .replaceAll('v{{PLUGIN_VERSION}}', 'v' + version);
}

function stripHeadingIds(markdown) {
  return markdown.replace(/^(#{1,6}\s+.*?)\s*\{#[\w-]+\}\s*$/gm, '$1');
}

pinReleaseLinks.stripHeadingIds = stripHeadingIds;

module.exports = pinReleaseLinks;
