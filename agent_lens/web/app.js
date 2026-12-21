'use strict';

const $ = selector => document.querySelector(selector);
const $$ = selector => [...document.querySelectorAll(selector)];
const pageSize = 60;
const marksByStep = new Map();
let lang = localStorage.getItem('agent-lens-lang') === 'zh' ? 'zh' : 'en';
const url = new URL(location.href);
const requestedLang = url.searchParams.get('lang');
if (['zh', 'zh-CN', 'en'].includes(requestedLang)) {
  lang = requestedLang === 'en' ? 'en' : 'zh';
  localStorage.setItem('agent-lens-lang', lang);
  url.searchParams.delete('lang');
  history.replaceState(null, '', url);
}
let dark = localStorage.getItem('agent-lens-theme') === 'dark';
let review = Review.build([], {}), summary = {};
let view = 'timeline', filter = 'actions', scope = null, page = 0, expanded = null;
let cursor = 0, playing = false, timer, request, tipTimer, seekPosition = null;
let traceLoaded = false;
const t = key => Object.hasOwn(UI.labels, key) ? UI.labels[key][lang === 'zh' ? 1 : 0] : key;
const count = n => Number(n).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US');
const total = () => review.rows.length;
const isFull = () => cursor === total();
const text = (selector, value) => { $(selector).textContent = value; };
const toolName = e => e.tool || e.name || '';
const iconFor = s => s.failed ? 'fail' : s.event.metadata?.record_role === 'task_complete' ? 'assistant' : ({
  assistant: 'assistant', prompt: 'prompt', tool_result: 'result', error: 'fail',
})[s.event.kind] || s.lane;
const laneOrder = ['messages', 'reads', 'writes', 'commands', 'tools', 'errors', 'system'];
const harness = {codex: 'Codex', claude_code: 'Claude Code', antigravity: 'Antigravity', cursor: 'Cursor', cline: 'Cline', opencode: 'OpenCode'};

// Trace content is always inserted as text, never as HTML or a URL.
function el(tag, cls = '', value) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value != null) node.textContent = String(value);
  return node;
}

function icon(name) {
  const node = el('i');
  node.innerHTML = UI.icon(name);
  return node;
}

function label(node, value) {
  node.title = value;
  node.setAttribute('aria-label', value);
}

function button(cls, action, ...children) {
  const node = el('button', cls);
  node.append(...children);
  node.addEventListener('click', action);
  return node;
}

function duration(ms) {
  if (ms < 1000) return Math.round(ms) + ' ms';
  if (ms < 60000) return +(ms / 1000).toFixed(2) + ' s';
  return clock(ms);
}

function clock(ms) {
  const seconds = Math.floor(ms / 1000);
  const parts = [Math.floor(seconds / 60) % 60, seconds % 60];
  if (seconds >= 3600) parts.unshift(Math.floor(seconds / 3600));
  return parts.map(n => String(n).padStart(2, '0')).join(':');
}

function when(step) {
  if (review.timed && review.duration < 1000) return duration(step.offset);
  return review.timed ? clock(step.offset) : '#' + (step.index + 1);
}

function subject(step) {
  const e = step.event;
  if (step.system) {
    if (step.duplicate) return t('duplicate');
    if (e.name === 'Unparsed line') return t('unparsed');
    if (e.metadata?.role === 'developer') return t('developer');
    if (e.metadata?.role === 'system' || e.metadata?.cursor_role === 'system') return t('setup');
    const role = e.metadata?.record_role;
    if (role && UI.labels[role] && role !== 'message') return t(role);
    if (e.kind === 'prompt' || e.kind === 'assistant') return t('setup');
    return e.name?.replaceAll('_', ' ') || t('system');
  }
  if (e.metadata?.record_role === 'task_complete') return step.text || t('task_complete');
  return step.text || t(e.kind);
}

function translate() {
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  document.title = 'Agent Lens · ' + t('title');
  $$('[data-t]').forEach(n => { n.textContent = t(n.dataset.t); });
  $$('[data-label]').forEach(n => label(n, t(n.dataset.label)));
  text('#lang-toggle span', lang === 'zh' ? 'English' : '简体中文');
  $('#search').placeholder = t('search');
}

function theme() {
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  $('#theme').replaceChildren(icon(dark ? 'sun' : 'moon'));
  $('#theme').setAttribute('aria-pressed', dark);
}

function dialog(kind) {
  text('#dialog-title', t(kind));
  const body = $('#help-body');
  if (kind === 'about') {
    const code = el('pre', '', 'git clone https://github.com/wind127/agent-lens\ncd agent-lens\npython -m agent_lens serve');
    const copy = button('quiet', async () => {
      try {
        await navigator.clipboard.writeText(code.textContent);
        copy.replaceChildren(icon('check'), t('copied'));
      } catch {
        window.getSelection().selectAllChildren(code);
      }
    }, icon('copy'), t('copy'));
    const head = el('div', 'card-head');
    head.append(el('b', '', t('setupTitle')), copy);
    body.replaceChildren(el('p', '', t('overview')), head, code, el('p', '', t('privateNote')));
  } else {
    body.replaceChildren(el('p', '', t('scoring')), el('p', '', t('scoreNote')));
  }
  $('#help').showModal();
}

function header() {
  const sources = [...new Set(review.rows.map(r => Object.hasOwn(harness, r.source) && harness[r.source]).filter(Boolean))];
  const demo = summary.trace?.demo ?? (review.rows[0]?.session_id === 'demo' && review.rows[0]?.source === 'demo');
  text('#source', demo ? t('demo') : sources.length === 1 ? sources[0] : t('local'));
  text('#trace-name', summary.trace?.name || t('trace'));
  $('#trace-name').title = $('#trace-name').textContent;
  text('#duration', review.timed ? duration(review.duration) : t('untimed'));
  text('#event-count', count(total()) + ' ' + t(total() === 1 ? 'event' : 'events'));
  const paired = total() - review.steps.length - review.system.length;
  $('#event-count').title = [t('steps') + ' ' + count(review.steps.length), t('paired') + ' ' + count(paired),
    t('system') + ' ' + count(review.system.length)].join(' · ');
  $('#token-stat').hidden = !summary.tokens;
  text('#tokens', count(summary.tokens) + ' ' + t('tokens'));
}

function overview() {
  const hasSteps = review.steps.length > 0;
  const score = hasSteps ? summary.rationality_score : null;
  const repeated = review.steps.filter(s => s.repeat);
  const failed = Review.select(review, total(), 'failed');
  text('#score-value', score ?? '—');
  $('#arc').setAttribute('stroke-dasharray', (score || 0) + ' 100');
  $('.dial').dataset.state = score == null ? 'empty' : score >= 80 ? 'good' : score >= 60 ? 'warn' : 'bad';
  text('#success-ratio', hasSteps ? +(summary.success_ratio * 100).toFixed(1) + '%' : '—');
  text('#file-count', count(summary.files.length));
  text('#tool-count', count(summary.tools.reduce((n, tool) => n + tool.count, 0)));
  text('#failures', count(failed.length));
  text('#repeated-reads', count(repeated.length));
  $('.signals [data-filter="failed"]').disabled = !failed.length;
  $('.signals [data-filter="repeat"]').disabled = !repeated.length;

  const findings = $('#findings');
  findings.replaceChildren();
  function finding(s, type, name, detail) {
    const copy = el('span', 'finding-text');
    copy.append(el('strong', '', name), el('span', 'clamp', detail));
    const jump = button('finding ' + type, () => jumpTo(s), icon(type), copy, icon('right'));
    findings.append(jump);
  }
  for (const item of failed.slice(0, 2)) {
    const s = Review.visible(item, total());
    const msg = Review.resultPreview(s.output, true);
    finding(s, 'fail', t(s.event.kind === 'shell' ? 'failedCommand' : 'failedStep'), msg || subject(s));
  }
  if (repeated.length) {
    const s = repeated[0];
    finding(s, 'repeat', t('reread'), Review.shortPath(s.event.path, 38) + ' · ' + review.reads.get(s.event.path) + ' ' + t('times'));
  }
  if (!findings.childElementCount) {
    const ok = el('div', 'clear-state');
    ok.append(icon(hasSteps ? 'check' : 'info'), el('span', '', t(hasSteps ? 'clean' : total() ? 'systemOnly' : 'empty')));
    findings.append(ok);
  }
  toolList(false);
  pathList();
}

function pathList() {
  const paths = $('#path-list');
  paths.replaceChildren();
  $('.paths').hidden = !summary.files.length;
  for (const file of summary.files.slice(0, 3)) {
    const link = button('path-link', () => {
      fullRun();
      narrow('file', file.path);
    }, el('span', 'cut', Review.shortPath(file.path, 24)));
    link.title = file.path;
    // A path in a shell command is a mention, not proof the file was read.
    const other = file.count - file.reads - file.writes;
    for (const [key, n] of [['read', file.reads], ['write', file.writes], ['mention', other]]) {
      if (n) link.append(el('span', 'path-' + key, t(key) + ' ×' + count(n)));
    }
    paths.append(link);
  }
}

function toolList(showMore) {
  const container = $('#tool-list');
  container.replaceChildren();
  const tools = summary.tools;
  if (!tools.length) container.append(el('p', 'muted', t('noTools')));
  const kinds = new Map(review.steps.map(s => [toolName(s.event), s.lane]));
  tools.slice(0, showMore ? tools.length : 6).forEach(({name, count: n}) => {
    const meter = el('span', 'meter');
    const bar = el('span');
    bar.style.width = (n / tools[0].count * 100) + '%';
    meter.append(bar);
    const row = button('tool-row', () => narrow('tool', name), el('span', 'cut', name), meter, el('b', '', count(n)));
    row.dataset.lane = kinds.get(name) || 'tools';
    row.title = name;
    container.append(row);
  });
  if (tools.length > 6) container.append(button('link', () => toolList(!showMore), t(showMore ? 'less' : 'more')));
}

function hideTip() {
  clearTimeout(tipTimer);
  $('#tip').hidden = true;
}

function highlightStep(index) {
  $('#lanes .linked')?.classList.remove('linked');
  marksByStep.get(index)?.classList.add('linked');
}

function linkStep(node, index) {
  for (const type of ['pointerenter', 'focus']) node.addEventListener(type, () => highlightStep(index));
  for (const type of ['pointerleave', 'blur']) node.addEventListener(type, () => highlightStep(expanded));
}

function showTip(mark, step, size) {
  const tip = $('#tip');
  hideTip();
  tip.replaceChildren(el('b', '', when(step) + '  ' + t(step.event.kind) + (size > 1 ? '  ×' + size : '')),
    el('span', 'clamp', subject(step)));
  tip.hidden = false;
  const rect = $('.activity').getBoundingClientRect(), point = mark.getBoundingClientRect();
  const left = point.left - rect.left + point.width / 2 - tip.offsetWidth / 2;
  tip.style.left = Math.max(6, Math.min(left, rect.width - tip.offsetWidth - 6)) + 'px';
  tip.style.top = Math.max(4, point.top - rect.top - tip.offsetHeight - 7) + 'px';
  tipTimer = setTimeout(hideTip, 5000);
}

function chart() {
  hideTip();
  const box = $('#lanes'), width = $('.scale').clientWidth;
  const tracks = Review.tracks(review, width);
  marksByStep.clear();
  box.replaceChildren();
  const divisions = width < 290 ? 3 : width < 530 ? 4 : 6;
  $('.activity').style.setProperty('--grid', 100 / divisions + '%');
  const ticks = $('#ticks');
  ticks.replaceChildren();
  for (let i = 0; i <= divisions; i++) {
    const elapsed = review.duration * i / divisions;
    const time = review.duration < 60000 ? +(elapsed / 1000).toFixed(2) + 's' : clock(elapsed);
    const step = Math.round((total() - 1) * i / divisions) + 1;
    const showStep = !i || total() > divisions || (i === divisions && total() > 1);
    ticks.append(el('span', '', !total() ? '' : review.timed ? time : showStep ? '#' + step : ''));
  }
  if (!tracks.size) box.append(el('p', 'empty', t('empty')));
  for (const key of laneOrder) {
    const track = tracks.get(key);
    if (!track) continue;
    const lane = el('div', 'lane');
    lane.dataset.lane = key;
    const caption = el('div', 'lane-name');
    caption.append(icon(key === 'errors' ? 'fail' : key), el('span', '', t(key)), el('b', '', count(track.count)));
    const rail = el('div', 'rail');
    for (const [i, {pos, focus, failed, items}] of track.marks.entries()) {
      const mark = button('mark' + (failed ? ' bad' : ''), () => {
        hideTip();
        if (items.length === 1) jumpTo(focus);
        else narrow('group', new Set(items.map(s => s.index)), key);
      });
      mark.style.left = (100 * pos) + '%';
      mark.dataset.index = focus.index;
      for (const item of items) marksByStep.set(item.index, mark);
      const ms = focus.event.duration_ms || focus.result?.event.duration_ms;
      const stop = track.marks[i + 1]?.pos;
      const available = (stop == null ? 1 : stop - 17 / width) - pos;
      const max = Math.min(available * 100, ms / review.duration * 100);
      if (items.length > 1) {
        mark.classList.add('cluster');
        mark.textContent = items.length > 99 ? '99+' : items.length;
      } else if (ms && review.timed && max * width >= 1800 && focus.lane !== 'messages') {
        mark.classList.add('span');
        mark.style.setProperty('--span', max + '%');
      }
      if (failed && items.length === 1) mark.append(icon('close'));
      label(mark, [when(focus), t(key), failed ? t('failed') : '', items.length > 1 ? count(items.length) : subject(focus)].join(' '));
      mark.removeAttribute('title');
      for (const type of ['pointerenter', 'focus']) mark.addEventListener(type, () => showTip(mark, focus, items.length));
      for (const type of ['pointerleave', 'blur']) mark.addEventListener(type, hideTip);
      rail.append(mark);
    }
    lane.append(caption, rail);
    box.append(lane);
  }
  highlightStep(expanded);
  updateControls();
}

function updateControls() {
  const start = $('#replay-play');
  start.replaceChildren(icon(playing ? 'pause' : 'play'), t(playing ? 'pause' : cursor && !isFull() ? 'resume' : 'play'));
  const slider = $('#replay-scrubber');
  const max = review.timed ? review.duration : total();
  const value = seekPosition ?? (review.timed ? review.rows[cursor - 1]?.offset_ms || 0 : cursor);
  slider.max = max;
  slider.value = value;
  slider.step = 1;
  $$('.playback button, .playback select, #replay-scrubber').forEach(n => { n.disabled = !total(); });
  const time = max < 1000 ? duration : clock;
  text('#replay-status', review.timed ? time(value) + ' / ' + time(max) : cursor + ' / ' + max);
  slider.setAttribute('aria-valuetext', $('#replay-status').textContent);
  $('.activity').style.setProperty('--progress', (max ? value / max * 100 : 0) + '%');
  $$('.mark').forEach(mark => {
    mark.classList.toggle('future', Number(mark.dataset.index) >= cursor);
    mark.classList.toggle('now', !isFull() && Number(mark.dataset.index) === cursor - 1);
  });
}

function pause() {
  playing = false;
  clearTimeout(timer);
  updateControls();
}

function changeCursor(next, position = null) {
  seekPosition = position;
  cursor = Math.max(0, Math.min(total(), next));
  if (isFull()) playing = false;
  expanded = null;
  updateControls();
  renderView(true);
}

function nextIndex() {
  const next = review.checkpoints.find(i => i >= cursor);
  return next == null || next === review.checkpoints.at(-1) ? total() : next + 1;
}

function advance() {
  if (!playing) return;
  changeCursor(nextIndex());
  if (playing) schedule();
}

function schedule() {
  clearTimeout(timer);
  const gap = (review.rows[nextIndex() - 1]?.offset_ms || 0) - (seekPosition ?? (review.rows[cursor - 1]?.offset_ms || 0));
  const delay = review.timed ? Math.min(5000, Math.max(140, gap / Number($('#replay-speed').value))) : 450;
  timer = setTimeout(advance, delay);
}

function togglePlayback() {
  if (playing) return pause();
  if (isFull()) cursor = 0;
  if (view === 'agents' || filter !== 'actions' || scope || $('#search').value) {
    clearFilters();
    view = 'timeline';
  }
  playing = true;
  if (!cursor) advance();
  else { updateControls(); schedule(); }
}

function clearFilters() {
  filter = review.steps.length ? 'actions' : 'system';
  scope = null;
  page = 0;
  expanded = null;
  $('#search').value = '';
}

function fullRun() {
  cursor = total();
  seekPosition = null;
  updateControls();
}

function setView(key) {
  view = key;
  page = 0;
  expanded = null;
  if (view === 'agents') pause();
  renderView();
}

function scrollToPanel(node) {
  const rect = node.getBoundingClientRect();
  if (rect.top < 0 || rect.top > window.innerHeight - 110) node.scrollIntoView({block: 'center'});
}

function jumpTo(step) {
  pause();
  clearFilters();
  view = 'timeline';
  if (step.system) filter = 'system';
  if (step.index >= cursor || (step.result && step.result.index >= cursor)) {
    fullRun();
  }
  const list = step.system ? review.system : review.steps;
  page = Math.floor(list.findIndex(s => s.index === step.index) / pageSize);
  expanded = step.index;
  renderView();
  const row = $('#events details[open] > summary');
  if (row) {
    row.focus({preventScroll: true});
    const rect = row.getBoundingClientRect(), bounds = $('#events').getBoundingClientRect();
    if (rect.bottom > Math.min(window.innerHeight, bounds.bottom) - 130 || rect.top < Math.max(0, bounds.top)) {
      row.scrollIntoView({block: 'center'});
    }
  }
}

function narrow(type, value, lane) {
  pause();
  clearFilters();
  if (type === 'group' && lane === 'system') filter = 'system';
  scope = {type, value, lane};
  if (type !== 'file') fullRun();
  setView('timeline');
  scrollToPanel($('#explorer'));
}

function chooseFilter(key, full) {
  pause();
  clearFilters();
  if (full) fullRun();
  filter = key;
  setView('timeline');
  if (full) scrollToPanel($('#explorer'));
}

function emptyState(container, found = false) {
  const empty = el('div', 'empty');
  empty.append(icon('search'), el('strong', '', t(found ? 'noMatch' : 'noSteps')));
  if (!isFull()) {
    empty.append(el('span', '', t('waiting')), button('link', () => { pause(); changeCursor(total()); }, t('showAll')));
  }
  if (found) empty.append(button('link', () => { clearFilters(); renderView(); }, t('clear')));
  container.append(empty);
}

function formatted(value) {
  if (typeof value !== 'string') return JSON.stringify(value, null, 2);
  try {
    if (/^\s*[\[{]/.test(value)) return JSON.stringify(JSON.parse(value), null, 2);
  } catch { /* Keep non-JSON text verbatim. */ }
  return value;
}

function rawDisclosure(title, record) {
  const details = el('details', 'raw');
  details.append(el('summary', '', title));
  details.addEventListener('toggle', () => {
    if (details.open && !details.querySelector('pre')) details.append(el('pre', '', formatted(record)));
  });
  return details;
}

function detailPane(s) {
  const pane = el('div', 'detail');
  const e = s.event;
  const facts = el('div', 'facts');
  for (const value of [e.ts, Object.hasOwn(harness, e.source) ? harness[e.source] : '', e.tool, s.ms ? duration(s.ms) : '', Review.shortPath(e.path)]) {
    if (value) facts.append(el('span', '', value));
  }
  pane.append(facts);
  const cmd = e.kind === 'shell' && Review.commandText(e.input);
  for (const [name, value] of [[cmd ? 'shell' : 'input', cmd || e.input], ['output', Review.outputText(s.output)]]) {
    if (value == null || value === '') continue;
    pane.append(el('h3', '', t(name)));
    if (e.kind === 'file_write' && name === 'input' && typeof value.old === 'string' && typeof value.new === 'string') {
      const diff = el('pre', 'diff');
      diff.append(el('span', 'removed', '− ' + value.old), el('span', 'added', '+ ' + value.new));
      pane.append(diff);
    } else {
      pane.append(el('pre', '', formatted(value)));
    }
  }
  pane.append(rawDisclosure(t('raw'), e));
  if (s.result) pane.append(rawDisclosure(t('rawResult'), s.result.event));
  return pane;
}

function rowStatus(s) {
  const flags = el('span', 'flags');
  if (s.repeat) {
    const again = el('span', 'flag repeat');
    again.append(icon('repeat'), t('rereadFlag'));
    flags.append(again);
  }
  let state = '';
  if (s.failed) state = 'failed';
  else if (/^(?:pending|running|started)$/.test(s.status)) state = 'running';
  else if (['shell', 'file_write', 'tool_call', 'subagent', 'file_read'].includes(s.event.kind) &&
      /^(?:ok|success|succeeded|completed|done)$/i.test(s.status)) state = 'ok';
  if (state) {
    const flag = el('span', 'flag ' + state);
    flag.append(icon({ok: 'check', failed: 'fail', running: 'clock'}[state]), t(state));
    flags.append(flag);
  }
  return flags;
}

function eventRow(s) {
  const details = el('details', 'event');
  details.dataset.lane = s.lane;
  if (s.failed) details.classList.add('problem');
  if (s.repeat) details.classList.add('reread');
  const head = el('summary', 'row');
  linkStep(head, s.index);
  const action = el('span', 'action');
  const kind = s.event.metadata?.record_role === 'task_complete' ? 'assistant' : s.event.kind;
  action.append(icon(iconFor(s)), el('b', '', t(s.system ? 'system' : kind)));
  const copy = el('span', 'copy');
  const title = el('span', 'subject', subject(s));
  copy.append(title);
  if (s.failed || s.event.kind === 'shell' && s.output) {
    const reason = Review.resultPreview(s.output, s.failed);
    if (reason && reason !== title.textContent && (s.failed || reason.length <= 160)) {
      copy.append(el('span', 'result-line', reason));
    }
  }
  head.append(el('span', 'time', when(s)), action, copy, rowStatus(s),
    el('span', 'time took', s.ms ? duration(s.ms) : ''), icon('right'));
  details.append(head);
  const open = () => {
    if (!details.querySelector('.detail')) details.append(detailPane(s));
  };
  if (expanded === s.index) { details.open = true; open(); }
  details.addEventListener('toggle', () => {
    if (!details.isConnected) return;
    if (details.open) { open(); expanded = s.index; if (playing) pause(); }
    else if (expanded === s.index) expanded = null;
    highlightStep(expanded);
  });
  return details;
}

function paginate(items, follow) {
  const lastPage = Math.max(0, Math.ceil(items.length / pageSize) - 1);
  page = follow ? lastPage : Math.min(page, lastPage);
  const first = page * pageSize;
  $('#pagination').hidden = items.length <= pageSize;
  text('#page-info', count(first + 1) + '–' + count(Math.min(first + pageSize, items.length)) + ' / ' + count(items.length));
  $('#prev').disabled = page <= 0;
  $('#next').disabled = first + pageSize >= items.length;
  return items.slice(first, first + pageSize);
}

function timeline(follow) {
  const counts = {actions: 0, failed: 0, repeat: 0, system: 0};
  for (const s of review.steps) {
    if (s.index >= cursor) break;
    counts.actions++;
    if (s.failed || (s.result?.failed && s.result.index < cursor)) counts.failed++;
    if (s.repeat) counts.repeat++;
  }
  counts.system = review.system.filter(s => s.index < cursor).length;
  for (const btn of $$('.filters button')) {
    const key = btn.dataset.filter;
    btn.querySelector('b').textContent = count(counts[key]);
    btn.setAttribute('aria-pressed', key === filter);
    btn.hidden = key === 'system' && !review.system.length;
  }
  const narrowed = $('#narrow');
  narrowed.hidden = !scope;
  if (scope) {
    const value = scope.type === 'group' ? t(scope.lane) + ' × ' + scope.value.size : scope.value;
    const clear = button('quiet', () => { scope = null; page = 0; renderView(); }, icon('close'));
    label(clear, t('clear'));
    narrowed.replaceChildren(el('span', 'cut', value), clear);
  }
  const query = $('#search').value;
  const matches = Review.select(review, cursor, filter, query, scope);
  const container = $('#events');
  const batch = paginate(matches, follow);
  container.classList.toggle('compact-list', batch.length <= 10);
  container.replaceChildren(...batch.map(s => eventRow(Review.visible(s, cursor))));
  if (!matches.length) emptyState(container, Boolean(query || scope || filter !== 'actions'));
  if (follow && batch.length) {
    // Keep only the event list moving, so the controls remain within reach.
    container.scrollTop = container.scrollHeight;
  } else if (!follow) container.scrollTop = 0;
}

function filesView() {
  const files = new Map();
  for (const e of review.rows.slice(0, cursor)) {
    if (!e.path) continue;
    if (!files.has(e.path)) files.set(e.path, {path: e.path, reads: 0, writes: 0, hits: 0});
    const f = files.get(e.path);
    f.hits++;
    if (e.kind === 'file_read') f.reads++;
    if (e.kind === 'file_write') f.writes++;
  }
  const list = [...files.values()].sort((a, b) => b.hits - a.hits);
  const container = $('#files');
  container.scrollTop = 0;
  const head = el('div', 'file-row columns');
  for (const field of ['file', 'readCount', 'writeCount', 'hits']) head.append(el('span', '', t(field)));
  container.replaceChildren(head);
  if (!list.length) container.append(el('p', 'empty', t('noFiles')));
  for (const f of paginate(list)) {
    const row = button('file-row', () => narrow('file', f.path));
    const file = el('span', 'file-name');
    file.append(icon('reads'), el('span', 'clamp', Review.shortPath(f.path)));
    row.title = f.path.slice(0, 512);
    const reads = el('b', f.reads > 1 ? 'multiple' : '', f.reads);
    row.append(file, reads, el('b', '', f.writes), el('b', '', f.hits), icon('right'));
    container.append(row);
  }
}

function flowView(follow) {
  const container = $('#flow');
  const list = Review.select(review, cursor);
  container.replaceChildren();
  if (!list.length) emptyState(container);
  let chain;
  for (const item of paginate(list, follow)) {
    const s = Review.visible(item, cursor);
    if (!chain || s.event.kind === 'prompt') {
      chain = el('div', 'chain');
      container.append(chain);
    }
    const node = button('node', () => jumpTo(s));
    linkStep(node, s.index);
    node.dataset.lane = s.lane;
    if (s.failed) node.classList.add('problem');
    const head = el('span', 'node-title');
    head.append(icon(iconFor(s)), el('b', '', t(s.event.kind)), el('span', 'time', when(s)));
    const title = el('span', 'clamp', subject(s));
    node.append(head, title);
    const flags = rowStatus(s);
    if (flags.childElementCount) node.append(flags);
    chain.append(node);
  }
  fitChains();
  container.scrollTop = follow ? container.scrollHeight : 0;
}

// Each turn reads across a row, then down to the next one. The arrows always
// end at the next real step, even when the last row isn't full.
function fitChains() {
  for (const chain of $$('.chain')) {
    const nodes = [...chain.querySelectorAll('.node')];
    const cols = Math.max(1, Math.min(4, Math.floor((chain.clientWidth - 10) / 200)));
    chain.style.setProperty('--cols', cols);
    nodes.forEach((node, i) => {
      const row = Math.floor(i / cols);
      const column = i % cols;
      node.style.gridRow = row + 1;
      node.style.gridColumn = row % 2 ? cols - column : column + 1;
      const arrow = column === cols - 1 ? 'down' : row % 2 ? 'left' : 'right';
      node.querySelector(':scope > i')?.remove();
      if (i < nodes.length - 1) node.append(icon(arrow));
    });
  }
}

function agentsView() {
  const container = $('#agents');
  container.replaceChildren(el('h2', '', t('rules')));
  if (!summary.agents_md.length) {
    container.append(el('p', 'muted', t('noRules')), el('pre', '', 'python -m agent_lens serve --project path/to/repo'));
    return;
  }
  container.append(el('p', 'muted', t('projectHint')));
  const files = [...summary.agents_md].sort((a, b) => b.bytes - a.bytes);
  for (const file of paginate(files)) {
    const item = el('div', 'rule');
    const name = el('h3');
    name.append(icon('rules'), el('span', '', Review.shortPath(file.path, 92)));
    name.title = file.path;
    const metrics = el('div', 'metrics');
    for (const key of ['lines', 'bytes', 'headings', 'bullets', 'focus']) {
      const metric = el('div');
      metric.append(el('span', '', t(key)), el('b', '', key === 'focus' ? +file.score.toFixed(1) + '/100' : count(file[key])));
      metrics.append(metric);
    }
    item.append(name, metrics);
    if (file.lines > 120 || file.bytes > 16000) item.append(el('p', 'multiple', t('large')));
    container.append(item);
  }
}

function renderView(follow = false) {
  $('#pagination').hidden = true;
  highlightStep(expanded);
  for (const tab of $$('[data-view]')) {
    const name = tab.dataset.view;
    tab.id = 'tab-' + name;
    tab.setAttribute('aria-controls', name);
    tab.setAttribute('aria-selected', name === view);
    tab.tabIndex = name === view ? 0 : -1;
    const panel = $('#' + name);
    panel.hidden = name !== view;
    panel.setAttribute('aria-labelledby', tab.id);
  }
  ({timeline, files: filesView, flow: flowView, agents: agentsView})[view](follow);
}

function render() {
  header();
  overview();
  chart();
  renderView();
}

function init(rows, data) {
  review = Review.build(rows, data);
  summary = data;
  traceLoaded = true;
  view = 'timeline';
  cursor = total();
  seekPosition = null;
  // Release hidden panes and listeners referring to a previously opened trace.
  for (const node of $$('#files, #flow, #agents, #tip, #narrow')) node.replaceChildren();
  clearFilters();
  $('#review').hidden = false;
  render();
}

async function load(file) {
  request?.abort();
  const controller = request = new AbortController();
  const signal = controller.signal;
  pause();
  hideTip();
  $('#loading').hidden = false;
  $('#notice').hidden = true;
  try {
    if (file) {
      if (file.size > 64 * 1024 * 1024) throw new Error('tooLarge');
      const response = await fetch('/api/open?name=' + encodeURIComponent(file.name), {
        method: 'POST', signal, body: file, headers: {'Content-Type': 'application/octet-stream'},
      });
      if (!response.ok) throw new Error(({413: 'tooLarge', 501: 'restart', 404: 'restart'})[response.status] || 'fileError');
      const {summary: data, replay} = await response.json();
      if (!signal.aborted) init(replay, data);
    } else {
      const [rows, data] = await Promise.all(['/api/replay', '/api/summary'].map(async path => {
        const response = await fetch(path, {signal});
        if (!response.ok) throw new Error('loadError');
        return response.json();
      }));
      if (!signal.aborted) init(rows, data);
    }
  } catch (err) {
    if (signal.aborted) return;
    const notice = $('#notice');
    notice.dataset.t = UI.labels[err.message] ? err.message : 'loadError';
    notice.textContent = t(notice.dataset.t);
    notice.hidden = false;
  } finally {
    if (!signal.aborted) $('#loading').hidden = true;
  }
}

$$('[data-icon]').forEach(node => node.replaceWith(icon(node.dataset.icon)));
$('#about').onclick = () => dialog('about');
$('#all-files').onclick = () => {
  pause();
  fullRun();
  setView('files');
  scrollToPanel($('#explorer'));
};
$('#score-info').onclick = () => dialog('scoreInfo');
$('#theme').onclick = () => {
  dark = !dark;
  localStorage.setItem('agent-lens-theme', dark ? 'dark' : 'light');
  theme();
};
$('#lang-toggle').onclick = () => {
  lang = lang === 'zh' ? 'en' : 'zh';
  localStorage.setItem('agent-lens-lang', lang);
  translate();
  if (traceLoaded) render();
};
$('#open').onclick = () => $('#file-input').click();
$('#file-input').onchange = event => {
  const file = event.target.files[0];
  if (file) load(file);
  event.target.value = '';
};
window.addEventListener('dragover', event => {
  if (!event.dataTransfer.types.includes('Files')) return;
  event.preventDefault();
  $('#drop').hidden = false;
});
window.addEventListener('dragleave', event => { if (!event.relatedTarget) $('#drop').hidden = true; });
window.addEventListener('drop', event => {
  event.preventDefault();
  $('#drop').hidden = true;
  if (event.dataTransfer.files.length) load(event.dataTransfer.files[0]);
});
$('#replay-play').onclick = togglePlayback;
$('#replay-step').onclick = () => {
  pause();
  if (isFull()) cursor = 0;
  if (view === 'agents' || filter !== 'actions' || scope || $('#search').value) { view = 'timeline'; clearFilters(); }
  changeCursor(nextIndex());
};
$('#replay-reset').onclick = () => { pause(); view = 'timeline'; clearFilters(); changeCursor(0); };
$('#replay-speed').onchange = () => { if (playing) schedule(); };
$('#replay-scrubber').oninput = event => {
  const position = Number(event.target.value);
  pause();
  const next = review.timed ? review.rows.findIndex(r => r.offset_ms > position) : position;
  if (view === 'agents') view = 'timeline';
  changeCursor(!position ? 0 : next < 0 ? total() : next, position);
};
$('#replay-scrubber').onkeydown = event => {
  if (!['ArrowRight', 'ArrowUp', 'ArrowDown', 'ArrowLeft'].includes(event.key)) return;
  event.preventDefault();
  pause();
  if (view === 'agents') view = 'timeline';
  if (['ArrowRight', 'ArrowUp'].includes(event.key)) changeCursor(nextIndex());
  else {
    const prior = review.checkpoints.filter(i => i + 1 < cursor && i !== review.checkpoints.at(-1));
    changeCursor((prior.at(-1) ?? -1) + 1);
  }
};
$$('[data-view]').forEach((tab, i, tabs) => {
  tab.onclick = () => setView(tab.dataset.view);
  tab.onkeydown = event => {
    const index = {ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1}[event.key];
    if (index == null) return;
    event.preventDefault();
    const other = tabs[(index + tabs.length) % tabs.length];
    other.click();
    other.focus();
  };
});
$$('[data-filter]').forEach(btn => {
  btn.onclick = () => chooseFilter(btn.dataset.filter, !!btn.closest('.signals'));
});
$('#search').oninput = () => { pause(); page = 0; expanded = null; renderView(); };
for (const [id, delta] of [['prev', -1], ['next', 1]]) {
  $('#' + id).onclick = () => {
    pause();
    page += delta;
    expanded = null;
    renderView();
    $('#explorer').scrollIntoView({block: 'start'});
  };
}

let trackWidth = 0;
new ResizeObserver(([entry]) => {
  const width = Math.round(entry.contentRect.width);
  if (traceLoaded && width && width !== trackWidth) {
    trackWidth = width;
    chart();
    if (view === 'flow') fitChains();
  }
}).observe($('.scale'));
translate();
theme();
load();
