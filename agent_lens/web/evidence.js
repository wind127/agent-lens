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
    same_media:['Same media copy','媒体副本相同'], changed_media:['Different media copies','媒体副本不同'],
    unknown:['Insufficient evidence','证据不足'], recovered:['Recovered','有恢复证据'],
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
    const step = [...review.steps, ...review.system].find(s => [s.index,s.result?.index,s.launch?.index].includes(i));
    if (step) jumpTo(step);
  }, title || '', ' #' + (row.metadata?.step_index ?? row.metadata?.raw_index ?? i) + ' ',
    timestamp({index:i,instant:Review.instantOf(row.ts)}));
  go.dataset.source = i;
  return go;
}

function projectBinding(container) {
  const project = summary.project_option;
  container.append(el('p', 'muted', summary.project_bound ?
    dual('Bound rules · current disk snapshot, not historical · ','已绑定规则 · 当前磁盘快照，历史版本未知 · ') + project :
    dual('Unbound. Trace paths never load local rules.','未关联项目。日志中的路径不会触发本机规则读取。')));
  if (project && !summary.project_bound) {
    container.append(button('link', () => load(summary.trace.key === 'upload' ? upload.file : null,
      summary.trace.key, false, true), dual('Bind this session to ','为此会话绑定 ') + project));
  }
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
  para(dual('Tool time merges overlapping measured intervals. Gaps mark boundaries, not verified waiting or thinking.',
            '工具活动按可证实的起止区间取并集。轮次及 API 间隔不等于实际等待或思考时长。'));
  const gaps = s.intervals.filter(v => v.kind !== 'tool');
  for (const g of gaps) row(panel,reasonText(g.kind),duration(g.ms),evidenceLink(g.start),evidenceLink(g.end));
  const phases = group(dual('Phases · filter timeline','阶段 · 筛选时间线'),s.phases.length);
  s.phases.forEach((p,i) => row(phases,button('link phase-link',() => narrow('group',new Set(p.indices),'phase'),
    (i+1)+' · '+reasonText(p.reason)),evidenceLink(p.index)));
  const rate = cmd.denominator ? (100*cmd.success_rate).toFixed(1)+'%' : '—';
  para(dual('Commands · success / known outcomes','命令 · 成功 / 明确成败')+' '+cmd.ok+'/'+cmd.denominator+' ('+rate+') · '+
    t('failed')+' '+cmd.error+' · '+t('cancelled')+' '+cmd.cancelled+' · '+t('running')+' '+cmd.running+' · API '+s.api_indices.length);
  const recovery = group(dual('Failure history · original → fix → check','失败历史 · 原操作 → 修正 → 核验'),s.failures);
  recovery.open = true;
  for (const r of s.recoveries) {
    row(recovery,el('b','',reasonText(r.state)),r.reason, evidenceLink(r.index),evidenceLink(r.end),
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
      r.path || '—',r.mode==='read'?reasonText(r.reason):'',r.interval?.join(' ') || '', reasonText(r.status),
      r.replacements ? '× '+r.replacements : '',...Number.isInteger(r.write_index)?[evidenceLink(r.write_index,t('file_write'))]:[]);
  }
  const calls = group(dual('Calls and results · match basis','调用与返回 · 关联依据'),s.calls.length);
  for (const c of s.calls) row(calls,c.name,evidenceLink(c.index),reasonText(c.status),c.basis || '',
    ...[c.launch,c.end].filter(i=>Number.isInteger(i)&&i!==c.index).map(i=>evidenceLink(i)));
  const miss = group(dual('Unmatched','未配对'),s.unmatched.length);
  for (const i of s.unmatched) row(miss,evidenceLink(i));
  const tokens=group(t('tokenDetails'),s.usage_rows.length);
  for(const r of s.usage_rows) row(tokens,evidenceLink(r.index),r.role,
    [r.missing.includes('input_tokens')?'—':r.input,r.missing.includes('output_tokens')?'—':r.output,r.read??'—',r.write??'—'].join(' / '));
  tokens.prepend(el('p','muted',[t('input'),t('output'),t('cacheRead'),t('cacheWrite')].join(' / ')));
}
