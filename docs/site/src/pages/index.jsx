import React from 'react';
import Layout from '@theme/Layout';
import Link from '@docusaurus/Link';
import useBaseUrl from '@docusaurus/useBaseUrl';
import useDocusaurusContext from '@docusaurus/useDocusaurusContext';

const copy = {
  ko: {
    title: 'Figma Flow 문서',
    intro: 'Figma 연결과 일상 작업은 사용자 안내에서, 구조와 검증 절차는 개발자 문서에서 찾아보세요.',
    search: '문서 검색',
    placeholder: '예: Figma 연결, 역동기화',
    action: '검색',
    resources: 'AI 도구용 문서',
    areas: [
      {title: '사용자 안내', path: 'user', intro: '처음 연결하는 방법부터 작업 실행, 연결 오류 해결까지.',
        links: [['빠른 시작', 'quickstart'], ['자주 쓰는 작업', 'workflows'], ['문제 해결', 'troubleshooting']]},
      {title: '개발자 문서', path: 'dev', intro: '릴레이와 그래프의 동작을 이해하고, 변경을 검증하고 배포합니다.',
        links: [['시스템 구조', 'architecture'], ['로컬 개발', 'local-development'], ['검증과 릴리스', 'release']]},
    ],
  },
  ja: {
    title: 'Figma Flow ドキュメント',
    intro: 'Figma の接続や日常の操作はユーザーガイドへ。構成や検証手順は開発者向けドキュメントへ。',
    search: 'ドキュメント検索',
    placeholder: '例: Figma 接続、逆同期',
    action: '検索',
    resources: 'AI ツール向けドキュメント',
    areas: [
      {title: 'ユーザーガイド', path: 'user', intro: '初回接続からタスクの実行、接続トラブルの解決まで。',
        links: [['クイックスタート', 'quickstart'], ['よく使う操作', 'workflows'], ['トラブルシューティング', 'troubleshooting']]},
      {title: '開発者向け', path: 'dev', intro: 'リレーとグラフの仕組みを理解し、変更を検証してリリースします。',
        links: [['システム構成', 'architecture'], ['ローカル開発', 'local-development'], ['検証とリリース', 'release']]},
    ],
  },
};

export default function DocsHome() {
  const {i18n} = useDocusaurusContext();
  const text = copy[i18n.currentLocale];
  const searchUrl = useBaseUrl('/search/');
  const llms = useBaseUrl('/llms.txt');
  const llmsFull = useBaseUrl('/llms-full.txt');
  return (
    <Layout title={text.title} description={text.intro}>
      <main className="docs-portal">
        <header className="portal-hero">
          <h1>{text.title}</h1>
          <p>{text.intro}</p>
          <form className="portal-search" action={searchUrl} role="search" aria-label={text.search}>
            <input type="search" name="q" aria-label={text.search} placeholder={text.placeholder} required />
            <button type="submit">{text.action}</button>
          </form>
        </header>
        <div className="portal-areas">
          {text.areas.map(({title, path, intro, links}) => (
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
        <nav className="portal-ai" aria-label={text.resources}>
          <span>{text.resources}</span>
          <a href={llms}>llms.txt</a>
          <a href={llmsFull}>llms-full.txt</a>
        </nav>
      </main>
    </Layout>
  );
}
