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
        snapshots = agents.get('snapshots', {})
        rule_cards = ""
        if snapshots.get('state') in ('same', 'changed'):
            rule_cards = (
                card('AGENTS lines', f"{agents['delta']['lines']:+d}", 'after minus before')
                + card('AGENTS bytes', f"{agents['delta']['bytes']:+d}", 'after minus before')
                + card('Focus delta', f"{agents['delta']['focus_score']:+.2f}", 'after minus before')
            )
        comparison_html = f"""
        <section>
          <h2>AGENTS.md and run comparison</h2>
          <div class="cards">
            {card('Score delta', f"{delta.get('score_delta', 0):+d}", f"{comparison.get('before', {}).get('rationality_score', 0)} → {comparison.get('after', {}).get('rationality_score', 0)}")}
            {card('Failure delta', f"{delta.get('failures', 0):+d}", 'after minus before')}
            {card('Events delta', f"{delta.get('events', 0):+d}", 'after minus before')}
            {rule_cards}
          </div>
        </section>"""
        if rule_cards:
            comparison_html += (f"<p>AGENTS.md · Modified / 修改 {snapshots['modified']} · "
                                f"Added / 新增 {snapshots['added']} · Removed / 移除 {snapshots['removed']}</p>")
        else:
            comparison_html += '<p>No complete pair of rule snapshots. 未取得两份完整的规则快照。</p>'
    info = summary.get('context', {}).get('insights')
    if attribution := summary.get('attribution'):
        coverage = attribution['coverage']
        window = summary['recovery_window']
        minutes = window['window_ms'] // 60000

        def fraction(count, total):
            return f'{count}/{total}' if total else 'Unknown / 未知'

        observations = [
            card('Confirmed causes · 已确认主因', fraction(coverage['confirmed'], coverage['eligible']),
                 f"Unknown / 未知 {coverage['unknown']}"),
            card('Rule-triggered calls · 规则触发调用', attribution['by_reason']['rule']['calls'],
                 f"Shared / 共享 {attribution['totals']['shared_calls']}"),
            card('Corrections / rework · 纠正 / 返工', f"{attribution['corrections']} / {attribution['rework']}"),
            card(f'Recovered within {minutes} min · {minutes} 分钟内恢复',
                 fraction(window['recovered'], window['eligible']),
                 f"Incomplete windows / 观察不足 {window['insufficient']}"),
        ]
        comparison_html += ('<section><h2>Call attribution · 行为归因</h2><div class="cards">'
                            + ''.join(observations) + '</div></section>')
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
        verdict = f'<section><h2>{heading}</h2>'
        if pair.get('quality_preserved') is None:
            verdict += ('<p>Verification applies to the selected metric only. Quality preservation is unknown. '
                        '验证结论只适用于所选指标。成果质量是否保持仍未知。</p>')
        def coverage(value):
            return f'{value}%' if value is not None else 'Unknown'
        if quality := pair.get('quality'):
            verdict += '<p>' + html.escape(' · '.join(quality['label'].values())) + '</p>'
        focus = next((r for r in pair['metrics'] if r['id'] == pair['focus']), None)
        if focus:
            change = pair.get('strict_reduction')
            value = 'Unknown / 未知' if change is None else f"{change} {focus['unit']}"
            verdict += '<p>' + html.escape(f"{focus['label']['en']} · {focus['label']['zh']} · "
                                         f"Verified difference / 严格减量　{value}") + '</p>'
        if not quality or quality['code_required']:
            verdict += f"<p>Coverage / 覆盖率　{coverage(pair['before_coverage'])} → {coverage(pair['after_coverage'])}</p>"
        verdict += '<p>One pair cannot establish the effect of a rule edit. 单次对比无法证明规则修改是变化原因。</p>'
        for reason in pair['reasons']:
            verdict += '<p class="reason">' + html.escape(reason['en'] + ' ' + reason['zh']) + '</p>'

        def result(check, side):
            count = check[side + '_count']
            steps = ', '.join(f'#{j+1}' for j in dict.fromkeys(check[side + '_indices']))
            return f"{check[side]} ({count if count is not None else '?'}) {steps}".strip()

        for i, check in enumerate(pair['checks'], 1):
            label = check.get('cases', {}).get('label', {})
            verdict += (f"<div class=\"check\"><b>Test {i} / 测试 {i}</b>　"
                        + html.escape(result(check, 'before') + ' → ' + result(check, 'after'))
                        + '<br>' + html.escape('　'.join(label.get(lang, '') for lang in ('zh', 'en'))) + '</div>')
        comparison_html = verdict + '</section>' + comparison_html
        comparison_html += '<section><h2>Measured differences · 实测差值</h2>'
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
        if info.get('scenario_metrics'):
            metrics['scenario_metrics'] = info['scenario_metrics']
    evidence = '<section><h2>Full run · 全会话统计</h2><p>Input + output + unsplit. Cache reads and writes are separate. Unknown fields are null. Checkpoint settlement is unverified. Source steps are zero-based.</p>'
    for key, value in metrics.items():
        evidence += f'<details><summary>{key}</summary><pre>{html.escape(json.dumps(value, ensure_ascii=False, indent=2))}</pre></details>'
    evidence += '</section>'
    html_doc = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title><style>
:root{color-scheme:dark;--bg:#0c0f14;--panel:#131720;--subtle:#191f2b;--line:#262e3e;--rule:#1d2432;--text:#edf1f7;--soft:#b4bece;--muted:#8490a6;--accent:#6da8ff;--good:#4dd9b0;--warn:#f5be5b;--bad:#ff7c92}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 'Segoe UI Variable Text','Segoe UI',system-ui,-apple-system,sans-serif;font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased}main{max-width:1180px;margin:0 auto;padding:36px 22px 64px}h1{font-size:28px;letter-spacing:-.028em;margin:8px 0 6px}h2{font-size:18px;letter-spacing:-.015em;margin:30px 0 12px}p,.muted{color:var(--muted)}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));gap:10px}.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:13px 14px;min-height:92px;box-shadow:inset 0 1px 0 rgba(255,255,255,.03)}.card span,.card small{display:block;color:var(--muted);font-size:12.5px}.card strong{display:block;font-size:22px;letter-spacing:-.02em;margin:4px 0;color:var(--text)}section{margin-top:24px;overflow:auto}pre{overflow-wrap:anywhere;white-space:pre-wrap;background:var(--subtle);border:1px solid var(--line);border-radius:8px;padding:12px 14px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:800px){.grid{grid-template-columns:1fr}}table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden}th,td{padding:9px 12px;border-bottom:1px solid var(--rule);text-align:left}th{color:var(--muted);font-weight:560;background:var(--subtle);font-size:12.5px}.replay{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:15px}button,select{background:var(--subtle);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:6px 11px;margin-right:6px;cursor:pointer;font:inherit;font-size:13px}button:hover,select:hover{border-color:#3a455a;background:#202736}button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}input[type=range]{width:100%;accent-color:var(--accent);margin-top:10px}#replay-log{max-height:330px;overflow:auto;margin-top:12px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;border:1px solid var(--rule);border-radius:8px}.row{padding:6px 9px;border-bottom:1px solid var(--rule);color:var(--soft)}.active{color:var(--accent);background:rgba(109,168,255,.12)}li{margin:7px 0;color:var(--soft)}li.high{color:var(--bad)}li.medium{color:var(--warn)}.badge{display:inline-flex;align-items:center;padding:3px 10px;border:1px solid rgba(109,168,255,.28);background:rgba(109,168,255,.12);border-radius:999px;color:var(--accent);font-size:12px;font-weight:580}
.reason{color:var(--warn)}.check{padding:10px 12px;background:var(--panel);color:var(--soft);border-bottom:1px solid var(--line);overflow-wrap:anywhere}.check b{color:var(--text)}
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
