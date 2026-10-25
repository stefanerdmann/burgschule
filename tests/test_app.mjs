import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { Window } from 'happy-dom';

test('mobile app renders dishes, blocks uncertain days and navigates dates', async () => {
  const html = await readFile(new URL('../site/index.html', import.meta.url), 'utf8');
  // UI fixture is independent of the live PDF; tests must still pass after the
  // real 2026 plan expires and the published JSON is intentionally emptied.
  const url = 'https://burgschule-nieder-olm.de/wp-content/uploads/plan.pdf';
  const timestamp = '2026-09-29T09:00:00Z';
  const data = {
    schema: 1, published_at: '2026-08-10T06:00:00Z', sources: {
      [url]: { url, start: '2026-08-10', end: '2026-10-02' },
    },
    days: {
      '2026-08-12': { status: 'uncertain', source: url },
      '2026-09-21': { status: 'ok', source: url, menu_i: 'Suppe', menu_ii: 'Suppe', dessert: 'Birne' },
      '2026-09-29': { status: 'ok', source: url, menu_i: 'Gyros aus der Hühnerbrust', menu_ii: 'Vegetarisches Gyros', dessert: 'Tafeltrauben' },
    },
  };
  const window = new Window({ url: 'https://example.org/?tag=2026-09-29', settings: { disableJavaScriptEvaluation: true } });
  window.document.write(html);
  const oldInterval = globalThis.setInterval;
  const realDate = globalThis.Date;
  class TestDate extends realDate {
    constructor(...args) { super(...(args.length ? args : [timestamp])); }
    static now() { return realDate.parse(timestamp); }
  }
  try {
    Object.defineProperties(globalThis, {
      Date: { configurable: true, value: TestDate },
      document: { configurable: true, value: window.document },
      window: { configurable: true, value: window },
      location: { configurable: true, value: window.location },
      navigator: { configurable: true, value: window.navigator },
      fetch: { configurable: true, value: async () => new Response(JSON.stringify(data), { status: 200 }) },
      setInterval: { configurable: true, value: () => 0 },
    });
    await import('../site/app.mjs?weekday-test');
    assert.match(window.document.querySelector('#menu').textContent, /Gyros aus der Hühnerbrust/);
    assert.match(window.document.querySelector('#menu').textContent, /Vegetarisches Gyros/);
    assert.match(window.document.querySelector('#menu').textContent, /Tafeltrauben/);
    assert.equal(window.document.querySelector('#screen-week').hidden, true);
    assert.equal(window.document.querySelector('#screen-info').hidden, true);
    assert.equal(window.document.querySelector('.tab[data-screen="day"]').getAttribute('aria-current'), 'page');
    assert.match(window.document.querySelector('#provenance a').href, /^https:\/\/burgschule-nieder-olm.de\//);
    // A still-valid plan can be weeks old without implying a missed check.
    assert.equal(window.document.querySelector('#connection').hidden, true);
    assert.match(window.document.querySelector('#info-status').textContent, /Datenstand veröffentlicht: 10\.08\.2026/);
    assert.ok(!window.document.querySelector('#provenance').textContent.includes('zuletzt geprüft'));
    Object.defineProperty(window.navigator, 'onLine', { configurable: true, value: false });
    window.dispatchEvent(new window.Event('offline'));
    assert.match(window.document.querySelector('#connection').textContent, /Offline/);
    assert.equal(window.document.querySelector('#connection').hidden, false);
    Object.defineProperty(window.navigator, 'onLine', { configurable: true, value: true });
    window.dispatchEvent(new window.Event('online'));
    assert.equal(window.document.querySelector('#connection').hidden, true);

    assert.equal(window.document.querySelectorAll('.day').length, 5);
    window.document.querySelectorAll('.day')[4].click();
    assert.equal(new URL(window.location.href).searchParams.get('tag'), '2026-10-02');
    assert.match(window.document.querySelector('#menu').textContent, /Kein Eintrag/);
    window.document.querySelector('#open-week').click();
    assert.equal(window.document.querySelector('#screen-day').hidden, true);
    assert.equal(window.document.querySelector('#screen-week').hidden, false);
    assert.equal(window.document.querySelector('#week-select').value, '2026-09-28');
    assert.equal(window.document.querySelectorAll('#week-days .week-day').length, 5);
    window.document.querySelector('#previous-week').click();
    assert.equal(window.document.querySelector('#week-select').value, '2026-09-21');
    assert.equal(new URL(window.location.href).searchParams.get('tag'), '2026-10-02');
    window.document.querySelector('#week-days .week-day').click();
    assert.equal(new URL(window.location.href).searchParams.get('tag'), '2026-09-21');
    assert.equal(window.document.querySelector('#screen-day').hidden, false);
    assert.match(window.document.querySelector('#menu').textContent, /Suppe/);

    window.document.querySelector('.tab[data-screen="week"]').click();
    window.document.querySelector('#week-select').value = '2026-08-10';
    window.document.querySelector('#week-select').dispatchEvent(new window.Event('change'));
    const blocked = [...window.document.querySelectorAll('#week-days .week-day')].find((day) => day.textContent.includes('12. August'));
    blocked.click();
    assert.equal(new URL(window.location.href).searchParams.get('tag'), '2026-08-12');
    assert.match(window.document.querySelector('#menu').textContent, /kein verlässlich ausgelesener Plan/);
    assert.ok(!window.document.querySelector('#menu').textContent.includes('Putenmedaillon'));

    window.document.querySelector('.tab[data-screen="info"]').click();
    assert.equal(window.document.querySelector('#screen-info').hidden, false);
    assert.ok(window.document.querySelector('#screen-day').hidden);
    assert.ok(window.document.querySelector('.tab[data-screen="info"]').hasAttribute('aria-current'));
    assert.ok(window.document.querySelector('a[href="./impressum.html"]'));
    window.document.querySelector('.tab[data-screen="day"]').click();
    assert.equal(window.document.querySelector('#screen-day').hidden, false);
    assert.equal(new URL(window.location.href).searchParams.has('tag'), false);
  } finally {
    globalThis.Date = realDate;
    globalThis.setInterval = oldInterval;
    window.close();
  }
});

test('Saturday opens the next Monday, with no weekend choices or misleading Today label', async () => {
  const html = await readFile(new URL('../site/index.html', import.meta.url), 'utf8');
  const window = new Window({ url: 'https://example.org/', settings: { disableJavaScriptEvaluation: true } });
  window.document.write(html);
  const realDate = globalThis.Date;
  const oldInterval = globalThis.setInterval;
  let timestamp = '2026-10-03T09:00:00Z';
  let tick;
  class Saturday extends realDate {
    constructor(...args) { super(...(args.length ? args : [timestamp])); }
    static now() { return realDate.parse(timestamp); }
  }
  try {
    Object.defineProperties(globalThis, {
      document: { configurable: true, value: window.document },
      window: { configurable: true, value: window },
      location: { configurable: true, value: window.location },
      navigator: { configurable: true, value: window.navigator },
      fetch: { configurable: true, value: async () => new Response(JSON.stringify({
        schema: 1, checked_at: timestamp, sources: {
          plan: { start: '2026-10-05', end: '2026-10-09' },
        }, days: {
          '2026-10-05': { status: 'ok', menu_i: 'Nudeln', menu_ii: 'Gemüse', dessert: 'Apfel' },
        },
      }), { status: 200 }) },
      setInterval: { configurable: true, value: (callback) => { tick = callback; return 0; } },
      Date: { configurable: true, value: Saturday },
    });
    await import('../site/app.mjs?weekend-test');
    assert.equal(window.document.querySelector('#view-title').textContent, 'Nächster Montag');
    assert.equal(window.document.querySelector('#selected-date').dateTime, '2026-10-05');
    assert.equal(window.document.querySelector('#day-tab-label').textContent, 'Montag');
    assert.match(window.document.querySelector('#menu').textContent, /Nudeln/);
    // Legacy checked_at snapshots remain readable, without claiming a live check.
    assert.match(window.document.querySelector('#info-status').textContent, /Datenstand veröffentlicht/);
    assert.equal(window.document.querySelectorAll('.day').length, 5);
    assert.deepEqual([...window.document.querySelectorAll('.day-name')].map((node) => node.textContent), ['Mo', 'Di', 'Mi', 'Do', 'Fr']);
    window.document.querySelector('.tab[data-screen="week"]').click();
    assert.equal(window.document.querySelectorAll('#week-days .week-day').length, 5);
    assert.ok(!/Samstag|Sonntag/.test(window.document.querySelector('#week-days').textContent));

    // Old shared weekend URLs and browser history also resolve to Monday.
    window.history.pushState({}, '', '?tag=2026-10-04');
    window.dispatchEvent(new window.Event('popstate'));
    assert.equal(window.document.querySelector('#selected-date').dateTime, '2026-10-05');
    assert.equal(new URL(window.location.href).searchParams.get('tag'), '2026-10-05');
    // A real plan expiry, unlike an old publication date, still warrants a notice.
    timestamp = '2026-10-12T09:00:00Z';
    tick();
    assert.equal(window.document.querySelector('#connection').hidden, false);
    assert.match(window.document.querySelector('#connection').textContent, /deckt den aktuellen Tag nicht mehr ab/);
    assert.match(window.document.querySelector('#menu').textContent, /Kein Eintrag/);
    assert.ok(!window.document.querySelector('#menu').textContent.includes('Nudeln'));
  } finally {
    globalThis.Date = realDate;
    globalThis.setInterval = oldInterval;
    window.close();
  }
});
