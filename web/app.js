const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
let events = [], summary = {};
const escapeHTML = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[c]));
const safeJson = (v) => typeof v === 'string' ? v : JSON.stringify(v ?? '', null, 0);
function icon(kind){ return ({prompt:'↗',assistant:'✦',file_read:'R',file_write:'W',shell:'⌘',tool_call:'◎',tool_result:'↳',error:'!',subagent:'◇'}[kind] || '·'); }
function renderSummary(){
  const score = summary.rationality_score ?? 0;
  $('#hero-score').textContent = score;
  $('#hero-events').textContent = summary.events ?? events.length;
  $('#hero-files').textContent = summary.files?.length ?? 0;
  $('#score-value').textContent = score;
  $('#score-caption').textContent = score >= 80 ? '证据链清晰，运行状态健康。' : score >= 60 ? '有可优化的重复或失败信号。' : '建议先处理失败和重复调用。';
  $('#success-ratio').textContent = `${Math.round((summary.success_ratio ?? 0) * 100)}%`;
  $('#repeated-reads').textContent = summary.repeated_reads?.length ?? 0;
  $('#failures').textContent = summary.failures ?? 0;
  $('#event-count').textContent = `${events.length} events`;
  $('#tool-list').innerHTML = (summary.tools || []).slice(0,6).map(t => `<div class="tool-row"><span>${escapeHTML(t.name)}</span><b>×${t.count}</b></div>`).join('') || '<div class="tool-row">No tool calls yet</div>';
}
function renderTimeline(){
  $('#timeline').innerHTML = events.map(e => {
    const cls = e.kind === 'file_read' ? 'read' : e.kind === 'file_write' ? 'write' : e.kind === 'shell' ? 'shell' : e.kind === 'error' ? 'error' : e.status === 'ok' ? 'test' : '';
    const detail = e.path || e.tool || safeJson(e.input) || safeJson(e.output);
    const status = e.status || (e.kind === 'file_write' ? 'mutated' : 'observed');
    return `<div class="event ${cls}"><span>${icon(e.kind)}</span><span class="event-kind">${escapeHTML(e.kind)}</span><div><div class="event-title">${escapeHTML(e.name || e.tool || 'Event')}</div><div class="event-detail" title="${escapeHTML(detail)}">${escapeHTML(detail)}</div></div><span class="event-status ${status === 'ok' ? 'status-ok' : status === 'error' ? 'status-error' : ''}">${escapeHTML(status)}</span></div>`;
  }).join('');
}
function renderFlow(){
  const counts = summary.kinds || {};
  const labels = [['prompt','intent'],['file_read','context'],['shell','execution'],['file_write','effect'],['error','feedback'],['assistant','result']];
  $('#flow').innerHTML = `<div class="flow-map"><div class="panel-label">EVIDENCE FLOW · ${events.length} linked observations</div>${labels.map(([k,l]) => `<span class="flow-node"><b>${counts[k] || 0}</b> ${l}</span>`).join('')}<p style="color:var(--muted);font:11px var(--mono);margin:35px 10px">The flow view keeps the raw event count visible so a summary never hides the evidence behind it.</p></div>`;
}
function renderAgents(){
  const list = summary.agents_md || [];
  $('#agents').innerHTML = list.length ? list.map(a => `<div class="agent-card"><div class="panel-label">${escapeHTML(a.path)}</div><h3>${a.lines} lines · ${a.bytes} bytes</h3><div class="agent-bar"><i style="width:${Math.max(8, a.score)}%"></i></div><div class="agent-meta"><span>focus score ${Math.round(a.score)}</span><span>${a.headings} headings</span><span>${a.bullets} bullets</span></div></div>`).join('') : '<div class="agent-card"><div class="panel-label">AGENTS.md AUDIT</div><h3>未提供项目根目录</h3><p style="color:var(--muted)">使用 <code>--project path/to/repo</code>，即可把规则文件体量和运行证据放在同一视图。</p></div>';
}
function setView(view){ $$('.view-switch button').forEach(b => b.classList.toggle('active', b.dataset.view === view)); ['timeline','flow','agents'].forEach(v => $(`#${v}`).classList.toggle('hidden', v !== view)); if(view === 'flow') renderFlow(); if(view === 'agents') renderAgents(); }
async function load(){ try { const [a,b] = await Promise.all([fetch('/api/events'), fetch('/api/summary')]); events = await a.json(); summary = await b.json(); renderSummary(); renderTimeline(); } catch(e) { console.error(e); } }
$('#file-input').addEventListener('change', async (ev) => { const file = ev.target.files[0]; if(!file) return; const lines = await file.text(); events = lines.split(/\r?\n/).filter(Boolean).map((line,i) => { try { const x=JSON.parse(line); x.id ||= `local-${i}`; return x; } catch { return null; } }).filter(Boolean); summary = {events:events.length, files:[], tools:[], repeated_reads:[], failures:events.filter(e=>e.status==='error').length, success_ratio:1, rationality_score:82, kinds:events.reduce((a,e)=>(a[e.kind]=(a[e.kind]||0)+1,a),{}), agents_md:[], recommendations:[]}; renderSummary(); renderTimeline(); });
$$('.view-switch button').forEach(b => b.addEventListener('click', () => setView(b.dataset.view)));
$('#jump-timeline').addEventListener('click', () => $('#dashboard').scrollIntoView({behavior:'smooth'}));
$('#copy-install').addEventListener('click', async () => { await navigator.clipboard.writeText(`git clone https://github.com/wind127/agent-lens\ncd agent-lens\npython -m agent_lens serve --file examples/demo.jsonl`); $('#copy-install').textContent='copied'; setTimeout(()=>$('#copy-install').textContent='copy',1200); });
load();
