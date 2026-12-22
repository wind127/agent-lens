// Run with Playwright installed, just like dashboard.browser.cjs. Use the real
// dashboard, settings store and review handlers. Only the model peers are fake.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require('playwright-core');

const serverScript = String.raw`
import http.client, json, sys
from pathlib import Path
from agent_lens.server import serve

def no_network(event, args):
    if event == 'socket.connect':
        raise AssertionError('The browser test must not connect to a model service')

class Peer:
    def __init__(self, host, port=None, **kwargs):
        self.host = host

    def request(self, method, path, payload=None, headers=None):
        body = json.loads(payload) if payload else None
        auth = headers.get('Authorization') == 'Bearer lens-fake-key'
        with (Path.home() / 'requests.jsonl').open('a', encoding='utf8') as out:
            print(json.dumps(dict(host=self.host, method=method, path=path, body=body, auth=auth)), file=out)
        if method == 'GET':
            self.data = {'data': [{'id': 'example-1'}, {'id': 'example-2'}]}
        else:
            advice = {'id':'E1', 'reason':'Identical retry', 'change':'Check the exit code', 'verify':'Repeat the test'}
            content = json.dumps({'advice':[advice]}) if 'E1' in json.dumps(body) else 'OK'
            self.data = {'choices':[{'message':{'content':content}}]}

    status = 200
    def getresponse(self):
        return self
    def read(self, limit):
        return json.dumps(self.data).encode()[:limit]
    def close(self):
        pass

sys.addaudithook(no_network)
http.client.HTTPSConnection = Peer
http.client.HTTPConnection = Peer
serve('examples/context-review.jsonl', 'examples/context-project', port=0, open_browser=False)
`;

async function start(home, page, lang) {
  const server = spawn('python', ['-c', serverScript], {
    cwd: path.resolve(__dirname, '..'), windowsHide: true, stdio: ['ignore', 'pipe', 'inherit'],
    env: {...process.env, HOME: home, USERPROFILE: home, APPDATA: home, LOCALAPPDATA: home,
      XDG_CONFIG_HOME: home, PYTHONUTF8: '1', AGENT_LENS_AI_MODEL: '', AGENT_LENS_AI_BASE_URL: '', AGENT_LENS_AI_KEY: ''},
  });
  const exited = once(server, 'exit');
  const stop = async () => { server.kill(); await exited; };
  try {
    const [line] = await Promise.race([once(server.stdout, 'data'), exited]);
    const [url] = String(line).match(/http:\/\/127\.0\.0\.1:\d+/) || [];
    assert.ok(url, 'Agent Lens did not start');
    await page.goto(url + '/?view=diagnosis&lang=' + lang);
    await page.waitForSelector('#ai-run');
    return stop;
  } catch (e) {
    await stop();
    throw e;
  }
}

async function narrow(page, selector) {
  await page.setViewportSize({width: 320, height: 800});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  // The longer privacy notice must wrap before it squeezes the GitHub link.
  assert.equal(await page.locator('footer a').evaluate(link => link.scrollWidth > link.clientWidth), false);
  assert.equal(await page.locator(selector).evaluate(d => d.scrollWidth > d.clientWidth), false);
  await page.setViewportSize({width: 1320, height: 900});
}

async function clickAndRead(page, button, operation) {
  const [response] = await Promise.all([
    page.waitForResponse(r => new URL(r.url()).pathname === '/api/ai/' + operation),
    page.click(button),
  ]);
  const data = await response.json();
  assert.equal(response.ok(), true, data.error);
  assert.doesNotMatch(JSON.stringify(data), /lens-fake-key/);
  if (operation === 'settings') await page.waitForSelector('#settings-fields:enabled');
  return data;
}

test('model settings persist and cloud requests exactly match each approved preview', {timeout: 90000}, async t => {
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
  await clickAndRead(page, '#model-settings', 'settings');
  assert.match(await page.innerText('#settings-dialog'), /model settings/i);
  assert.equal(await page.inputValue('#settings-provider'), 'local');
  for (const provider of ['deepseek', 'qwen', 'custom', 'openai']) {
    await page.selectOption('#settings-provider', provider);
    if (provider !== 'custom') assert.match(await page.inputValue('#settings-base-url'), /^https:\/\//);
    if (provider === 'qwen') {
      const original = await page.inputValue('#settings-base-url');
      await page.fill('#settings-api-key', 'region-specific-token');
      await page.selectOption('#settings-region', 'intl');
      assert.notEqual(await page.inputValue('#settings-base-url'), original);
      assert.equal(await page.inputValue('#settings-api-key'), '');
    }
  }
  await narrow(page, '#settings-dialog');
  assert.deepEqual(requests(), []);
  await page.fill('#settings-api-key', 'lens-fake-key');
  const list = await clickAndRead(page, '#settings-discover', 'discover');
  assert.deepEqual(list.models, ['example-1', 'example-2']);
  await page.selectOption('#settings-list', 'example-2');
  assert.equal(await page.inputValue('#settings-model'), 'example-2');
  assert.equal((await clickAndRead(page, '#settings-test', 'test')).ok, true);
  const saved = await clickAndRead(page, '#settings-save', 'save');
  await page.waitForSelector('#settings-dialog', {state: 'hidden'});
  assert.equal(saved.model, 'example-2');
  assert.equal(saved.has_key, true);
  assert.doesNotMatch(await page.evaluate(() => JSON.stringify([localStorage,sessionStorage])), /lens-fake-key/);
  assert.deepEqual(requests().map(r => r.path), ['/v1/models', '/v1/chat/completions']);
  assert.doesNotMatch(JSON.stringify(requests()[1].body), /checkout|pytest|E1|read every file/);

  // Both the process and the browser origin change. The saved key stays server-side.
  await stop();
  stop = await start(home, page, 'zh');
  const current = await clickAndRead(page, '#model-settings', 'settings');
  assert.match(await page.innerText('#settings-dialog'), /模型设置/);
  assert.equal(current.has_key, true);
  assert.equal(await page.inputValue('#settings-api-key'), '');
  assert.equal(await page.inputValue('#settings-provider'), 'openai');
  assert.equal(await page.inputValue('#settings-model'), 'example-2');
  await page.click('#settings-cancel');

  async function preview(button) {
    const data = await clickAndRead(page, button, 'consent');
    await page.waitForSelector('#cloud-confirm');
    assert.match(await page.innerText('#cloud-destination'), /api\.openai\.com/);
    assert.equal(await page.isChecked('#cloud-consent'), false);
    assert.equal(await page.isDisabled('#cloud-send'), true);
    assert.equal(await page.isVisible('#cloud-messages'), true);
    assert.equal(await page.isVisible('#cloud-payload'), false);
    for (const message of data.body.messages) {
      assert.ok((await page.textContent('#cloud-messages')).includes(message.content));
    }
    await page.click('#cloud-json');
    assert.equal(await page.isVisible('#cloud-payload'), true);
    const body = JSON.parse(await page.textContent('#cloud-payload'));
    assert.deepEqual(body, data.body);
    assert.equal(body.model, 'example-2');
    assert.doesNotMatch(JSON.stringify(body), /checkout|router\.py|pytest|lens-fake-key|read every file|Check route|def total/);
    await page.click('#cloud-text');
    return body;
  }
  await preview('#ai-run');
  await narrow(page, '#cloud-confirm');
  await page.check('#cloud-consent');
  assert.equal((await clickAndRead(page, '#cloud-cancel', 'cancel')).ok, true);
  assert.equal(await page.textContent('#cloud-payload'), '');
  assert.equal(await page.textContent('#cloud-messages'), '');
  assert.equal(requests().length, 2);
  const single = await preview('#ai-run');
  assert.equal(requests().length, 2);
  await page.check('#cloud-consent');
  await clickAndRead(page, '#cloud-send', 'review');
  await page.waitForSelector('.model-note');
  assert.match(await page.innerText('.model-note'), /Check the exit code/);
  assert.deepEqual(requests()[2].body, single);

  await page.click('#project-review summary');
  for (const k of ['before', 'after']) {
    await page.setInputFiles('#series-' + k, [1,2].map(i => path.resolve(__dirname, '../examples/series-' + k + '-' + i + '.jsonl')));
  }
  await page.click('#series-run');
  const project = await preview('#series-ai');
  assert.match(JSON.stringify(project), /cohort/);
  assert.equal(requests().length, 3);
  await page.check('#cloud-consent');
  await clickAndRead(page, '#cloud-send', 'review');
  await page.locator('.series-output').getByText(/Check the exit code/).waitFor();
  assert.equal(requests().length, 4);
  assert.deepEqual(requests()[3].body, project);
  assert.ok(requests().every(r => r.auth && r.host === 'api.openai.com'));

  // A manually entered local model needs neither discovery nor cloud permission.
  await clickAndRead(page, '#model-settings', 'settings');
  await page.selectOption('#settings-provider', 'local');
  await page.fill('#settings-model', 'demo:local');
  const local = await clickAndRead(page, '#settings-save', 'save');
  assert.equal(local.cloud, false);
  assert.equal(local.has_key, false);
  await page.waitForSelector('#settings-dialog', {state: 'hidden'});
  assert.equal(await page.locator('#series-before').evaluate(input => input.files.length), 2);
  assert.match(await page.innerText('#series-ai'), /本地/);
  assert.match(await page.innerText('.series-output'), /2\/2/);
  assert.doesNotMatch(await page.innerText('.series-model'), /api\.openai\.com|Check the exit code/);
  await page.selectOption('#ai-focus', 'E1');
  await clickAndRead(page, '#ai-run', 'review');
  await page.waitForSelector('.model-note');
  assert.equal(requests().length, 5);
  assert.equal(requests()[4].host, '127.0.0.1');
  assert.equal(requests()[4].auth, false);
  assert.equal(requests()[4].body.model, 'demo:local');
  assert.deepEqual(errors, []);
});
