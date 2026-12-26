from __future__ import annotations

import html
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from .presentation import OLDER, RULE_STATES, comparison_lines, metric_lines, single_lines
from .replay import build_replay
from .schema import Event


def write_effect_report(data, output, lang='en'):
    """A portable, content-free view. Links use plan positions, never user labels."""
    from .effect_view import sections
    if data['planned'] is None:
        raise ValueError('An effect report needs an effect plan.')
    path = Path(output)
    if path.suffix.lower() != '.html':
        raise ValueError('Choose a new .html file for the effect report.')
    title = '规则与工作流效果' if lang == 'zh' else 'Rule and workflow effects'
    page = [f'<!doctype html><html lang="{lang}"><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            f'<title>Agent Lens · {title}</title>', """<style>
body{margin:0;background:#10151d;color:#e8edf6;font:16px/1.55 system-ui,sans-serif}
main{max-width:55rem;margin:auto;padding:clamp(1rem,4vw,3rem);overflow-wrap:anywhere}
h1,h2{line-height:1.35;margin:.5rem 0 1rem}h2{font-size:1.14rem}h1{font-size:1.65rem}
section{border-top:1px solid #394758;padding:1rem 0;scroll-margin-top:1rem}
section:target{outline:2px solid #80dace;outline-offset:.4rem}
p{margin:.4rem 0;color:#cbd6e5}a{color:#80dace;display:inline-block;padding:.4rem .65rem .4rem 0}
@media print{body{background:white;color:black}p,a{color:inherit}section{break-inside:avoid}}
</style><main id="overview">Agent Lens"""]
    for section in sections(data, lang):
        tag = 'h1' if section['kind'] == 'overview' else 'h2'
        anchor = f' id="pair-{section["pair"]}"' if 'pair' in section else ''
        page.append(f'<section{anchor}><{tag}>{html.escape(section["title"])}</{tag}>')
        page.extend('<p>' + html.escape(line) + '</p>' for line in section['lines'])
        for n in section.get('pairs', []):
            label = '配对' if lang == 'zh' else 'Pair'
            page.append(f'<a href="#pair-{n}">{label} #{n}</a>')
        if anchor:
            page.append('<a href="#overview">' + ('返回概览' if lang == 'zh' else 'Overview') + '</a>')
        page.append('</section>')
    page.append('</main></html>')
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open('x', encoding='utf-8') as file:
            file.write('\n'.join(page))
    except OSError:
        raise ValueError('Choose a new writable HTML file for the effect report.') from None
    return path


def _json_script(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _bilingual(lines, data, **options):
    return ''.join('<p>' + html.escape(en + ' · ' + zh) + '</p>'
                   for en, zh in zip(lines(data, 'en', **options), lines(data, 'zh', **options)))


def _step(index, turn=''):
    prefix = f'{html.escape(turn)} · ' if turn else ''
    return f'<a href="#replay" data-step="{index}">{prefix}#{index + 1}</a>'


def _scenario_report(info, comparison):
    title = ('Retest alone · 仅看复测日志，未核对基线' if comparison else 'Task acceptance · 任务验收')
    out = [f'<section><h2>{title}</h2>', _bilingual(single_lines, info)]
    for (en, indices), (zh, _) in zip(metric_lines(info, 'en'), metric_lines(info, 'zh')):
        out.append('<div class="check">' + html.escape(en + ' · ' + zh) + ' '
                   + ' '.join(map(_step, indices)) + '</div>')
    return ''.join(out) + '</section>'


def _rule_report(graph, attribution):
    """Use graph ordinals for anchors. Only include source locations, never scanned text."""
    if not graph.get('nodes'):
        return '<p>Rule sources unavailable · 未取得规则来源</p>'
    out = ['<section><h2>Rule evidence · 规则证据</h2>']
    if graph['partial']:
        out.append('<p class="reason">Partial scan · 部分依赖未解析</p>')
    edges = defaultdict(list)
    for edge in graph['edges']:
        edges[edge['source'], edge['line']].append(edge)
    records = {(row['node'], row['line']): row for row in attribution['by_rule']}
    paths = {i: node['id'] for i, node in enumerate(graph['nodes'], 1)}
    links = {path: i for i, path in paths.items()}
    for path, line in edges:
        if path in links:
            records.setdefault((links[path], line), {})
    refs = defaultdict(list)
    for call in attribution['calls']:
        for ref in call['rules']:
            key = ref['node'], ref['line']
            if key in records:
                refs[ref['confirmed']].append(
                    _step(call['index'], call['turn']) +
                    f' → <a href="#rule-{key[0]}-{key[1]}">{html.escape(paths[key[0]])} L{key[1]}</a>')
    for confirmed, title in [(True, 'Confirmed triggers · 已确认触发'), (False, 'Possible links · 待核实')]:
        items = refs[confirmed]
        out.append(f'<details><summary>{title} ({len(items)})</summary>'
                   + ''.join(f'<div class="check">{item}</div>' for item in items) + '</details>')
    out.append('<details id="rule-index"><summary>Source lines · 规则来源行</summary>')
    for (node, line), row in records.items():
        path = paths[node]
        state = RULE_STATES[row.get('state', 'unknown')]
        details = [f"{path} L{line}", f"{state['en']} / {state['zh']}"]
        if row:
            details.extend([f"{row['calls']} calls", f"{row['shared_calls']} shared",
                            f"{row['missing']} unconfirmed", f"{row['timed']}/{row['calls']} timed"])
        for edge in edges[path, line]:
            details.append(f"{edge['relation']} → {edge['target'] or '?'} ({edge['status']})")
        out.append(f'<div class="check" id="rule-{node}-{line}">' + html.escape(' · '.join(details)) + '</div>')
    return ''.join(out) + '</details></section>'


def export_report(
    path: str | Path,
    events: Iterable[Event],
    summary: dict[str, Any],
    comparison: dict[str, Any] | None = None,
    title: str = "Agent Lens review",
) -> Path:
    """Write a self-contained HTML review artifact.

    The file embeds normalized events, replay timing and summaries. It has no
    network dependencies, external fonts or analytics. Redact before sharing.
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
            {card('Tool score change · 工具评分变化', f"{delta.get('score_delta', 0):+d}", f"{comparison.get('before', {}).get('rationality_score', 0)} → {comparison.get('after', {}).get('rationality_score', 0)}")}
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
        comparison_html += _rule_report(summary.get('rule_dependencies', {}), attribution)
    if info:
        comparison_html = _scenario_report(info, comparison) + comparison_html
    if info and info['cards']:
        comparison_html += '<section><h2>Local review · 本机诊断</h2>'
        for item in info['cards'][:3]:
            parts = [' '.join(item[k][language] for k in ('title','what','impact','action','verify'))
                     for language in ('en','zh')]
            comparison_html += '<h3>' + html.escape(item['id']) + '</h3>'
            comparison_html += ''.join('<p>' + html.escape(part) + '</p>' for part in parts)
        comparison_html += '</section>'
    if pair := (comparison or {}).get('verification'):
        current = 'before_scenarios' in (pair.get('quality') or {}) and pair.get('mode') != 'reanalysis'
        heading = ('Verified in this pair · 本次复测已验证' if current and pair['verified']
                   else 'Improvement unconfirmed · 尚不能确认优化有效')
        verdict = f'<section><h2>{heading}</h2>'
        if current and pair.get('quality_preserved') is None:
            verdict += ('<p>Verification applies to the selected metric only. Quality preservation is unknown. '
                        '验证结论只适用于所选指标。成果质量是否保持仍未知。</p>')
        verdict += _bilingual(comparison_lines, pair, show_reduction=False)
        focus = next((r for r in pair.get('metrics', []) if r['id'] == pair.get('focus')), None)
        if current and focus:
            change = pair.get('strict_reduction')
            unit = 'calls / 次' if focus['unit'] == 'call' else focus['unit']
            value = 'Unknown / 未知' if change is None else f'{change} {unit}'
            verdict += '<p>Verified difference / 严格减量　' + html.escape(value) + '</p>'
        verdict += '<p>One pair cannot establish the effect of a rule edit. 单次对比无法证明规则修改是变化原因。</p>'
        for reason in pair.get('reasons', []):
            verdict += '<p class="reason">' + html.escape(reason['en'] + ' ' + reason['zh']) + '</p>'

        def result(check, side):
            count = check[side + '_count']
            steps = ', '.join(f'#{j+1}' for j in dict.fromkeys(check[side + '_indices']))
            return f"{check[side]} ({count if count is not None else '?'}) {steps}".strip()

        for i, check in enumerate(pair.get('checks', []), 1):
            label = check.get('cases', {}).get('label', {})
            verdict += (f"<div class=\"check\"><b>Test {i} / 测试 {i}</b>　"
                        + html.escape(result(check, 'before') + ' → ' + result(check, 'after'))
                        + '<br>' + html.escape('　'.join(label.get(lang, '') for lang in ('zh', 'en'))) + '</div>')
        comparison_html = verdict + '</section>' + comparison_html
        comparison_html += '<section><h2>Measured differences · 实测差值</h2>'
        comparison_html += '<table><tr><th>Metric</th><th>Before</th><th>After</th><th>Reduction</th><th>%</th><th>Coverage</th></tr>'
        for row in pair.get('metrics', []):
            cells = [row['label']['en'] + ' · ' + row['unit'], row['before'], row['after'],
                     row['delta'], row['percent'], row['coverage']['en']]
            comparison_html += '<tr>' + ''.join('<td>' + html.escape(str(v) if v is not None else 'Unknown') + '</td>' for v in cells) + '</tr>'
        comparison_html += '</table></section>'
    elif comparison:
        comparison_html = f"<p>{OLDER['en']} {OLDER['zh']}</p>" + comparison_html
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
a{color:var(--accent)}summary{cursor:pointer;color:var(--soft);padding:7px 0}
:target{outline:2px solid var(--accent);outline-offset:-2px}details{overflow-wrap:anywhere}
@media(max-width:520px){main{padding:18px 12px}.grid{grid-template-columns:minmax(0,1fr)}.card{min-width:0;overflow-wrap:anywhere}}
</style></head><body><main>
<p class="badge">Agent Lens · Local report / 离线报告</p><h1>__TITLE__</h1>
<p>Contains replay data and local paths. Redact before sharing. 报告含回放记录和本机路径，分享前请脱敏。</p>
<div class="cards">__SUMMARY_CARDS__</div>
__COMPARISON__
__EVIDENCE__
<section id="replay"><h2>Replay · 回放</h2><div class="replay"><button id="play">Play</button><button id="step">Step</button><button id="reset">Reset</button><select id="speed"><option value="0">No wait</option><option value="4">4×</option><option value="10" selected>10×</option><option value="20">20×</option></select><input id="scrub" type="range" min="0" max="__MAX_INDEX__" value="0"><span id="status" class="muted">0 / __ROW_COUNT__</span><div id="replay-log"></div></div></section>
<div class="grid"><section><h2>Tools</h2><table><thead><tr><th>Tool</th><th>Count</th></tr></thead><tbody>__TOOLS__</tbody></table></section><section><h2>Files</h2><table><thead><tr><th>Path</th><th>Total</th><th>Reads</th><th>Writes</th></tr></thead><tbody>__FILES__</tbody></table></section></div>
<section><h2>Recommendations</h2><ul>__RECOMMENDATIONS__</ul></section>
<script>const rows=__ROWS__;let index=-1,timer=null;const log=document.querySelector('#replay-log'),status=document.querySelector('#status'),scrub=document.querySelector('#scrub');function render(){log.replaceChildren(...rows.slice(0,index+1).map((r,i)=>{const line=document.createElement('div');line.className=i===index?'row active':'row';line.textContent=[r.ts||'#'+i,r.kind,r.path||r.tool||r.name,r.status||'observed'].join(' · ');return line}));status.textContent=`${Math.max(0,index+1)} / ${rows.length}`;scrub.value=Math.max(0,index)}function step(){if(index<rows.length-1){index++;render()}else stop()}function stop(){if(timer)clearTimeout(timer);timer=null;document.querySelector('#play').textContent='Play'}function play(){if(timer){stop();return}document.querySelector('#play').textContent='Pause';const loop=()=>{if(index>=rows.length-1){stop();return}step();const speed=Number(document.querySelector('#speed').value||0);const gap=(rows[index+1]?.delay_ms||0)/1000;timer=setTimeout(loop,speed?Math.min(5000,gap*1000/speed):0)};loop()}document.querySelector('#play').onclick=play;document.querySelector('#step').onclick=()=>{stop();step()};document.querySelector('#reset').onclick=()=>{stop();index=-1;render()};scrub.oninput=()=>{stop();index=Number(scrub.value);render()};render();</script>
<script>
document.addEventListener('click', event => {
  const link = event.target.closest('a');
  if (!link) return;
  if (link.hash.startsWith('#rule-')) document.querySelector('#rule-index').open = true;
  if (link.hasAttribute('data-step')) {
    stop();
    index = Number(link.dataset.step);
    render();
    log.scrollTop = log.scrollHeight;
  }
});
</script>
</main></body></html>"""
    cards = "".join([
        card('Tool execution score · 工具执行评分', f"{summary.get('rationality_score', 0)}/100",
             'Failures and retries only · 只计工具失败与重试'),
        card('Events', summary.get('events', 0), f"{summary.get('sessions', 0)} session(s)"), card('Failure signals', summary.get('failures', 0), f"{summary['success_ratio']:.1%} tool success" if summary.get('success_ratio') is not None else 'Unknown'), card('Tokens', (info['metrics']['tokens'] if info else summary.get('tokens')) or 'Unknown', 'input + output + unsplit'), card('Raw records',summary.get('raw_records')),card('Tool calls',summary.get('tool_calls')),card('Task notices',summary.get('notifications')),card('Tool results',summary.get('tool_results')), card('Files', len(files), 'unique read/write paths'), card('Replay rows', len(rows), 'timestamp-aware')
    ])
    # Replace once. An event, path or title may literally contain a placeholder.
    fields = dict(TITLE=safe_title, SUMMARY_CARDS=cards, COMPARISON=comparison_html,
                  MAX_INDEX=str(max(0, len(rows) - 1)), ROW_COUNT=str(len(rows)),
                  TOOLS=tool_rows, FILES=file_rows, RECOMMENDATIONS=rec_rows,
                  EVIDENCE=evidence, ROWS=_json_script(rows))
    html_doc = re.sub(r'__([A-Z_]+)__', lambda match: fields[match[1]], html_doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_doc, encoding="utf-8")
    return path
