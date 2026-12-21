const { test } = require('node:test');
const assert = require('node:assert/strict');
const Review = require('../agent_lens/web/review.js');

function event(kind, data = {}) {
  return {kind, session_id: 'one', name: kind, offset_ms: 0, source: 'codex', ...data};
}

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
  const scope = {type: 'group', value: new Set(marks[0].items.map(s => s.index))};
  assert.equal(Review.select(review, rows.length, 'actions', '', scope).length, marks[0].items.length);
});

test('empty and system-only sessions offer no invented data', () => {
  assert.equal(Review.tracks(Review.build([], {}), 400).size, 0);
  const review = Review.build([event('unknown'), event('unknown')], {});
  assert.equal(Review.tracks(review, 180).get('system').count, 2);
  assert.deepEqual(review.checkpoints, [0, 1]);
});
