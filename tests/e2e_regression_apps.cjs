const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createInterface} = require('node:readline');
const test = require('node:test');

/** Open PATH of an example in Chrome and run the steps of a visitor. */
function visit(name, path, steps, serve = ['examples/regression-program/server/serve.py']) {
  test(name, {timeout: 60_000}, async (t) => {
    const {chromiumBinary, until, withChromiumPage} = await import('../tools/chromium_pipe.mjs');
    let binary;
    try { binary = chromiumBinary(); } catch { return t.skip('Chromium executable unavailable'); }
    const server = spawn(process.env.PYTHON || 'python3', ['-B', ...serve]);
    const lines = createInterface({input: server.stdout});
    try {
      const [line] = await once(lines, 'line');
      await withChromiumPage(binary, async ({command, evaluate}) => {
        const element = (selector) => `document.querySelector(${JSON.stringify(selector)})`;
        const wait = (expression) => until(() => evaluate(expression), Date.now() + 5000, `Never true: ${expression}`);
        const click = async (selector) => { await wait(`Boolean(${element(selector)})`); await evaluate(`${element(selector)}.click()`); };
        const type = async (selector, text) => {
          await wait(`Boolean(${element(selector)})`);
          await evaluate(`${element(selector)}.focus(); ${element(selector)}.select()`);
          await command('Input.insertText', {text});
        };
        const text = (selector) => evaluate(`${element(selector)}?.textContent`);
        const value = (selector) => evaluate(`${element(selector)}?.value`);
        await command('Page.navigate', {url: `http://127.0.0.1:${line.match(/(\d+)\D*$/)[1]}${path}`});
        await steps({server, command, evaluate, wait, click, type, text, value});
      });
    } finally {
      lines.close();
      server.kill();
    }
  });
}

for (const path of ['/morrow/cart', '/morrow/checkout/review']) {
  visit(`An empty cart cannot be ordered on ${path}`, path, async ({evaluate, wait, click, text}) => {
    await click('#primary-action');
    await wait(`Boolean(document.querySelector('#notice')) || location.pathname !== ${JSON.stringify(path)}`);
    assert.equal(await evaluate('location.pathname'), path);
    assert.equal(await text('#notice'), '장바구니가 비어 있습니다. 상품을 담아 주세요.');
  });
}

visit('Back keeps a saved product', '/morrow/products/linen', async ({evaluate, wait, click, text}) => {
  await click('#save-product');
  await wait("Boolean(document.querySelector('#notice'))");
  await evaluate("window.wentBack = false; addEventListener('popstate', () => { window.wentBack = true; }); history.back()");
  await wait('window.wentBack');
  await click('a[href="/morrow/saved"]');
  await wait("location.pathname === '/morrow/saved'");
  assert.match(await text('main'), /리넨 냅킨/);
});

visit('A return without a reason asks for the reason', '/morrow/orders', async ({evaluate, wait, click, type, text, value}) => {
  await wait("Boolean(document.querySelector('#prose'))");
  await evaluate(`sessionStorage.setItem('draftmaru-regression-morrow', JSON.stringify({orders: [{id: 'order-1'}]}));
    setTimeout(() => { location.href = '/morrow/returns/new/order-1'; })`);
  await type('#return-note', '상자가 젖었습니다');
  await click('#primary-action');
  await wait("Boolean(document.querySelector('#notice'))");
  assert.equal(await text('#notice'), '반품 사유를 입력해 주세요. 입력은 그대로입니다.');
  assert.equal(await evaluate('document.activeElement.id'), 'return-reason');
  assert.equal(await value('#return-note'), '상자가 젖었습니다');
});

for (const reload of [true, false]) {
  visit(`The previous step of the delivery page is the contact page after ${reload ? 'a reload' : "the browser's Back"}`, '/morrow/checkout/contact', async ({evaluate, wait, click, type, value}) => {
    await type('#contact-name', '김하나');
    await click('#primary-action');
    await wait("location.pathname === '/morrow/checkout/delivery'");
    if (reload) {
      await evaluate('window.old = true; setTimeout(() => location.reload())');
      await wait('!window.old');
    } else {
      await click('#primary-action');
      await wait("location.pathname === '/morrow/checkout/review'");
      await evaluate('history.back()');
    }
    await click('#back');
    await wait("location.pathname === '/morrow/checkout/contact'");
    assert.equal(await value('#contact-name'), '김하나');
  });
}

visit('The previous step keeps the delivery note', '/morrow/checkout/delivery', async ({wait, click, type, value}) => {
  await type('#delivery-note', '문 앞에 놓아 주세요');
  await click('#back');
  await wait("location.pathname === '/morrow/checkout/contact'");
  await click('#primary-action');
  await wait("location.pathname === '/morrow/checkout/delivery'");
  assert.equal(await value('#delivery-note'), '문 앞에 놓아 주세요');
});

visit('An order empties the cart, and the next one is a new order', '/morrow/products/linen', async ({evaluate, wait, click, text}) => {
  const order = async (page) => {
    for (const next of ['/morrow/cart', '/morrow/checkout/contact', '/morrow/checkout/delivery', '/morrow/checkout/review', page]) {
      await click('#primary-action');
      await wait(`location.pathname === ${JSON.stringify(next)}`);
      if (next === '/morrow/checkout/review') assert.match(await text('#prose'), / 12000원/);
    }
    assert.equal(await text('#prose'), page.split('/').at(-1));
  };
  await order('/morrow/orders/complete/order-1');
  await evaluate('history.back()');
  await wait("location.pathname === '/morrow/checkout/review'");
  await click('#primary-action');
  await wait("location.pathname === '/morrow/orders/complete/order-1'");
  assert.equal(await text('#notice'), '이미 접수된 주문입니다.');
  await click('a[href="/morrow/cart"]');
  await wait("location.pathname === '/morrow/cart'");
  assert.doesNotMatch(await text('#data-table'), /linen/);
  await evaluate("window.old = true; setTimeout(() => { location.href = '/morrow/products/linen'; })");
  await wait('!window.old');
  await order('/morrow/orders/complete/order-2');
  for (const page of ['/morrow/orders/order-2', '/morrow/returns/new/order-2']) {
    await click('#primary-action');
    await wait(`location.pathname === ${JSON.stringify(page)}`);
  }
  await click('a[href="/morrow/orders"]');
  await wait("location.pathname === '/morrow/orders'");
  assert.equal(await text('#prose'), 'order-1, order-2');
});

for (const [query, message] of [['', '반품을 접수했습니다.'], ['?fault=return', '반품을 접수하지 못했습니다. 입력은 그대로입니다.']]) {
  visit(`The return form of another order is empty after: ${message}`, '/morrow/orders', async ({evaluate, wait, click, type, text, value}) => {
    const open = async (order) => {
      await evaluate(`window.old = true; setTimeout(() => { location.href = '/morrow/returns/new/${order}${query}'; })`);
      await wait("!window.old && Boolean(document.querySelector('#return-reason'))");
    };
    await wait("Boolean(document.querySelector('#prose'))");
    await evaluate("sessionStorage.setItem('draftmaru-regression-morrow', JSON.stringify({orders: [{id: 'order-1'}, {id: 'order-2'}]}))");
    await open('order-1');
    await type('#return-reason', '냅킨이 찢어짐');
    await click('#primary-action');
    await wait("Boolean(document.querySelector('#notice'))");
    assert.equal(await text('#notice'), message);
    assert.equal(await value('#return-reason'), '냅킨이 찢어짐');
    await open('order-2');
    assert.equal(await value('#return-reason'), '');
    await open('order-1');
    assert.equal(await value('#return-reason'), '냅킨이 찢어짐');
  });
}

for (const [path, match] of [['/atlas/projects?signed=1&workspace=northwind', '할 일 1'], ['/morrow/search', '리넨 냅킨'], ['/paper/search', '책상 위의 램프']]) {
  visit(`A filter without a match can be changed on ${path}`, path, async ({wait, type}) => {
    const shown = `document.querySelector('main').textContent.includes(${JSON.stringify(match)})`;
    await type('#list-filter', '없는 이름');
    await wait(`!${shown}`);
    await type('#list-filter', match);
    await wait(shown);
  });
}

for (const path of ['/atlas/members?signed=1&workspace=northwind', '/morrow/compare', '/paper/studio/articles?role=author']) {
  visit(`A table that cannot be filtered has no filter field on ${path}`, path, async ({evaluate, wait}) => {
    await wait("Boolean(document.querySelector('#data-table'))");
    assert.equal(await evaluate("Boolean(document.querySelector('#list-filter'))"), false);
  });
}

for (const [path, message] of [
  ['/morrow/products/velvet', '상품을 찾지 못했습니다.'],
  ['/morrow/orders', '접수한 주문이 없습니다.'],
  ['/morrow/orders/order-1', '주문을 찾지 못했습니다.'],
  ['/morrow/orders/complete/order-1', '주문을 찾지 못했습니다.'],
  ['/morrow/returns/new/order-1', '주문을 찾지 못했습니다.'],
  ['/atlas/approvals/velvet?signed=1&workspace=northwind&subject=adm-1', '승인 요청을 찾지 못했습니다.'],
  ['/atlas/tasks/task-9999?signed=1&workspace=northwind', '할 일을 찾지 못했습니다.'],
  ['/paper/studio/reviews/velvet?role=editor', '글을 찾지 못했습니다.'],
  ['/paper/studio/articles/velvet/edit?role=editor', '글을 찾지 못했습니다.'],
]) {
  visit(`An unknown address shows no other record on ${path}`, path, async ({evaluate, wait, text}) => {
    await wait("Boolean(document.querySelector('#prose'))");
    assert.equal(await text('#prose'), message);
    assert.equal(await evaluate("document.querySelectorAll('button').length"), 0);
  });
}

visit("The browser's Back removes the message of the last action", '/morrow/search', async ({evaluate, wait, click}) => {
  await click('#primary-action');
  await click('#save-product');
  await wait("Boolean(document.querySelector('#notice'))");
  await evaluate('history.go(-2)');
  await wait("location.pathname === '/morrow/search' && Boolean(document.querySelector('#list-filter'))");
  assert.equal(await evaluate("Boolean(document.querySelector('#notice'))"), false);
});

visit('The home page shows every product after a search', '/morrow/search', async ({evaluate, wait, click, type, text}) => {
  await type('#list-filter', '오크');
  await wait("!document.querySelector('#data-table').textContent.includes('리넨 냅킨')");
  await click('a[href="/morrow/"]');
  await wait("location.pathname === '/morrow/'");
  assert.match(await text('#prose'), /상품 12개/);
  assert.equal(await evaluate("document.querySelectorAll('.card').length"), 4);
});

visit('An address with a stray percent sign is an unknown address', '/morrow/products/100%', async ({wait, text}) => {
  await wait("Boolean(document.querySelector('#app').textContent.trim())");
  assert.equal(await text('#screen-title'), '없는 경로');
});

visit('Korean typing in the list filter stays whole and filters the list', '/morrow/search', async ({command, evaluate, wait, text, value}) => {
  await wait("Boolean(document.querySelector('#list-filter'))");
  await evaluate("document.querySelector('#list-filter').focus()");
  // The second syllable starts when the first one is complete.
  for (const parts of [['ㅇ', '오', '옼', '오'], ['크']]) {
    for (const part of parts) await command('Input.imeSetComposition', {text: part, selectionStart: part.length, selectionEnd: part.length});
    await command('Input.insertText', {text: parts.at(-1)});
  }
  await wait("!document.querySelector('#data-table').textContent.includes('리넨 냅킨')");
  assert.equal(await value('#list-filter'), '오크');
  assert.match(await text('#data-table'), /오크 도마/);
});

visit('A new article opens in the editor with the text that was typed', '/paper/studio/articles/new?role=author', async ({wait, click, type, text, value}) => {
  await type('#article-title', '새 제목');
  await type('#article-body', '새 본문');
  await click('#primary-action');
  await wait("location.pathname.endsWith('/edit')");
  assert.deepEqual([await value('#article-title'), await value('#article-body')], ['새 제목', '새 본문']);
  await click('a[href="/paper/studio"]');
  await wait("location.pathname === '/paper/studio'");
  await click('#primary-action');
  await wait("location.pathname === '/paper/studio/articles'");
  assert.match(await text('#data-table'), /아직 제목이 짧은 초고draft새 제목draft/);
});

visit('An author who asks for a review sees that it was asked for', '/paper/studio/articles/draft-1/edit?role=author', async ({evaluate, wait, click, type, text}) => {
  await type('#article-body', '검토할 본문');
  await click('#primary-action');
  await wait("!location.pathname.endsWith('/edit')");
  assert.equal(await evaluate("Boolean(document.querySelector('#access'))"), false);
  assert.equal(await text('#notice'), '검토를 요청했습니다.');
  assert.match(await text('#data-table'), /아직 제목이 짧은 초고in-review/);
});

visit('The review list opens the listed draft', '/paper/studio/articles/new?role=editor', async ({wait, click, type, text}) => {
  await type('#article-title', '둘째 글');
  await click('#primary-action');
  await wait("location.pathname.endsWith('/edit')");
  await click('#primary-action');
  await wait("location.pathname === '/paper/studio/reviews'");
  await click('#primary-action');
  await wait("location.pathname.startsWith('/paper/studio/reviews/')");
  assert.match(await text('#prose'), /둘째 글.*in-review/s);
});

for (const [path, filter, page] of [
  ['/morrow/search', '오크', '/morrow/products/oak'],
  ['/paper/search', '글 4', '/paper/articles/article-4'],
  ['/atlas/projects?signed=1&workspace=northwind', '할 일 2', '/atlas/projects/harbor'],
]) {
  visit(`The main button of ${path} opens the first listed record`, path, async ({evaluate, wait, click, type}) => {
    const before = await evaluate('location.pathname');
    await type('#list-filter', filter);
    await click('#primary-action');
    await wait(`location.pathname !== ${JSON.stringify(before)}`);
    assert.equal(await evaluate('location.pathname'), page);
  });
}

for (const [path, ...pages] of [
  ['/atlas/projects/harbor?signed=1&workspace=northwind', '/atlas/projects/harbor/board'],
]) {
  visit(`The main button keeps the record of ${path}`, path, async ({evaluate, wait, click}) => {
    for (const page of pages) {
      const before = await evaluate('location.pathname');
      await click('#primary-action');
      await wait(`location.pathname !== ${JSON.stringify(before)}`);
      assert.equal(await evaluate('location.pathname'), page);
    }
  });
}

visit('A virtual publish says that nothing became public', '/paper/studio/reviews/draft-1?role=editor', async ({wait, click, text}) => {
  await click('#primary-action');
  await wait("location.pathname === '/paper/'");
  assert.match((await text('#notice')) ?? '', /가상 발행했습니다/);
});

/** Hold every answer of the server until the page runs answer(). */
const HOLD_ANSWERS = "{ const send = fetch; const held = new Promise((resolve) => { window.answer = resolve; }); window.fetch = (...request) => held.then(() => send(...request)); }";

visit('A double click publishes only the article on the page', '/paper/studio/reviews/article-3?role=editor', async ({command, evaluate, wait}) => {
  await wait("Boolean(document.querySelector('#primary-action'))");
  await evaluate(HOLD_ANSWERS);
  const [x, y] = await evaluate("(() => { const box = document.querySelector('#primary-action').getBoundingClientRect(); return [box.x + 5, box.y + 5]; })()");
  for (const clickCount of [1, 2]) {
    for (const type of ['mousePressed', 'mouseReleased']) await command('Input.dispatchMouseEvent', {type, x, y, button: 'left', clickCount});
  }
  await evaluate('answer()');
  await wait("location.pathname === '/paper/'");
  await new Promise((resolve) => { setTimeout(resolve, 300); });
  assert.equal(await evaluate("JSON.parse(sessionStorage['draftmaru-regression-paper']).articles.find(({id}) => id === 'draft-1').status"), 'draft');
});

visit("The browser's Back during a save does not save the text to another task", '/atlas/projects/harbor/board?signed=1&workspace=northwind', async ({command, evaluate, wait, click, type, value}) => {
  await click('#primary-action');
  await type('#task-detail', '두 번째 할 일');
  await evaluate(HOLD_ANSWERS);
  await click('#primary-action');
  await command('Input.insertText', {text: '에 더 쓴 글'});
  assert.equal(await value('#task-detail'), '두 번째 할 일');
  await evaluate('history.back()');
  await wait("location.pathname.endsWith('/board') && Boolean(document.querySelector('.board'))");
  await evaluate('answer()');
  await wait("Boolean(document.querySelector('#notice'))");
  assert.equal(await evaluate('location.pathname'), '/atlas/projects/harbor/board');
  assert.deepEqual(await evaluate("JSON.parse(sessionStorage['draftmaru-regression-atlas']).savedTasks"), {'task-0002': {detail: '두 번째 할 일'}});
});

visit("The browser's Back during an order says that the order was placed", '/morrow/products/linen', async ({evaluate, wait, click, text}) => {
  for (const next of ['/morrow/cart', '/morrow/checkout/contact', '/morrow/checkout/delivery', '/morrow/checkout/review']) {
    await click('#primary-action');
    await wait(`location.pathname === ${JSON.stringify(next)}`);
  }
  await evaluate(HOLD_ANSWERS);
  await click('#primary-action');
  await evaluate('history.back()');
  await wait("location.pathname === '/morrow/checkout/delivery' && Boolean(document.querySelector('#delivery-note'))");
  await evaluate('answer()');
  await wait("JSON.parse(sessionStorage['draftmaru-regression-morrow']).orders.length === 1");
  assert.equal(await evaluate('location.pathname'), '/morrow/checkout/delivery');
  assert.equal(await text('#notice'), '주문을 접수했습니다.');
});

visit('An article without a draft keeps its text when it is edited or published', '/paper/studio/articles/desk-lamp/edit?role=editor', async ({evaluate, wait, click, text, value}) => {
  await wait("Boolean(document.querySelector('#article-body'))");
  assert.equal(await value('#article-title'), '책상 위의 램프');
  assert.match(await value('#article-body'), /램프 아래의 문장/);
  await evaluate("window.old = true; setTimeout(() => { location.href = '/paper/studio/reviews/desk-lamp?role=editor'; })");
  await wait('!window.old');
  await click('#primary-action');
  await wait("location.pathname === '/paper/'");
  assert.match(await text('main'), /책상 위의 램프/);
});

visit('The main button of an article saves it and opens the saved list', '/paper/articles/desk-lamp', async ({wait, click, text}) => {
  await click('#primary-action');
  await wait("location.pathname === '/paper/saved'");
  assert.match(await text('#data-table'), /책상 위의 램프/);
  assert.match((await text('#notice')) ?? '', /보관한 글에 넣었습니다/);
});

visit('A reader cannot open an article that is not published', '/paper/articles/draft-1', async ({evaluate, wait, text}) => {
  await wait("Boolean(document.querySelector('#prose'))");
  assert.equal(await text('#prose'), '글을 찾지 못했습니다.');
  assert.equal(await evaluate("document.querySelectorAll('button').length"), 0);
});

visit('The Paper workspace page has no fields whose text would be lost', '/paper/studio?role=author', async ({evaluate, wait}) => {
  await wait("Boolean(document.querySelector('#primary-action'))");
  assert.equal(await evaluate("document.querySelectorAll('input, textarea').length"), 0);
});

visit('A stopped mock server is reported and the typed text stays', '/paper/studio/articles/draft-1/edit?role=author', async ({server, wait, click, type, text, value}) => {
  await type('#article-body', '저장하지 않은 본문');
  server.kill();
  await once(server, 'exit');
  await click('#primary-action');
  await wait("Boolean(document.querySelector('#notice'))");
  assert.match(await text('#notice'), /모의 서버를 다시 실행해 주세요/);
  assert.equal(await value('#article-body'), '저장하지 않은 본문');
});

for (const [state, choice, note] of [['', 'changes', 'Focus ring is missing'], ['/invalid', 'changes', 'Too short']]) {
  visit(`Opening a gate keeps the typed review on #/review${state}`, `/#/review${state}?package=pkg-field-input`, async ({evaluate, wait, click, type, text, value}) => {
    await click(`#decision-${choice}`);
    await type('#decision-note', note);
    const errors = await text('#error-summary');
    await click('#gate-trigger-1');
    await wait("document.querySelector('#gate-trigger-1').getAttribute('aria-expanded') === 'true'");
    assert.deepEqual([await value('[name=decision]:checked'), await value('#decision-note')], [choice, note]);
    assert.equal(await text('#error-summary'), errors);
    await click('.decision-form [type=submit]');
    await wait(`location.hash.startsWith('#/review/${state ? 'invalid' : 'recorded'}')`);
    assert.equal(await value('#decision-note'), note);
  }, ['tools/owned_production_workspace.py', 'serve', '--port', '0']);
}

visit('An invite name that was cleared stays empty', '/atlas/members/invite?signed=1&workspace=northwind', async ({evaluate, wait, click, type, value}) => {
  for (const name of ['지우', '']) {
    await click('#invite-button');
    await wait("Boolean(document.querySelector('#invite-name'))");
    if (name) await type('#invite-name', name);
    else await evaluate("document.querySelector('#invite-name').value = ''");
    await click('#dialog-close');
    await click('#invite-button');
    assert.equal(await value('#invite-name'), name);
    await click('#dialog-close');
  }
});

const WORKSPACE = ['tools/owned_production_workspace.py', 'serve', '--port', '0'];
visit("The browser's Back and Forward keep a recorded decision", '/#/review?package=pkg-field-input', async ({evaluate, wait, click, type, text, value}) => {
  await click('#decision-changes');
  await type('#decision-note', 'Focus ring is missing');
  await click('.decision-form [type=submit]');
  await wait("location.hash.startsWith('#/review/recorded')");
  const recorded = await text('#decision-status');
  assert.match(recorded, /^Request changes recorded/);
  await evaluate('history.back()');
  await wait("!document.querySelector('#decision-status')");
  await evaluate('history.forward()');
  await wait("Boolean(document.querySelector('#decision-status'))");
  assert.deepEqual([await text('#decision-status'), await value('[name=decision]:checked'), await value('#decision-note')], [recorded, 'changes', 'Focus ring is missing']);
}, WORKSPACE);

for (const [query, page] of [['zzz', '#/queue/empty'], ['field', '#/queue']]) {
  visit(`The browser's Back keeps the typed search ${query}`, '/#/queue', async ({evaluate, wait, click, type, text, value}) => {
    await type('#filter-search', query);
    await click('#filter-apply');
    await wait(`location.hash === ${JSON.stringify(page)}`);
    const shown = await text('.result-count');
    await click('a[href^="#/review"]');
    await wait("Boolean(document.querySelector('#decision-note'))");
    await evaluate('history.back()');
    await wait("Boolean(document.querySelector('#filter-search'))");
    assert.deepEqual([await value('#filter-search'), await text('.result-count')], [query, shown]);
  }, WORKSPACE);
}

visit('Idea Notes saves again after the browser storage was cleared', '/index.html', async ({command, evaluate, wait, click, type, text}) => {
  const save = async (title) => {
    await click('#add');
    await type('#title', title);
    await click('#save');
    await wait(`!document.querySelector('#list-screen').hidden && document.querySelector('#ideas').textContent.includes(${JSON.stringify(title)})`);
  };
  // app.js is deferred: a click before it has run does nothing. It fills the list last.
  await wait("Boolean(document.querySelector('#ideas')?.children.length)");
  await save('처음');
  await command('Storage.clearDataForOrigin', {origin: await evaluate('location.origin'), storageTypes: 'indexeddb'});
  await save('둘째');
  assert.equal(await text('#count'), '1');
}, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', 'examples/idea-notes/app']);

visit('The disclosure icon of the design baseline has the colors of the graph', '/index.html', async ({evaluate, wait, click}) => {
  const colors = "[...document.querySelectorAll('.disclosure-trigger')].map((trigger) => trigger.querySelector('path').getAttribute('stroke'))";
  const [accent, secondary] = await evaluate("fetch('graph.json').then((response) => response.json()).then(({design_tokens: tokens}) => [tokens['ink-accent'], tokens['ink-secondary']])");
  await click('.disclosure-trigger');
  await wait("Boolean(document.querySelector('.disclosure-trigger[data-state=open]'))");
  assert.deepEqual(await evaluate(colors), [accent, secondary]);
}, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', 'examples/owned-design-baseline']);

visit('A double click sends a form of Little Hands once', '/', async ({command, evaluate, wait}) => {
  await evaluate(`document.body.innerHTML = '<form data-submit-feedback><button>보내기</button></form>';
    const script = document.createElement('script');
    script.src = '/littlehands/app.js';
    script.onload = () => { window.sent = 0; addEventListener('submit', (event) => { window.sent += !event.defaultPrevented; event.preventDefault(); }); };
    document.head.append(script);`);
  await wait('window.sent === 0');
  const [x, y] = await evaluate("(() => { const box = document.querySelector('button').getBoundingClientRect(); return [box.x + 5, box.y + 5]; })()");
  for (const [clickCount, sent] of [[1, 1], [2, 1], [1, 2]]) {
    for (const type of ['mousePressed', 'mouseReleased']) await command('Input.dispatchMouseEvent', {type, x, y, button: 'left', clickCount});
    assert.equal(await evaluate('window.sent'), sent);
  }
}, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', 'apps/little-hands/static']);
