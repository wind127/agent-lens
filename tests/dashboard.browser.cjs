// Exercise native <details>, focus and scrolling in a real browser. Only the
// checked-in demo and the synthetic rows below are visible to this process.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require('playwright-core');
require('./model_settings.browser.cjs');
require('./profiles.browser.cjs');

async function openDashboard(t, timezoneId = 'Asia/Shanghai', options = {}) {
  const root = path.resolve(__dirname, '..');
  const home = options.home || path.join(__dirname, 'fixtures');
  const server = spawn('python', ['-m', 'agent_lens', 'serve', '--no-open', '--port', '0',
    '--file', options.file || 'examples/rollout-auth.jsonl',
    ...(options.project === null ? [] : ['--project', options.project || 'examples/project']),
    ...(options.dependencies || []).flatMap(file => ['--dependency-file', file]),
    ...(options.endpoint ? ['--ai-base-url', options.endpoint] : [])], {
    cwd: root, windowsHide: true, stdio: ['ignore', 'pipe', 'inherit'],
    env: {...process.env, HOME: home, USERPROFILE: home, PYTHONUTF8: '1',
      AGENT_LENS_AI_MODEL: '', AGENT_LENS_AI_BASE_URL: '', AGENT_LENS_AI_KEY: ''},
  });
  t.after(() => server.kill());
  const [line] = await once(server.stdout, 'data');
  const url = line.toString().match(/http:\/\/127\.0\.0\.1:\d+/)[0];
  const browser = await chromium.launch({channel: process.env.AGENT_LENS_BROWSER || 'chrome'});
  t.after(() => browser.close());
  const context = await browser.newContext({timezoneId, viewport: {width: 1440, height: 920}});
  const page = await context.newPage();
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  const failed = [];
  const onFailure = r => failed.push([new URL(r.url()).pathname, r.failure()?.errorText]);
  page.on('requestfailed', onFailure);
  try {
    await page.goto(url + (options.query || ''));
    await page.locator(options.query ? '#diagnosis .audit-item' : '.event > summary').first().waitFor();
  } catch (error) {
    const notice = await page.evaluate(() => document.querySelector('#notice')?.dataset.t).catch(() => null);
    throw new Error('Dashboard startup failed ' + JSON.stringify({errors,failed,notice}), {cause:error});
  } finally {
    page.off('requestfailed', onFailure);
  }
  return {page, errors};
}

test('rule links, observed reads and confirmed causes stay separate', {timeout: 60000}, async t => {
  const {page, errors} = await openDashboard(t, 'Asia/Shanghai', {
    file:'examples/rule-review.jsonl', project:'examples/rule-project',
    dependencies:['review/SKILL.md','review/check.py','review/settings.json'],
  });
  await page.click('[data-view="agents"]');
  assert.match(await page.innerText('#call-causes'), /Confirmed causes/);
  await page.click('#dependency-links > summary');
  await page.locator('#dependency-links .ledger-row').first().waitFor();
  const links = await page.innerText('#dependency-links');
  assert.match(links,/review\/settings.json/);
  assert.match(links,/Not authorized/);
  assert.doesNotMatch(links,/require_source/);
  await page.click('#cause-details > summary');
  await page.locator('#cause-details button[data-source="2"]').filter({hasText:'T1'}).click();
  await page.locator('#events details[open]').first().waitFor();
  assert.deepEqual(errors, []);
});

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
    delete data.context.insights.quality;
    delete data.context.insights.baseline.task;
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
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.task-quality'),/旧版结果|Older result/);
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

const contextExample = {file: 'examples/context-review.jsonl', project: 'examples/context-project'};

async function captureDemo(page, locator, name) {
  if (!process.env.AGENT_LENS_QA_SHOTS) return;
  const root = path.resolve(__dirname, '../.agent-lens/qa');
  require('node:fs').mkdirSync(root, {recursive:true});
  await page.locator(locator).first().screenshot({path:path.join(root,name+'.png')});
}

test('insights identify incomplete outputs and keep cost, tokens and potential savings separate', {timeout:45000},async t=>{
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',{file:'examples/retest-unknown.jsonl',project:null});
  await page.click('#lang-toggle');
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.audit-overview'),/缺少可比较的完整返回/);
  await captureDemo(page,'.local-analysis','insufficient');
  await page.locator('.audit-overview > .metric-group').first().locator('summary').click();
  const table=await page.innerText('.audit-overview');
  assert.match(table,/缺少可归因的用量/);
  assert.match(table,/费率版本/);
  assert.match(table,/复测/);
  await page.getByRole('button',{name:'查看缺失证据'}).first().click();
  await page.waitForSelector('.proof-step');
  await page.keyboard.press('Escape');
  assert.deepEqual(errors,[]);
});

test('insights keep an isolated failed command visible without a project or a model', {timeout:45000}, async t => {
  const {page, errors} = await openDashboard(t);
  await openRows(page, [
    {kind:'prompt', input:'Run the checks.'},
    {kind:'shell', tool:'exec_command', input:{cmd:'pytest -q'}, status:'error', output:'1 failed'},
  ]);
  await page.click('[data-view="diagnosis"]');
  const overview = await page.innerText('#diagnosis');
  assert.doesNotMatch(overview, /No alerts|No issues|No problems/);
  assert.match(overview, /Failed calls\s*1/);
  assert.match(overview, /Rules not checked/);
  assert.match(overview, /Not verified/);
  await page.click('#lang-toggle');
  await page.click('#theme');
  await page.setViewportSize({width:320,height:820});
  const localized = await page.innerText('#diagnosis');
  assert.doesNotMatch(localized, /未见异常|无异常/);
  assert.match(localized, /失败调用\s*1/);
  assert.match(localized, /未检查项目规则/);
  assert.match(localized, /未验证/);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),false);
  assert.deepEqual(errors, []);
});

test('dependency_source_link follows the right turn and rule line beyond the first page', {timeout:60000}, async t => {
  const {page, errors}=await openDashboard(t,'Asia/Shanghai',{
    file:'examples/rule-review.jsonl', project:'examples/rule-project',
    dependencies:['review/SKILL.md','review/check.py','review/settings.json'],
  });
  const example = require('node:fs').readFileSync(path.resolve(__dirname,'../examples/rule-review.jsonl'),'utf8');
  const records = example.trim().split('\n').map(s=>JSON.parse(s));
  const earlier = Array.from({length:65}, (_,i)=>({
    session_id:records[0].session_id,id:'early-'+i,ts:'2026-01-01T08:00:00Z',
    ...(i ? {kind:'file_read',path:'notes-'+i+'.md',output:'Prior work',status:'ok'} :
      {kind:'prompt',input:'Read the earlier notes.'})
  }));
  await openRows(page,[...earlier,...records]);
  await page.click('[data-view="agents"]');
  await page.locator('#agents button.link').first().click();
  await page.waitForFunction(()=>!document.querySelector('#timeline').hidden);
  await page.click('[data-view="agents"]');
  assert.match(await page.innerText('#call-causes'), /Attribution coverage/);
  assert.match(await page.innerText('#call-causes'), /Confirmed triggers/);
  assert.match(await page.innerText('#call-causes'), /Rule clues/);
  await page.click('#rule-triggers > summary');
  const triggered = page.locator('#rule-triggers .ledger-row').filter({hasText:'AGENTS.md L2'});
  await triggered.locator('button[data-source="70"]').click();
  assert.match(await page.innerText('#page-info'),/61–/);
  assert.match(await page.innerText('.event[open]'),/source\.md/);
  await page.click('[data-view="agents"]');
  await page.click('#cause-details > summary');
  await page.getByRole('button',{name:'Show more',exact:true}).click();
  const call = page.locator('#cause-details .ledger-row').filter({has:page.locator('button[data-source="70"]')});
  assert.match(await call.innerText(),/T2/);
  assert.equal(await call.locator('[data-source="66"]').count(),1);
  await call.getByRole('button',{name:/AGENTS.md L2/}).click();
  assert.match(await page.innerText('#rule-0-2:focus'),/source note/);
  await page.setViewportSize({width:320,height:840});
  await page.click('#lang-toggle');
  await page.click('#rule-triggers > summary');
  await page.locator('#rule-triggers').getByRole('button',{name:/SKILL.md L1/}).click();
  assert.match(await page.innerText('#dependency-links .ledger-row:focus'),/review\/check\.py/);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth),false);
  assert.deepEqual(errors,[]);
});

test('mixed_missing_test shows the omitted case despite a passing writing checklist', {timeout:60000}, async t => {
  const {page,errors} = await openDashboard(t,'Asia/Shanghai',{file:'examples/mixed-before.jsonl',project:null});
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.audit-overview'), /Academic writing.*Software development/);
  await page.locator('.scope-retest .retest-file').setInputFiles(path.resolve(__dirname,'../examples/mixed-omitted.jsonl'));
  const comparison=await page.innerText('.pair-window .comparison');
  assert.match(comparison,/Acceptance Passed → Failed/);
  assert.match(comparison,/92% → 92%/);
  assert.match(comparison,/Missing|omitted/);
  await page.keyboard.press('Escape');
  const rows=require('node:fs').readFileSync(path.resolve(__dirname,'../examples/mixed-omitted.jsonl'),'utf8');
  await openRows(page,rows.trim().split('\n').map(s=>JSON.parse(s)));
  await page.click('[data-view="diagnosis"]');
  await page.click('#lang-toggle');
  await page.setViewportSize({width:320,height:850});
  const text=await page.innerText('.task-quality');
  assert.match(text,/验收.*失败/);
  assert.match(text,/缺少必测用例/);
  assert.match(text,/1\/2/);
  assert.match(text,/92%/);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth),false);
  assert.deepEqual(errors,[]);
});

test('writing_without_coverage distinguishes inapplicable tests and stale saved results', {timeout:60000}, async t => {
  const {page,errors} = await openDashboard(t,'Asia/Shanghai',{file:'examples/writing-before.jsonl',project:null});
  await page.click('[data-view="diagnosis"]');
  const text=await page.innerText('.audit-overview');
  assert.match(text,/Academic writing/);
  assert.match(text,/Code coverage does not apply/);
  assert.match(text,/Citation[^\n]*\s*1\/1/);
  await page.locator('.task-quality [data-metric="citation_accuracy"] .link').click();
  assert.match(await page.innerText('.proof-step'),/review|editor/i);
  await page.keyboard.press('Escape');
  await page.click('.scope-retest .save-baseline');
  await page.evaluate(()=>{
    const key='agent-lens-baseline-v1', saved=JSON.parse(localStorage.getItem(key));
    delete saved.baseline.task;
    localStorage.setItem(key,JSON.stringify(saved));
  });
  await page.setViewportSize({width:320,height:850});
  await page.click('#lang-toggle');
  assert.match(await page.innerText('.stored-pair'), /旧版结果，请用当前版本重新分析/);
  assert.match(await page.innerText('.task-quality'), /代码覆盖率不适用/);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth),false);
  assert.deepEqual(errors,[]);
});

test('writing and experiment retests respect their own checks and primary metrics', {timeout:60000}, async t => {
  const file = name => path.resolve(__dirname, '../examples/'+name+'.jsonl');
  const {page, errors} = await openDashboard(t,'Asia/Shanghai',{file:file('writing-before'),project:null});
  await page.click('[data-view="diagnosis"]');
  // A closed dialog can remain in the DOM until its close event is dispatched.
  const pair = page.locator('.pair-window[open]');
  const check = async (selector, name, expected) => {
    const response = page.waitForResponse(r => r.url().endsWith('/api/retest'));
    await page.locator(selector+' .retest-file').setInputFiles(file(name));
    const reply=await response;
    assert.equal('issue' in reply.request().postDataJSON(),false);
    const result = await reply.json();
    assert.equal(result.strict_reduction,expected);
    await pair.locator('.compare-acceptance').waitFor();
    const text = await pair.locator('.comparison').innerText();
    assert.doesNotMatch(text,/Required checks|No matching test targets|Coverage missing/);
    await page.keyboard.press('Escape');
    return text;
  };
  assert.match(await check('.scope-retest','writing-after',2),/Acceptance Passed → Passed/);
  assert.match(await check('.scope-retest','writing-omitted',null),/explicitly skipped/);
  const missing = require('node:fs').readFileSync(file('writing-after'),'utf8').trim().split('\n')
    .filter(line=>JSON.parse(line).kind!=='file_read').join('\n');
  const pending = page.waitForResponse(r=>r.url().endsWith('/api/retest'));
  await page.locator('.insight-card .retest-file').first().setInputFiles({name:'no-reads.jsonl',
    mimeType:'application/json',buffer:Buffer.from(missing)});
  const absent = await (await pending).json();
  assert.equal(absent.focus,'target');
  assert.equal(absent.comparable,false);
  assert.equal(absent.strict_reduction,null);
  assert.match(await pair.locator('.compare-focus').innerText(),/Selected target.*Unknown → Unknown/);
  await page.keyboard.press('Escape');
  const contents = require('node:fs').readFileSync(file('experiment-before'),'utf8');
  await openRows(page,contents.trim().split('\n').map(row => JSON.parse(row)));
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.scope-retest summary'),/Active time/);
  assert.equal(await page.locator('.insight-card').count(),0);
  assert.match(await check('.scope-retest','experiment-after',300),/1,200 → 900 ms/);
  await page.selectOption('#review-scope','T1');
  assert.match(await check('.scope-retest','experiment-after',300),/Down 300 ms/);
  await page.click('.scope-retest .save-baseline');
  await page.reload();
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.stored-pair'),/Active time .*1,200/);
  assert.match(await check('.stored-pair','experiment-after',300),/Down 300 ms/);
  assert.match(await check('.stored-pair','experiment-drift',null),/outside the declared tolerance/);
  // A selected read within a timed task must compare only that operation.
  const timedWriting = stage=>{
    const input=require('node:fs').readFileSync(file('writing-'+stage),'utf8');
    const rows=input.trim().split('\n').map(line=>JSON.parse(line));
    rows[0].metadata.evaluation.primary_metric='activity_ms';
    return rows;
  };
  await openRows(page,timedWriting('before'));
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.scope-retest summary'),/Active time/);
  const response = page.waitForResponse(r => r.url().endsWith('/api/retest'));
  await page.locator('.insight-card .retest-file').first().setInputFiles({name:'timed.jsonl',mimeType:'application/json',
    buffer:Buffer.from(timedWriting('after').map(row=>JSON.stringify(row)).join('\n'))});
  const reply=await response;
  assert.ok(reply.request().postDataJSON().issue);
  assert.equal((await reply.json()).focus,'target');
  assert.match(await pair.locator('.compare-focus').innerText(),/Selected target.*3 → 1 calls/);
  assert.deepEqual(errors, []);
});

test('scenario checks show analysis, literature and office evidence in both languages', {timeout:90000}, async t => {
  const file = name => path.resolve(__dirname,'../examples/'+name+'.jsonl');
  const rows = name => require('node:fs').readFileSync(file(name),'utf8').trim().split('\n').map(s=>JSON.parse(s));
  const {page,errors} = await openDashboard(t,'Asia/Shanghai',{file:file('analysis-before'),project:null});
  const scenarios = [
    ['analysis',400,['data_accuracy','Data accuracy','数据准确性','2/2'],
      ['duplicate_computations','Duplicate computations','重复计算'],
      ['analysis_completeness','Analysis completeness','分析完整性','2/2','1/2']],
    ['literature',200,['evidence_quality','Evidence quality','证据质量'],
      ['duplicate_searches','Duplicate searches','重复检索'],
      ['source_coverage','Source coverage','来源覆盖','2/2','1/2']],
    ['office',400,['task_completion','Task completion','任务完成度','1/1'],
      ['rework_batches','Rework batches','返工批次'],
      ['format_compliance','Format compliance','格式合规','3/3','2/3']],
  ];
  const metric = key => page.locator('.task-quality [data-metric="'+key+'"]');
  for (const [name,delta,quality,activity,coverage] of scenarios) {
    if (name !== 'analysis') await openRows(page,rows(name+'-before'));
    await page.click('[data-view="diagnosis"]');
    for (const zh of [false,true]) {
      await page.setViewportSize({width:zh?320:1440,height:850});
      if (zh) await page.click('#lang-toggle');
      if (name==='analysis') {
        await page.click('#about');
        assert.match(await page.innerText('#help-body'),zh ? /数据分析、文献调研和日常办公/ : /data analysis, literature reviews and office work/);
        await page.keyboard.press('Escape');
      }
      assert.match(await page.innerText('.profile-summary'),zh ? /专属验收/ : /Scenario checks/);
      for (const [key,enLabel,zhLabel,ratio] of [quality,activity,coverage]) {
        const line = await metric(key).innerText();
        assert.ok(line.includes(zh ? zhLabel : enLabel),line);
        if (ratio) assert.ok(line.includes(ratio+' · 100%'),line);
      }
      assert.equal(await metric(activity[0]).locator('.link').innerText(),'1');
      if (name==='office') assert.match(await metric('rework_batches').innerText(),
        zh ? /新要求 0 · 新模板 0/ : /New requests 0 · New templates 0/);
      if (name==='literature') {
        assert.match(await metric('evidence_quality').innerText(),zh ? /通过 1\s*· 失败 0 · 待核实 0/ : /Passed 1\s*· Failed 0 · Pending 0/);
        assert.match(await metric('duplicate_searches').innerText(),zh ? /翻页 1 · 更新 1/ : /Pagination 1 · Updates 1/);
      }
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth),false);
      for (const stage of ['after','omitted']) {
        const accepted = stage==='after';
        const reply = page.waitForResponse(r=>r.url().endsWith('/api/retest'));
        await page.locator('.scope-retest .retest-file').setInputFiles(file(name+'-'+stage));
        assert.equal((await (await reply).json()).strict_reduction,accepted ? delta : null);
        assert.equal(await page.innerText('.pair-window[open] .compare-acceptance'),zh ?
          (accepted ? '验收 通过 → 通过' : '验收 通过 → 失败') :
          (accepted ? 'Acceptance Passed → Passed' : 'Acceptance Passed → Failed'));
        await page.keyboard.press('Escape');
      }
    }
    await openRows(page,rows(name+'-omitted'));
    await page.click('[data-view="diagnosis"]');
    assert.match(await page.innerText('.task-quality .review-badge'),/验收 失败/);
    assert.ok((await metric(coverage[0]).innerText()).includes(coverage[4]));
    await metric(coverage[0]).locator('.link').click();
    await page.locator('.proof-window .proof-step').first().waitFor();
    await page.keyboard.press('Escape');
    await page.click('#lang-toggle');
  }
  const claims = rows('literature-after');
  const review = claims.find(row=>row.metadata?.review?.requirement_id==='cooling').metadata.review;
  review.supported = false;
  await openRows(page,claims);
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.task-quality .review-badge'),/Acceptance Failed/);
  assert.match(await metric('evidence_quality').innerText(),/Passed 0 · Failed 1 · Pending 0/);
  assert.equal(await metric('duplicate_searches').locator('.link').innerText(),'0');
  delete review.supported;
  await openRows(page,claims);
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.task-quality .review-badge'),/Acceptance Unknown/);
  assert.match(await metric('evidence_quality').innerText(),/Passed 0 · Failed 0 · Pending 1/);
  const missing = rows('analysis-after');
  delete missing.find(row=>row.metadata?.computation).metadata.computation;
  await openRows(page,missing);
  await page.click('[data-view="diagnosis"]');
  assert.match(await metric('duplicate_computations').innerText(),/Unknown\s+Activity log missing/);
  assert.deepEqual(errors,[]);
});

test('custom checklists stay distinct from scenario checks and cannot transfer across scenarios', {timeout:45000}, async t => {
  const {page,errors} = await openDashboard(t,'Asia/Shanghai',{file:'examples/custom-before.jsonl',project:null});
  const custom = (scenario,stage) => {
    const file = path.resolve(__dirname,'../examples/custom-'+stage+'.jsonl');
    const rows = require('node:fs').readFileSync(file,'utf8').trim().split('\n').map(s=>JSON.parse(s));
    const spec = rows[0].metadata.evaluation;
    spec.scenarios = [scenario];
    spec.profiles = {[scenario]:['custom']};
    spec.requirements[0].scenario = scenario;
    return rows;
  };
  await openRows(page,custom('analysis','before'));
  await page.click('[data-view="diagnosis"]');
  assert.match(await page.innerText('.profile-summary'),/Data analysis · Custom checklist only/);
  assert.equal(await page.locator('.task-quality [data-metric]').count(),0);
  await page.click('#lang-toggle');
  assert.match(await page.innerText('.profile-summary'),/数据分析 · 仅自定义清单/);
  const response = page.waitForResponse(r=>r.url().endsWith('/api/retest'));
  await page.locator('.scope-retest .retest-file').setInputFiles({name:'office.jsonl',mimeType:'application/json',
    buffer:Buffer.from(custom('office','after').map(row=>JSON.stringify(row)).join('\n'))});
  assert.equal((await (await response).json()).strict_reduction,null);
  assert.match(await page.innerText('.pair-window .comparison'),/场景或验收方法发生变化/);
  assert.deepEqual(errors,[]);
});

test('scope retests work without issue cards and restore a saved turn independently', {timeout:45000}, async t => {
  const file = name => path.resolve(__dirname, '../examples/retest-' + name + '.jsonl');
  const {page,errors} = await openDashboard(t,'Asia/Shanghai',{file:file('before'),project:null});
  const saved = () => page.evaluate(()=>JSON.parse(localStorage.getItem('agent-lens-baseline-v1')));
  const compare = async (source,turn) => {
    const response = page.waitForResponse(r=>r.url().endsWith('/api/retest'));
    await page.locator(source+' .retest-file').setInputFiles(file('after'));
    const pair = await response;
    assert.equal(pair.status(),200);
    const request = pair.request().postDataJSON();
    assert.equal(Object.hasOwn(request,'issue'),false);
    assert.equal(request.turn,turn);
    assert.equal(request.baseline.turn,turn);
    assert.equal((await pair.json()).focus,'candidate_calls');
    await page.waitForSelector('.pair-window .comparison');
    assert.equal(await page.locator('.pair-window [data-metric="target"]').count(),0);
    await page.keyboard.press('Escape');
  };

  await openRows(page,[{kind:'prompt',input:'A session without any tool calls.'}]);
  await page.click('[data-view="diagnosis"]');
  await page.setViewportSize({width:320,height:850});
  assert.equal(await page.locator('.insight-card').count(),0);
  assert.ok(await page.locator('.scope-retest .save-baseline').isVisible());
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth),false);
  await compare('.scope-retest','');
  assert.match(await page.innerText('#comparison-state'),/Full session.*Improvement unconfirmed/);
  await page.click('.scope-retest .save-baseline');
  const session = await saved();
  assert.equal(Object.hasOwn(session,'issue'),false);
  assert.equal(session.baseline.scope,'session');
  assert.doesNotMatch(JSON.stringify(session),/without any tool calls/);
  await page.click('#lang-toggle');
  assert.match(await page.innerText('.stored-pair'),/完整会话.*候选调用次数/);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth),false);
  await compare('.stored-pair','');
  assert.match(await page.innerText('#comparison-state'),/完整会话.*尚不能确认优化有效/);

  await page.reload();
  await page.click('[data-view="diagnosis"]');
  await page.selectOption('#review-scope','T1');
  assert.ok(await page.locator('.insight-card .save-baseline').first().isVisible());
  await page.click('.scope-retest > summary');
  await page.click('.scope-retest .save-baseline');
  const turn = await saved();
  assert.equal(Object.hasOwn(turn,'issue'),false);
  assert.equal(turn.baseline.turn,'T1');
  await page.reload();
  await page.click('[data-view="diagnosis"]');
  assert.equal(await page.inputValue('.stored-pair input[type=text]'),'T1');
  await compare('.stored-pair','T1');
  assert.match(await page.innerText('#comparison-state'),/尚未验证|Not verified/);
  await page.selectOption('#review-scope','T1');
  const impact = await page.innerText('.review-impact');
  await compare('.stored-pair','T1');
  assert.match(await page.innerText('#comparison-state'),/T1.*(复测已验证|Verified by retest)/);
  assert.equal(await page.innerText('.review-impact'),impact);
  await page.selectOption('#review-scope','');
  assert.match(await page.innerText('#comparison-state'),/尚未验证|Not verified/);
  await page.selectOption('#review-scope','T1');
  assert.match(await page.innerText('#comparison-state'),/T1.*(复测已验证|Verified by retest)/);
  assert.deepEqual(errors,[]);
});

test('insights follow a local fact through the original call, a draft and comparable retests', {timeout:90000}, async t => {
  const file = name => path.resolve(__dirname, '../examples/retest-' + name + '.jsonl');
  const {page, errors} = await openDashboard(t, 'Asia/Shanghai', {file:file('before'),project:null});
  const noOverflow = async () => assert.equal(await page.evaluate(() =>
    document.documentElement.scrollWidth > innerWidth || [...document.querySelectorAll('dialog[open]')]
      .some(node => node.scrollWidth > node.clientWidth)), false);
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {
    value: {writeText: async value => window.copiedDraft = value},
  }));
  await page.click('[data-view="diagnosis"]');
  for (const zh of [true,false]) {
    await page.click('#lang-toggle');
    for (const width of [1440,320]) {
      await page.setViewportSize({width,height:850});
      if (width===320) await page.click('#theme');
      await page.selectOption('#review-scope','T1');
      assert.match(await page.innerText('.audit-overview'), /2,400/);
      assert.match(await page.innerText('.audit-overview'), zh ? /可能减少/ : /Could reduce/);
      const card = page.locator('[data-issue="redundant_read"]').first();
      assert.match(await card.innerText(), /config\.py/);
      const shot = zh && width===1440;
      if (shot) {
        await page.locator('#review-scope').blur();
        await captureDemo(page,'.audit-overview','overview');
        await captureDemo(page,'.priorities','issue');
      }
      await noOverflow();
      const link = card.locator('.see-proof');
      await link.evaluate(n => n.scrollIntoView({block:'center'}));
      const y = await page.evaluate(() => scrollY);
      await link.press('Enter');
      await page.locator('.proof-window .raw summary').first().click();
      if (shot) await captureDemo(page,'.proof-window','evidence');
      assert.match(await page.innerText('.proof-window .raw[open] pre'), /src\/config\.py/);
      await noOverflow();
      await page.locator('.proof-window .back-review').click();
      assert.ok(await link.evaluate(n => document.activeElement === n));
      assert.equal(await page.evaluate(() => scrollY),y);
      assert.equal(await page.inputValue('#review-scope'),'T1');
      await card.locator('.preview-draft').click();
      const draft = await page.inputValue('.draft-window textarea');
      assert.ok(draft.length>20);
      await page.click('.draft-window .copy-draft');
      assert.equal(await page.evaluate(() => window.copiedDraft),draft);
      await page.keyboard.press('Escape');
      await card.locator('.save-baseline').click();
      const stored = await page.evaluate(()=>localStorage.getItem('agent-lens-baseline-v1'));
      assert.doesNotMatch(stored,/config\.py|pytest|demo-before|Check the configuration/);
      assert.equal(JSON.parse(stored).baseline.turn,'T1');
      const retest = async (name,source=card) => {
        const response = page.waitForResponse(r=>r.url().endsWith('/api/retest'));
        await source.locator('.retest-file').setInputFiles(file(name));
        assert.equal((await response).status(),200);
        await page.waitForSelector('.pair-window .comparison');
        if (name==='after' || name==='swapped') {
          const focus = await page.innerText('.pair-window .compare-focus');
          assert.match(focus,zh ? /所选目标/ : /Selected target/);
          assert.match(focus,/2 → 0/);
        }
        if (name==='swapped') {
          const check = page.locator('.pair-window .compare-check').first();
          assert.match(await check.locator('span').innerText(),/\(3\).*→.*\(3\)/);
          assert.match(await check.locator('.compare-cases.caution').innerText(),zh ? /缺少 1/ : /1 missing/);
        }
        if (shot && name==='after') await captureDemo(page,'.pair-window','comparison');
        await noOverflow();
        const output = await page.innerText('.pair-window');
        await page.keyboard.press('Escape');
        return output;
      };
      const ok = await retest('after');
      assert.match(ok,zh ? /复测已验证/ : /Verified by retest/);
      assert.match(ok,zh ? /减少 2 次/ : /2 fewer calls/);
      assert.match(ok,/2,400/);
      assert.match(ok,/92% → 92%/);
      assert.match(ok,zh ? /是否由 AGENTS\.md 引起/ : /AGENTS\.md caused a change/);
      assert.match(await page.innerText('#comparison-state'),zh ? /复测已验证/ : /Verified by retest/);
      if (shot) await captureDemo(page,'.audit-overview','verified-overview');
      const swapped = await retest('swapped');
      assert.match(swapped,zh ? /尚不能确认优化有效/ : /Improvement unconfirmed/);
      assert.doesNotMatch(await page.innerText('#comparison-state'),zh ? /复测已验证/ : /Verified by retest/);
      assert.match(await retest('missing',page.locator('.stored-pair')),zh ? /尚不能确认优化有效/ : /Improvement unconfirmed/);
      assert.doesNotMatch(await page.innerText('#comparison-state'),zh ? /复测已验证/ : /Verified by retest/);
      assert.match(await retest('before'),zh ? /同一日志/ : /Same log/);
      await page.selectOption('#review-scope','');
      assert.match(await page.innerText('#comparison-state'),zh ? /尚未验证/ : /Not verified/);
      await page.selectOption('#review-scope','T1');
      assert.match(await page.innerText('#comparison-state'),zh ? /尚不能确认优化有效/ : /Improvement unconfirmed/);
      await page.selectOption('#review-scope','');
    }
  }
  await page.reload();
  await page.click('[data-view="diagnosis"]');
  await page.locator('.stored-pair button').click();
  assert.equal(await page.evaluate(()=>localStorage.getItem('agent-lens-baseline-v1')),null);
  assert.deepEqual(errors,[]);
});

test('insights show the delivered sample, zero or multiple suggestions, and offline checks after timeout', {timeout:45000},async t=>{
  const {page,errors} = await openDashboard(t,'Asia/Shanghai',contextExample);
  const coverage={findings:9,groups:4,selected:2,represented:7,sampled_steps:5,omitted:2,reason:{en:'Budget',zh:'容量限制'}};
  const empty={advice:[],model:'example',coverage};
  const advice = ['E1','E2'].map(id=>({id,reason:'Check '+id,change:'Keep tests',condition:'On rerun',verify:'Run checks'}));
  const replies=[empty,{...empty,advice}];
  await page.route('**/api/ai/models',route=>route.fulfill({json:{models:['example']}}));
  await page.route('**/api/ai/review',route=>route.fulfill(replies.length ?
    {json:replies.shift()} : {status:504,json:{error:'timeout'}}));
  await page.click('[data-view="diagnosis"]');
  await page.click('#ai-run');
  await page.waitForSelector('#ai-model');
  await page.click('#ai-run');
  const note = await page.innerText('.model-notes .coverage-note');
  assert.match(note,/findings 9 in 4 groups.*2 groups representing 7 findings.*5 sampled steps.*Excluded 2.*Budget/);
  assert.match(note,/Suggestions returned 0/);
  await page.click('#ai-run');
  await page.waitForSelector('.model-note');
  assert.equal(await page.locator('.model-note').count(),2);
  await page.click('#ai-run');
  await page.waitForSelector('.model-error');
  assert.equal(await page.locator('.model-note').count(),0);
  assert.ok(await page.locator('.insight-card .see-proof').first().isVisible());
  assert.ok(await page.locator('.insight-card .save-baseline').first().isVisible());
  assert.deepEqual(errors,[]);
});

test('diagnosis links the full session to exact event times and scoped rule lines', {timeout: 45000}, async t => {
  const {page, errors} = await openDashboard(t, 'Asia/Shanghai', contextExample);
  const tab = page.locator('[data-view="diagnosis"]');
  assert.equal(await page.locator('#ai-count').innerText(), '4');
  await page.click('#replay-reset');
  await tab.click();
  assert.equal(await page.locator('.audit-item').count(), 4);
  assert.equal(await page.locator('.audit-item[open]').count(), 1);
  await page.click('#audit-expand');
  assert.equal(await page.locator('.audit-item[open]').count(), 4);
  await page.click('#audit-expand');
  assert.equal(await page.locator('.audit-item[open]').count(), 0);
  await page.click('#audit-E1 summary');
  const link = page.locator('[data-record="5"]');
  assert.match(await link.innerText(), /14:18:25/);
  await link.click();
  assert.equal(await page.locator('.event[open] .row time').innerText(), '14:18:25');
  assert.match(await page.locator('.event[open]').innerText(), /pytest -q/);
  await page.click('#return-review');
  assert.ok(await link.evaluate(n=>document.activeElement===n));
  assert.equal(await page.locator('#audit-E1[open]').count(),1);
  await page.locator('.audit-filters button').filter({hasText: 'Project rules'}).click();
  assert.equal(await page.locator('.audit-item').count(), 1);
  await page.locator('.audit-refs button').filter({hasText: 'AGENTS.md:3'}).click();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'rule-0-3');
  assert.match(await page.locator('.rule-evidence:focus').innerText(), /read every file/);
  await page.click('#return-review');
  assert.equal(await page.locator('.audit-item').count(),1);
  await page.click('#lang-toggle');
  assert.match(await page.locator('.audit-item').innerText(), /规则要求大范围读取/);
  await page.click('#theme');
  await page.click('#ai-preview');
  await page.waitForSelector('#ai-include');
  for (const width of [320, 375, 768, 1280]) {
    await page.setViewportSize({width, height: 860});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  }
  assert.deepEqual(errors, []);
});

test('local AI is opt-in and isolated from prompt copy, other traces and model failures', {timeout: 60000}, async t => {
  const requests = [];
  let responseId = 'E3';
  const chat = http.createServer(async (req, res) => {
    let body = '';
    for await (const chunk of req) body += chunk;
    requests.push({path: req.url, body});
    res.setHeader('Content-Type', 'application/json');
    if (req.url === '/v1/models') return res.end(JSON.stringify({data: [{id: 'example:1'}]}));
    const packet = JSON.parse(JSON.parse(body).messages.at(-1).content.split('\n')[1]);
    const selected = packet.options.find(option => option.id === responseId);
    const advice = [selected || {...packet.options[0], id:responseId}];
    if (responseId === 'R1:3') advice.push({...selected, reason:'<img src=x> repeated read'});
    const content = JSON.stringify({snapshot:packet.snapshot,status:'priorities',advice});
    res.end(JSON.stringify({choices: [{message: {content}}]}));
  });
  chat.listen(0, '127.0.0.1');
  t.after(() => chat.close());
  await once(chat, 'listening');
  const {page, errors} = await openDashboard(t, 'Asia/Shanghai', {...contextExample,
    endpoint: 'http://127.0.0.1:' + chat.address().port + '/v1', query: '/?lang=zh&view=diagnosis'});
  assert.equal(await page.locator('#ai-run').innerText(), '连接本地模型');
  await page.click('#ai-preview');
  await page.waitForSelector('#ai-include');
  assert.equal(await page.isChecked('#ai-include'), false);
  // Make clipboard fallback deterministic and leave the developer's clipboard alone.
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {value: undefined}));
  await page.click('#ai-copy');
  const copied = await page.locator('.model-prompt').inputValue();
  assert.match(copied, /R1:3/);
  assert.doesNotMatch(copied, /read every file|checkout\.py|pytest -q/);
  assert.equal(requests.length, 0);
  await page.click('#ai-run');
  await page.waitForSelector('#ai-model');
  assert.equal(requests.length, 1);
  await page.selectOption('#ai-focus', 'E3');
  await page.click('#ai-run');
  await page.waitForSelector('.model-note');
  assert.equal(requests[1].path, '/v1/chat/completions');
  assert.doesNotMatch(requests[1].body, /read every file|checkout\.py|pytest -q/);
  assert.deepEqual(JSON.parse(requests[1].body).response_format.json_schema.schema.properties.advice.items.properties.id.enum, ['E3']);
  await page.click('.model-note .evidence-ref');
  assert.equal(await page.locator('#audit-E3[open]').count(), 1);
  await page.selectOption('#ai-focus', '');
  await page.check('#ai-include');
  responseId = 'R1:3';
  await page.click('#ai-run');
  await page.waitForSelector('.model-note');
  assert.doesNotMatch(await page.locator('.model-note').innerText(), /<img src=x>/);
  assert.match(await page.locator('.model-notes .coverage-note').innerText(), /已过滤无法核实的建议 1/);
  assert.equal(await page.locator('.model-note img').count(), 0);
  assert.match(requests[2].body, /read every file/);
  assert.doesNotMatch(requests[2].body, /checkout\.py/);
  await page.click('#ai-preview');
  await page.click('.model-note .evidence-ref');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'sample-R1:3');
  await page.uncheck('#ai-include');
  responseId = 'E999';
  await page.click('#ai-run');
  await page.waitForSelector('.model-error');
  assert.equal(await page.locator('.audit-item').count(), 4);
  assert.equal(await page.locator('.model-note').count(), 0);
  await openRows(page, [{kind: 'file_read', path: 'elsewhere.py'}]);
  await page.click('[data-view="diagnosis"]');
  assert.equal(await page.locator('#ai-include, .model-note, .model-error').count(), 0);
  // No implicit association between an uploaded trace and the launch project.
  assert.equal(await page.locator('.audit-item').count(), 0);
  await page.click('[data-view="agents"]');
  await page.locator('#agents button.link').click();
  await page.waitForFunction(() => document.querySelector('#timeline').hidden === false);
  await page.click('[data-view="diagnosis"]');
  assert.equal(await page.locator('.audit-item').count(), 1);
  assert.equal(requests.length, 4); // Discovery + one request per accepted user action.
  assert.deepEqual(errors, []);
});

test('insights ignore late model results after switching turns or replaying', {timeout:45000},async t=>{
  const {page,errors} = await openDashboard(t,'Asia/Shanghai',contextExample);
  await page.route('**/api/ai/models',route=>route.fulfill({json:{models:['fixture-model']}}));
  await page.click('[data-view="diagnosis"]');
  await page.click('#ai-run');
  await page.waitForSelector('#ai-model');
  let pending;
  await page.route('**/api/ai/review',route=>{pending=route;});
  for (const change of ['turn','replay','session']) {
    await Promise.all([page.waitForRequest(r=>r.url().endsWith('/api/ai/review')), page.click('#ai-run')]);
    if (change==='turn') await page.selectOption('#review-scope','T1');
    if (change==='replay') await page.click('#replay-reset');
    if (change==='session') await openRows(page,[{kind:'file_read',path:'unrelated.txt'}]);
    if (change!=='turn') await page.click('[data-view="diagnosis"]');
    await pending.fulfill({json:{advice:[{id:'E1',reason:'late output'}],model:'old-model'}}).catch(()=>{});
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.doesNotMatch(await page.innerText('#diagnosis'),/late output|old-model/);
    assert.equal(await page.locator('.model-note').count(),0);
    assert.equal(await page.locator('#ai-run').isDisabled(),false);
  }
  assert.deepEqual(errors,[]);
});

test('CLI evidence distinguishes task output, clocks and recovery', {timeout:45000},async t=>{
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',{file:'tests/fixtures/antigravity-cli.jsonl'});
  assert.equal(await page.innerText('#tool-count'),'6');
  assert.equal(await page.innerText('#failures'),'2');
  await page.click('#token-stat');
  assert.match(await page.innerText('.usage'),/134/);
  await page.keyboard.press('Escape');
  await page.click('[data-view="evidence"]');
  assert.match(await page.innerText('#evidence'),/Recovered/);
  await page.locator('.phase-link').first().evaluate(e=>e.click());
  assert.match(await page.innerText('#narrow'),/Phase/);
  await page.locator('#replay-scrubber').evaluate(e=>{e.value=26000;e.dispatchEvent(new Event('input'));});
  assert.equal(await page.innerText('#failures'),'0');
  assert.doesNotMatch(await page.innerText('#timeline'),/FileNotFoundError|checks=4/);
  await page.click('[data-view="files"]');
  assert.equal(await page.innerText('.file-row:not(.columns) .last-access time >> nth=0'),'08:00:22');
  await page.click('#zone-toggle');
  assert.equal(await page.innerText('.file-row:not(.columns) .last-access time >> nth=0'),'00:00:22');
  assert.deepEqual(errors,[]);
});

test('switch, search, refresh and alias are isolated between tabs and explicit projects', {timeout:45000},async t=>{
  const fs = require('node:fs'), os = require('node:os');
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'lens-nav-'));
  t.after(()=>fs.rmSync(home,{recursive:true,force:true}));
  const dir=path.join(home,'.gemini','antigravity-cli','brain','nav-sample','.system_generated','logs');
  fs.mkdirSync(dir,{recursive:true});
  fs.copyFileSync(path.join(__dirname,'fixtures','antigravity-cli.jsonl'),path.join(dir,'transcript_full.jsonl'));
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',{home});
  const other=await page.context().newPage();
  await other.goto(page.url());
  await other.waitForSelector('.event');
  await page.selectOption('#agent-select','antigravity');
  // Both fixtures have six calls. Wait for the new session before checking its counters.
  await page.waitForFunction(()=>document.querySelector('#model-name').innerText==='example-model');
  assert.equal(await page.innerText('#tool-count'),'6');
  assert.match(await page.innerText('#trace-name'),/Untitled/);
  await page.click('[data-view="agents"]');
  assert.match(await page.innerText('#agents'),/Unbound/);
  await page.click('[data-view="evidence"]');
  page.once('dialog',d=>d.accept('Navigation test'));
  await page.getByText('Rename locally').click();
  await page.click('#refresh');
  await page.waitForFunction(()=>document.querySelector('#trace-name').innerText==='Navigation test');
  await page.click('#session-select');
  await page.selectOption('#picker-agent','');
  await page.fill('#session-search','nav-sample');
  assert.equal(await page.locator('.session-row').count(),1);
  await page.fill('#session-search','rollout-auth');
  await page.locator('.session-row').first().click();
  await page.waitForFunction(()=>document.querySelector('#tokens').innerText.includes('3,072'));
  assert.match(await other.innerText('#tokens'),/3,072/);
  assert.deepEqual(errors,[]);
});

test('primary fees, token usage and study decisions stay distinct', {timeout:60000},async t=>{
  const sample = file=>path.resolve(__dirname,'../examples/effects/'+file);
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',{file:sample('rule-before-1.jsonl'),
    project:'examples/project'});
  await page.click('[data-view="diagnosis"]');
  const header=async()=>page.locator('.metric-row').filter({hasText:'Primary metric'}).first().innerText();
  assert.match(await header(),/Billed cost · USD/);
  await page.locator('.scope-retest .retest-file').setInputFiles(sample('rule-after-1.jsonl'));
  assert.match(await page.locator('.pair-window[open] .compare-focus').innerText(),/2 → 1 USD/);
  await page.keyboard.press('Escape');
  await page.click('#project-review summary');
  for (const side of ['before','after']) {
    await page.setInputFiles('#series-'+side,[1,2,3].map(n=>sample('rule-'+side+'-'+n+'.jsonl')));
  }
  await page.setInputFiles('#series-plan',sample('rule-pairs.json'));
  await page.setInputFiles('#series-effect-plan',sample('rule-plan.json'));
  await page.click('#series-run');
  const advice = page.locator('.study-decision');
  await advice.waitFor();
  assert.match(await advice.innerText(),/Benefit unconfirmed/);
  assert.match(await advice.innerText(),/Total spending rose/);
  assert.match(await advice.innerText(),/6 → 7 USD/);
  await page.setInputFiles('#series-after',['after-1','after-2','regression-3'].map(n=>sample('rule-'+n+'.jsonl')));
  await page.click('#series-run');
  await advice.waitFor();
  assert.match(await advice.innerText(),/Restore the previous version/);
  assert.match(await advice.innerText(),/Quality loss exceeds tolerance/);
  await advice.locator('button').last().click();
  assert.match(await page.innerText('#effect-pair-3'),/Rule line 1/);
  const metered=side=>{
    const rows=require('node:fs').readFileSync(sample('rule-'+side+'-1.jsonl'),'utf8').trim().split('\n').map(JSON.parse);
    rows[0].metadata.evaluation.primary_metric='tokens';
    return rows;
  };
  await openRows(page,metered('before'));
  await page.click('[data-view="diagnosis"]');
  assert.match(await header(),/Token usage · Token/);
  await page.locator('.scope-retest .retest-file').setInputFiles({name:'tokens.jsonl',mimeType:'application/json',
    buffer:Buffer.from(metered('after').map(r=>JSON.stringify(r)).join('\n'))});
  assert.match(await page.locator('.pair-window[open] .compare-focus').innerText(),/100 → 80 Token/);
  assert.deepEqual(errors,[]);
});

test('aggregate citation reviews and zero-call failures stay visible without false advice', {timeout:45000},async t=>{
  const sample = name=>path.resolve(__dirname,'../examples/effects/'+name);
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',{file:sample('rule-before-3.jsonl'),
    project:'examples/project'});
  await page.click('[data-view="diagnosis"]');
  const accuracy=page.locator('.task-quality [data-metric="citation_accuracy"]');
  assert.match(await accuracy.innerText(),/Unknown.*review_rate/s);
  await page.click('#lang-toggle');
  assert.match(await accuracy.innerText(),/未知.*review_rate/s);
  await page.click('#project-review summary');
  await page.setInputFiles('#series-before',[1,2].map(n=>sample('before-'+n+'.jsonl')));
  const after=[2,1].map(n=>{
    const name='after-'+n+'.jsonl';
    const rows=require('node:fs').readFileSync(sample(name),'utf8').trim().split('\n').map(JSON.parse);
    if(n===1){
      rows.splice(1,rows.length-2);
      rows[1].metadata={task_completed:false};
    }
    return {name,mimeType:'application/json',buffer:Buffer.from(rows.map(x=>JSON.stringify(x)).join('\n'))};
  });
  await page.setInputFiles('#series-after',after);
  await page.setInputFiles('#series-plan',sample('pairs.json'));
  await page.setInputFiles('#series-effect-plan',sample('plan.json'));
  const pending=page.waitForResponse(r=>r.url().endsWith('/api/cohort'));
  await page.click('#series-run');
  const reply=await pending;
  assert.equal(reply.status(),200);
  const result=(await reply.json()).evaluation.verification.effects;
  assert.equal(result.quality_transitions.passed_to_failed,1);
  assert.equal(result.resource_pairs,1);
  assert.match(await page.innerText('.study-decision'),/补齐证据/);
  assert.deepEqual(errors,[]);
});

test('registered batch matches shuffled files and clears stale results', {timeout:45000},async t=>{
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',contextExample);
  await page.click('[data-view="diagnosis"]');
  await page.click('#project-review summary');
  await page.check('#series-auto');
  const sample = name=>path.resolve(__dirname,'../examples/effects/'+name);
  await page.setInputFiles('#series-logs',['after-2','before-1','before-2','after-1'].map(s=>sample(s+'.jsonl')));
  await page.click('#series-run');
  assert.match(await page.innerText('.series-output'),/effect plan/i);
  await page.setInputFiles('#series-effect-plan',sample('plan.json'));
  const request=page.waitForRequest(r=>r.url().endsWith('/api/cohort'));
  await page.click('#series-run');
  const body=(await request).postDataJSON();
  assert.equal(body.logs.length,4);
  assert.ok(!('before' in body || 'after' in body || 'pair_plan' in body));
  await page.waitForSelector('.study-overview');
  assert.match(await page.innerText('.study-group'),/Quality preserved 2\/2/);
  assert.match(await page.innerText('.study-decision'),/Keep within the tested scope/);
  const clash=structuredClone(body);
  clash.logs[0].body=clash.logs[0].body.replace('"side":','"side":"hidden","side":');
  const rejection=await page.evaluate(async payload=>{
    const response=await fetch('/api/cohort',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    return [response.status,await response.text()];
  },clash);
  assert.deepEqual(rejection,[422,'']);
  await page.uncheck('#series-auto');
  assert.equal(await page.innerText('.series-output'),'');
  assert.equal(await page.locator('#series-logs').isVisible(),false);
  assert.deepEqual(errors,[]);
});

test('create a writing declaration with no saved review or network request', {timeout:45000},async t=>{
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',{project:null});
  await page.click('[data-view="diagnosis"]');
  await page.click('#registration > summary');
  const sent=[];
  page.on('request', r=>{ if (r.method()==='POST') sent.push(r.url()); });
  await page.selectOption('#registration-scenario','writing');
  await page.fill('#registration-revision','draft-v1');
  for (const name of ['id','artifact','scope','criterion']) {
    await page.fill('#registration [data-kind="citation"] [name="'+name+'"]','example-'+name);
  }
  await page.click('#registration-generate');
  const result=JSON.parse(await page.inputValue('#registration-preview'));
  assert.deepEqual(Object.keys(result.metadata),['evaluation']);
  const spec=result.metadata.evaluation;
  assert.deepEqual(spec.profiles,{writing:['writing']});
  assert.equal(spec.requirements[0].criterion,'example-criterion');
  assert.ok(!('passed' in spec.requirements[0]));
  const download=page.waitForEvent('download');
  await page.click('#registration-download');
  const file=await download;
  assert.deepEqual(JSON.parse(require('node:fs').readFileSync(await file.path(),'utf8')),result);
  await page.setViewportSize({width:320,height:800});
  assert.equal(await page.locator('#registration').evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
  await page.fill('#registration-revision','draft-v2');
  assert.equal(await page.inputValue('#registration-preview'),'');
  assert.deepEqual(sent,[]);
  assert.deepEqual(errors,[]);
});

test('registered workflow windows lead to real paired calls and checks', {timeout:45000},async t=>{
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',contextExample);
  await page.click('[data-view="diagnosis"]');
  await page.click('#project-review summary');
  const sample = name=>path.resolve(__dirname,'../examples/effects/'+name);
  await page.setInputFiles('#series-before',[1,2].map(n=>sample('before-'+n+'.jsonl')));
  await page.setInputFiles('#series-after',[2,1].map(n=>sample('after-'+n+'.jsonl')));
  await page.setInputFiles('#series-plan',sample('pairs.json'));
  await page.setInputFiles('#series-effect-plan',sample('plan.json'));
  await page.click('#series-run');
  await page.waitForSelector('.study-overview');
  assert.match(await page.innerText('.study-overview'),/Planned 2 · Observed 2/);
  assert.match(await page.innerText('.study-group'),/Quality preserved 2\/2/);
  assert.match(await page.innerText('.study-decision'),/Keep within the tested scope/);
  assert.match(await page.innerText('.study-window'),/400 ms|400 … 400\) ms/);
  await page.locator('.study-window button').last().click();
  const second = page.locator('#effect-pair-2');
  assert.match(await second.innerText(),/Step 1 · Calls #2, #4 · 800 ms/);
  assert.match(await second.innerText(),/Step 2 · Calls #2 · 400 ms/);
  assert.match(await second.innerText(),/Reviews #5, #7/);
  assert.doesNotMatch(await page.innerText('.study-overview'),/citation-batch|editor-A/);
  await second.locator('button').click();
  assert.deepEqual(await page.locator('.cohort-qa > details[open]').evaluateAll(rows=>rows.map(row=>row.id)),
    ['effect-pair-2','observed-pair-2']);
  await page.setViewportSize({width:320,height:800});
  assert.equal(await page.locator('.study-group').evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
  await page.setInputFiles('#series-effect-plan',[]);
  assert.equal(await page.locator('.study-overview').count(),0);
  assert.deepEqual(errors,[]);
});

test('paired retests preserve an absent run and align reordered files', {timeout:45000},async t=>{
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',contextExample);
  await page.click('[data-view="diagnosis"]');
  await page.click('#project-review summary');
  const trace=(stage,label)=>{
    const source=require('node:fs').readFileSync(path.resolve(__dirname,'../examples/retest-'+stage+'.jsonl'),'utf8');
    const rows=source.trim().split('\n').map(s=>JSON.parse(s));
    for (const row of rows) {
      row.session_id+='-'+label;
      row.ts=row.ts.replace('09:',({A:'10:',B:'11:',C:'12:'})[label]);
    }
    rows[0].metadata.model='synthetic-'+label;
    rows[0].metadata.billing_expected_records=1;
    rows[1].tokens_in=10;
    rows[1].metadata={...rows[1].metadata,model:rows[0].metadata.model,billing:{
      model:rows[0].metadata.model,rate_version:'v1',currency:'USD',cache_relation:'included',
      amount:stage==='before'?2:label==='C'?5:1,
    }};
    return {name:stage+label+'.jsonl',mimeType:'application/json',buffer:Buffer.from(rows.map(r=>JSON.stringify(r)).join('\n'))};
  };
  await page.setInputFiles('#series-before',['A','B','C'].map(k=>trace('before',k)));
  await page.setInputFiles('#series-after',['C','A'].map(k=>trace('after',k)));
  await page.setInputFiles('#series-plan',{name:'pairs.json',mimeType:'application/json',
    buffer:Buffer.from('{"before":["A","B","C"],"after":["C","A"]}')});
  await page.click('#series-run');
  await page.waitForSelector('.cohort-qa');
  const text=await page.innerText('.cohort-qa');
  assert.match(text,/Comparable pairs 2\/3/);
  assert.match(text,/Pair 2 · Retest not supplied/);
  assert.match(text,/Excluded.*2.*Retest not supplied/);
  assert.match(text,/Valid pairs 0\/1/);
  assert.match(await page.innerText('#project-review'),/Matched acceptance 2\/3/);
  assert.match(text,/2 → 1 USD · Down 1 USD/);
  assert.match(text,/2 → 5 USD · Up 3 USD/);
  assert.match(await page.innerText('#project-review'),/Missing runs prevent a comparison of totals/);
  assert.doesNotMatch(await page.innerText('.series-metrics'),/→/);
  assert.equal(await page.locator('.cohort-qa > .compare-metrics').count(),2);
  assert.deepEqual(errors,[]);
});

test('mixed cohorts separate call counts, signed milliseconds and excluded runs', {timeout:45000},async t=>{
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',contextExample);
  const files=names=>names.map(name=>path.resolve(__dirname,'../examples/'+name+'.jsonl'));
  await page.click('[data-view="diagnosis"]');
  await page.click('#lang-toggle');
  await page.setViewportSize({width:320,height:850});
  await page.click('#project-review summary');
  await page.setInputFiles('#series-before',files(['writing-before','experiment-after','mixed-before']));
  await page.setInputFiles('#series-after',files(['writing-after','experiment-before','mixed-omitted']));
  await page.click('#series-run');
  await page.waitForSelector('.cohort-qa');
  const headings = await page.locator('.cohort-group').allInnerTexts();
  assert.equal(headings.length,3);
  assert.match(headings[0],/论文写作.*候选调用次数.*配对 1.*有效配对 1\/1/);
  assert.match(headings[1],/科学实验.*活动时长.*配对 2.*有效配对 1\/1/);
  assert.match(headings[2],/论文写作.*软件开发.*配对 3.*有效配对 0\/1/);
  const text=await page.innerText('.series-output');
  assert.match(text,/验收匹配 2\/3/);
  assert.match(text,/测试信号匹配 0\/1/);
  assert.match(text,/减少量中位数 -300 ms.*范围 -300 … -300 ms/);
  assert.match(text,/排除配对 3.*用例/);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth),false);
  assert.deepEqual(errors,[]);
});

test('explicit multi-session cohort compares verification and repeat signals', {timeout:45000},async t=>{
  const {page,errors}=await openDashboard(t,'Asia/Shanghai',contextExample);
  await page.click('[data-view="diagnosis"]');
  await page.click('#project-review summary');
  for (const k of ['before','after']) await page.setInputFiles('#series-'+k,[1,2].map(n=>path.resolve(__dirname,'../examples/series-'+k+'-'+n+'.jsonl')));
  await page.click('#series-run');
  await page.waitForSelector('.series-output h3');
  const text=await page.innerText('.series-output');
  assert.match(text,/2\/2/);
  assert.match(text,/router\.py/);
  assert.match(text,/2 → 0/);
  assert.match(text,/Comparable pairs 0\/2/);
  assert.match(text,/Matching checks alone do not establish comparability/);
  assert.match(text,/Suggested AGENTS\.md rule/);
  assert.equal(await page.locator('.series-metrics dd').count(),6);
  assert.equal(await page.locator('.series-picker span').first().innerText(),'Choose files');
  for (const width of [375,320]) {
    await page.setViewportSize({width,height:860});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),false);
  }
  // A wider system font can push the long comparison label past its flex row.
  const largeText = await page.addStyleTag({content:'.series-heading .review-badge { font-size: 16px; }'});
  const badge = page.locator('.series-heading .review-badge').first();
  assert.match(await badge.innerText(), /Matched check signals 2\/2/);
  assert.ok(await badge.evaluate(el => el.getBoundingClientRect().right <= el.parentElement.getBoundingClientRect().right + 0.5));
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),false);
  await largeText.evaluate(el => el.remove());
  await page.click('#lang-toggle');
  await page.click('#project-review summary');
  assert.equal(await page.locator('.series-picker span').first().innerText(),'选择文件');
  assert.deepEqual(errors,[]);
});
