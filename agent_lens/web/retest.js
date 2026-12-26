'use strict';

/* Only a locally computed, content-free baseline can be saved. Retest files
   go to the local analyzer. They never become part of a model request. */
const Retest = (() => {
  const storageKey = 'agent-lens-baseline-v1';
  const nameOf = value => value?.[lang] ?? (typeof value === 'string' ? value : '');
  const NA = () => dual('Unknown', '未知');
  const older = () => dual('Older result. Reanalyze with the current version.','旧版结果，请用当前版本重新分析。');
  const noCoverage = () => dual('Code coverage does not apply.','代码覆盖率不适用。');
  function scenarios(ids) {
    const labels = {
      writing:dual('Academic writing','论文写作'), code:dual('Software development','软件开发'),
      experiment:dual('Scientific experiments','科学实验'), analysis:dual('Data analysis','数据分析'),
      literature:dual('Literature review','文献调研'), office:dual('Office work','日常办公'), other:dual('Other','其他')
    };
    return Array.isArray(ids) && ids.length ? ids.map(k=>Object.hasOwn(labels,k)?labels[k]:NA()).join(' + ') : NA();
  }
  const primary = metric => ({
    activity_ms:dual('Active time','活动时长'), candidate_calls:dual('Candidate calls','候选调用次数'),
    cost:dual('Billed cost','账单费用'), tokens:dual('Token usage','Token 用量'),
    failed_calls:dual('Failed calls','失败调用')
  })[metric] || NA();
  const primaryUnit = metric => ({activity_ms:'ms',cost:'USD',tokens:'Token'})[metric] || dual('calls','次');
  const units = () => ({
    call: dual('calls', '次'), count: dual('items', '项'), byte: dual('bytes', '字节'),
    ms:'ms', token: 'Token', path: dual('paths', '条路径'), USD:'USD',
  });
  const number = n => Number.isFinite(n) ? n.toLocaleString(lang==='zh'?'zh-CN':'en-US',
    n && Math.abs(n)<1e-10 ? {notation:'scientific', maximumSignificantDigits:8} : {maximumFractionDigits:10}) : NA();
  function delta(n, unit) {
    if (!Number.isFinite(n)) return NA();
    if (!n) return dual('Unchanged','持平');
    const amount = number(Math.abs(n));
    const word = units()[unit] || unit;
    const comparative = unit === 'call' && n>0 ? (n===1 ? '1 fewer call' : amount+' fewer calls') :
      (n>0 ? 'Down ' : 'Up ') + amount + ' ' + word;
    return dual(comparative,
      (n > 0 ? '减少 ' : '增加 ') + amount + ' ' + word);
  }

  function metricsTable(rows, aggregated = false) {
    const table = el('table','compare-metrics');
    const names = aggregated ?
      [dual('Metric','指标'), dual('Median reduction','减少量中位数'),dual('Range','减少量范围'),dual('Valid pairs','有效配对')] :
      [dual('Metric','指标'), dual('Before','基线'),dual('After','复测'),dual('Change','差值'),
        dual('Change %','变化比例'),dual('Coverage','证据覆盖')];
    const head = table.createTHead().insertRow(), body = table.createTBody();
    for (const title of names) head.append(el('th','',title));
    for (const row of rows) {
      const tr = body.insertRow();
      tr.dataset.metric = row.id;
      const unit = units()[row.unit] || row.unit;
      const pct = !Number.isFinite(row.percent) || !row.before ? dual('Not applicable','不适用') :
        (row.delta ? (row.delta>0 ? dual('Down ','减少 ') : dual('Up ','增加 ')) : '') + count(Math.abs(row.percent)) + '%';
      const values = aggregated ? [delta(row.median,row.unit),number(row.min)+' … '+number(row.max),number(row.n)] :
        [number(row.before),number(row.after),delta(row.delta,row.unit),pct,nameOf(row.coverage) || NA()];
      const metric = el('th','',nameOf(row.label) + ' · ' + unit);
      metric.scope = 'row';
      tr.append(metric);
      values.forEach((v,i) => {
        const td = tr.insertCell();
        td.dataset.name = names[i+1];
        td.textContent = v;
      });
    }
    return table;
  }

  function focusRow(data) {
    if ('focus' in data) return data.metrics.find(row => row.id === data.focus);
    return data.metrics.find(row => row.id === 'target') || data.metrics.find(row => row.id === 'candidate_calls');
  }

  function comparison(data) {
    const box = el('section','comparison');
    const mode = {same_log:dual('Same log · recognition only','同一日志 · 仅核对识别结果'),
      reanalysis:dual('Reanalysis · recognition only','重新分析 · 仅核对识别结果'),
      rerun:dual('One observed pair','本次观察 · 1 组配对')}[data.mode];
    const verified = data.quality?.before_scenarios && data.mode === 'rerun' && data.comparable && data.verified;
    const status = verified ? resultText(data) : dual('Improvement unconfirmed','尚不能确认优化有效');
    const scope = id => id || dual('Full session','完整会话');
    box.append(el('h3',verified ? 'pass' : 'caution',status));
    const target = focusRow(data);
    if (target) box.append(el('p','compare-focus',nameOf(target.label)+' · '+
      number(target.before)+' → '+number(target.after)+' '+(units()[target.unit] || target.unit)));
    box.append(el('p','',mode+' · '+scope(data.before_turn)+' → '+scope(data.after_turn)));
    const codeRequired = data.quality?.code_required !== false;
    if (!data.quality?.before_scenarios || data.mode==='reanalysis') box.append(el('p','caution',older()));
    else {
      const a = scenarios(data.quality.before_scenarios), b = scenarios(data.quality.after_scenarios);
      box.append(el('p','',a===b ? a : a+' → '+b));
    }
    if (data.quality?.label) box.append(el('p','compare-acceptance',nameOf(data.quality.label)));
    if (Number.isInteger(data.acceptance?.before_count)) box.append(el('p','compare-checklist',
      dual('Checklist · Retained ','清单 · 保留 ')+number(data.acceptance.retained)+'/'+number(data.acceptance.before_count)));
    if ('before_completed' in data) {
      const completion = x => x===true ? dual('Completed','已完成') :
        x===false ? dual('Incomplete','未完成') : NA();
      const coverage = x => Number.isFinite(x) ? number(x)+'%' : NA();
      const declared = [data.quality?.before_scenarios,data.quality?.after_scenarios].every(
        ids=>ids?.length && !ids.includes('unknown'));
      const testInfo = codeRequired ? dual(' · Code coverage ',' · 代码覆盖率 ')+
        coverage(data.before_coverage)+' → '+coverage(data.after_coverage) : declared ? ' · '+noCoverage() : '';
      box.append(el('p','',dual('Task ','任务 ')+completion(data.before_completed)+' → '+completion(data.after_completed)+testInfo));
    }
    if (data.quality_preserved === null) box.append(el('p','muted',
      dual('Quality preservation is unknown. Verification applies to the selected metric only.',
        '成果质量是否保持仍未知。验证结论只适用于所选指标。')));
    if (typeof data.quality_preserved === 'boolean') box.append(el('p',data.quality_preserved?'pass':'caution',
      data.quality_preserved ? dual('Quality within tolerance','质量在容差内') :
        dual('Quality loss exceeds tolerance','质量退化超出容差')));
    for (const reason of data.reasons) box.append(el('p','caution',nameOf(reason)));
    if (codeRequired) box.append(el('h4','',dual('Required checks','必要测试')));
    if (codeRequired && !data.checks.length) box.append(el('p','',dual('No matching test targets recorded.','没有可逐项比较的测试目标。')));
    for (const c of data.checks) {
      const state = (name,n) => (name && name !== 'missing' ? reasonText(name) : dual('Missing','缺失')) +
        (Number.isInteger(n) ? ' ('+count(n)+')' : '');
      const row = el('div','compare-check');
      const title = lang==='zh' ? c.target.replace(/^Test /,'测试 ') : c.target;
      const refs = ids => ids?.length ? ' · '+[...new Set(ids)].map(i=>'#'+(i+1)).join(', ') : '';
      row.append(el('code','',title),el('span','',state(c.before,c.before_count)+refs(c.before_indices)+' → '+
        state(c.after,c.after_count)+refs(c.after_indices)));
      if (c.cases?.label) {
        const warn = ['changed','missing','invalid'].includes(c.cases.state);
        row.append(el('small','compare-cases '+(warn ? 'caution' : 'muted'),nameOf(c.cases.label)));
      }
      box.append(row);
    }
    box.append(el('p','muted',dual('Reduction = baseline − retest. One pair cannot establish that AGENTS.md caused a change or predict future savings.',
      '减少量按基线减复测计算。仅凭一组日志无法判断变化是否由 AGENTS.md 引起，也不能预测未来收益。')));
    box.append(metricsTable(data.metrics));
    return box;
  }

  function showEffects(box, sections) {
    function jump(id) {
      const target = box.querySelector('#'+id);
      if (!target) return;
      target.open = true;
      target.firstElementChild.focus({preventScroll:true});
      target.scrollIntoView({block:'nearest'});
    }
    for (const section of sections || []) {
      const pair = section.kind==='pair';
      const row = el(pair?'details':'section','study-'+section.kind);
      if (pair) row.id='effect-pair-'+section.pair;
      row.append(el(pair?'summary':'h4','',section.title));
      for (const text of section.lines) row.append(el('p','',text));
      for (const n of section.pairs || []) {
        row.append(button('link',()=>jump('effect-pair-'+n),dual('Pair #','配对 #')+n));
      }
      if (section.selection) row.append(button('link',()=>jump('observed-pair-'+section.selection),
        dual('Inspect selected files #','查看所选文件 #')+section.selection));
      box.append(row);
    }
  }

  function cohort(data) {
    const box = el('section','cohort-qa');
    showEffects(box,data.effect_view);
    box.append(el('h3','',dual('Comparable pairs','可比较的配对')+' '+data.valid_pairs+'/'+data.total_pairs));
    if (data.missing_retests) box.append(el('p','caution',
      dual('Missing retests · ','缺少复测 · ')+data.missing_retests));
    for (const group of data.groups || [{metrics:data.metrics}]) {
      if (group.all_pairs) {
        const unit=units()[group.unit] || NA();
        box.append(el('h4','cohort-group',[scenarios(group.scenarios), primary(group.primary_metric)+' · '+unit,
          dual('Pairs ','配对 ')+group.all_pairs.join(', '), dual('Valid pairs ','有效配对 ')+group.valid_pairs+'/'+group.total_pairs].join(' · ')));
        const reduction=Number.isFinite(group.median_reduction) ?
          number(group.median_reduction)+' '+unit+' · '+dual('Range ','范围 ')+number(group.min_reduction)+' … '+number(group.max_reduction)+' '+unit : NA();
        box.append(el('p','',dual('Median reduction ','减少量中位数 ')+reduction));
        for (const item of group.excluded) box.append(el('p','caution',
          dual('Excluded pair ','排除配对 ')+item.pair+' · '+item.reasons.map(nameOf).join(' · ')));
      } else {
        box.append(el('p','caution',older()));
        if (group.pairs) box.append(el('h4','',dual('Pairs ','配对 ')+group.pairs.join(', ')));
      }
      if (group.metrics.length) box.append(metricsTable(group.metrics,true));
      const cost=group.metrics.find(row=>row.id==='cost');
      if (cost) {
        const total=cost.total_reduction==null ? dual('Incomplete billing coverage','计费证据不完整') :
          number(cost.total_before)+' → '+number(cost.total_after)+' USD · '+delta(cost.total_reduction,cost.unit);
        box.append(el('p','muted',dual('Total charges for comparable pairs in this group · ','本组可比配对的总费用 · ')+total));
      }
    }
    if (!data.valid_pairs) box.append(el('p','caution',dual('Improvement unconfirmed','尚不能确认优化有效')));
    data.pairs.forEach((pair,i) => {
      const line = el('details');
      line.id='observed-pair-'+(i+1);
      line.append(el('summary','',dual('Pair ','配对 ')+(i+1)+' · '+
        (pair.verified && pair.quality?.before_scenarios ? dual('Verified','已验证') : pair.reasons.map(nameOf).join(' · ') || dual('Unverified','尚未验证'))));
      if (pair.mode!=='missing_retest') line.append(comparison(pair));
      else line.append(el('p','muted',dual('Outcome unknown.','结果未知。')));
      box.append(line);
    });
    return box;
  }

  function picker(saved, state) {
    const labelNode = el('label','retest-picker');
    const file = el('input','sr-only retest-file');
    file.type = 'file';
    file.accept = '.jsonl,.json,.txt,.ndjson';
    labelNode.append(file,el('span','',dual('Select retest session','选择复测会话')));
    file.onchange = async () => {
      const selected = file.files[0];
      if (!selected) return;
      file.value = '';
      const {box, body} = Insights.windowFor('pair-window',dual('Compare retest results','对比复测结果'));
      const controller = new AbortController();
      box.addEventListener('close',() => controller.abort(),{once:true});
      body.setAttribute('aria-live','polite');
      body.append(el('p','',dual('Checking task, execution conditions and tests…','正在核对任务、执行条件和检查项…')));
      try {
        if (selected.size > 64*1024*1024) throw new Error();
        const content = {name:selected.name,body:await selected.text()};
        const response = await fetch('/api/retest',{method:'POST',signal:controller.signal,
          headers:{'Content-Type':'application/json'},body:JSON.stringify({...saved,file:content})});
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (!box.open || controller.signal.aborted) return;
        body.replaceChildren(comparison(data));
        state.update?.(data);
      } catch {
        if (box.open) body.replaceChildren(el('p','caution',dual(
          'Could not compare this pair. Check the log format, baseline version, task turn and the 64 MiB limit.',
          '本次配对失败。请检查日志格式、基线版本、任务轮次和 64 MiB 大小限制。')));
      }
    };
    return labelNode;
  }

  function resultText(data) {
    if (!data?.verified || !data.quality?.before_scenarios) return dual('Improvement unconfirmed','尚不能确认优化有效');
    const target = focusRow(data);
    return dual('Verified by retest','复测已验证') + (target ? ' · '+delta(target.delta,target.unit) : '');
  }

  function controls(card, scope, results, changed) {
    const state = card ? results.byId.get(card.id) : results.scope;
    const wrap = el('div','verify-actions');
    const status = el('small','baseline-note');
    status.setAttribute('role','status');
    const actions = el('div','audit-refs');
    const pair = {baseline:scope.baseline,turn:scope.id || ''};
    if (card) pair.issue = card.id;
    const save = button('evidence-ref save-baseline',() => {
      try {
        localStorage.setItem(storageKey,JSON.stringify(pair));
        status.textContent = dual('Saved to this browser.','已保存至当前浏览器。');
        document.querySelector('.stored-pair')?.replaceWith(stored(scope,results));
      } catch {
        status.textContent = dual('Storage unavailable. You can still compare now.','无法保存，仍可直接对比。');
      }
    },dual('Set baseline','设为基线'));
    const last = button('link',() => {
      const {body} = Insights.windowFor('pair-window',dual('Compare retest results','对比复测结果'));
      body.append(comparison(state.last));
    });
    state.update = data => {
      if (data) state.last = data;
      last.hidden = !state.last;
      last.textContent = state.last?.verified ? dual('Verified by retest','复测已验证') : dual('Last comparison','上次对比');
      if (data) changed(data);
    };
    state.update();
    actions.append(save,picker(pair,state),last);
    wrap.append(actions);
    if (!card) wrap.append(el('p','',dual(
      'This checks for a decrease in the selected metric. Quality and costs require separate evidence.',
      '这里只核对所选指标是否下降，质量保持与费用下降需要独立证据。')));
    wrap.append(el('small','',dual(
      'Compare directly here. Saving replaces one baseline in this browser only, with fingerprints, scope, evidence IDs and metrics. No log text.',
      '可直接对比。设为基线会替换本浏览器中的一份记录，仅含指纹、范围、证据编号和指标，不保存日志原文。')),status);
    return wrap;
  }

  function stored(current,results) {
    const wrap = el('div','stored-pair');
    let data;
    try {data = JSON.parse(localStorage.getItem(storageKey));} catch {return wrap;}
    if (!data?.baseline || ('issue' in data && typeof data.issue !== 'string')) return wrap;
    const live = current.baseline;
    const stale = !data.baseline.task?.scenarios || !live ||
      ['version','definition'].some(k=>!live[k] || live[k]!==data.baseline[k]);
    const same = !stale && ['log','turn'].every(k=>live[k]===data.baseline[k]) &&
      (!data.issue || Object.hasOwn(live.issues,data.issue));
    if (same && data.issue && !results.byId.has(data.issue)) results.byId.set(data.issue,{});
    const state = data.issue ? results.byId.get(data.issue) : results.scope;
    const scope = el('input');
    scope.type = 'text';
    scope.value = data.turn || '';
    scope.placeholder = dual('Full session','完整会话');
    scope.onchange = () => {data.turn = scope.value.trim();};
    const prompt = el('label','',dual('Retest turn ','复测轮次 '));
    prompt.append(scope);
    const clear = button('link',() => {
      localStorage.removeItem(storageKey);
      wrap.replaceChildren();
    },dual('Clear baseline','清除基线'));
    const target = data.baseline.issues?.[data.issue];
    const metric = data.issue ? target?.metric : data.baseline.task?.primary_metric;
    const observed = data.issue ? data.baseline.targets?.[target?.target]?.count : data.baseline.metrics?.[metric];
    const hint = metric ? primary(metric)+' ('+primaryUnit(metric)+') '+number(observed) : target?.code || '';
    wrap.append(el('b','',[dual('Saved baseline','已存基线'),data.turn || dual('Full session','完整会话'),
      stale ? older() : scenarios(data.baseline.task.scenarios),stale ? '' : hint,
      data.issue,data.baseline.version].filter(Boolean).join(' · ')),
      ...(!stale ? [prompt,picker(data,same ? state : {})] : []),clear);
    return wrap;
  }

  return {controls, cohort, stored, resultText, scenarios, older, noCoverage, primary, primaryUnit, number};
})();
