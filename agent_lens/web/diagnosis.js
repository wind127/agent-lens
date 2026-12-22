/* Review the complete snapshot. Model calls run only in response to a user action. */
const Diagnosis = (() => {
  let state;
  const say = (en, zh) => lang === 'zh' ? zh : en;
  const status = value => ({
    review: say('Review', '待核查'), clear: say('No alerts', '未见异常'),
    insufficient: say('No tool evidence', '缺少调用证据'), missing: say('No rules found', '未发现规则'),
    not_selected: say('No project', '未选择项目'), partial: say('Partial scan', '扫描不完整'),
  })[value];
  const labelFor = area => ({
    all: say('All', '全部'), chain: say('Tool chain', '工具链'),
    files: say('File reads', '文件读取'), rules: say('Project rules', '项目规则'),
  })[area];

  function reset() {
    state?.request?.abort();
    state = {filter: 'all', focus: '', model: summary.ai?.model || '', models: [], answers: {},
      open: new Set(summary.context?.findings.slice(0, 1).map(item => item.id))};
    $('#diagnosis').replaceChildren();
    const issues = summary.context?.issues;
    $('#ai-count').hidden = !issues;
    $('#ai-count').textContent = issues ? count(issues) : '';
  }

  function overview(report) {
    const {metrics: m, issues} = report;
    const section = el('div', 'audit-overview');
    const title = el('div', 'audit-heading');
    const head = el('h2');
    head.append(icon('assistant'), say('Context review', '上下文诊断'));
    const badge = el('b', 'review-badge ' + (issues ? 'medium' : 'info'),
      issues ? say(issues + ' to review', issues + ' 项待核查') : say('Local checks', '本地检查'));
    title.append(head, badge);
    const hint = el('p', 'audit-scope', say('Full session', '完整会话') + ' · ' +
      (report.project || status(report.project_status)) + ' · ' +
      say('Scores unchanged', '不改变运行评分'));
    const facts = el('div', 'audit-metrics');
    const sessionIssues = (report.issue_counts.chain || 0) + (report.issue_counts.files || 0);
    const ruleIssues = report.issue_counts.rules || 0;
    const rereads = say(count(m.rereads) + (m.rereads === 1 ? ' reread' : ' rereads'), '重读 ' + count(m.rereads) + ' 次');
    const repeated = m.repeated_chars ? say(' · ' + count(m.repeated_chars) + ' repeated chars',
      ' · 重复 ' + count(m.repeated_chars) + ' 字符') : '';
    for (const [name, value, info] of [
      [say('Tool calls', '工具调用'), m.calls, sessionIssues ? say(
        sessionIssues + (sessionIssues === 1 ? ' session alert' : ' session alerts'),
        '会话待核查 ' + sessionIssues + ' 项') : status(report.session_status)],
      [say('Reads', '文件读取'), m.reads, rereads + repeated],
      [say('Paths touched', '涉及文件'), m.paths, say(m.writes + (m.writes === 1 ? ' write' : ' writes'), '写入 ' + m.writes + ' 次')],
      ['AGENTS.md', m.rule_files, ruleIssues ? say(ruleIssues + (ruleIssues === 1 ? ' rule alert' : ' rule alerts'),
        '规则待核查 ' + ruleIssues + ' 项') : status(report.project_status)],
    ]) {
      const cell = el('div');
      cell.append(el('span', '', name), el('b', '', count(value)), el('small', '', info));
      facts.append(cell);
    }
    section.append(title, hint, facts);
    if (report.omitted) {
      const shown = count(report.findings.length);
      const found = count(report.findings.length + report.omitted);
      section.append(el('p', 'audit-note', say(
        'Showing ' + shown + ' of ' + found + ' observations, with examples from each category.',
        '共 ' + found + ' 条观察，展示其中 ' + shown + ' 条，优先覆盖不同类型。')));
    }
    if (report.partial) section.append(el('p', 'audit-note', say(
      'Some rules could not be scanned fully. Check file sizes, links and permissions.',
      '部分规则未能完整扫描，请核对文件大小、链接和读取权限。')));
    return section;
  }

  function warning(code) {
    return ({
      consent_required: say('Approval expired. Preview the request again.', '授权已过期，请重新预览并确认。'),
      settings_changed: say('Model settings changed. Refresh or reopen Model settings.', '模型设置已更改，请刷新或重新打开模型设置。'),
      unauthorized: say('Check your API key and provider permissions.', '请核对 API Key 和模型访问权限。'),
      key_required: say('Add a key in Model settings.', '请先在模型设置中填写 API Key。'),
      rate_limit: say('The provider rate limit was reached. Try again later.', '模型服务已限流，请稍后重试。'),
      expired: say('This snapshot expired. Refresh the session to try again.', '快照已过期，请刷新当前会话后重试。'),
      unreachable: say('Cannot reach the model. Check the endpoint in Model settings.', '无法连接模型，请在模型设置中检查服务地址。'),
      empty: say('No local models found. Load a chat model first.', '未发现本地模型，请先在本地服务中加载对话模型。'),
      timeout: say('Model timed out. The local checks are still available.', '模型响应超时，本地检查结果已保留。'),
      invalid_response: say('The reply lacked valid evidence references or structured advice. Try a different model.',
        '模型返回的证据编号或建议格式无效，请重试或更换模型。'),
      busy: say('A review is already running. Try again shortly.', '已有分析正在运行，请稍后再试。'),
      no_evidence: say('No tool or rule evidence to review.', '没有可供分析的工具调用或项目规则。'),
    })[code] || say('Check the model and endpoint. Local findings are preserved.', '请检查模型和服务地址。本地诊断结果已保留。');
  }

  function refreshControls() {
    if (view !== 'diagnosis') return;
    $('#ai-controls')?.replaceWith(controls(summary.context));
  }

  function configure() {
    // Preserve the current finding and any selected project files across a save.
    state.request?.abort();
    state = {filter: state.filter, open: state.open, focus: state.focus,
      model: summary.ai.model, models: [], answers: {}};
    refreshControls();
    $('#project-review')?.dispatchEvent(new Event('modelchange'));
  }

  async function modelAction(ai, operation, options, signal) {
    const params = {ticket: ai.ticket, revision: ai.revision, lang, ...options};
    async function post(action, body) {
      const response = await fetch('/api/ai/' + action, {
        method: 'POST', signal, headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      return data;
    }
    if (operation === 'review' && ai.cloud) {
      const preview = await post('consent', params);
      if (signal?.aborted) return null;
      const approved = await ModelSettings.authorize(preview);
      params.grant = preview.grant;
      if (!approved || signal?.aborted) {
        await post('cancel', params).catch(() => {});
        return null;
      }
      params.authorized = true;
    }
    return post(operation, params);
  }

  async function run(operation) {
    if (state.request) return;
    const current = state, language = lang;
    const controller = current.request = new AbortController();
    current.error = current.copied = current.manual = '';
    current.operation = operation;
    refreshControls();
    try {
      const params = {model: current.model, focus: current.focus};
      if (operation === 'review' && !summary.ai.cloud && current.includeRules) params.rules_key = current.preview.rules_key;
      const data = await modelAction(summary.ai, operation, params, controller.signal);
      if (!data || current !== state) return;
      if (operation === 'preview') {
        current.preview = data;
        current.showPreview = true;
      } else if (operation === 'models') {
        if (!data.models.length) throw new Error('empty');
        current.models = data.models;
        current.model = data.models[0];
      } else if (operation === 'prompt') {
        try {
          await navigator.clipboard.writeText(data.prompt);
          current.copied = language;
        } catch {
          current.manual = data.prompt;
        }
      } else {
        current.answers[language] = data;
      }
    } catch (err) {
      if (!controller.signal.aborted) current.error = err.message;
    } finally {
      if (current === state) {
        current.request = null;
        refreshControls();
      }
    }
  }

  function modelNotes(answer, report) {
    const response = el('div', 'model-notes');
    response.append(el('h3', '', say('Model suggestions · Verify before applying',
      '模型建议 · 请核对后再采用')), el('small', '', answer.model + (answer.included_rules
      ? say(' · Includes rule excerpts', ' · 已附带规则原文') : '')));
    for (const item of answer.advice) {
      const block = el('article', 'model-note');
      const evidence = report.findings.find(f => f.id === item.id);
      const ref = item.rule;
      const title = ref ? Review.shortPath(ref.file, 44) + ':' + ref.line :
        evidence ? evidence.text[lang].title : say('Overview', '整体概览');
      const jump = button('evidence-ref', () => {
        if (ref) {
          state.showPreview = true;
          refreshControls();
          const sample = document.getElementById('sample-' + item.id);
          sample?.focus({preventScroll: true});
          sample?.scrollIntoView({block: 'center'});
          return;
        }
        state.filter = 'all';
        if (evidence) state.open.add(evidence.id);
        renderList(report);
        const target = document.getElementById(evidence ? 'audit-' + item.id : 'diagnosis');
        target.focus({preventScroll: true});
        target.scrollIntoView({block: 'center'});
      }, icon('external'), item.id + ' · ' + title);
      block.append(jump);
      for (const [name, value] of [[say('Reason', '判断'), item.reason], [say('Change', '建议'), item.change],
        [say('Verify', '复验'), item.verify]]) {
        const line = el('p');
        line.append(el('b', '', name), el('span', '', value));
        block.append(line);
      }
      response.append(block);
    }
    return response;
  }

  function resetAdvice() {
    state.answers = {};
    state.error = state.copied = state.manual = '';
    refreshControls();
  }

  function rulePreview() {
    const container = el('div', 'model-samples');
    const toggle = button('quiet', () => {
      if (!state.preview) return run('preview');
      state.showPreview = !state.showPreview;
      refreshControls();
    }, icon('rules'), state.showPreview ? say('Hide preview', '收起原文预览') :
      say('Preview AGENTS.md excerpts', '预览 AGENTS.md 片段'));
    toggle.id = 'ai-preview';
    toggle.disabled = Boolean(state.request);
    toggle.setAttribute('aria-expanded', Boolean(state.showPreview));
    container.append(toggle);
    if (state.showPreview) {
      container.append(el('p', '', say(
        'These original lines may include sensitive text. Review them before sharing with the selected local model. The copied prompt always excludes them.',
        '以下原文可能含有敏感信息。请先核对，再决定是否交给选中的本地模型。复制的提示词始终不含原文。')));
      const box = el('div', 'sample-lines');
      for (const line of state.preview.samples) {
        const row = el('div', 'rule-evidence');
        row.tabIndex = -1;
        row.id = 'sample-' + line.id;
        row.append(el('b', '', line.id), el('span', '', line.file + ':' + line.line + ' · ' + line.text));
        box.append(row);
      }
      container.append(box);
    }
    if (state.showPreview || state.includeRules) {
      const consent = el('label');
      const input = el('input');
      input.id = 'ai-include';
      input.type = 'checkbox';
      input.checked = Boolean(state.includeRules);
      input.disabled = Boolean(state.request);
      input.onchange = () => {
        state.includeRules = input.checked;
        resetAdvice();
        $('#ai-include')?.focus({preventScroll: true});
      };
      consent.append(input, say('Include the previewed lines in local AI review', '本地 AI 分析时附带这些原文'));
      container.append(consent);
    }
    return container;
  }

  function controls(report) {
    const group = el('section', 'ai-controls');
    group.id = 'ai-controls';
    group.setAttribute('aria-live', 'polite');
    const row = el('div', 'model-actions');
    const waiting = Boolean(state.request);
    const selected = Boolean(state.model);
    const answer = state.answers[lang];
    const start = button('primary', () => run(selected ? 'review' : 'models'), icon('assistant'),
      waiting && state.operation !== 'prompt' ? say('Working…', '处理中…') :
        summary.ai.cloud ? say('Preview cloud review', '预览云端分析') :
        !selected ? say('Find local models', '连接本地模型') :
          answer ? say('Analyze again', '重新分析') : say('Run AI review', '开始 AI 分析'));
    start.id = 'ai-run';
    const copyPrompt = button('quiet', () => run('prompt'), icon(state.copied === lang ? 'check' : 'copy'),
      state.copied === lang ? say('Copied', '已复制') : say('Copy redacted prompt', '复制脱敏提示词'));
    copyPrompt.id = 'ai-copy';
    start.disabled = copyPrompt.disabled = waiting || (!report.metrics.calls && !report.metrics.rule_files);
    if (report.findings.length > 1) {
      const focus = el('select');
      focus.id = 'ai-focus';
      label(focus, say('Evidence to review', '选择分析范围'));
      focus.append(new Option(say('Full review', '综合分析'), ''));
      for (const item of report.findings) {
        focus.append(new Option(item.id + ' · ' + item.text[lang].title, item.id));
      }
      focus.value = state.focus;
      focus.disabled = waiting;
      focus.onchange = () => {
        state.focus = focus.value;
        resetAdvice();
        $('#ai-focus').focus({preventScroll: true});
      };
      row.append(focus);
    }
    if (state.models.length) {
      const select = el('select');
      select.id = 'ai-model';
      label(select, say('Choose a local model', '选择本地模型'));
      for (const model of state.models) select.append(new Option(model, model));
      select.value = state.model;
      select.disabled = waiting;
      select.onchange = () => {
        state.model = select.value;
        state.includeRules = false;
        resetAdvice();
        $('#ai-model').focus({preventScroll: true});
      };
      row.append(select);
    }
    row.append(start, copyPrompt);
    const note = el('div', 'model-info');
    const where = (summary.ai.cloud ? say('Cloud · ', '云端 · ') : '') + (state.model || summary.ai.endpoint);
    note.append(icon('lock'), el('span', '', where + ' · ' +
      (state.includeRules ? say('Rule excerpts included', '将附带规则原文') :
        say('Anonymous evidence only', '仅使用脱敏证据'))));
    const details = el('details', 'model-privacy');
    const toggle = el('summary');
    toggle.append(note);
    details.append(toggle, el('p', '', summary.ai.cloud ? say(
      'Preview the exact request each time. Only anonymized evidence is shared after approval. Rule excerpts stay local.',
      '每次分析前可查看完整请求，确认后仅发送脱敏证据。规则原文留在本机。') : say(
      'Only counters, sampled actions and anonymous evidence go to the local model by default. Rule excerpts require a separate opt-in. Use a trusted server.',
      '默认仅把统计、操作样本和匿名证据交给本地模型。规则原文需单独勾选。请使用可信的本地服务。')),
      el('code', '', summary.ai.endpoint),
      button('link', () => ModelSettings.open(), say('Model settings', '模型设置')));
    group.append(row, details);
    if (report.findings.length > 8 && !state.focus) group.append(el('p', 'audit-scope', say(
      'Full review samples up to eight findings. Choose a specific ID to examine it directly.',
      '综合分析最多选取八项发现。可通过上方列表选定其他编号单独分析。')));
    if (summary.ai.sample_count && !summary.ai.cloud) group.append(rulePreview());
    if (state.error) {
      const alert = el('p', 'model-error', warning(state.error));
      alert.setAttribute('role', 'alert');
      group.append(alert);
    }
    if (state.manual) {
      const text = el('textarea', 'model-prompt');
      text.readOnly = true;
      text.value = state.manual;
      label(text, say('Select and copy the review prompt', '选中并复制分析提示词'));
      group.append(text);
      requestAnimationFrame(() => text.select());
    }
    if (answer) group.append(modelNotes(answer, report));
    return group;
  }

  function finding(item, steps) {
    const {severity, id, text, area} = item;
    const block = el('details', 'audit-item ' + severity);
    block.id = 'audit-' + id;
    block.tabIndex = -1;
    block.open = state.open.has(id);
    block.ontoggle = () => {
      if (!block.isConnected) return;
      if (block.open) state.open.add(id);
      else state.open.delete(id);
      updateExpand();
    };
    const header = el('summary', 'audit-heading');
    const name = el('h3');
    const rule = item.rules[0];
    const sample = item.path || (rule ? rule.file + ':' + rule.line : '');
    const context = [id, labelFor(area), sample && Review.shortPath(sample, 42)].filter(Boolean).join(' · ');
    name.append(el('small', 'audit-index', context), el('span', '', text[lang].title));
    header.append(icon(({high: 'fail', medium: 'flag', positive: 'check', info: 'info'})[severity]),
      name, el('b', 'review-badge ' + severity, ({
      high: say('Priority', '优先检查'), medium: say('Review', '待核查'),
      info: say('Note', '提示'), positive: say('Keep', '建议保留'),
    })[severity]), icon('down'));
    block.append(header, el('p', 'audit-observation', text[lang].observation));
    const command = item.code === 'failed_retry' && steps.get(item.indices[0]);
    if (command || item.path) {
      const detail = command ? subject(command) : item.path;
      const code = el('code', 'audit-path', command ? detail.slice(0, 140) : Review.shortPath(detail, 84));
      code.title = detail;
      block.append(code);
    }
    const refs = el('div', 'audit-refs');
    for (const rule of item.rules) {
      const link = button('evidence-ref', () => showRule(rule), icon('rules'),
        Review.shortPath(rule.file, 44) + ':' + rule.line);
      link.title = rule.file + ':' + rule.line;
      refs.append(link);
    }
    for (const i of item.indices) {
      const step = steps.get(i);
      if (!step) continue;
      const ref = button('evidence-ref', () => jumpTo(step),
        icon(step.failed || step.result?.failed ? 'fail' : iconFor(step)), '#' + (i + 1) + ' ' + t(step.event.kind));
      ref.dataset.record = i + 1;
      if (step.instant != null) ref.append(timestamp(step));
      ref.title = when(step) + ' · ' + subject(step);
      linkStep(ref, i);
      refs.append(ref);
    }
    const action = el('p', 'audit-action');
    action.append(el('b', '', say('Next step', '建议')), el('span', '', text[lang].action));
    block.append(refs, action);
    return block;
  }

  function updateExpand() {
    const toggle = $('#audit-expand');
    if (!toggle) return;
    const allOpen = !$('#audit-list .audit-item:not([open])');
    toggle.textContent = allOpen ? t('collapseAll') : say('Expand all', '全部展开');
    toggle.setAttribute('aria-expanded', allOpen);
  }

  function renderList(report) {
    const filters = el('div', 'filters audit-filters');
    const list = $('#audit-list');
    list.replaceChildren(filters);
    for (const area of ['all', 'chain', 'files', 'rules']) {
      const n = report.findings.filter(item => area === 'all' || item.area === area).length;
      const pick = button('', () => {
        state.filter = area;
        const first = report.findings.find(item => area === 'all' || item.area === area);
        if (first) state.open.add(first.id);
        renderList(report);
        list.querySelector('[aria-pressed="true"]').focus({preventScroll: true});
      }, labelFor(area), el('b', '', count(n)));
      pick.setAttribute('aria-pressed', area === state.filter);
      filters.append(pick);
    }
    const selected = report.findings.filter(item => state.filter === 'all' || item.area === state.filter);
    if (selected.length > 1) {
      const toggle = button('quiet', () => {
        const expand = Boolean($('#audit-list .audit-item:not([open])'));
        for (const card of $$('#audit-list .audit-item')) {
          card.open = expand;
          const id = card.id.slice('audit-'.length);
          if (expand) state.open.add(id);
          else state.open.delete(id);
        }
        updateExpand();
      });
      toggle.id = 'audit-expand';
      filters.append(toggle);
    }
    if (!selected.length) {
      const empty = el('p', 'audit-empty', say(
        'No matching signals in the available evidence. This does not establish that the task succeeded.',
        '现有证据没有触发这类检查，任务是否完成仍需核对结果。'));
      list.append(empty);
    }
    const steps = new Map(review.steps.map(s => [s.index, s]));
    for (const item of selected) list.append(finding(item, steps));
    updateExpand();
  }

  function render() {
    const container = $('#diagnosis'), report = summary.context;
    container.tabIndex = -1;
    if (!report || !summary.ai) {
      container.replaceChildren(el('p', 'empty', say('Restart Agent Lens to enable context review.',
        '请重启 Agent Lens 服务以启用上下文分析。')));
      return;
    }
    const list = el('div');
    list.id = 'audit-list';
    container.replaceChildren(overview(report), controls(report), projectReview(), list);
    renderList(report);
  }

  return {reset, render, configure, modelAction, warning};
})();
