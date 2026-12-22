from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Iterable

from .replay import build_replay
from .schema import Event


def _json_script(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def export_report(
    path: str | Path,
    events: Iterable[Event],
    summary: dict[str, Any],
    comparison: dict[str, Any] | None = None,
    title: str = "Agent Lens review",
) -> Path:
    """Write a self-contained, shareable HTML review artifact.

    The file embeds normalized events, replay timing and summaries. It has no
    network dependencies, external fonts or analytics and can be attached to a
    code review after the trace has been redacted.
    """
    path = Path(path)
    rows = build_replay(events)
    safe_title = html.escape(title)
    tools = summary.get("tools", [])
    files = summary.get("files", [])
    recs = summary.get("recommendations", [])
    delta = (comparison or {}).get("delta", {})
    agents = (comparison or {}).get("agents_md", {})

    def card(label: str, value: Any, detail: str = "") -> str:
        return f'<div class="card"><span>{html.escape(str(label))}</span><strong>{html.escape(str(value))}</strong><small>{html.escape(str(detail))}</small></div>'

    tool_rows = "".join(f"<tr><td>{html.escape(str(item.get('name', 'unknown')))}</td><td>{item.get('count', 0)}</td></tr>" for item in tools[:12]) or '<tr><td colspan="2">No tools observed</td></tr>'
    file_rows = "".join(f"<tr><td>{html.escape(str(item.get('path', '')))}</td><td>{item.get('count', 0)}</td><td>{item.get('reads', 0)}</td><td>{item.get('writes', 0)}</td></tr>" for item in files[:20]) or '<tr><td colspan="4">No files observed</td></tr>'
    rec_rows = "".join(
        f'<li class="{html.escape(str(item.get("severity", "low")))}"><b>{html.escape(str(item.get("title", "Recommendation")))}</b> — {html.escape(str(item.get("detail", "")))}</li>'
        for item in recs
    ) or '<li>No recommendations</li>'
    comparison_html = ""
    if comparison:
        comparison_html = f"""
        <section>
          <h2>AGENTS.md and run comparison</h2>
          <div class="cards">
            {card('Score delta', f"{delta.get('score_delta', 0):+d}", f"{comparison.get('before', {}).get('rationality_score', 0)} → {comparison.get('after', {}).get('rationality_score', 0)}")}
            {card('Failure delta', f"{delta.get('failures', 0):+d}", 'after minus before')}
            {card('Events delta', f"{delta.get('events', 0):+d}", 'after minus before')}
            {card('AGENTS lines', f"{agents.get('delta', {}).get('lines', 0):+d}", 'after minus before')}
            {card('AGENTS bytes', f"{agents.get('delta', {}).get('bytes', 0):+d}", 'after minus before')}
            {card('Focus delta', f"{agents.get('delta', {}).get('focus_score', 0):+.2f}", 'after minus before')}
          </div>
        </section>"""
    info = summary.get('context', {}).get('insights')
    if info:
        comparison_html += '<section><h2>Local review · 本机诊断</h2>'
        for item in info['cards'][:3]:
            parts = [' '.join(item[k][language] for k in ('title','what','impact','action','verify'))
                     for language in ('en','zh')]
            comparison_html += '<h3>' + html.escape(item['id']) + '</h3>'
            comparison_html += ''.join('<p>' + html.escape(part) + '</p>' for part in parts)
        comparison_html += '</section>'
    if pair := (comparison or {}).get('verification'):
        heading = 'Verified in this pair · 本次复测已验证' if pair['verified'] else 'Improvement unconfirmed · 尚不能确认优化有效'
        comparison_html += f'<section><h2>{heading}</h2>'
        for reason in pair['reasons']:
            comparison_html += '<p>' + html.escape(reason['en'] + ' ' + reason['zh']) + '</p>'
        comparison_html += '<table><tr><th>Metric</th><th>Before</th><th>After</th><th>Reduction</th><th>%</th><th>Coverage</th></tr>'
        for row in pair['metrics']:
            cells = [row['label']['en'] + ' · ' + row['unit'], row['before'], row['after'],
                     row['delta'], row['percent'], row['coverage']['en']]
            comparison_html += '<tr>' + ''.join('<td>' + html.escape(str(v) if v is not None else 'Unknown') + '</td>' for v in cells) + '</tr>'
        comparison_html += '</table></section>'
    metrics = {key:summary.get(key) for key in ('commands','token_usage','file_sources','score_parts',
               'activity','recoveries','unmatched','phases','accesses','usage_rows','calls','tests','intervals')}
    if info:
        metrics.update(measures=info['metrics'], failures=info['failures'], reads=info['reads'],
                       issues=info['cards'], checks=(comparison or {}).get('verification', {}).get('checks'))
    evidence = '<section><h2>Full run · 全会话统计</h2><p>Input + output + unsplit. Cache reads and writes are separate. Unknown fields are null. Checkpoint settlement is unverified. Source steps are zero-based.</p>'
    for key, value in metrics.items():
        evidence += f'<details><summary>{key}</summary><pre>{html.escape(json.dumps(value, ensure_ascii=False, indent=2))}</pre></details>'
    evidence += '</section>'
    html_doc = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title><style>
:root{color-scheme:dark;--bg:#0d1117;--panel:#161b22;--line:#30363d;--text:#e6edf3;--muted:#8b949e;--accent:#7ee787;--warn:#d29922;--bad:#ff7b72}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}main{max-width:1180px;margin:0 auto;padding:36px 22px 64px}h1{font-size:32px;margin:0 0 6px}h2{font-size:20px;margin:30px 0 12px}p,.muted{color:var(--muted)}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:13px;min-height:92px}.card span,.card small{display:block;color:var(--muted)}.card strong{display:block;font-size:24px;margin:4px 0}section{margin-top:24px;overflow:auto}pre{overflow-wrap:anywhere;white-space:pre-wrap}.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:800px){.grid{grid-template-columns:1fr}}table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden}th,td{padding:9px 11px;border-bottom:1px solid var(--line);text-align:left}th{color:var(--muted);font-weight:500}.replay{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px}button,select{background:#21262d;color:var(--text);border:1px solid var(--line);border-radius:6px;padding:7px 10px;margin-right:6px;cursor:pointer}input[type=range]{width:100%;accent-color:var(--accent)}#replay-log{max-height:330px;overflow:auto;margin-top:12px;font-family:ui-monospace,SFMono-Regular,monospace;font-size:12px}.row{padding:5px 7px;border-bottom:1px solid #21262d}.active{color:var(--accent);background:#1b2a1e}li{margin:7px 0}li.high{color:var(--bad)}li.medium{color:var(--warn)}.badge{display:inline-block;padding:3px 8px;border:1px solid var(--line);border-radius:20px;color:var(--accent)}
</style></head><body><main>
<p class="badge">Agent Lens · local review artifact</p><h1>__TITLE__</h1><p>Static HTML report generated locally. Redact prompts, source and tool output before sharing outside your team.</p>
<div class="cards">__SUMMARY_CARDS__</div>
__COMPARISON__
__EVIDENCE__
<section><h2>Replay</h2><div class="replay"><button id="play">Play</button><button id="step">Step</button><button id="reset">Reset</button><select id="speed"><option value="0">No wait</option><option value="4">4×</option><option value="10" selected>10×</option><option value="20">20×</option></select><input id="scrub" type="range" min="0" max="__MAX_INDEX__" value="0"><span id="status" class="muted">0 / __ROW_COUNT__</span><div id="replay-log"></div></div></section>
<div class="grid"><section><h2>Tools</h2><table><thead><tr><th>Tool</th><th>Count</th></tr></thead><tbody>__TOOLS__</tbody></table></section><section><h2>Files</h2><table><thead><tr><th>Path</th><th>Total</th><th>Reads</th><th>Writes</th></tr></thead><tbody>__FILES__</tbody></table></section></div>
<section><h2>Recommendations</h2><ul>__RECOMMENDATIONS__</ul></section>
<script>const rows=__ROWS__;let index=-1,timer=null;const log=document.querySelector('#replay-log'),status=document.querySelector('#status'),scrub=document.querySelector('#scrub');function render(){log.replaceChildren(...rows.slice(0,index+1).map((r,i)=>{const line=document.createElement('div');line.className=i===index?'row active':'row';line.textContent=[r.ts||'#'+i,r.kind,r.path||r.tool||r.name,r.status||'observed'].join(' · ');return line}));status.textContent=`${Math.max(0,index+1)} / ${rows.length}`;scrub.value=Math.max(0,index)}function step(){if(index<rows.length-1){index++;render()}else stop()}function stop(){if(timer)clearTimeout(timer);timer=null;document.querySelector('#play').textContent='Play'}function play(){if(timer){stop();return}document.querySelector('#play').textContent='Pause';const loop=()=>{if(index>=rows.length-1){stop();return}step();const speed=Number(document.querySelector('#speed').value||0);const gap=(rows[index+1]?.delay_ms||0)/1000;timer=setTimeout(loop,speed?Math.min(5000,gap*1000/speed):0)};loop()}document.querySelector('#play').onclick=play;document.querySelector('#step').onclick=()=>{stop();step()};document.querySelector('#reset').onclick=()=>{stop();index=-1;render()};scrub.oninput=()=>{stop();index=Number(scrub.value);render()};render();</script>
</main></body></html>"""
    html_doc = html_doc.replace("__TITLE__", safe_title).replace("__SUMMARY_CARDS__", "".join([
        card('Review score', f"{summary.get('rationality_score', 0)}/100", 'rule-based estimate'), card('Events', summary.get('events', 0), f"{summary.get('sessions', 0)} session(s)"), card('Failure signals', summary.get('failures', 0), f"{summary['success_ratio']:.1%} tool success" if summary.get('success_ratio') is not None else 'Unknown'), card('Tokens', (info['metrics']['tokens'] if info else summary.get('tokens')) or 'Unknown', 'input + output + unsplit'), card('Raw records',summary.get('raw_records')),card('Tool calls',summary.get('tool_calls')),card('Task notices',summary.get('notifications')),card('Tool results',summary.get('tool_results')), card('Files', len(files), 'unique read/write paths'), card('Replay rows', len(rows), 'timestamp-aware')
    ])).replace("__COMPARISON__", comparison_html).replace("__MAX_INDEX__", str(max(0, len(rows) - 1))).replace("__ROW_COUNT__", str(len(rows))).replace("__TOOLS__", tool_rows).replace("__FILES__", file_rows).replace("__RECOMMENDATIONS__", rec_rows).replace("__EVIDENCE__", evidence).replace("__ROWS__", _json_script(rows))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_doc, encoding="utf-8")
    return path
