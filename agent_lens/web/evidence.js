'use strict';

const dual = (en, zh) => lang === 'zh' ? zh : en;
const aliasKey = info => 'lens-alias:' + JSON.stringify([info.source, info.session_id]);
function sessionTitle(info) {
  return localStorage.getItem(aliasKey(info)) ||
    (info.untitled ? t('untitled') + ' · ' + info.session_id.slice(0, 8) : info.title || info.name || t('trace'));
}

function reasonText(code) {
  const labels = {
    first:['First read','首次读取'], post_write:['Review after write','修改后复核'],
    byte_continuation:['Continued bytes','字节续读'], distinct_lines:['Distinct lines','不同行区间'],
    distinct_bytes:['Distinct bytes','不同字节区间'], overlap:['Overlap','区间重叠'],
    same_text:['Same text','返回文本相同'], changed_text:['Changed text','返回文本变化'],
    mixed_batch:['Only part of the batch matched','仅部分读取可复用'],
    same_media:['Same media copy','媒体副本相同'], changed_media:['Different media copies','媒体副本不同'],
    ok:['Success','成功'], error:['Failed','失败'], running:['Running','运行中'], cancelled:['Cancelled','取消'],
    unknown:['Insufficient evidence','证据不足'], recovered:['Recovered','有恢复证据'],
    confirmed:['Matching recovery confirmed','已核实对应操作恢复'],
    other_success:['Another operation succeeded','同轮有其他成功操作'],
    wrapper_only:['Only wrapper completion seen','仅见外层脚本完成'],
    none:['No later success in this turn','同轮未见后续成功'],
    test:['Test failures','测试失败'], command:['Command failures','命令失败'], service:['Service errors','服务异常'],
    timeout:['Timeouts','超时'], unpaired:['Unpaired results','未配对结果'],
    different_turn:['New task','不同轮次'], requested_review:['Required review','要求复查'],
    edit:['After an edit','修改后'], recovery:['Recovery check','故障复查'],
    context_restore:['Context restored','恢复上下文'], concurrent:['Overlapping calls','调用并发'],
    conditional:['Conditional target','条件性目标'], partial:['Partial match','部分匹配'], changed:['Changed output','返回变化'],
    unresolved:['Unresolved','未恢复'], turn:['User turn','用户轮次'], plan_update:['Plan update','任务更新'],
    checkpoint:['Checkpoint','上下文压缩'], start:['Start','开始'], retry_gap:['API gap','API 异常后间隔'],
    turn_gap:['Turn gap','轮次间隔'], tool:['Tool activity','工具活动'],
  };
  return Object.hasOwn(labels, code) ? dual(...labels[code]) : code;
}

function evidenceLink(i, title) {
  const row = review.rows[i];
  const go = button('link record-link', () => {
    $('#help').close();
    const step = Review.evidenceIndex(review).get(i);
    if (step) jumpTo(step);
  }, title || '', ' #' + (row.metadata?.step_index ?? row.metadata?.raw_index ?? i) + ' ',
    timestamp({index:i,instant:Review.instantOf(row.ts)}));
  go.dataset.source = i;
  return go;
}

function projectBinding(container) {
  const project = summary.project_option;
  if (summary.trace.session_root) container.append(el('p','muted',
    dual('Session directory · path comparison only · ','会话工作目录 · 仅用于路径比对 · ')+summary.trace.session_root));
  container.append(el('p', 'muted', summary.project_bound ?
    dual('Bound rules · current disk snapshot, not historical · ','已绑定规则 · 当前磁盘快照，历史版本未知 · ') + project :
    dual('Unbound. Trace paths never load local rules.','未关联项目。日志中的路径不会触发本机规则读取。')));
  if (project && !summary.project_bound) {
    container.append(button('link', () => load(summary.trace.key === 'upload' ? upload.file : null,
      summary.trace.key, false, true), dual('Bind this session to ','为此会话绑定 ') + project));
  }
}

// Build the long evidence lists only when expanded, in bounded batches.
function ledgerDetails(container, id, title, rows, render) {
  if (!rows.length) return;
  const group = el('details','ledger-group');
  group.id = id;
  group.append(el('summary','',title + ' · ' + count(rows.length)));
  let start = 0;
  const more = button('link', () => appendRows(), dual('Show more','显示更多'));
  function appendRows() {
    const stop = Math.min(start + 40, rows.length);
    for (; start < stop; start++) {
      const line = el('div','ledger-row');
      render(line, rows[start]);
      group.append(line);
    }
    if (stop < rows.length) group.append(more);
    else more.remove();
  }
  group.addEventListener('toggle', () => { if (group.open && !start) appendRows(); });
  container.append(group);
  return index => {
    if (index < 0 || index >= rows.length) return;
    group.open = true;
    while (start <= index) appendRows();
    const row = group.children[index+1];
    row.tabIndex = -1;
    row.focus({preventScroll:true});
    row.scrollIntoView({block:'center'});
  };
}

function behaviorView(container) {
  const data = summary.attribution, graph = summary.rule_dependencies;
  if (!data || !graph) return;
  const names = {
    rule:dual('Rule','规则要求'), task:dual('Task','任务需要'), followup:dual('New request','追加要求'),
    correction:dual('User correction','用户纠正'), recovery:dual('Recovery','失败恢复'), unknown:dual('Unknown','未知')
  };
  const observed = n => n == null ? names.unknown : count(n);
  const ratio = (n, d) => d ? count(n) + '/' + count(d) : names.unknown;
  const section = el('section','rule');
  section.id = 'call-causes';
  const totals = data.totals, coverage = data.coverage, window = summary.recovery_window;
  const grid = el('div','metrics');
  const fields = [
    [dual('Confirmed causes','已确认主因'), ratio(coverage.confirmed,coverage.eligible)],
    [dual('Attribution coverage','归因覆盖率'), Number.isFinite(coverage.rate) ? count(coverage.rate*100)+'%' : names.unknown],
    [dual('Unknown causes','主因未知'), count(coverage.unknown)],
    [dual('Cancelled before dispatch','执行前取消'), count(coverage.cancelled_before_dispatch)],
    [dual('Corrections / rework','纠正 / 返工'), count(data.corrections)+' / '+count(data.rework)],
    [dual('Recovered within 10 min','10 分钟内恢复'), ratio(window.recovered,window.eligible)],
    [dual('Incomplete windows','观察不足'), count(window.insufficient)]
  ];
  if (graph.nodes.length) fields.push(
    [dual('Rule bytes on disk','规则文件字节'), observed(totals.rule_bytes)],
    [dual('Rule reads','规则读取'), count(totals.rule_reads)],
    [dual('Direct / indirect reads','直接 / 间接依赖读取'), count(totals.direct_reads)+' / '+count(totals.indirect_reads)]
  );
  for (const [name,value] of fields) {
    const cell = el('div');
    cell.append(el('span','',name), el('b','',value));
    grid.append(cell);
  }
  section.append(el('h3','',dual('Call attribution','行为归因')), grid);
  const reasons = Object.entries(data.by_reason).filter(([,value]) => value.calls);
  section.append(el('p','',reasons.map(([key,value]) => names[key]+' '+count(value.calls)).join(' · ')));
  const edges = new Map(), rules = new Map(), clues = [];
  const key = (path,line) => path + ':' + line;
  graph.edges.forEach((edge,i)=>{
    if (edge.relation==='reference' && !edges.has(key(edge.source,edge.line))) edges.set(key(edge.source,edge.line),i);
  });
  const cited = new Set(summary.agents_md.flatMap(file=>(file.references || []).map(r=>key(file.relative,r.line))));
  let locateEdge;
  function sourceLink(path,n,sourceRow=false) {
    const id = key(path,n), label = path+' L'+n;
    if (cited.has(id)) return button('link',()=>showRule({file:path,line:n}),label);
    if (!sourceRow && edges.has(id)) return button('link',()=>locateEdge(edges.get(id)),label);
    return el('b','',label);
  }
  for (const call of data.calls) for (const ref of call.rules) {
    if (!ref.confirmed) {
      clues.push({call,ref});
      continue;
    }
    const id = key(ref.node,ref.line);
    if (!rules.has(id)) rules.set(id,[]);
    rules.get(id).push(call);
  }
  ledgerDetails(section,'cause-details',dual('Call evidence','逐次调用证据'),data.calls,(line,call)=>{
    line.append(evidenceLink(call.index,call.turn), el('b','',names[call.reason]));
    for (const i of call.events || []) {
      if (i!==call.index && i!==call.end && review.rows[i]) line.append(evidenceLink(i,dual('Source','来源')));
    }
    for (const ref of call.rules) {
      const path = graph.nodes[ref.node-1]?.path;
      if (path) line.append(sourceLink(path,ref.line),el('span','',ref.confirmed ?
        dual('Confirmed','已确认') : dual('Clue','线索')));
    }
    if (call.recheck) line.append(el('span','',dual('Required review','必要复核')));
    if (call.candidate) line.append(el('span','',dual('Potential reuse','可复用候选')));
    line.append(el('span','',[
      dual('Returned bytes ','返回字节 ')+observed(call.return_bytes),
      dual('Injected bytes ','注入字节 ')+observed(call.injected_bytes),
      'Token '+observed(call.tokens), call.cost == null ? dual('Cost unknown','费用未知') : 'USD '+call.cost,
      call.activity_ms == null ? dual('Time unknown','时长未知') : count(call.activity_ms)+' ms'
    ].join(' · ')));
  });
  if (graph.edges.length || graph.partial) {
    section.append(el('p','',dual('Links describe references. Confirmed triggers need separate event evidence.',
      '引用关系只说明规则提到了哪些文件。确认触发还需对应的事件证据。')));
    if (graph.partial) section.append(el('p','multiple',dual('Some references could not be resolved.','部分引用未能解析。')));
    const status = {
      parsed:dual('Parsed','已解析'), unauthorized:dual('Not authorized','未授权读取'),
      remote:dual('Remote link','外部链接'), outside:dual('Outside project','项目外'),
      missing:dual('Missing','缺失'), dynamic:dual('Dynamic path','动态路径'),
      unsupported:dual('Unsupported','格式不支持'), unsafe:dual('Blocked','已阻止'),
      cycle:dual('Cycle','循环引用'), limit:dual('Limit reached','达到上限'),
      triggered:dual('Triggered','已触发'), not_triggered:dual('Not triggered','未触发'), unknown:names.unknown
    };
    locateEdge = ledgerDetails(section,'dependency-links',dual('Rule dependencies','规则依赖'),graph.edges,(line,edge)=>{
      const inherit = edge.relation === 'inheritance';
      line.append(inherit ? el('b','',edge.source+dual(' inherits',' 继承')) : sourceLink(edge.source,edge.line,true),
        el('span','','→ '+(edge.target || '…')), el('span','',status[edge.status] || names.unknown));
      if (edge.condition) line.append(el('span','',dual('Conditional','有条件')));
      if (edge.negative) line.append(el('span','',dual('Prohibited','禁止')));
      if (edge.overrides) line.append(dual('Overrides ','覆盖 '),sourceLink(edge.overrides.source,edge.overrides.line));
    });
    const triggers = data.by_rule.filter(rule=>rule.state==='triggered');
    ledgerDetails(section,'rule-triggers',dual('Confirmed triggers','已确认触发'),triggers,(line,rule)=>{
      line.append(sourceLink(graph.nodes[rule.node-1].path,rule.line), el('span','',status[rule.state]),
        el('span','',[dual('Calls ','调用 ')+count(rule.calls), dual('Sessions ','会话 ')+count(rule.sessions),
          dual('Shared calls ','共享调用 ')+count(rule.shared_calls),dual('Missing evidence ','缺证据 ')+count(rule.missing)].join(' · ')));
      for (const call of rules.get(key(rule.node,rule.line)) || []) line.append(evidenceLink(call.index,call.turn));
    });
    ledgerDetails(section,'rule-clues',dual('Rule clues','规则线索'),clues,(line,{call,ref})=>{
      line.append(evidenceLink(call.index,call.turn),el('span','',dual('Unconfirmed link','关联未确认')));
      line.append(sourceLink(graph.nodes[ref.node-1].path,ref.line));
    });
    ledgerDetails(section,'unconfirmed-rules',dual('Other rule lines','其他规则行'),
      data.by_rule.filter(rule=>rule.state!=='triggered'),(line,rule)=>{
      line.append(sourceLink(graph.nodes[rule.node-1].path,rule.line), el('span','',status[rule.state]),
        el('span','',dual('Missing evidence ','缺证据 ')+count(rule.missing)));
    });
  }
  container.append(section);
}

function evidenceView() {
  const panel = $('#evidence'), s = summary, info = s.trace;
  panel.replaceChildren();
  const para = value => panel.append(el('p', 'muted', value));
  const group = (title, n) => {
    const section = el('details','ledger-group');
    section.append(el('summary','', title + ' · ' + count(n)));
    panel.append(section);
    return section;
  };
  const row = (section, ...nodes) => {
    const line = el('div','ledger-row');
    line.append(...nodes);
    section.append(line);
  };
  const copy = button('link', async () => {
    try { await navigator.clipboard.writeText(info.session_id); copy.textContent=t('copied'); }
    catch { window.getSelection().selectAllChildren($('#session-id')); }
  },t('copy'));
  const alias = button('link', () => {
    const value = window.prompt(dual('Local alias','本机别名'),localStorage.getItem(aliasKey(info)) || '');
    if (value == null) return;
    localStorage.setItem(aliasKey(info), value.trim().slice(0,100));
    header(); evidenceView();
  },dual('Rename locally','设置本机别名'));
  row(panel, el('strong','',agentName(info)+' · '+(info.model || '—')),el('span','',sessionTitle(info)), alias);
  const id = el('code','',info.session_id || '—');
  id.id='session-id';
  row(panel,id,copy);
  projectBinding(panel);
  if (!s.calls) return;
  para(dual('Full session · # is the source step or zero-based record. Click a time to inspect the operation.',
            '全会话 · # 为原始步骤或从 0 开始的记录序号。点击时间查看操作。'));
  const cards = el('div','ledger-grid');
  panel.append(cards);
  function metric(label,value) {
    const card = el('div');
    card.append(el('b','',value),el('span','',label));
    cards.append(card);
  }
  metric(dual('Source records','原始记录'),s.raw_records);
  metric(dual('Expanded events','展开事件'),s.events);
  metric(t('steps'),review.steps.length);
  metric(t('calls'),s.tool_calls);
  metric(dual('Results','工具结果'),s.tool_results);
  metric(dual('Task notices','后台通知'),s.notifications);
  const a=s.activity, cmd=s.commands;
  for (const [label,ms] of [[dual('Span','总跨度'),a.span_ms], [reasonText('tool'),a.tool_ms],
    [reasonText('turn_gap'),a.turn_gap_ms],[reasonText('retry_gap'),a.retry_gap_ms],
    [dual('Unattributed','未知间隔'),a.unknown_ms]]) metric(label,duration(ms));
  metric(dual('Unmatched','未配对'),s.unmatched.length);
  para(dual('Tool time merges overlapping measured intervals. Gaps mark boundaries, not verified waiting or thinking.',
            '工具活动按可证实的起止区间取并集。轮次及 API 间隔不等于实际等待或思考时长。'));
  const gaps = s.intervals.filter(v => v.kind !== 'tool');
  for (const g of gaps) row(panel,reasonText(g.kind),duration(g.ms),evidenceLink(g.start),evidenceLink(g.end));
  const measured = s.intervals.filter(v=>v.kind==='tool');
  const periods = group(dual('Measured intervals before merging','合并前的工具区间'),measured.length);
  for(const iv of measured) row(periods,evidenceLink(iv.start),evidenceLink(iv.end),duration(iv.ms));
  const phases = group(dual('Phases · filter timeline','阶段 · 筛选时间线'),s.phases.length);
  s.phases.forEach((p,i) => row(phases,button('link phase-link',() => narrow('group',new Set(p.indices),'phase'),
    (i+1)+' · '+reasonText(p.reason)),evidenceLink(p.index)));
  const rate = cmd.denominator ? (100*cmd.success_rate).toFixed(1)+'%' : '—';
  para(dual('Commands · success / known outcomes','命令 · 成功 / 明确成败')+' '+cmd.ok+'/'+cmd.denominator+' ('+rate+') · '+
    t('failed')+' '+cmd.error+' · '+t('cancelled')+' '+cmd.cancelled+' · '+t('running')+' '+cmd.running+' · API '+s.api_indices.length);
  const recovery = group(dual('Failure history · original → fix → check','失败历史 · 原操作 → 修正 → 核验'),s.failures);
  recovery.open = true;
  for (const k of ['recovered','unresolved','unknown']) recovery.append(el('span','reason-link',reasonText(k)+' '+(s.recovery_counts?.[k]||0)));
  for (const r of s.recoveries) {
    row(recovery,el('b','',reasonText(r.state)),r.reason,r.recovery_evidence ? reasonText(r.recovery_evidence) : '',
      evidenceLink(r.index),r.end===r.index?'':evidenceLink(r.end),
      ...[r.fix,r.verification].filter(Number.isInteger).map(i=>evidenceLink(i)));
  }
  const listed = new Set(s.recoveries.flatMap(r=>[r.index,r.end]));
  for (const i of s.failure_indices.filter(i=>!listed.has(i))) row(recovery,s.api_indices.includes(i)?'API':t('failed'),evidenceLink(i));
  for (const src of ['direct','shell']) {
    const f = s.file_sources[src];
    const label = src==='direct' ? dual('Direct tools','直接工具') : dual('Shell operands','命令静态目标');
    const records = s.accesses.filter(v=>v.source===src);
    const details = group(label+' · '+t('file_read')+' '+f.reads+' / '+f.read_paths+' · '+t('file_write')+' '+f.writes+
      ' / '+f.write_paths+' · '+t('files')+' '+f.paths+' · '+dual('Attempts','尝试'),records.length);
    details.append(el('p','muted',dual('Operations / unique paths. Equal text and different media copies do not establish waste or a source change. Shell operands are inferred.',
      '操作次数 / 唯一路径。文本相同不能证明浪费，媒体副本变化也不能证明源文件被改。命令目标为静态推断。')));
    for (const [reason,n] of Object.entries(f.reasons)) {
      const ids = records.filter(r=>r.mode==='read' && r.reason===reason && r.counted).map(r=>r.index);
      details.append(button('link reason-link',()=>narrow('group',new Set(ids),'evidence'),reasonText(reason)+' × '+n));
    }
    for (const r of records) row(details, evidenceLink(r.index), t(r.mode==='read'?'file_read':'file_write'),
      r.path || '—',r.mode==='read'?reasonText(r.reason):'',r.attributed?dual('Per-file result','逐文件返回'):r.interval?.join(' ') || '', reasonText(r.status),
      (r.tags||[]).map(reasonText).join(' · '),r.duplicate_bytes == null ? '' : count(r.duplicate_bytes)+dual(' identical bytes',' 相同字节'),
      ...Number.isInteger(r.previous)?[evidenceLink(r.previous,dual('Previous','上次'))]:[],
      r.replacements ? '× '+r.replacements : '',...Number.isInteger(r.write_index)?[evidenceLink(r.write_index,t('file_write'))]:[]);
  }
  const calls = group(dual('Calls and results · match basis','调用与返回 · 关联依据'),s.calls.length);
  for (const c of s.calls) row(calls,c.name,evidenceLink(c.index),reasonText(c.status),c.basis || '',
    ...[...new Set([c.launch,c.end])].filter(i=>Number.isInteger(i)&&i!==c.index).map(i=>evidenceLink(i)));
  const miss = group(dual('Unmatched','未配对'),s.unmatched.length);
  for (const i of s.unmatched) row(miss,evidenceLink(i));
  const tokens=group(t('tokenDetails'),s.usage_rows.length);
  for(const r of s.usage_rows) row(tokens,evidenceLink(r.index),r.role,
    [r.missing.includes('input_tokens')?'—':r.input,r.missing.includes('output_tokens')?'—':r.output,r.read??'—',r.write??'—'].join(' / '));
  tokens.querySelector('summary').after(el('p','muted',[t('input'),t('output'),t('cacheRead'),t('cacheWrite')].join(' / ')));
}

function projectReview(signal) {
  const panel=el('details','ledger-group');
  panel.id='project-review';
  panel.append(el('summary','',dual('Project · compare sessions','项目分析 · 对比多次会话')));
  if (!summary.project_option) {
    panel.append(el('p','muted',dual('Select a trusted root at startup with --project.','启动时用 --project 指定可信项目。')));
    return panel;
  }
  panel.append(el('p','muted',dual('Choose two or more baselines, or one with a registered effect plan. Retests pair in listed order by default. ',
    '选择至少两条基线，已登记效果计划时可选一条。复测默认按列表顺序配对。')+summary.project_option));
  const toggle=el('label','ledger-row');
  const auto=el('input');
  auto.id='series-auto'; auto.type='checkbox';
  toggle.append(auto,dual('Match registered logs in one selection','一次选取日志，按登记编号配对'));
  const hint=el('p','muted',dual('Choose a saved effect plan and its logs in any order. Each retest needs a baseline. Missing retests stay unknown.',
    '选择事先登记的效果计划及对应日志，顺序不限。每条复测须有基线，缺少的复测保留为未知。'));
  hint.hidden=true;
  panel.append(toggle,hint);
  const inputs = {};
  const stages={before:dual('Baseline','基线'),after:dual('Follow-ups','复测'),logs:dual('Registered logs','已登记日志')};
  for (const [stage,title] of Object.entries(stages)) {
    const field=el('label','ledger-row series-picker');
    field.hidden=stage==='logs';
    const input=inputs[stage]=el('input','sr-only');
    label(input,title);
    input.type='file'; input.multiple=true; input.accept='.jsonl,.json,.txt,.ndjson'; input.id='series-'+stage;
    const empty=stage==='after'?dual('Optional','可选'):dual('Required','必选');
    const filenames=el('small','muted',empty);
    input.onchange=()=>{
      filenames.textContent=Array.from(input.files,f=>f.name).join(' · ') || empty;
      clearSeries();
    };
    field.append(el('b','',title),input,el('span','',dual('Choose files','选择文件')),filenames);
    panel.append(field);
  }
  const options=el('details','pair-options');
  const plan=el('input','sr-only');
  plan.id='series-plan'; plan.type='file'; plan.accept='.json';
  label(plan,dual('Pair plan','配对清单'));
  const planLabel=el('label','ledger-row series-picker');
  const planName=el('small','muted');
  const reset=button('link',()=>{ plan.value=''; plan.onchange(); },dual('Clear plan','清除清单'));
  plan.onchange=()=>{
    planName.textContent=plan.files[0]?.name || '';
    reset.hidden=!plan.files.length;
    clearSeries();
  };
  reset.hidden=true;
  planLabel.append(plan,el('span','',dual('Choose JSON','选择 JSON')),planName);
  const manual=el('div');
  manual.append(
    el('p','muted',dual('List one label per selected file, in display order. Missing retests stay unknown.',
      '按两侧所选文件的显示顺序分别填写编号。没有对应复测的基线保留为未知。')),
    el('code','', '{"before":["A","B","C"],"after":["C","A"]}'),planLabel,reset);
  const design=el('input','sr-only');
  design.id='series-effect-plan'; design.type='file'; design.accept='.json';
  label(design,dual('Effect plan','效果计划'));
  const designLabel=el('label','ledger-row series-picker');
  const designName=el('small','muted');
  const resetDesign=button('link',()=>{ design.value=''; design.onchange(); },dual('Clear effect plan','清除效果计划'));
  design.onchange=()=>{
    designName.textContent=design.files[0]?.name || '';
    resetDesign.hidden=!design.files.length;
    clearSeries();
  };
  resetDesign.hidden=true;
  designLabel.append(design,el('span','',dual('Choose effect plan','选择效果计划')),designName);
  const heading=el('summary','',dual('Pairing and effect plans','配对清单与效果计划'));
  options.append(heading,manual,el('p','muted',dual('To evaluate a rule or workflow, also select the JSON plan recorded before the runs.',
    '评估规则或工作流时，请同时选择运行前登记的 JSON 效果计划。')),designLabel,resetDesign);
  panel.append(options);
  auto.onchange=()=>{
    manual.hidden=auto.checked;
    hint.hidden=!auto.checked;
    options.open=auto.checked;
    heading.textContent=auto.checked?dual('Required effect plan','必选效果计划'):dual('Pairing and effect plans','配对清单与效果计划');
    for (const [stage,input] of Object.entries(inputs)) input.parentElement.hidden=auto.checked!==(stage==='logs');
    clearSeries();
  };
  const out=el('div','series-output');
  out.setAttribute('aria-live','polite');
  let cohort, pending;
  signal.addEventListener('abort',()=>pending?.abort(),{once:true});
  function clearSeries() {
    pending?.abort();
    cohort = null;
    out.replaceChildren();
  }
  panel.addEventListener('modelchange', () => {
    if (cohort) updateModel({...summary.ai, ticket:cohort.ticket, coverage:cohort.coverage});
  });
  function updateModel(ai) {
    pending?.abort();
    cohort = ai;
    const controls = el('div','series-model');
    const note = el('p','muted',ai.cloud ?
      dual('Preview anonymous evidence before sharing with ','发送前预览脱敏证据，云端服务为 ') + ai.endpoint :
      dual('Only counts and anonymous signals go to the local model. ','本地模型仅接收统计和匿名信号。') + ai.endpoint);
    const ask = button('link',async () => {
      ask.disabled = true;
      pending = new AbortController();
      const {signal} = pending;
      try {
        const model = ai.model || (await Diagnosis.modelAction(ai, 'models', {}, signal)).models[0];
        if (!model) throw new Error('empty');
        const result = await Diagnosis.modelAction(ai, 'review', {model}, signal);
        if (!result || signal.aborted) return;
        note.replaceChildren(result.model,Diagnosis.coverageNote(result.coverage,result));
        for (const a of result.advice) {
          note.append(el('span','series-advice',[a.id,a.reason,a.impact,a.condition,a.change,a.exception,a.verify,a.quality].filter(Boolean).join(' · ')));
        }
      } catch (e) {
        if (!signal.aborted) note.textContent = Diagnosis.warning(e.message);
      } finally {ask.disabled = false;}
    }, ai.cloud ? dual('Preview cloud review','预览云端分析') :
      dual('Ask local AI to prioritize','用本地 AI 选出优先改动'));
    ask.id = 'series-ai';
    controls.append(note,ModelSettings.quickSwitch(ai),ask);
    out.querySelector('.series-model')?.remove();
    out.append(controls);
  }
  const run=button('primary',async()=>{
    run.disabled=true;
    clearSeries();
    const controls=[...Object.values(inputs),plan,reset,design,resetDesign,auto];
    for (const input of controls) input.disabled=true;
    try {
      const payload={lang};
      if (auto.checked && (!design.files.length || !inputs.logs.files.length)) {
        out.textContent=dual('Choose both an effect plan and its registered logs.','请同时选择效果计划和已登记日志。');
        return;
      }
      if (!auto.checked && plan.files.length) payload.pair_plan=await plan.files[0].text();
      if (design.files.length) payload.effect_plan=await design.files[0].text();
      for (const [stage,input] of Object.entries(inputs)) {
        if (auto.checked!==(stage==='logs')) continue;
        payload[stage]=await Promise.all(Array.from(input.files,async f=>({name:f.name,body:await f.text()})));
      }
      const post=async (path,data)=>{
        const response=await fetch('/api/'+path,{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
        if(!response.ok) throw new Error();
        return response.json();
      };
      const {groups,evaluation:v,ai}=await post('cohort',payload);
      if (signal.aborted) return;
      const planned=v.verification?.effects?.planned;
      const partial=!!v.verification?.missing_retests || (planned!=null && planned!==v.pairs.length);
      const metrics={sessions:dual('Sessions','会话'),calls:t('calls'),same_text:reasonText('same_text'),
        retries:dual('Failed retries','重试失败'),failures:t('failures'),verified:dual('Passing checks','通过的验证')};
      const heading=el('div','series-heading');
      heading.append(el('h3','',v.after?dual('Baseline and retest','基线与复测'):dual('Baseline','基线')));
      const codePairs = v.verification?.code_pairs ?? v.pairs.length;
      if(v.after && codePairs) heading.append(el('span','review-badge info',
        dual('Matched check signals','测试信号匹配')+' '+v.matched_checks+'/'+codePairs));
      if(v.after && Number.isInteger(v.matched_acceptance)) heading.append(el('span','review-badge info',
        dual('Matched acceptance','验收匹配')+' '+v.matched_acceptance+'/'+v.pairs.length));
      const values=el('dl','series-metrics');
      for (const [k,name] of Object.entries(metrics)) {
        if (k==='verified' && v.after && !codePairs) continue;
        const cell=el('div');
        cell.append(el('dt','',name),el('dd','',String(v.before[k])+(v.after?(partial?' / ':' → ')+v.after[k]:'')));
        values.append(cell);
      }
      out.append(heading,values);
      if (v.after) out.append(el('p','muted',partial ?
        dual('Selected baselines / supplied retests. Missing runs prevent a comparison of totals.',
          '已交基线 / 已交复测。缺少记录，无法比较两侧总量。') : v.comparable ?
        dual('All pairs are comparable. The totals describe these runs only.',
          '全部配对均可比较。以上合计只描述本次样本。') :
        dual('The totals include runs that cannot be compared. Matching checks alone do not establish comparability.',
          '以上合计含不可比较的会话。仅凭测试信号匹配，无法确定两次运行可比。')));
      if (v.verification?.total_pairs) out.append(Retest.cohort(v.verification));
      if (!groups.length) out.append(el('p','muted',dual('No recurring signal in this sample.','样本中未发现跨会话重复信号。')));
      for (const g of groups) {
        const line=el('div','series-heading');
        line.append(el('h3','',g.id+' · '+g.target),el('span','review-badge info',
          dual('Affected sessions','涉及会话')+' '+g.evidence.length+'/'+v.before.sessions+
            (v.after && g.after_sessions!=null?' → '+g.after_sessions+'/'+v.after.sessions:'')));
        const rule=el('p','series-rule');
        rule.append(el('b','',dual('Suggested AGENTS.md rule · ','AGENTS.md 建议规则 · ')),g.rule[lang]);
        out.append(line,rule,el('small','muted',g.evidence.map(r=>'S'+r.session+' #'+r.indices.map(i=>i+1).join(', #')).join(' · ')));
        if (g.counterexamples) out.append(el('p','muted',dual('Counterexamples · ','反例 · ')+
          (g.counterexamples.map(n=>'S'+n).join(' · ') || dual('None recorded','未记录'))));
        if (g.verify) out.append(el('p','',dual('Verify · ','复验 · ')+g.verify[lang]));
      }
      if (groups.length) updateModel(ai);
    } catch {out.textContent=dual('Check session identities, pair labels, effect plan, file counts and the 64 MiB limit.',
      '请核对会话是否重复、配对编号与文件数量是否匹配、效果计划是否有效、总请求是否超过 64 MiB。');}
    finally {
      run.disabled=false;
      for (const input of controls) input.disabled=false;
    }
  },dual('Analyze selected sessions','分析所选会话'));
  run.id='series-run';
  panel.append(run,out);
  return panel;
}
