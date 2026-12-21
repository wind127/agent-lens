// Exercise native <details>, focus and scrolling in a real browser. Only the
// checked-in demo and the synthetic rows below are visible to this process.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const path = require('node:path');
const {chromium} = require('playwright-core');

async function openDashboard(t, timezoneId = 'Asia/Shanghai') {
  const root = path.resolve(__dirname, '..');
  const home = path.join(__dirname, 'fixtures');
  const server = spawn('python', ['-m', 'agent_lens', 'serve', '--no-open', '--port', '0',
    '--file', 'examples/rollout-auth.jsonl', '--project', 'examples/project'], {
    cwd: root, windowsHide: true, stdio: ['ignore', 'pipe', 'inherit'],
    env: {...process.env, HOME: home, USERPROFILE: home, PYTHONUTF8: '1'},
  });
  t.after(() => server.kill());
  const [line] = await once(server.stdout, 'data');
  const url = line.toString().match(/http:\/\/127\.0\.0\.1:\d+/)[0];
  const browser = await chromium.launch({channel: process.env.AGENT_LENS_BROWSER || 'chrome'});
  t.after(() => browser.close());
  const page = await browser.newPage({timezoneId, viewport: {width: 1440, height: 920}});
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  await page.goto(url);
  await page.locator('.event > summary').first().waitFor();
  return {page, errors};
}

test('collapse nested details without losing the current review', {timeout: 60000}, async t => {
  const {page, errors} = await openDashboard(t);
  const collapse = page.locator('#collapse-all');
  const rows = page.locator('.event > summary');
  await rows.first().waitFor();
  assert.equal(await collapse.innerText(), 'Collapse all');
  assert.equal(await collapse.isDisabled(), true);

  await rows.nth(1).click();
  await rows.nth(2).click();
  await page.locator('.event[open] .raw > summary').nth(3).waitFor();
  for (const summary of await page.locator('.event[open] .raw > summary').all()) await summary.click();
  assert.equal(await page.locator('#events details[open]').count(), 6);
  await collapse.press('Enter');
  assert.equal(await page.locator('#events details[open]').count(), 0);
  assert.equal(await collapse.isDisabled(), true);
  await rows.nth(1).click();
  assert.equal(await page.locator('.raw[open]').count(), 0);

  await page.click('#lang-toggle');
  assert.equal(await collapse.innerText(), '全部收起');
  await page.click('.finding.fail');
  await collapse.click();
  assert.equal(await page.locator('.mark.linked').count(), 0);
  await page.click('[data-view="files"]');
  await page.locator('button.file-row').filter({hasText: 'src/auth.py'}).click();
  await rows.first().click();
  await collapse.click();
  assert.equal(await rows.count(), 3);
  assert.match(await page.locator('#narrow').innerText(), /src\/auth\.py/);
  await page.click('#narrow button');
  await page.click('#replay-reset');
  for (let i = 0; i < 5; i++) await page.click('#replay-step');
  await page.fill('#search', 'auth');
  const position = await page.locator('#replay-scrubber').inputValue();
  await rows.first().click();
  await collapse.click();
  assert.equal(await page.locator('#search').inputValue(), 'auth');
  assert.equal(await page.locator('#replay-scrubber').inputValue(), position);

  const lines = Array.from({length: 158}, (_, i) => JSON.stringify({
    kind: 'shell', status: 'ok', tool: 'Bash', input: {cmd: 'cat src/test-' + i + '.py'},
    output: 'Sample output\n'.repeat(800),
  }));
  await page.setInputFiles('#file-input', {
    name: 'long.jsonl', mimeType: 'application/json', buffer: Buffer.from(lines.join('\n')),
  });
  await page.getByText('1–60 / 158', {exact: true}).waitFor();
  await page.click('#next');
  const firstVisible = () => page.evaluate(() => {
    const list = document.querySelector('#events');
    const top = Math.max(list.getBoundingClientRect().top, document.querySelector('.toolbar').getBoundingClientRect().bottom);
    return [...list.children].findIndex(row => row.getBoundingClientRect().bottom > top + 1);
  });
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({width, height: 875});
    for (const index of [0, 4, 9, 18]) await rows.nth(index).click();
    await rows.nth(18).evaluate(row => row.scrollIntoView({block: 'start'}));
    const first = await firstVisible();
    await collapse.click();
    assert.equal(await firstVisible(), first);
    assert.equal(await page.locator('#page-info').innerText(), '61–120 / 158');
    assert.equal(await page.locator('#events details[open]').count(), 0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  }
  // A server left running across an upgrade can return the new static UI
  // while still exposing only the previous single-trace API.
  await page.route('**/api/sessions', route => route.fulfill({status: 404}));
  await page.route('**/api/summary', async route => {
    const data = await (await route.fetch()).json();
    data.trace = {name: 'demo.jsonl', demo: false};
    delete data.token_usage;
    await route.fulfill({json: data});
  });
  await page.reload();
  await rows.first().waitFor();
  assert.equal(await page.isDisabled('#session-select'), true);
  assert.equal(await page.locator('#trace-name').innerText(), 'demo.jsonl');
  await page.click('#token-stat');
  assert.match(await page.locator('dl.usage').innerText(), /3,072/);
  await page.keyboard.press('Escape');
  await rows.first().click();
  await collapse.click();
  assert.equal(await page.locator('#events details[open]').count(), 0);
  assert.deepEqual(errors, []);
});

async function openRows(page, rows) {
  const loaded = page.waitForResponse(res => new URL(res.url()).pathname === '/api/open');
  await page.setInputFiles('#file-input', {name: 'test.jsonl', mimeType: 'application/json',
    buffer: Buffer.from(rows.map(row => JSON.stringify(row)).join('\n'))});
  assert.equal((await loaded).status(), 200);
  await page.locator('#loading').waitFor({state: 'hidden'});
}

test('the clock matches the log in local time and UTC without moving the replay', {timeout: 45000}, async t => {
  const {page, errors} = await openDashboard(t);
  const seek = page.locator('#replay-scrubber');
  const text = selector => page.locator(selector).innerText();
  assert.equal(await text('#axis-date'), '2026-12-21');
  assert.equal(await text('#zone-toggle'), 'UTC+08:00');
  assert.equal(await text('#ticks span:first-child'), '16:00:00');
  assert.equal(await text('#ticks span:last-child'), '16:00:09');
  assert.equal(await text('.finding.fail time'), '16:00:04');
  await page.locator('.mark.bad').hover();
  assert.match(await text('#tip'), /16:00:04 UTC\+08:00/);
  await seek.hover();
  assert.match(await text('#seek-tip'), /16:00:04\.\d{3}/);
  const tip = await page.locator('#seek-tip').boundingBox();
  const lastLane = await page.locator('.lane').last().boundingBox();
  assert.ok(tip.y >= lastLane.y + lastLane.height - 1, 'the seek time should not cover any lanes');
  await seek.evaluate(el => { el.value = 4500; el.dispatchEvent(new Event('input')); });
  assert.equal(await text('#replay-status'), '16:00:04');
  await page.click('.event.problem > summary');
  await page.locator('.event[open] .raw > summary').first().click();
  await page.click('#zone-toggle');
  assert.equal(await seek.inputValue(), '4500');
  assert.equal(await text('#zone-toggle'), 'UTC');
  assert.equal(await text('#replay-status'), '08:00:04');
  assert.equal(await seek.getAttribute('aria-valuetext'), '2026-12-21 08:00:04 UTC');
  assert.equal(await text('.event[open] .row time'), '08:00:04');
  assert.equal(await text('.event[open] .full-time'), '2026-12-21 08:00:04 UTC');
  assert.equal(await page.locator('.raw[open]').count(), 1);
  await page.click('#collapse-all');
  await page.click('[data-view="flow"]');
  assert.equal(await text('.node.problem time'), '08:00:04');
  await page.click('[data-view="files"]');
  const access = page.locator('.last-access time').first();
  assert.equal(await access.innerText(), '08:00:01');
  await seek.press('End');
  assert.equal(await access.innerText(), '08:00:07');
  await page.click('#zone-toggle');
  assert.equal(await access.innerText(), '16:00:07');
  await page.click('#zone-toggle');
  await page.click('#lang-toggle');
  assert.equal(await text('#zone-toggle'), 'UTC');
  await page.reload();
  await page.locator('.event').first().waitFor();
  assert.equal(await text('#ticks span:first-child'), '08:00:00');
  await page.click('#zone-toggle');
  await page.click('#replay-reset');
  assert.equal(await text('#replay-status'), '16:00:00');
  await page.click('#replay-step');
  await seek.press('ArrowRight');
  assert.equal(await text('#replay-status'), '16:00:01');
  assert.deepEqual(errors, []);
});

test('cross-midnight, dense, subsecond and missing timestamps', {timeout: 45000}, async t => {
  const {page, errors} = await openDashboard(t);
  const start = Date.parse('2026-12-21T15:10:30Z');
  await openRows(page, Array.from({length: 158}, (_, i) => ({
    kind: 'shell', input: {cmd: 'run test ' + i}, status: i === 50 ? 'error' : 'ok',
    ts: new Date(start + Math.round(4344000 * i / 157)).toISOString(),
  })));
  assert.equal(await page.locator('#ticks span:first-child').getAttribute('title'), '2026-12-21 23:10:30 UTC+08:00');
  assert.equal(await page.locator('#ticks span:last-child').getAttribute('title'), '2026-12-22 00:22:54 UTC+08:00');
  assert.equal(await page.locator('.mark.density .bad').count(), 1);
  await page.locator('.mark.density.bad').hover();
  assert.match(await page.locator('#tip b').innerText(), /23:\d\d:\d\d – 23:\d\d:\d\d UTC\+08:00/);
  await page.click('.mark.density.bad');
  assert.equal(await page.locator('.event.problem').count(), 1);
  assert.ok(await page.locator('.event').count() < 158);
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({width, height: 880});
    await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
    const boxes = await page.locator('#ticks span').evaluateAll(nodes => nodes.map(n => {
      const range = document.createRange();
      range.selectNodeContents(n);
      const {left, right} = range.getBoundingClientRect();
      return {left, right};
    }));
    assert.ok(boxes.length >= 2);
    assert.ok(boxes.every((box, i) => box.left >= 0 && box.right <= width && (!i || box.left >= boxes[i - 1].right)));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  }
  await openRows(page, [{kind: 'prompt', ts: '2026-12-21T00:00:00.101Z'},
    {kind: 'assistant', ts: '2026-12-21T00:00:00.113Z'}]);
  assert.equal(await page.locator('#ticks span:last-child').innerText(), '08:00:00.113');
  await openRows(page, [{kind: 'prompt'}, {kind: 'assistant', ts: 'unknown'}]);
  assert.ok(await page.isHidden('#zone-toggle'));
  assert.deepEqual(await page.locator('#ticks span').allInnerTexts(), ['#1', '#2']);
  assert.equal(await page.locator('.row .time').first().innerText(), '#1');
  assert.deepEqual(errors, []);
});

test('clock labels disambiguate a daylight saving rollback', {timeout: 30000}, async t => {
  const {page, errors} = await openDashboard(t, 'America/New_York');
  await openRows(page, [{kind: 'prompt', ts: '2026-11-01T05:30:00Z'},
    {kind: 'assistant', ts: '2026-11-01T06:30:00Z'}]);
  const ticks = page.locator('#ticks span');
  assert.match(await ticks.first().innerText(), /01:30:00\s*UTC-04:00/);
  assert.match(await ticks.last().innerText(), /01:30:00\s*UTC-05:00/);
  await page.click('#replay-reset');
  assert.equal(await page.locator('#zone-toggle').innerText(), 'UTC-04:00');
  assert.deepEqual(errors, []);
});
