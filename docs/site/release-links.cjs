const {version} = require('../../plugin.json');

const repository = 'https://github.com/jonsoku-dev/figma-flow/blob/';

module.exports = function pinReleaseLinks(markdown) {
  return markdown.replaceAll('](' + repository + 'main/', '](' + repository + 'v' + version + '/');
};
