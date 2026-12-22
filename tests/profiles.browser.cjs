// Run with Playwright installed, just like dashboard.browser.cjs. Use the real
// dashboard, settings store and review handlers. Only the model peers are fake.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require('playwright-core');

const {start, narrow, clickAndRead} = require('./model_peers.cjs');

test('switch saved accounts without resending keys or sharing previous consent', {timeout: 60000}, async t => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'lens-model-'));
  const log = path.join(home, 'requests.jsonl');
  const requests = () => fs.existsSync(log) ? fs.readFileSync(log, 'utf8').trim().split('\n').map(JSON.parse) : [];
  const browser = await chromium.launch({channel: process.env.AGENT_LENS_BROWSER || 'chrome'});
  let stop;
  t.after(async () => {
    await browser.close();
    if (stop) await stop();
    fs.rmSync(home, {recursive:true, force:true});
  });
  const page = await browser.newPage({viewport: {width: 1320, height: 900}});
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  await page.route('**/*', route => {
    if (new URL(route.request().url()).hostname === '127.0.0.1') return route.continue();
    errors.push('Unexpected external browser request');
    return route.abort();
  });

  stop = await start(home, page, 'en');
  async function save(name, provider, model, key) {
    await clickAndRead(page, '#model-settings', 'settings');
    await page.selectOption('#settings-profile', '');
    await page.selectOption('#settings-provider', provider);
    assert.equal(await page.inputValue('#settings-api-key'), '');
    await page.fill('#settings-name', name);
    await page.fill('#settings-model', model);
    await page.fill('#settings-api-key', key);
    const info = await clickAndRead(page, '#settings-save', 'save');
    await page.waitForSelector('#settings-dialog', {state:'hidden'});
    return info.profile_id;
  }
  const cloud = await save('Work <b>', 'openai', 'cloud-demo', 'lens-fake-key');
  const local = await save('Device', 'local', 'local-demo', '');
  const select = page.locator('.ai-profile-select').first();
  await select.waitFor();
  await narrow(page, '.ai-profile-select');
  assert.equal(await select.inputValue(), local);
  assert.equal(await page.locator('.ai-profile-select b').count(), 0);
  async function activate(id) {
    const [res] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/api/ai/activate')),
      select.selectOption(id),
    ]);
    assert.ok(res.ok(), await res.text());
    assert.equal((await res.json()).profile_id, id);
    assert.doesNotMatch(res.request().postData(), /lens-fake-key|api_key/);
    assert.doesNotMatch(await res.text(), /lens-fake-key/);
    await page.waitForFunction(id => document.querySelector('.ai-profile-select:enabled')?.value === id, id);
  }
  await activate(cloud);
  assert.equal(requests().length, 0);
  await clickAndRead(page, '#ai-run', 'consent');
  await page.waitForSelector('#cloud-confirm');
  assert.equal(await page.isChecked('#cloud-consent'), false);
  await page.check('#cloud-consent');
  await clickAndRead(page, '#cloud-send', 'review');
  assert.equal(requests().length, 1);
  assert.equal(requests()[0].auth, true);
  await activate(local);
  assert.equal(await page.locator('.model-note').count(), 0);
  // The prior model may still be running when a different account becomes active.
  const delayed = new Promise(resolve => page.route('**/api/ai/review', resolve, {times:1}));
  await page.click('#ai-run');
  const oldRequest = await delayed;
  await activate(cloud);
  await oldRequest.fulfill({json:{model:'previous-account', advice:[{id:'E1', reason:'late output'}]}}).catch(()=>{});
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.doesNotMatch(await page.innerText('#diagnosis'), /late output|previous-account/);
  assert.equal(await page.locator('.model-note').count(), 0);
  await clickAndRead(page, '#ai-run', 'consent');
  await page.waitForSelector('#cloud-confirm');
  assert.equal(await page.isChecked('#cloud-consent'), false);
  await clickAndRead(page, '#cloud-cancel', 'cancel');
  assert.equal(requests().length, 1);

  await clickAndRead(page, '#model-settings', 'settings');
  await narrow(page, '#settings-dialog');
  assert.equal(await page.inputValue('#settings-profile'), cloud);
  assert.equal(await page.inputValue('#settings-api-key'), '');
  page.once('dialog', d => d.accept());
  const removed = await clickAndRead(page, '#settings-delete', 'remove');
  assert.deepEqual(removed.profiles.map(p => p.id), [local]);
  assert.equal(removed.profile_id, local);
  assert.deepEqual(errors, []);
});
