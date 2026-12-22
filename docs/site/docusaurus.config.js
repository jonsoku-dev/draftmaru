const pinReleaseLinks = require('./release-links.cjs');
const {version} = require('../../plugin.json');
const {controlEndpoint} = require('../../library/figma-profile/policy.json');

module.exports = {
  title: 'Figma Flow',
  tagline: '사용자 안내와 개발자 문서',
  url: 'http://' + controlEndpoint.bindHost,
  favicon: 'favicon.svg',
  baseUrl: '/',
  trailingSlash: true,
  onBrokenLinks: 'throw',
  markdown: {
    preprocessor: ({fileContent}) => pinReleaseLinks(fileContent),
    hooks: {onBrokenMarkdownLinks: 'throw'},
  },
  i18n: {
    defaultLocale: 'ko',
    locales: ['ko', 'ja'],
    localeConfigs: {ko: {label: '한국어'}, ja: {label: '日本語'}},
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
      description: 'Figma Design + Codex',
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
      title: 'Figma Flow',
      items: [
        {type: 'docSidebar', sidebarId: 'user', label: '사용자 안내', position: 'left'},
        {type: 'docSidebar', sidebarId: 'dev', label: '개발자 문서', position: 'left'},
        {to: '/search/', label: '검색', position: 'right'},
        {type: 'localeDropdown', position: 'right'},
      ],
    },
    docs: {sidebar: {hideable: true, autoCollapseCategories: true}},
    footer: {copyright: 'Figma Flow ' + version},
  },
};
