// Exercise native <details>, focus and scrolling in a real browser. Only the
// checked-in demo and the synthetic rows below are visible to this process.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const path = require('node:path');
const {chromium} = require('playwright-core');

test('collapse nested details without losing the current review', {timeout: 60000}, async t => {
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
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  await page.goto(url);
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
