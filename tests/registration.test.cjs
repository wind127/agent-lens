'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const { spawnSync } = require('node:child_process');
const path = require('node:path');
const { build, declaration } = require('../agent_lens/web/registration.js');

const make = (scenario, data={}) => build({
  scenario, primary_metric:'activity_ms', input_revision:'draft-v1', ...data,
}).metadata.evaluation;
const row = (kind, extra={}) => ({
  kind, id:kind+'-1', artifact:'report', scope:'table', criterion:'Verify totals', ...extra,
});
const protocol = {
  dataset_revision:'data-1', parameters:'n=2', environment:'CPU', randomness:'seed=0',
  metric:'error', unit:'km', target:'-1.25', abs_tol:'1e-5', repetitions:'2',
};

test('only declared test cases enter the code template, without any result or material data', () => {
  const data = build({scenario:'code', tests:' A \r\n\n B ', primary_metric:'candidate_calls',
    input_revision:'unused', task_completed:true, coverage:100, protocol});
  assert.deepEqual(data, {metadata:{evaluation:{scenarios:['code'], profiles:{code:['code']},
    primary_metric:'candidate_calls', test_ids:['A','B']}}});
  assert.ok(!('test_ids' in make('code')));
  assert.throws(()=>make('code',{tests:'A\n A '}), {field:'tests'});
});

test('download contains only the planned values and round-trips exactly as previewed', async () => {
  const request = {scenario:'writing', primary_metric:'tokens', input_revision:'原稿',
    requirements:[row('citation',{criterion:'Check </textarea> & text',passed:false})]};
  const result = declaration(request);
  assert.equal(result.blob.type,'application/json');
  assert.equal(await result.blob.text(),result.preview);
  assert.deepEqual(JSON.parse(result.preview).metadata.evaluation.requirements,
    [row('citation',{scenario:'writing',criterion:'Check </textarea> & text'})]);
  assert.throws(()=>declaration({...request,input_revision:''}),{field:'input_revision'});
});

test('scientific protocol distinguishes a real zero from invalid numbers', () => {
  assert.deepEqual(make('experiment',{protocol}).protocol,
    {...protocol, target:-1.25, abs_tol:0.00001, repetitions:2});
  assert.equal(make('experiment',{protocol:{...protocol, abs_tol:'0'}}).protocol.abs_tol,0);
  for (const [field, value] of [['target',''],['target','Infinity'],['target','0x10'],['abs_tol','-1'],
    ['repetitions','1.2'],['repetitions','-3'],['repetitions','9007199254740993'],['environment','未知']]) {
    assert.throws(()=>make('experiment',{protocol:{...protocol,[field]:value}}), {field});
  }
});

test('does not silently round integer targets or nonzero tolerances to zero', () => {
  for (const [field,value] of [['target','9007199254740993'],['abs_tol','1e-400']]) {
    assert.throws(()=>make('experiment',{protocol:{...protocol,[field]:value}}),{field});
  }
  assert.equal(make('experiment',{protocol:{...protocol,target:'1e-12'}}).protocol.target,1e-12);
});

test('citation and extra checklist items carry their own scope and no outcomes', () => {
  const citation = row('citation',{scope:'<svg onload="alert(1)">'});
  const custom = row('custom');
  const spec = make('writing',{requirements:[{...citation,passed:true,source:'fake'},custom]});
  assert.deepEqual(spec.profiles,{writing:['writing','custom']});
  assert.deepEqual(spec.requirements,[{...citation,scenario:'writing'},{...custom,scenario:'writing'}]);
  assert.deepEqual(make('other',{requirements:[custom]}).profiles,{other:['custom']});
  assert.throws(()=>make('writing',{requirements:[citation,{...custom,id:'citation-1'}]}),{field:'id'});
  assert.throws(()=>make('writing',{requirements:[row('citation',{criterion:'     '})]}),{field:'criterion'});
});

test('rejects invalid scenarios, metrics, placeholder labels and incomplete checks', () => {
  assert.throws(()=>make('__proto__'), {field:'scenario'});
  assert.throws(()=>make(['code']), {field:'scenario'});
  assert.throws(()=>make('code',{primary_metric:'tool_ms'}), {field:'primary_metric'});
  for (const input_revision of ['','unknown','[REDACTED]','已脱敏','\u200bHi']) {
    assert.throws(()=>make('writing',{input_revision}), {field:'input_revision'});
  }
  for (const scenario of ['writing','analysis','literature','office','other']) {
    assert.throws(()=>make(scenario), {field:'requirements'});
  }
  assert.throws(()=>make('analysis',{requirements:[row('question')]}));
  assert.throws(()=>make('code',{requirements:[row('citation')]}));
});

const question = row('question',{data_scope:'region A',method:'sum',output_kind:'table'});
const value = row('value',{reference_id:'manual',reference:'10',unit:'km',abs_tol:'0.1'});
const source = row('source',{database:'index',topic:'trees',filters:'all',window:'2020-2025',cutoff:'2025-12-31'});
const delivery = row('delivery',{template:'v1'});
const format = row('format',{template:'v1',rule_type:'layout'});

test('respects paired requirements and office template identity', () => {
  for (const invalid of [{template:'v2'}, {artifact:'other'}, {rule_type:'unknown'}]) {
    assert.throws(()=>make('office',{requirements:[delivery,{...format,...invalid}]}));
  }
  assert.throws(()=>make('analysis',{requirements:[question,{...value,abs_tol:'-1'}]}),{field:'abs_tol'});
  assert.throws(()=>make('literature',{requirements:[{...source,filters:''},row('claim')]}),{field:'filters'});
});

test('each native profile and custom checklist is accepted by the Python task declaration parser', () => {
  const inputs = [
    ['code',{tests:'case1'}],
    ['writing',{requirements:[row('citation')]}],
    ['experiment',{protocol}],
    ['analysis',{requirements:[question,value,row('custom')]}],
    ['literature',{requirements:[source,row('claim')]}],
    ['office',{requirements:[delivery,format]}],
    ['other',{requirements:[row('custom')]}],
  ];
  const declarations = inputs.map(([scenario, data], i) => build({scenario, ...data,
    input_revision:'材料-v1',primary_metric:['activity_ms','cost','tokens','candidate_calls'][i%4]}));
  const probe = spawnSync(process.env.PYTHON || 'python', ['-B','-X','utf8','-c',[
    'import json, sys',
    'from agent_lens.schema import normalize',
    'from agent_lens.quality import task_spec',
    'for data in json.load(sys.stdin):',
    '    task = task_spec(normalize(dict(kind="prompt", input="Review", **data), 0))',
    '    spec = data["metadata"]["evaluation"]',
    '    assert task["mode"] == "declared", task',
    '    assert task["methods"] == {s: sorted(m) for s, m in spec["profiles"].items()}',
    '    assert task["primary_metric"] == spec["primary_metric"]',
  ].join('\n')], {cwd:path.resolve(__dirname,'..'), input:JSON.stringify(declarations), encoding:'utf8'});
  assert.equal(probe.status,0,probe.stderr || String(probe.error));
});
