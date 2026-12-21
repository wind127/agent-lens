const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
let events = [], replayEvents = [], summary = {};
let replayIndex = 0, replayActive = false, replayPlaying = false, replayTimer = null;
let currentLang = localStorage.getItem('agent-lens-lang') || 'en';

const translations = {
  en: {
    privacy: 'Only on your machine', open_jsonl: 'Open JSONL',
    'hero.eyebrow': 'MISSION CONTROL FOR CODING AGENTS',
    'hero.title': 'Stop guessing.<br><em>See the evidence.</em>',
    'hero.lede': 'Turn Codex, Claude Code and Antigravity from a black box into an auditable evidence trail. See the tools, files, failures and context pressure at a glance.',
    'hero.inspect': 'Inspect this run', 'hero.deploy': 'One-line deploy prompt',
    'signal.score': 'reasoning score', 'signal.events': 'evidence events', 'signal.files': 'files touched',
    'about.eyebrow': 'ABOUT AGENT LENS', 'about.title': 'A review surface for people who own the outcome.',
    'about.body': 'Agent Lens is a local-first visual debugger for coding agents. It turns session transcripts into a shared language for evidence, review and iteration, so you can improve an agent run without trusting a polished final message.',
    'about.note': 'Built for developers, maintainers of AGENTS.md and teams evaluating agent workflows.',
    'why.eyebrow': 'WHY THIS EXISTS', 'why.title': 'Your agent is busy.<br>Did it do the right thing?',
    'why.body': 'Terminal scrollback cannot answer three important questions. What did it read, why did it repeat itself and are your rules files eating the context window?',
    'pain.blackbox.title': 'Black-box execution', 'pain.blackbox.body': 'You see “done” without the actual tool arguments, file paths or failure reasons.',
    'pain.context.title': 'Context inflation', 'pain.context.body': 'AGENTS.md grows, repeated reads hide in the noise and retries quietly raise the cost.',
    'pain.eval.title': 'Evidence-free evaluation', 'pain.eval.body': 'Without one event shape, you cannot tell whether an optimization really made the agent better.',
    'dashboard.eyebrow': 'LIVE TRACE / DEMO DATA', 'dashboard.title': 'One run, four views',
    'tab.timeline': 'Timeline', 'tab.flow': 'Flow', 'run_health': 'RUN HEALTH', 'health.success': 'success ratio', 'health.repeated': 'repeated reads', 'health.failures': 'failures', 'top_tools': 'TOP TOOLS', 'event_stream': 'EVENT STREAM',
    'principles.eyebrow': 'DESIGN PRINCIPLES', 'principles.title': 'Make improvement traceable.',
    'principles.local': 'No prompt, tool output or source code leaves your machine. Static UI plus a local Python server.',
    'principles.adapter': 'Normalize first, then add a new agent harness without rewriting the dashboard.',
    'principles.eval': 'Every score points back to evidence and a next action you can verify.',
    'principles.local_label': 'local-first', 'principles.adapter_label': 'adapter-friendly', 'principles.eval_label': 'actionable evals',
    'art.run': 'RUN / demo-session', 'art.evidence': 'evidence, connected', 'art.raw': 'each action keeps its raw input + result', 'art.pressure': 'CONTEXT PRESSURE', 'art.headroom': 'healthy headroom', 'art.tool_calls': 'TOOL CALLS', 'art.file_effects': 'FILE EFFECTS',
    'install.eyebrow': 'ZERO-FRICTION START', 'install.title': 'Two commands to start auditing.', 'install.body': 'Python 3.10+, no database, account or Docker setup.', 'install.terminal': 'TERMINAL', 'copy': 'copy', 'license': 'AGENT LENS · MIT LICENSE',
    footer: 'Built for people who review agent work, not just admire it.',
    'score.healthy': 'Evidence chain is clear and the run looks healthy.', 'score.optimize': 'There are repeated or failed signals worth reviewing.', 'score.fix': 'Start with failures and repeated calls.',
    events: 'events', observed: 'observed', mutated: 'mutated', ok: 'ok', error: 'error', running: 'running',
    'flow.intent': 'intent', 'flow.context': 'context', 'flow.execution': 'execution', 'flow.effect': 'effect', 'flow.feedback': 'feedback', 'flow.result': 'result',
    'flow.note': 'The flow view keeps the raw event count visible so a summary never hides the evidence behind it.',
    'agents.empty.title': 'No AGENTS.md project root supplied', 'agents.empty.body': 'Pass --project path/to/repo to put rule-file size and run evidence in the same view.',
    'agents.focus': 'focus score', 'agents.headings': 'headings', 'agents.bullets': 'bullets', 'flow.evidence': 'EVIDENCE FLOW',
    'replay.play': 'Replay', 'replay.pause': 'Pause', 'replay.step': 'Step', 'replay.reset': 'Reset', 'replay.speed': 'Speed', 'replay.done': 'Replay complete',
    'kind.prompt': 'prompt', 'kind.assistant': 'assistant', 'kind.file_read': 'file read', 'kind.file_write': 'file write', 'kind.shell': 'shell', 'kind.error': 'error', 'kind.subagent': 'subagent', 'kind.tool_call': 'tool call', 'kind.tool_result': 'tool result', 'kind.unknown': 'unknown'
  },
  zh: {
    privacy: '仅在你的机器上运行', open_jsonl: '打开 JSONL',
    'hero.eyebrow': 'CODING AGENT 任务控制台', 'hero.title': '别再猜。<br><em>看见证据。</em>',
    'hero.lede': '把 Codex、Claude Code 和 Antigravity 的黑箱执行，变成一条可审计的证据链。工具、文件、失败和上下文负担，一眼看清。',
    'hero.inspect': '检查本次运行', 'hero.deploy': '一键部署 Prompt', 'signal.score': '推理评分', 'signal.events': '证据事件', 'signal.files': '涉及文件',
    'about.eyebrow': '关于 AGENT LENS', 'about.title': '给真正对结果负责的人准备的审查界面。',
    'about.body': 'Agent Lens 是一个本地优先的 coding agent 可视化调试器。它把 session transcript 变成一套用于证据、审查和迭代的共同语言，让你无需相信一条漂亮的“已完成”就能改进 Agent 运行。',
    'about.note': '面向开发者、AGENTS.md 维护者和评测 Agent 工作流的团队。',
    'why.eyebrow': '为什么做它', 'why.title': '你的 Agent 很忙。<br>但它做对了吗？',
    'why.body': '终端滚屏无法回答三个关键问题。它读了什么，为什么反复读，规则文件是否正在吞掉上下文窗口？',
    'pain.blackbox.title': '黑箱执行', 'pain.blackbox.body': '你只看到“已完成”，看不到真实工具参数、文件路径和失败原因。',
    'pain.context.title': '上下文膨胀', 'pain.context.body': 'AGENTS.md 越写越长，重复读取藏在噪声中，重试悄悄抬高成本。',
    'pain.eval.title': '评测缺少证据', 'pain.eval.body': '没有统一事件格式，就无法判断一次优化是否真的让 Agent 变好。',
    'dashboard.eyebrow': '实时轨迹 / 演示数据', 'dashboard.title': '一条运行，四个视角', 'tab.timeline': '时间线', 'tab.flow': '流程', 'run_health': '运行健康度', 'health.success': '成功比例', 'health.repeated': '重复读取', 'health.failures': '失败', 'top_tools': '高频工具', 'event_stream': '事件流',
    'principles.eyebrow': '设计原则', 'principles.title': '让优化有迹可循。', 'principles.local_label': '本地优先', 'principles.adapter_label': '适配器友好', 'principles.eval_label': '可执行评测', 'principles.local': 'Prompt、工具输出和源代码都不会离开你的机器。静态 UI 加本地 Python server。', 'principles.adapter': '先归一化，再接入新的 Agent harness，不重写整个面板。', 'principles.eval': '每个分数都能回到证据，并给出可验证的下一步。',
    'art.run': '运行 / demo-session', 'art.evidence': '证据已连接', 'art.raw': '每个动作都保留原始输入和结果', 'art.pressure': '上下文负担', 'art.headroom': '余量健康', 'art.tool_calls': '工具调用', 'art.file_effects': '文件效果',
    'install.eyebrow': '零摩擦开始', 'install.title': '两条命令，开始审计。', 'install.body': 'Python 3.10+，不需要数据库、账号或 Docker。', 'install.terminal': '终端', 'copy': '复制', 'license': 'AGENT LENS · MIT 许可证', footer: '为审查 Agent 工作的人而做，而不是只欣赏最终答案。',
    'score.healthy': '证据链清晰，本次运行状态健康。', 'score.optimize': '发现值得复查的重复或失败信号。', 'score.fix': '建议先处理失败和重复调用。', events: '个事件', observed: '已观察', mutated: '已修改', ok: '通过', error: '错误', running: '运行中',
    'flow.intent': '意图', 'flow.context': '上下文', 'flow.execution': '执行', 'flow.effect': '效果', 'flow.feedback': '反馈', 'flow.result': '结果', 'flow.note': '流程视图保留原始事件数量，摘要不会遮住证据。',
    'agents.empty.title': '未提供 AGENTS.md 项目根目录', 'agents.empty.body': '传入 --project path/to/repo，即可在同一视图中查看规则文件体量和运行证据。', 'agents.focus': '聚焦评分', 'agents.headings': '标题', 'agents.bullets': '列表', 'flow.evidence': '证据流程',
    'replay.play': '回放', 'replay.pause': '暂停', 'replay.step': '单步', 'replay.reset': '重置', 'replay.speed': '速度', 'replay.done': '回放完成',
    'kind.prompt': '提示', 'kind.assistant': '助手', 'kind.file_read': '读取文件', 'kind.file_write': '写入文件', 'kind.shell': '命令', 'kind.error': '错误', 'kind.subagent': '子 Agent', 'kind.tool_call': '工具调用', 'kind.tool_result': '工具结果', 'kind.unknown': '未知'
  }
};

const t = (key) => translations[currentLang][key] ?? translations.en[key] ?? key;
const escapeHTML = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[c]));
const safeJson = (v) => typeof v === 'string' ? v : JSON.stringify(v ?? '', null, 0);
const kindLabel = (kind) => t(`kind.${kind}`);
const statusLabel = (status, fallback) => t(status || fallback || 'observed');
const eventCountLabel = (n) => `${n} ${t('events')}`;
const icon = (kind) => ({prompt:'↗',assistant:'✦',file_read:'R',file_write:'W',shell:'⌘',tool_call:'◎',tool_result:'↳',error:'!',subagent:'◇'}[kind] || '·');

function applyLanguage(){
  document.documentElement.lang = currentLang === 'zh' ? 'zh-CN' : 'en';
  $$('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
  $$('[data-i18n-html]').forEach(el => { el.innerHTML = t(el.dataset.i18nHtml); });
  $('#lang-toggle').textContent = currentLang === 'en' ? '中文' : 'English';
  document.title = currentLang === 'en' ? 'Agent Lens · See what your agent actually did' : 'Agent Lens · 看见 Agent 的每一步';
  updateReplayControls();
}

function visibleEvents(){ return replayActive ? events.slice(0, replayIndex) : events; }

function updateReplayControls(){
  const button = $('#replay-play');
  if(button) button.textContent = replayPlaying ? t('replay.pause') : replayIndex >= events.length && replayActive ? t('replay.done') : t('replay.play');
  const slider = $('#replay-scrubber');
  if(slider){ slider.max = events.length; slider.value = replayActive ? replayIndex : events.length; }
  const status = $('#replay-status');
  if(status) status.textContent = `${replayActive ? replayIndex : events.length} / ${events.length}`;
}

function renderVisibleTimeline(){
  $('#event-count').textContent = eventCountLabel(visibleEvents().length);
  renderTimeline(visibleEvents());
}

function setReplayIndex(next){
  replayActive = true;
  replayIndex = Math.max(0, Math.min(events.length, next));
  updateReplayControls();
  renderVisibleTimeline();
}

function replayDelay(index){
  const row = replayEvents[index];
  const speed = Number($('#replay-speed')?.value || 10);
  if(!row || speed <= 0) return 0;
  return Math.min(10000, Math.max(80, Number(row.delay_ms || 0) / speed));
}

function scheduleReplay(){
  if(!replayPlaying) return;
  if(replayIndex >= events.length){ replayPlaying = false; updateReplayControls(); return; }
  const current = replayIndex;
  setReplayIndex(current + 1);
  replayTimer = setTimeout(scheduleReplay, replayDelay(current));
}

function toggleReplay(){
  if(replayPlaying){ replayPlaying = false; clearTimeout(replayTimer); updateReplayControls(); return; }
  if(replayIndex >= events.length) setReplayIndex(0);
  replayPlaying = true;
  updateReplayControls();
  scheduleReplay();
}

function stepReplay(){
  replayPlaying = false; clearTimeout(replayTimer);
  setReplayIndex((replayActive ? replayIndex : 0) + 1);
}

function resetReplay(){
  replayPlaying = false; clearTimeout(replayTimer);
  setReplayIndex(0);
}

function renderSummary(){
  const score = summary.rationality_score ?? 0;
  $('#hero-score').textContent = score; $('#hero-events').textContent = summary.events ?? events.length; $('#hero-files').textContent = summary.files?.length ?? 0;
  $('#score-value').textContent = score;
  $('#score-caption').textContent = score >= 80 ? t('score.healthy') : score >= 60 ? t('score.optimize') : t('score.fix');
  $('#success-ratio').textContent = `${Math.round((summary.success_ratio ?? 0) * 100)}%`;
  $('#repeated-reads').textContent = summary.repeated_reads?.length ?? 0;
  $('#failures').textContent = summary.failures ?? 0;
  $('#event-count').textContent = eventCountLabel(visibleEvents().length);
  $('#tool-list').innerHTML = (summary.tools || []).slice(0,6).map(x => `<div class="tool-row"><span>${escapeHTML(x.name)}</span><b>×${x.count}</b></div>`).join('') || `<div class="tool-row">${currentLang === 'en' ? 'No tool calls yet' : '暂无工具调用'}</div>`;
}

function renderTimeline(items = events){
  $('#timeline').innerHTML = items.map(e => {
    const cls = e.kind === 'file_read' ? 'read' : e.kind === 'file_write' ? 'write' : e.kind === 'shell' ? 'shell' : e.kind === 'error' ? 'error' : e.status === 'ok' ? 'test' : '';
    const detail = e.path || e.tool || safeJson(e.input) || safeJson(e.output);
    const fallback = e.kind === 'file_write' ? 'mutated' : 'observed';
    const status = e.status || fallback;
    return `<div class="event ${cls}"><span>${icon(e.kind)}</span><span class="event-kind">${escapeHTML(kindLabel(e.kind))}</span><div><div class="event-title">${escapeHTML(e.name || e.tool || 'Event')}</div><div class="event-detail" title="${escapeHTML(detail)}">${escapeHTML(detail)}</div></div><span class="event-status ${status === 'ok' ? 'status-ok' : status === 'error' ? 'status-error' : ''}">${escapeHTML(statusLabel(status, fallback))}</span></div>`;
  }).join('');
}

function renderFlow(){
  const counts = summary.kinds || {};
  const labels = [['prompt','intent'],['file_read','context'],['shell','execution'],['file_write','effect'],['error','feedback'],['assistant','result']];
  $('#flow').innerHTML = `<div class="flow-map"><div class="panel-label">${t('flow.evidence')} · ${eventCountLabel(events.length)}</div>${labels.map(([k,l]) => `<span class="flow-node"><b>${counts[k] || 0}</b> ${t(`flow.${l}`)}</span>`).join('')}<p style="color:var(--muted);font:11px var(--mono);margin:35px 10px">${t('flow.note')}</p></div>`;
}

function renderAgents(){
  const list = summary.agents_md || [];
  $('#agents').innerHTML = list.length ? list.map(a => `<div class="agent-card"><div class="panel-label">${escapeHTML(a.path)}</div><h3>${a.lines} ${currentLang === 'en' ? 'lines' : '行'} · ${a.bytes} ${currentLang === 'en' ? 'bytes' : '字节'}</h3><div class="agent-bar"><i style="width:${Math.max(8, a.score)}%"></i></div><div class="agent-meta"><span>${t('agents.focus')} ${Math.round(a.score)}</span><span>${a.headings} ${t('agents.headings')}</span><span>${a.bullets} ${t('agents.bullets')}</span></div></div>`).join('') : `<div class="agent-card"><div class="panel-label">AGENTS.md AUDIT</div><h3>${t('agents.empty.title')}</h3><p style="color:var(--muted)">${t('agents.empty.body')}</p></div>`;
}

function setView(view){
  $$('.view-switch button').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  ['timeline','flow','agents'].forEach(v => $(`#${v}`).classList.toggle('hidden', v !== view));
  if(view === 'flow') renderFlow(); if(view === 'agents') renderAgents();
}

async function load(){
  try { const [a,b,c] = await Promise.all([fetch('/api/events'), fetch('/api/summary'), fetch('/api/replay')]); events = await a.json(); summary = await b.json(); replayEvents = await c.json(); replayIndex = events.length; renderSummary(); renderTimeline(); updateReplayControls(); }
  catch(e) { console.error(e); }
}

$('#file-input').addEventListener('change', async (ev) => {
  const file = ev.target.files[0]; if(!file) return;
  const lines = await file.text();
  events = lines.split(/\r?\n/).filter(Boolean).map((line,i) => { try { const x=JSON.parse(line); x.id ||= `local-${i}`; return x; } catch { return null; } }).filter(Boolean);
  replayEvents = events.map((event, index) => ({...event, replay_index:index, offset_ms:index * 500, delay_ms:index ? 500 : 0}));
  replayActive = false; replayIndex = events.length;
  summary = {events:events.length, files:[], tools:[], repeated_reads:[], failures:events.filter(e=>e.status==='error').length, success_ratio:1, rationality_score:82, kinds:events.reduce((a,e)=>(a[e.kind]=(a[e.kind]||0)+1,a),{}), agents_md:[], recommendations:[]};
  renderSummary(); renderTimeline();
});

$('#replay-play').addEventListener('click', toggleReplay);
$('#replay-step').addEventListener('click', stepReplay);
$('#replay-reset').addEventListener('click', resetReplay);
$('#replay-scrubber').addEventListener('input', (ev) => { replayPlaying = false; clearTimeout(replayTimer); setReplayIndex(Number(ev.target.value)); });

$('#lang-toggle').addEventListener('click', () => { currentLang = currentLang === 'en' ? 'zh' : 'en'; localStorage.setItem('agent-lens-lang', currentLang); applyLanguage(); renderSummary(); renderTimeline(); const active = $('.view-switch button.active')?.dataset.view || 'timeline'; if(active === 'flow') renderFlow(); if(active === 'agents') renderAgents(); });
$$('.view-switch button').forEach(b => b.addEventListener('click', () => setView(b.dataset.view)));
$('#jump-timeline').addEventListener('click', () => $('#dashboard').scrollIntoView({behavior:'smooth'}));
$('#copy-install').addEventListener('click', async () => { await navigator.clipboard.writeText(`git clone https://github.com/wind127/agent-lens\ncd agent-lens\npython -m agent_lens serve`); $('#copy-install').textContent=currentLang === 'en' ? 'copied' : '已复制'; setTimeout(()=>$('#copy-install').textContent=t('copy'),1200); });

applyLanguage();
load();
