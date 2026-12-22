// Run with Playwright installed, just like dashboard.browser.cjs. Use the real
// dashboard, settings store and review handlers. Only the model peers are fake.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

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
            content = 'OK'
            if len(body['messages']) > 1:
                meta = json.loads(body['messages'][-1]['content'].split('\n')[1])
                choice = next(x for x in meta['options'] if x['id'] == 'E1')
                content = json.dumps(dict(snapshot=meta['snapshot'], status='priorities', advice=[choice]))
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

module.exports = {start, narrow, clickAndRead};
