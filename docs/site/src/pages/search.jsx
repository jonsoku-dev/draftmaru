import React, {useEffect, useState} from 'react';
import Layout from '@theme/Layout';
import Link from '@docusaurus/Link';
import {usePluginData} from '@docusaurus/useGlobalData';
import useIsBrowser from '@docusaurus/useIsBrowser';
import {useHistory, useLocation} from '@docusaurus/router';

const normalize = (value) => value.normalize('NFKC').toLowerCase();

export default function SearchPage() {
  const {entries} = usePluginData('draftmaru-local-search');
  const history = useHistory();
  const location = useLocation();
  const isBrowser = useIsBrowser();
  const query = isBrowser ? new URLSearchParams(location.search).get('q') || '' : '';

  // The router publishes a new address late. A field that reads it moves the caret and breaks input methods.
  const [text, setText] = useState('');
  useEffect(() => {
    if (history.action !== 'REPLACE') setText(query);
  }, [history, location, query]);

  function updateQuery(value) {
    setText(value);
    const params = new URLSearchParams(location.search);
    if (value) {
      params.set('q', value);
    } else {
      params.delete('q');
    }
    history.replace({...location, search: params.toString()});
  }

  const terms = normalize(query).trim().split(/\s+/).filter(Boolean);
  const results = terms.length ? entries.filter(({title, description, body}) => {
    const haystack = normalize(title + '\n' + description + '\n' + body);
    return terms.every((term) => haystack.includes(term));
  }) : [];

  return (
    <Layout title="Search the docs">
      <main className="docs-portal portal-results">
        <h1>Search the docs</h1>
        <div role="search" className="portal-search">
          <input type="search" aria-label="Search the docs" placeholder="Words from a title or page"
            value={text} onChange={(event) => updateQuery(event.target.value)} />
        </div>
        <p role="status">{terms.length ? `Results: ${results.length}` : 'Example: install, read, release'}</p>
        {terms.length > 0 && results.length === 0 && <p>No page matches. Try shorter or fewer words.</p>}
        <ul>
          {results.map(({href, title, description}) => (
            <li key={href}>
              <Link to={href}>{title}</Link>
              {description && <p>{description}</p>}
            </li>
          ))}
        </ul>
      </main>
    </Layout>
  );
}
