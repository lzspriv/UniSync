// Run with node --test tests/subscriptions.test.cjs and Playwright + Chromium.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

function fakeSupabase() {
    const session = { user: { id: 'test', user_metadata: {} } };
    window.rows = ['ed_news', 'retired'];
    window.writes = [];
    window.alert = message => { window.lastMessage = message; };
    const listeners = [];
    window.signIn = user => listeners.forEach(fn => fn(user ? 'SIGNED_IN' : 'SIGNED_OUT', user ? session : null));
    window.supabase = { createClient: () => ({
        auth: {
            getSession: async () => ({ data: { session } }),
            onAuthStateChange(fn) {
                listeners.push(fn);
                queueMicrotask(() => fn('INITIAL_SESSION', session));
            },
        },
        rpc: async () => ({ data: rows.includes('ed_news')
            ? [{ source: 'A', title: 'sample', url: 'https://example.org/news' }] : [] }),
        from(table) {
            return {
                select() { return this; },
                single: async () => ({ data: { keywords: [] } }),
                eq() {
                    if (table === 'profiles' || this.removing) return this;
                    return { data: rows.map(category_id => ({ category_id })) };
                },
                insert(items) {
                    writes.push('add');
                    if (window.rejectInsert) return { error: new Error('test') };
                    rows.push(...items.map(item => item.category_id));
                    return {};
                },
                delete() { this.removing = true; return this; },
                in(_, ids) {
                    writes.push('remove');
                    window.rows = rows.filter(id => !ids.includes(id));
                    return {};
                },
            };
        },
    }) };
}

test('shared categories, delayed menu, save/reload, removal, Feed and retry', async t => {
    const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || undefined });
    t.after(() => browser.close());
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const origin = 'https://unisync.test';
    let release;
    const ready = new Promise(resolve => { release = resolve; });
    await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        if (url.hostname === 'cdn.jsdelivr.net') {
            return route.fulfill({ contentType: 'application/javascript', body: '(' + fakeSupabase + ')();' });
        }
        if (url.origin !== origin) return route.fulfill({ status: 200, body: '' });
        if (url.pathname === '/config/university-config.json') await ready;
        if (url.pathname === '/category-previews.json') return route.fulfill({ json: {} });
        return route.fulfill({ path: url.pathname === '/' ? 'index.html' : url.pathname.slice(1) });
    });
    await page.goto(origin, { waitUntil: 'domcontentloaded' });
    const save = () => page.locator('#update-sub-btn').evaluate(button => button.click());
    await save();
    assert.deepEqual(await page.evaluate(() => writes), []);
    release();
    const selected = page.locator('#menu-selected-count');
    await page.waitForFunction(() => document.querySelector('#menu-selected-count')?.textContent === '已選 1');
    await page.waitForFunction(() => liveFeedState.allItems.length === 1);
    const shared = ['ed_news', 'gipa_news', 'ba_news', 'gbs_news'];
    for (const id of shared) {
        const boxes = page.locator('.child-checkbox[value="' + id + '"]');
        assert.equal(await boxes.count(), 2);
        if (id !== 'ed_news') await boxes.first().evaluate(cb => cb.click());
        assert.deepEqual(await boxes.evaluateAll(nodes => nodes.map(cb => cb.checked)), [true, true]);
        await boxes.last().evaluate(cb => cb.click());
        assert.deepEqual(await boxes.evaluateAll(nodes => nodes.map(cb => cb.checked)), [false, false]);
    }
    await page.evaluate(() => {
        document.querySelectorAll('.menu-checkbox-category').forEach(cb => cb.click());
    });
    const count = await page.evaluate(() => Object.keys(categoryConfig).length);
    assert.equal(await selected.textContent(), '已選 ' + count);
    assert.equal(await page.locator('.collapsible-content.expanded').count(), 0);
    await save();
    await page.waitForFunction(n => rows.length === n + 1, count);
    assert.equal(await page.evaluate(() => new Set(rows).size), count + 1);
    await page.evaluate(() => { signIn(false); signIn(true); });
    await page.waitForFunction(n => document.querySelector('#active-subscriptions-count').textContent === String(n), count);
    assert.equal(await page.locator('.child-checkbox:not(:checked)').count(), 0);
    await page.evaluate(() => {
        document.querySelectorAll('.menu-checkbox-category').forEach(cb => {
            if (cb.indeterminate) cb.click();
            if (cb.checked) cb.click();
        });
    });
    assert.equal(await selected.textContent(), '已選 0');
    await save();
    await page.waitForFunction(() => rows.length === 1 && liveFeedState.allItems.length === 0);
    assert.deepEqual(await page.evaluate(() => rows), ['retired']);
    await page.evaluate(() => {
        window.rejectInsert = true;
        document.querySelector('.child-checkbox[value="ed_news"]').click();
    });
    await save();
    assert.match(await page.evaluate(() => lastMessage), /再次更新/);
    await page.evaluate(() => { window.rejectInsert = false; });
    await save();
    await page.waitForFunction(() => liveFeedState.allItems.length === 1);
    assert.deepEqual(await page.evaluate(() => rows), ['retired', 'ed_news']);
    assert.deepEqual(await page.evaluate(() => {
        const item = { title: 'sample', url: 'https://example.org/news', source: 'A' };
        const [merged] = aggregateFeedItems([item, { ...item, source: 'B', triggers: [
            'global_keyword:key1', 'global_keyword:key2',
        ] }]);
        return [merged.sources, normalizeFeedTriggers(merged).length];
    }), [['A', 'B'], 2]);
    assert.deepEqual(errors, []);
});
