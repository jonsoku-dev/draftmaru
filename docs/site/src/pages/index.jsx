import React from 'react';
import Layout from '@theme/Layout';
import Link from '@docusaurus/Link';
import useBaseUrl from '@docusaurus/useBaseUrl';

const TITLE = 'Figma Flow documentation';
const INTRO = 'Connect Figma and run your design work with the user guide. Change, test and release the plugin with the developer docs.';
const AREAS = [
  {title: 'User guide', path: 'user', intro: 'First connection, everyday requests, and connection problems.',
    links: [['Quickstart', 'quickstart'], ['Ask Codex for work', 'workflows'], ['Troubleshooting', 'troubleshooting']]},
  {title: 'Developer docs', path: 'dev', intro: 'How the relay and the graphs work, and how to test and release a change.',
    links: [['Architecture', 'architecture'], ['Local development', 'local-development'], ['Release', 'release']]},
];

export default function DocsHome() {
  const searchUrl = useBaseUrl('/search/');
  const llms = useBaseUrl('/llms.txt');
  const llmsFull = useBaseUrl('/llms-full.txt');
  return (
    <Layout title={TITLE} description={INTRO}>
      <main className="docs-portal">
        <header className="portal-hero">
          <h1>{TITLE}</h1>
          <p>{INTRO}</p>
          <form className="portal-search" action={searchUrl} role="search" aria-label="Search the docs">
            <input type="search" name="q" aria-label="Search the docs" placeholder="Example: connect Figma" required />
            <button type="submit">Search</button>
          </form>
        </header>
        <div className="portal-areas">
          {AREAS.map(({title, path, intro, links}) => (
            <section key={path} aria-labelledby={path + '-heading'}>
              <h2 id={path + '-heading'}>
                <Link to={'/' + path + '/'}>{title} <span aria-hidden="true">↗</span></Link>
              </h2>
              <p>{intro}</p>
              <ul>
                {links.map(([label, slug]) => (
                  <li key={slug}><Link to={'/' + path + '/' + slug + '/'}>{label}</Link></li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        <nav className="portal-ai" aria-label="Docs for AI tools">
          <span>Docs for AI tools</span>
          <a href={llms}>llms.txt</a>
          <a href={llmsFull}>llms-full.txt</a>
        </nav>
      </main>
    </Layout>
  );
}
