const { test } = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { readFileSync } = require('node:fs');
const Review = require('../agent_lens/web/review.js');

test('use the ledger across all adapters for matching, replicas and last access', () => {
  const row = {kind:'file_read', session_id:'s', parent_id:'reused', source:'codex',
    metadata:{read_paths:['fragment']}};
  const rows = [row, row, {...row,kind:'tool_result'}, {...row,kind:'tool_result'}, row];
  const recorded = {index:0, end:2, mode:'read', path:'src/verified.py', counted:true};
  const calls = [{index:0,end:2},{index:1,end:3}];
  const r = Review.build(rows,{calls, replicas:{4:0}, accesses:[recorded], failure_indices:[2]});
  assert.deepEqual(r.steps.map(s=>s.result.index), [2,3]);
  assert.deepEqual(r.steps.map(s=>s.files.reads), [['src/verified.py'], []]);
  assert.equal(Review.select(r, 5, 'failed')[0].index, 0);
  const map = new Map([[0,[recorded]]]);
  assert.equal(Review.fileStats(rows, 2, map).length, 0);
  assert.deepEqual(Review.fileStats(rows, 5, map).map(f=>[f.path,f.lastIndex]), [['src/verified.py',2]]);
});

for (const file of ['diagnosis.js', 'evidence.js', 'insights.js', 'retest.js']) {
  test(`${file} parses and loads before the dashboard initializes`, () => {
    execFileSync(process.execPath, ['--check', require.resolve(`../agent_lens/web/${file}`)]);
    const html = readFileSync(require.resolve('../agent_lens/web/index.html'), 'utf8');
    const scripts = [...html.matchAll(/<script\b[^>]*\bsrc="([^"]+)"/g)].map(match => match[1]);
    const index = scripts.indexOf('/' + file);
    assert.ok(index >= 0 && index < scripts.indexOf('/app.js'));
  });
}

test('model settings parse and load after dashboard helpers', () => {
  execFileSync(process.execPath, ['--check', require.resolve('../agent_lens/web/settings.js')]);
  const html = readFileSync(require.resolve('../agent_lens/web/index.html'), 'utf8');
  assert.match(html, /<script defer src="\/app\.js"><\/script>\s*<script defer src="\/settings\.js">/);
});

function event(kind, data = {}) {
  return {kind, session_id: 'one', name: kind, offset_ms: 0, source: 'codex', ...data};
}

test('dependency_source_link resolves original steps across pages, paired results and system copies', () => {
  const rows = Array.from({length: 63}, () => event('file_read', {path:'same.md'}));
  rows.push(event('tool_result', {metadata:{launch:true}}), event('tool_result'), event('file_read'));
  const replay = Review.build(rows, {calls:[{index:62,launch:63,end:64}], accesses:[], replicas:{65:62}});
  const lookup = Review.evidenceIndex(replay);
  for (const i of [62,63,64]) assert.equal(lookup.get(i), replay.steps[62]);
  assert.equal(lookup.get(65), replay.system[0]);
  assert.equal(lookup.has(66), false);
});

test('setup, duplicated messages and raw metadata are accessible without crowding the timeline', () => {
  const records = [
    event('unknown', {name: 'Session metadata', input: {account: 'example-only'}}),
    event('unknown', {name: 'additional_tools', input: {text: 'x'.repeat(200000)}}),
    event('assistant', {metadata: {role: 'developer'}, output: 'instructions'}),
    event('prompt', {input: '<environment_context>time</environment_context>'}),
    event('prompt', {input: 'Fix the login form', metadata: {record_role: 'message'}}),
    event('prompt', {input: 'Fix the login form', metadata: {record_role: 'user_message'}}),
    event('assistant', {output: 'Done'}),
  ];
  const review = Review.build(records, {});
  assert.deepEqual(review.steps.map(s => s.text), ['Fix the login form', 'Done']);
  assert.deepEqual(review.system.map(s => s.index), [0, 1, 2, 3, 5]);
  assert.equal(review.system[0].event.input.account, 'example-only');
  assert.equal(review.system[1].text, 'additional_tools');
  assert.equal(Review.select(review, 3, 'system').length, 3);
  assert.equal(review.timed, false);
});

test('a paired failure becomes visible only at the result and respects session boundaries', () => {
  const records = [
    event('shell', {tool: 'exec_command', input: {cmd: 'pytest -q'}, parent_id: 'id'}),
    event('shell', {tool: 'exec_command', session_id: 'two', input: {cmd: 'pwd'}, parent_id: 'id'}),
    event('tool_result', {session_id: 'two', output: 'demo', status: 'ok', parent_id: 'id'}),
    event('tool_result', {output: '1 failed', parent_id: 'id', duration_ms: 130}),
  ];
  const review = Review.build(records, {failure_indices: [3]});
  assert.equal(review.steps.length, 2);
  assert.equal(Review.visible(review.steps[0], 3).result, null);
  assert.equal(Review.visible(review.steps[0], 3).status, 'running');
  assert.equal(Review.select(review, 3, 'failed').length, 0);
  const match = Review.select(review, 4, 'failed', '1 FAILED');
  assert.equal(match[0].text, 'pytest -q');
  assert.equal(Review.visible(match[0], 4).ms, 130);
  assert.equal(Review.visible(review.steps[1], 4).output, 'demo');
  assert.equal(Review.select(review, 3, 'actions', '1 failed').length, 0);
});

test('a Codex command is previewed without evaluating the JS or shell text', () => {
  const wrapped = [
    'const r = await tools.exec_command({cmd: `$env:PYTHONUTF8="1"; Get-Content README.md`}); text(r);',
    'await tools.exec_command({"cmd":"cat src/auth.py"})',
    "await tools.exec_command({cmd:'pytest tests/test_auth.py'})",
    'await tools.exec_command({cmd: String.raw`echo \${1+1}`})',
  ];
  const review = Review.build(wrapped.map(input => event('shell', {input})), {});
  assert.deepEqual(review.steps.map(s => s.text), [
    'Get-Content README.md', 'cat src/auth.py', 'pytest tests/test_auth.py', 'echo \${1+1}',
  ]);
  const output = [{text: 'Script completed\nWall time: 1.1 seconds\nOutput:\n'}, {text: 'ok'}];
  assert.equal(Review.resultPreview(output, false), 'ok');
  assert.equal(Review.outputText(output), output.map(record => record.text).join('\n'));
  assert.equal(Review.commandText(wrapped[0]), '$env:PYTHONUTF8="1"; Get-Content README.md');
  assert.equal(Review.commandText(wrapped.slice(1, 3).join(';\n')), 'cat src/auth.py\npytest tests/test_auth.py');
  assert.equal(Review.resultPreview('Process exited with code 2\nOutput:\nError: file missing', true), 'Error: file missing');
});

test('a false or zero result is preserved and never replaced by the original request', () => {
  for (const output of [false, 0]) {
    const rows = [event('tool_call', {parent_id: 'a', output: 'pending'}), event('tool_result', {parent_id: 'a', output})];
    const review = Review.build(rows, {});
    assert.equal(Review.visible(review.steps[0], 2).output, output);
  }
});

test('only later reads of the same path are marked, and scope filters use full paths', () => {
  const path = 'src/' + 'nested/'.repeat(500) + 'auth.py';
  const records = [
    event('file_read', {path, tool: 'Read'}),
    event('file_write', {path, tool: 'Edit'}),
    event('file_read', {path, tool: 'Read'}),
    event('file_read', {path: 'tests/auth.py', tool: 'Read'}),
  ];
  const review = Review.build(records, {});
  assert.deepEqual(Review.select(review, 4, 'repeat').map(s => s.index), [2]);
  assert.equal(Review.select(review, 2, 'repeat').length, 0);
  assert.equal(Review.select(review, 4, 'actions', '', {type: 'file', value: path}).length, 3);
  assert.equal(Review.select(review, 4, 'actions', 'nested', {type: 'tool', value: 'Read'}).length, 2);
  assert.match(review.steps[0].text, /…\/auth\.py$/);
  assert.ok(review.steps[0].text.length <= 62);
  assert.equal(review.steps[0].event.path, path);
});

test('a shell step can reread multiple files, independently per session', () => {
  const shell = (read_paths, session_id = 'one') => event('shell', {
    path: 'incidental.md', session_id, metadata: {read_paths, write_paths: []},
  });
  const rows = [shell(['a', 'b']), shell(['a'], 'two'), shell(['a', 'b', 'a']),
    event('file_read', {path: 'a', status: 'error', metadata: {read_paths: []}})];
  const review = Review.build(rows, {});
  assert.deepEqual(Review.select(review, 4, 'repeat').map(s => s.repeatedPaths), [['a', 'b', 'a']]);
  assert.equal(Review.select(review, 2, 'repeat').length, 0);
  assert.equal(Review.select(review, 4, 'actions', '', {type: 'file', value: 'b'}).length, 2);
  assert.equal(Review.select(review, 4, 'actions', '', {type: 'file', value: 'incidental.md'}).length, 0);
  assert.equal(Review.fileStats(rows, 1)[0].reads, 1);
  assert.deepEqual(Review.fileStats(rows, 4).map(f => f.reads), [4, 2]);
  assert.deepEqual(Review.fileStats(rows, 2).map(f => f.lastIndex), [1, 0]);
  assert.deepEqual(Review.fileStats(rows, 4).map(f => f.lastIndex), [2, 2]);
});

test('dense tracks preserve every step and keep failures discoverable', () => {
  const rows = Array.from({length: 2500}, (_, i) => event('shell', {offset_ms: 10 * i}));
  const review = Review.build(rows, {failure_indices: [11]});
  const {marks} = Review.tracks(review, 250).get('commands');
  assert.equal(review.timed, true);
  assert.equal(marks.flatMap(mark => mark.items).length, rows.length);
  assert.ok(marks.length <= 11);
  assert.equal(marks[0].failed, true);
  assert.equal(marks[0].focus.index, 11);
  const bins = marks.flatMap(mark => mark.bins);
  assert.equal(bins.reduce((n, bin) => n + bin.count, 0), 2500);
  assert.equal(bins.filter(bin => bin.failed).length, 1);
  const scope = {type: 'group', value: new Set(marks[0].items.map(s => s.index))};
  assert.equal(Review.select(review, rows.length, 'actions', '', scope).length, marks[0].items.length);
});

test('dense tracks retain gaps, last event and rereads while sparse lanes stay individually clickable', () => {
  const rows = [event('prompt'), ...Array.from({length: 80}, (_, i) =>
    event('file_read', {offset_ms: i < 40 ? i : 5000 + i, path: 'auth.js'}))];
  const tracks = Review.tracks(Review.build(rows, {}), 400);
  assert.equal(tracks.get('messages').marks[0].bins, undefined);
  const reads = tracks.get('reads');
  assert.equal(reads.marks.length, 2);
  assert.equal(reads.marks[1].bins.at(-1).count, 40);
  assert.equal(reads.marks[1].bins.at(-1).repeat, true);
  assert.equal(reads.marks[1].pos + 1 / reads.slots, 1);
  assert.deepEqual(reads.marks.flatMap(m => m.items.map(s => s.index)), rows.slice(1).map((_, i) => i + 1));
});

test('empty and system-only sessions offer no invented data', () => {
  assert.equal(Review.tracks(Review.build([], {}), 400).size, 0);
  const review = Review.build([event('unknown'), event('unknown')], {});
  assert.equal(Review.tracks(review, 180).get('system').count, 2);
  assert.deepEqual(review.checkpoints, [0, 1]);
});

test('wall time follows the log across midnight while replay keeps elapsed milliseconds', () => {
  const start = Date.parse('2026-12-21T23:10:30.000Z');
  const review = Review.build([
    event('prompt', {ts: '2026-12-22T07:10:30+08:00'}),
    event('shell', {ts: '2026-12-22T00:22:54.000Z', offset_ms: 4344000}),
  ], {});
  assert.equal(review.start, start);
  assert.equal(review.duration, 4344000);
  assert.equal(review.steps[1].instant, start + review.duration);
  const axis = Review.timeAxis(review, 965, true);
  assert.deepEqual(axis.map(t => t.text), [
    '23:10:30', '23:22:34', '23:34:38', '23:46:42', '23:58:46', '00:10:50', '00:22:54',
  ]);
  assert.equal(axis[0].date, '2026-12-21');
  assert.equal(axis.at(-1).date, '2026-12-22');
  assert.equal(Review.timeAxis(review, 165, true).length, 2);
});

test('untimed rows retain their record number, including gaps in a timed trace', () => {
  const missing = event('shell', {ts: ''});
  const invalid = event('shell', {ts: 'not a date'});
  const review = Review.build([missing, invalid, event('shell', {ts: '2026-02-30T00:00:00Z'})], {});
  assert.equal(review.start, null);
  assert.deepEqual(Review.timeAxis(review, 900, true).map(t => t.text), ['#1', '#2', '#3']);
  assert.deepEqual(Review.timeAxis(Review.build([], {}), 900, true), []);
  const mixed = Review.build([missing, event('prompt', {ts: '1970-01-01T00:00:00Z'}), invalid,
    event('assistant', {ts: '1970-01-01T00:00:01Z', offset_ms: 1000})], {});
  assert.equal(mixed.start, 0);
  assert.equal(mixed.steps[0].instant, null);
  assert.equal(mixed.steps[2].instant, null);
  assert.equal(Review.timeAxis(mixed, 600, true)[0].text, '00:00:00');
});

test('short and single-instant runs show distinct clock labels without made-up offsets', () => {
  const beginning = event('prompt', {ts: '2026-01-07T02:03:04.567800Z'});
  const single = Review.build([beginning], {});
  assert.deepEqual(Review.timeAxis(single, 500, true).map(t => t.text), ['02:03:04.567']);
  const rapid = Review.build([beginning, event('assistant', {ts: '2026-01-07T02:03:04.589Z', offset_ms: 22})], {});
  const ticks = Review.timeAxis(rapid, 620, true).map(t => t.text);
  assert.equal(ticks[0], '02:03:04.567');
  assert.equal(ticks.at(-1), '02:03:04.589');
  assert.equal(new Set(ticks).size, ticks.length);
  assert.equal(Review.clockParts(Date.parse('2026-05-01T00:00:00Z'), true).zone, 'UTC');
});
