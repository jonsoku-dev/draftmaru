const pinReleaseLinks = require('./release-links.cjs');
const {version} = require('../../plugin.json');
const {controlEndpoint} = require('../../library/figma-profile/policy.json');

module.exports = {
  title: 'Draftmaru',
  tagline: 'User guide and developer docs',
  url: 'http://' + controlEndpoint.bindHost,
  favicon: 'favicon.svg',
  baseUrl: '/',
  trailingSlash: true,
  onBrokenLinks: 'throw',
  markdown: {
    preprocessor: ({fileContent}) => pinReleaseLinks(fileContent),
    hooks: {onBrokenMarkdownLinks: 'throw'},
  },
  presets: [
    ['classic', {
      docs: {
        routeBasePath: '/',
        sidebarPath: './sidebars.js',
      },
      blog: false,
      sitemap: false,
      theme: {customCss: './src/site.css'},
    }],
  ],
  plugins: [
    ['docusaurus-plugin-llms', {
      description: 'Figma Design + Codex and Claude Code',
      useRelativeUrls: true,
      generateMarkdownFiles: true,
    }],
    './search-plugin.cjs',
    './licenses-plugin.cjs',
  ],
  clientModules: ['./src/anchor-fallback.js'],
  themeConfig: {
    colorMode: {respectPrefersColorScheme: true},
    navbar: {
      title: 'Draftmaru',
      items: [
        {type: 'docSidebar', sidebarId: 'user', label: 'User guide', position: 'left'},
        {type: 'docSidebar', sidebarId: 'dev', label: 'Developer docs', position: 'left'},
        {to: '/search/', label: 'Search', position: 'right'},
      ],
    },
    docs: {sidebar: {hideable: true, autoCollapseCategories: true}},
    footer: {copyright: 'Draftmaru ' + version + ' · An independent project, not made, sponsored or endorsed by Figma or OpenAI'},
  },
};
