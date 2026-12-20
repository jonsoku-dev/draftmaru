const pinReleaseLinks = require('./release-links.cjs');
const {stripHeadingIds} = pinReleaseLinks;
const {readFile} = require('node:fs/promises');
const path = require('node:path');

module.exports = function localSearch({siteDir}) {
  return {
    name: 'figma-flow-local-search',
    async allContentLoaded({allContent, actions}) {
      const {loadedVersions} = allContent['docusaurus-plugin-content-docs'].default;
      const docs = loadedVersions.flatMap((version) => version.docs);
      const entries = await Promise.all(docs.map(async (doc) => {
        const source = path.join(siteDir, doc.source.replace(/^@site\//, ''));
        const markdown = stripHeadingIds(pinReleaseLinks(await readFile(source, 'utf8')));
        return {
          title: doc.title,
          description: doc.description || '',
          href: doc.permalink,
          body: markdown.replace(/^---\r?\n[\s\S]+?\r?\n---\r?\n/, '').normalize('NFKC'),
        };
      }));
      actions.setGlobalData({entries});
    },
  };
};
