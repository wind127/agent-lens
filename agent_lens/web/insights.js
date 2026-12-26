'use strict';

// All issue counts and measurement bounds come from the current local snapshot.
// The browser resolves evidence against this exact replay, never against model text.
const Insights = (() => {
  const local = field => typeof field === 'string' ? field : field?.[lang] || '';
  const unknown = () => dual('Unknown','未知');
  const metricLabels = () => ({
    calls:dual('Tool calls','工具调用次数'), reads:dual('Read operations','读取操作次数'),
    failed_calls:dual('Failed calls','失败调用次数'),paths:dual('Paths','路径数'),
    read_steps:dual('Read steps','读取步骤数'),
    rereads:dual('Rereads','重读次数'), duplicate_bytes:dual('Identical bytes','相同返回字节'),
    tool_ms:dual('Tool time summed (ms)','工具耗时之和（毫秒）'),
    activity_ms:dual('Active time, overlaps merged (ms)','活动区间并集（毫秒）'),
    untimed:dual('Untimed calls','缺计时的调用次数'), tokens:dual('Recorded tokens','日志用量 Token'),
    duplicate_tokens:dual('Estimated tokens in identical text','相同文本的估算 Token'),
    cost:dual('Billed cost (USD)','实际费用（美元）'),
    candidate_calls:dual('Candidate calls','候选调用次数'), candidate_bytes:dual('Reusable bytes','可复用字节'),
    savable_ms:dual('Time saved (ms)','可省时间（毫秒）'), savable_tokens:dual('Tokens saved','可省 Token'),
    savable_cost:dual('Cost saved (USD)','可省费用（美元）'),
  });

  function windowFor(kind,title) {
    const box = el('dialog','insight-window '+kind);
    const header = el('div','audit-heading');
    const name = el('h2','',title);
    name.id = 'review-window-title';
    box.setAttribute('aria-labelledby',name.id);
    const body = el('div','window-body');
    const previous = document.activeElement;
    const anchor = [window.scrollX,window.scrollY];
    header.append(name,button('link back-review',() => box.close(),dual('Back to analysis','返回分析')));
    box.append(header,body);
    document.body.append(box);
    box.addEventListener('close',() => {
      box.remove();
      highlightStep(expanded);
      if (previous?.isConnected && view === 'diagnosis') {
        previous.focus({preventScroll:true});
        window.scrollTo(...anchor);
      }
    },{once:true});
    box.showModal();
    return {box,body,previous};
  }

  function openProof(indices,title) {
    const {box,body,previous} = windowFor('proof-window',title);
    const requested = new Set(indices.filter(i=>Number.isInteger(i) && review.rows[i]));
    const relevant = new Set(requested);
    for (const r of summary.recoveries || []) {
      if (!requested.has(r.index) && !requested.has(r.end)) continue;
      for (const index of [r.fix,r.verification]) if (Number.isInteger(index)) relevant.add(index);
    }
    for (const i of requested) for (const a of review.accesses.get(i) || []) {
      for (const j of [a.previous,a.write_index]) if (Number.isInteger(j)) relevant.add(j);
    }
    for (const call of summary.calls || []) {
      const links = [call.index,call.launch,call.end].filter(Number.isInteger);
      if (links.some(i=>relevant.has(i))) for (const i of links) relevant.add(i);
    }
    const lookup = Review.evidenceIndex(review), ids = new Set();
    for (const i of relevant) ids.add(lookup.get(i)?.index ?? i);
    const positions = [...ids].sort((a,b)=>a-b);
    if (!positions.length) body.append(el('p','',dual(
      'No trace step links this observation to a call. Check the project rules and log export.',
      '这项观察没有可关联的调用。请检查项目规则及日志导出范围。')));
    let start = 0;
    function batch() {
      for (const i of positions.slice(start,start+30)) {
        const step = lookup.get(i), event = review.rows[i];
        const row = el('article','proof-step');
        const time = when({index:i,instant:Review.instantOf(event.ts)});
        const jump = button('link',() => {box.close(); Diagnosis.locate(()=>jumpTo(step),previous);},
          '#'+(i+1)+' · '+time+' · '+dual('Timeline','时间线'));
        jump.disabled = !step;
        if (step) linkStep(jump,i);
        row.append(jump,el('h3','',step ? subject(step) : t(event.kind)));
        if (step) row.append(rowStatus(step));
        for (const check of (summary.tests || []).filter(test => test.index === i)) {
          const precision = check.precision === 'call' ? dual('Call time only','仅定位到整次调用') :
            dual('Subcommand ','子命令 ') + (check.order+1);
          const total = Number.isInteger(check.count) ? dual('Tests ','测试项 ')+count(check.count) :
            dual('Test count unknown','测试数量未知');
          row.append(el('p','',[check.runner, reasonText(check.status), total, precision].join(' · ')));
        }
        for (const a of review.accesses.get(i) || []) {
          const name = a.mode === 'read' ? t('file_read') : t('file_write');
          const [unit,start,end] = a.interval || [];
          const unitName = unit === 'lines' ? dual('lines','行') : dual('bytes','字节');
          const range = unit ? unitName+' '+start+'–'+(end ?? dual('end','末尾')) : '';
          const basis = a.source === 'direct' ? dual('Direct','直接工具') : dual('Inferred target','推断目标');
          row.append(el('p','',[name,a.path,basis,range,a.mode==='read' && reasonText(a.reason),
            ...(a.tags || []).map(reasonText)].filter(Boolean).join(' · ')));
        }
        row.append(rawDisclosure(t('raw'),event));
        for (const part of new Set([step?.launch,step?.result])) {
          if (part) row.append(rawDisclosure(t('rawResult')+' · '+when(part),part.event));
        }
        body.append(row);
      }
      start += 30;
      if (start < positions.length) {
        const next = button('link',()=>{next.remove();batch();},t('more'));
        body.append(next);
      }
    }
    highlightStep(positions[0]);
    batch();
  }

  function preview(card,rules) {
    const {body} = windowFor('draft-window',dual('Preview suggestion','预览改进建议'));
    const text = el('textarea','model-prompt');
    text.readOnly = true;
    text.value = [rules.map(rule=>rule.file+':'+rule.line).join(' · '),local(card.draft)].filter(Boolean).join('\n');
    label(text,dual('Suggestion to copy','可复制的建议'));
    const note = el('p','muted',dual('Preview only. No file will be changed.','只提供预览，不会修改文件。'));
    note.setAttribute('role','status');
    const copy = button('primary copy-draft',async () => {
      try {
        await navigator.clipboard.writeText(text.value);
        note.textContent = dual('Copied','已复制');
      } catch {
        text.select();
        note.textContent = dual('Text selected. Copy it manually.','文字已选中，请手动复制。');
      }
    },icon('copy'),dual('Copy suggestion','复制改进建议'));
    body.append(text,note,copy);
  }

  function metricLine(name,n,indices,reason) {
    const line = el('div','metric-row');
    const value = typeof n==='string' ? n : Retest.number(n);
    const cell = indices?.length ? button('link',()=>openProof(indices,name),value,icon('right')) : el('b','',value);
    if (indices?.length) label(cell,name+' · '+value+' · '+dual('See evidence','查看证据'));
    line.append(el('span','',name),cell);
    if (reason) line.append(el('small','muted',local(reason)));
    return line;
  }

  function scenarioLine(id,record) {
    const labels = {
      citation_accuracy:dual('Citation accuracy','引用准确性'), citation_coverage:dual('Citations checked','引文核查覆盖率'),
      omitted_requirements:dual('Requirements omitted','要求遗漏'), revision_rounds:dual('Revision rounds','修改轮次'),
      test_pass_rate:dual('Test pass rate','测试通过率'), defects:dual('Defects','缺陷'),
      rework_batches:dual('Rework batches','返工批次'), run_success_rate:dual('Experiment success rate','实验成功率'),
      reproducibility:dual('Reproducibility','可复现性'), wall_ms:dual('Elapsed time','实耗时间'),
      cpu_ms:dual('CPU time','CPU 时间'), gpu_ms:dual('GPU time','GPU 时间'),
      peak_memory_bytes:dual('Peak memory','峰值内存'), cost:dual('Cost','费用'),
      data_accuracy:dual('Data accuracy','数据准确性'), duplicate_computations:dual('Duplicate computations','重复计算'),
      analysis_completeness:dual('Analysis completeness','分析完整性'), source_coverage:dual('Source coverage','来源覆盖'),
      duplicate_searches:dual('Duplicate searches','重复检索'), evidence_quality:dual('Evidence quality','证据质量'),
      task_completion:dual('Task completion','任务完成度'), format_compliance:dual('Format compliance','格式合规')
    };
    const {value,unit,indices,observed,required,missing_reason,numerator,denominator} = record;
    const suffix = {byte:dual('bytes','字节'),call:dual('calls','次'),ms:'ms',USD:'USD'}[unit];
    const title = (labels[id] || id)+(suffix?' · '+suffix:'');
    let score = value;
    if (unit==='ratio' && Number.isFinite(value)) score = count(numerator)+'/'+count(denominator)+' · '+count(value*100)+'%';
    if (id==='evidence_quality' && Number.isFinite(value)) score = count(value)+'/'+count(required);
    const gaps = {
      missing_denominator:dual('No denominator','缺少分母'), missing_required_tests:dual('Required case list missing','缺少必测用例清单'),
      missing_resource:dual('Resource data missing','资源记录不全'), missing_bill:dual('Billing evidence missing','缺少计费证据'),
      missing_defect_review:dual('No defect review','缺少缺陷检查'), missing_rework:dual('No rework log','缺少返工记录'),
      missing_review:dual('Review evidence missing','缺少核查证据'), missing_delivery:dual('No delivery record','缺少交付记录'),
      aggregate_review:dual('Batch result only. Register review_rate for the fixed sample.',
        '只有批量核查结果。请为固定样本预先登记 review_rate。'),
      missing_activity:dual('Activity log missing','缺少活动记录'), partial_evidence:dual('Partial evidence','证据不完整')
    };
    const notes = [];
    if (missing_reason) {
      notes.push(gaps[missing_reason] || dual('Incomplete evidence','证据不完整'));
      if (Number.isFinite(required)) notes.push(dual('Recorded ','已记录 ')+observed+'/'+required);
    }
    const breakdown = {
      evidence_quality:{passed:dual('Passed','通过'),failed:dual('Failed','失败'),unknown:dual('Pending','待核实')},
      duplicate_searches:{pagination:dual('Pagination','翻页'),updates:dual('Updates','更新'),expansions:dual('Expansions','扩大范围')},
      rework_batches:{new_requests:dual('New requests','新要求'),new_templates:dual('New templates','新模板')}
    }[id];
    const exceptions = {failed:dual('Failed','失败'),skipped:dual('Skipped','跳过'),missing:dual('Missing','缺失'),unknown:unknown()};
    for (const [key,name] of Object.entries(breakdown || exceptions)) {
      if (Number.isFinite(record[key]) && (breakdown || record[key])) notes.push(name+' '+count(record[key]));
    }
    const line = metricLine(title,score,indices,notes.join(' · '));
    line.dataset.metric = id;
    return line;
  }

  function taskQuality(scope) {
    const {baseline:base,quality,scenario_metrics:metrics} = scope;
    const box = el('section','task-quality');
    if (!Array.isArray(base?.task?.scenarios) || !base.task.profiles || !quality) {
      box.append(el('p','caution',Retest.older()));
      return box;
    }
    const task = base.task;
    const state = {passed:dual('Passed','通过'),failed:dual('Failed','失败'),unknown:unknown()};
    const heading = el('h3','audit-heading');
    heading.append(el('span','',Retest.scenarios(task.scenarios)),el('span','review-badge '+
      (quality.state==='passed'?'positive':quality.state==='failed'?'high':'medium'),
      dual('Acceptance ','验收 ')+(state[quality.state] || unknown())));
    box.append(heading);
    if (task.mode==='legacy') box.append(el('p','audit-scope',dual(
      'No scenario declared. Using legacy code checks.','未声明场景，沿用代码验收。')));
    const coverage = Number.isFinite(base.coverage) ? count(base.coverage)+'%' : unknown();
    const checks = Object.values(base.checks || {});
    if (quality.code_required) {
      box.append(el('p','',dual('Code coverage ','代码覆盖率 ')+coverage+' · '+
        dual('Test targets ','测试目标 ')+count(checks.length)));
      if (task.mode==='legacy') for (const [i,check] of checks.entries()) {
        box.append(metricLine(dual('Test ','测试 ')+(i+1)+' · '+reasonText(check.status),check.count,check.steps,
          check.case_ids?.length ? dual('Named cases ','有标识的用例 ')+count(check.case_ids.length) : ''));
      }
    } else if (task.mode==='declared') box.append(el('p','audit-scope',Retest.noCoverage()));
    if (quality.reasons?.length) box.append(el('p','caution',dual('Check before comparing · ','比较前请核对 · ')+
      quality.reasons.map(local).join(' ')));
    const id = task.primary_metric;
    box.append(metricLine(dual('Primary metric · ','主指标 · ')+Retest.primary(id)+' · '+Retest.primaryUnit(id),
      scope.metrics[id],scope.metrics.evidence?.[id]));
    for (const scenario of task.scenarios) {
      const profile = task.profiles[scenario];
      if (profile?.required) {
        const methods = task.methods?.[scenario] || [];
        const description = [Retest.scenarios([scenario])];
        if (methods.includes(scenario)) description.push(methods.includes('custom') ?
          dual('Scenario checks + custom checklist','专属验收 + 自定义清单') : dual('Scenario checks','专属验收'));
        else if (methods.includes('custom')) description.push(dual('Custom checklist only','仅自定义清单'));
        description.push(dual('Checks passed ','验收项通过 ')+profile.passed+'/'+profile.required);
        if (profile.missing) description.push(dual('Missing ','缺失 ')+profile.missing);
        box.append(el('p','profile-summary',description.join(' · ')));
      }
      for (const [key,record] of Object.entries(metrics?.[scenario] || {})) box.append(scenarioLine(key,record));
    }
    return box;
  }

  function measures(metrics) {
    const group = el('details','metric-group');
    group.append(el('summary','',dual('Time, tokens, cost and evidence','时间、Token、费用与依据')));
    const c = metrics.coverage;
    group.append(el('p','',dual(
      'Measured tool intervals can include scheduling and waits. They do not establish process runtime or time saved.',
      '工具活动区间可能包含调度和等待，不能直接当作程序运行时间或可节省时间。')));
    if (c) group.append(el('p','',dual(
      'Measured calls '+c.measured+'/'+metrics.calls+' · intervals '+c.timed+' · identical returns '+c.compared+' · usage records '+c.usage,
      '计时调用 '+c.measured+'/'+metrics.calls+' · 完整区间 '+c.timed+' · 相同返回 '+c.compared+' · 用量记录 '+c.usage)));
    for (const [id,name] of Object.entries(metricLabels())) {
      if (id === 'calls') group.append(el('h4','',dual('Observed','实际发生')));
      if (id === 'candidate_calls') group.append(el('h4','',dual('Could reduce','可能减少')));
      group.append(metricLine(name,metrics[id],metrics.evidence?.[id],metrics.reasons?.[id]));
    }
    return group;
  }

  function boundary(turn) {
    const block = el('details','metric-group');
    block.append(el('summary','',turn.id+' · '+dual('Before first change or test','首次修改或测试前')));
    for (const [kind,paths] of [[dual('Before first change or test','首次修改或测试前'),turn.lead_paths],
      [dual('Before first test','首次测试前'),turn.pretest_paths]]) {
      const list = el('details');
      list.append(el('summary','',kind+' · '+(paths ? count(paths.length) : unknown())));
      if (paths) for (const path of paths) list.append(el('code','audit-path',path));
      else list.append(el('p','',dual('No confirmed boundary for this task.','本轮未定位到相应的修改或测试。')));
      block.append(list);
    }
    if (turn.uncertain || turn.fragment) block.append(el('p','caution',dual(
      'Partial task or ambiguous execution order. Review the boundary before drawing conclusions.',
      '轮次可能不完整或执行顺序不明确，请先核对边界。')));
    for (const [name,i] of [[dual('First edit or attempt','首次修改或尝试'),turn.first_write],[dual('First test','首次测试'),turn.first_test]]) {
      if (Number.isInteger(i)) block.append(button('link',()=>openProof([i],name),name+' #'+(i+1)));
    }
    if (turn.possible_indices?.length) block.append(button('link',
      ()=>openProof(turn.possible_indices,turn.id),dual('Check earlier possible actions','核对更早的疑似操作')));
    if (turn.ambiguous_indices?.length) block.append(button('link',
      ()=>openProof(turn.ambiguous_indices,turn.id),dual('Unclear steps','顺序不明的步骤')));
    return block;
  }

  function audit(insights,task) {
    const {failures:f,reads:r,metrics} = task || insights;
    const details = el('details','metric-group audit-breakdown');
    details.append(el('summary','',dual('Failures, rereads and task boundaries · ','失败、重读与任务边界 · ')+
      (task?.id || dual('Full session','完整会话'))));
    const keys = {
      signals:dual('Failure signals','失败信号'),failed_calls:dual('Failed calls','失败调用'),
      retries:dual('Retries','重试次数'),incidents:dual('Incidents','独立故障'),
      recovered:dual('Recovered','已恢复'),unresolved:dual('Unresolved','未解决'),
      unknown:dual('Recovery unknown','恢复情况未知'),unmatched:dual('Unmatched','未配对'),
      cancelled:dual('Canceled','取消'),api:dual('API failures','API 失败'),
    };
    for (const [key,title] of Object.entries(keys)) details.append(metricLine(title,f[key],f.evidence?.[key]));
    for (const [key,n] of Object.entries(f.types || {})) details.append(metricLine(
      key==='tool' ? dual('Tool failures','工具失败') : reasonText(key),n,f.evidence?.[key]));
    details.append(el('h4','',dual('File activity','文件活动')));
    for (const [key,title] of [['reads',dual('Reads','读取次数')],['rereads',dual('Rereads','重读次数')],
      ['paths',dual('Distinct read paths','读取路径数')],['steps',dual('Steps with rereads','含重读的步骤数')]]) {
      details.append(metricLine(title,r[key],metrics.evidence?.[key==='steps'?'rereads':key]));
    }
    for (const [key,n] of Object.entries(r.reasons)) details.append(metricLine(reasonText(key),n,r.examples[key]));
    for (const turn of task ? [task] : insights.turns) details.append(boundary(turn));
    return details;
  }

  function issue(card, scope, results, primary, showOutcome, rules = []) {
    const article = el('article','insight-card');
    article.dataset.issue = card.code;
    const title = el('h3');
    const owners = {agent:dual('Assistant','助手行为'),tool:dual('Tool or environment','工具或环境'),
      analyzer:dual('Analyzer','统计器'),unknown:dual('Cause unknown','原因不明')};
    const strengths = {observed:dual('Locally verified','本机已核实'),
      possible:dual('Possible cause','可能原因'),unknown:dual('Evidence missing','证据不足')};
    const name = local(card.title);
    title.append(el('span','',name),el('small','review-badge '+card.severity,strengths[card.strength]));
    const meta = [owners[card.owner],card.turn,card.id].filter(Boolean).join(' · ');
    const details = el('details','insight-body');
    details.open = primary;
    const header = el('summary');
    header.append(title,el('small','muted',meta));
    details.append(header);
    const sample = card.path || card.command;
    if (sample) details.append(el('code','audit-path',sample));
    const impact = el('span','',local(card.impact));
    for (const [label,field] of [[dual('What happened','发生了什么'),'what'],[dual('Impact','影响多少'),'impact'],
      [dual('What to change','建议怎么做'),'action'],[dual('How to verify','怎样验证'),'verify']]) {
      const item = el('div','issue-line');
      item.append(el('b','',label),field==='impact'?impact:el('span','',local(card[field])));
      if (field === 'action' && local(card.exception)) item.append(el('small','',local(card.exception)));
      details.append(item);
    }
    if (card.metrics) details.append(measures(card.metrics));
    const actions = el('div','insight-actions');
    const evidence = button('evidence-ref see-proof',()=>openProof(card.indices,name),icon('external'),
      card.strength === 'unknown' ? dual('See missing evidence','查看缺失证据') : dual('See evidence','查看证据'));
    if (card.indices?.length) linkStep(evidence,card.indices[0]);
    if (card.indices?.length || !rules.length) actions.append(evidence);
    for (const rule of rules) actions.append(button('evidence-ref',()=>Diagnosis.locate(()=>showRule(rule)),icon('rules'),rule.file+':'+rule.line));
    if (local(card.draft)) actions.append(button('evidence-ref preview-draft',()=>preview(card,rules),
      icon('copy'),dual('Copy suggestion','复制改进建议')));
    details.append(actions);
    if (scope.baseline) {
      if (!results.byId.has(card.id)) results.byId.set(card.id,{});
      const result = results.byId.get(card.id);
      const changed = data => {
        impact.textContent = data.verified ? Retest.resultText(data) : local(card.impact);
        showOutcome(card.id,data);
      };
      if (result.last?.verified) impact.textContent = Retest.resultText(result.last);
      details.append(Retest.controls(card,scope,results,changed));
    }
    article.append(details);
    return article;
  }

  function updateScope() {
    const stamp = $('#analysis-through');
    if (!stamp) return;
    const position = Number(stamp.dataset.cursor);
    let time;
    for (let i=review.rows.length-1; i>=0 && !time; i--) time = wallClock(Review.instantOf(review.rows[i].ts));
    stamp.textContent = dual('Data through ','数据截止 ') + (time ? fullTime(time) : t('noTimestamp'));
    if (position < total()) {
      const cursorTime = position ? wallClock(Review.instantOf(review.rows[position-1]?.ts)) : null;
      stamp.append(dual(' · Opened at replay position ',' · 进入前回放位置 ')+
        (cursorTime ? fullTime(cursorTime) : '#'+position)+' · '+dual('Statistics use the full log','统计使用完整日志'));
    }
  }

  function overview(report,state,selectTurn) {
    const data = report.insights;
    const section = el('section','audit-overview');
    if (!data) {
      section.append(el('p','audit-note',dual('Restart the server to see measurements and retests.',
        '请重启服务以查看开销与复测。')));
      return section;
    }
    const task = data.turns.find(turn=>turn.id===state.turn);
    const scope = task || data, current = scope.metrics, all = scope.failures;
    const ids = new Set(task?.cards);
    const cards = task ? data.cards.filter(card=>ids.has(card.id)) : data.cards;
    const rulesById = new Map((report.all_findings || report.findings).map(f=>[f.id,f.rules]));
    const title = el('div','audit-heading');
    const selector = el('select');
    selector.id = 'review-scope';
    label(selector,dual('Analysis scope','分析范围'));
    selector.append(new Option(dual('Full session','完整会话'),''));
    for (const turn of data.turns) selector.append(new Option(dual('Task ','任务 ')+turn.id,turn.id));
    selector.value = state.turn;
    selector.onchange = () => selectTurn(selector.value);
    title.append(el('h2','',dual('What to improve','优化建议')),selector);
    const info = summary.trace;
    const where = el('p','audit-scope',[sessionTitle(info),agentName(info),
      dual('Execution model ','执行模型 ')+(info.model || unknown()),
      dual('Review model ','分析模型 ')].join(' · '));
    const model = el('span','',state.model || dual('Local checks only','仅本机检查'));
    model.id = 'analysis-model';
    where.append(model);
    const stamp = el('p','audit-scope');
    stamp.id = 'analysis-through';
    stamp.dataset.cursor = state.position ?? total();
    section.append(title,where,stamp,taskQuality(scope));
    requestAnimationFrame(updateScope);
    const first = cards[0];
    const lead = first ? local(first.title) : current.failed_calls ? dual('Check failed calls first.',
      '请先核对失败步骤。') : dual('Check acceptance and evidence gaps before changing the workflow.',
        '先核对验收结果和缺失记录，再决定是否调整流程。');
    const advice = first ? local(first.impact) : dual('No savings can be attributed yet.','暂时无法判断能节省多少。');
    section.append(el('h3','review-lead',lead),el('p','review-impact',advice));
    if (first) {
      const action = el('p','review-first-step');
      action.append(el('b','',dual('Start here','先做这一步')),el('span','',local(first.action)));
      section.append(action);
    }
    const stats = el('div','audit-metrics');
    const gaps = [dual('Untimed calls ','缺计时调用 ')+(current.untimed ?? unknown())];
    if (current.tokens == null) gaps.push(dual('Unknown tokens','Token 未知'));
    if (current.cost == null) gaps.push(dual('Unknown cost','费用未知'));
    for (const [title,value,hint] of [
      [dual('Failed calls','失败调用'),all.failed_calls,
        dual('Signals ','信号 ')+all.signals+dual(' · recovered ',' · 已恢复 ')+all.recovered+
          dual(' · unknown ',' · 恢复未知 ')+all.unknown],
      [dual('Session context alerts','全会话上下文告警'),data.coverage.alerts,
        dual('Session notes ','全会话信息提示 ')+data.coverage.notes],
      [dual('Rereads','重读次数'),current.rereads,dual('Read operations ','读取操作 ')+(current.reads ?? unknown())],
      [dual('Data gaps','数据缺口'),gaps[0],gaps.slice(1).join(' · ') || dual('See coverage','查看覆盖范围')],
    ]) {
      const cell = el('div');
      cell.append(el('span','',title),el('b','',typeof value==='number'?count(value):value ?? unknown()),el('small','',hint));
      stats.append(cell);
    }
    section.append(stats);
    const rules = !summary.project_bound ?
      dual('Rules not checked · bind a trusted root with --project.','未检查项目规则 · 使用 --project 绑定可信项目。') :
      [dual('Bound project','已绑定项目'),report.project || summary.project_option,report.partial ?
        dual('Incomplete scan','规则扫描不完整') : 'AGENTS.md × '+count(report.metrics.rule_files)].join(' · ');
    section.append(el('p','audit-scope',rules));
    const summaryLines = el('div','summary-lines');
    const bytes = key => current[key] == null ? local(current.reasons?.[key]) || unknown() :
      count(current[key])+dual(' bytes',' 字节');
    const possible = current.candidate_bytes == null && !current.candidate_calls ?
      dual('No verified candidate. Check complete outputs.','暂无可确认的候选，请核对完整返回。') :
      current.candidate_calls == null ? local(current.reasons?.candidate_calls) || unknown() :
      count(current.candidate_calls)+dual(' candidate calls',' 次候选调用');
    const primary = scope.baseline?.task?.primary_metric;
    const observed = ['activity_ms','cost','tokens'].includes(primary) ?
      Retest.primary(primary)+' '+Retest.number(current[primary])+' '+Retest.primaryUnit(primary) :
      (current.duplicate_bytes == null ? '' : dual('Identical content ','相同返回 '))+bytes('duplicate_bytes');
    for (const [name,value] of [[dual('Observed','实际发生'),observed],
      [dual('Could reduce','可能减少'),possible],[dual('Retest','复测后变化'),dual('Not verified','尚未验证')]]) {
      const line = el('div');
      line.append(el('b','',name),el('span','',value));
      summaryLines.append(line);
    }
    const pairs = state.pairs ||= new Map();
    if (!pairs.has(state.turn)) pairs.set(state.turn,{byId:new Map(),scope:{}});
    const results = pairs.get(state.turn);
    section.append(summaryLines,measures(current),audit(data,task));
    summaryLines.lastElementChild.lastElementChild.id = 'comparison-state';
    const priorities = el('section','priorities');
    const showOutcome = (issue, pair) => {
      results.latest = {issue,pair};
      const name = issue || task?.id || dual('Full session','完整会话');
      section.querySelector('#comparison-state').textContent = name+' · '+Retest.resultText(pair);
      if (first && issue===first.id) section.querySelector('.review-impact').textContent = pair.verified ? Retest.resultText(pair) : advice;
    };
    if (results.latest) showOutcome(results.latest.issue,results.latest.pair);
    if (scope.baseline) {
      const retest = el('details','metric-group scope-retest');
      retest.open = !first || scope.baseline.task?.mode === 'declared';
      const title = task ? dual('Retest task ','复测任务 ')+task.id : dual('Retest full session','复测完整会话');
      const metric = scope.baseline.task?.primary_metric || 'candidate_calls';
      retest.append(el('summary','',title+' · '+metricLabels()[metric]),
        Retest.controls(null,scope,results,pair=>showOutcome(null,pair)));
      section.append(retest);
    }
    section.append(Retest.stored(scope,results));
    for (const card of cards.slice(0,3)) priorities.append(issue(card,scope,results,card===first,showOutcome,rulesById.get(card.id)));
    if (cards.length>3) {
      const other = el('details','more-issues');
      other.append(el('summary','',dual('Other observations · ','其他观察 · ')+count(cards.length-3)));
      other.ontoggle = () => {
        if (other.open && other.children.length===1) {
          for (const card of cards.slice(3)) other.append(issue(card,scope,results,false,showOutcome,rulesById.get(card.id)));
        }
      };
      priorities.append(other);
    }
    if (report.omitted) priorities.append(el('p','audit-note',dual(
      'Additional findings omitted from the index · ','索引未列出其余观察 ')+count(report.omitted)));
    const container = el('div','local-analysis');
    container.append(section,priorities);
    return container;
  }
  return {overview,openProof,windowFor,updateScope};
})();
