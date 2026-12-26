/* The original replay rows stay intact. A step only references its source indices. */
const Review = (() => {
  const lanes = {
    prompt: 'messages', assistant: 'messages', file_read: 'reads', file_write: 'writes',
    shell: 'commands', tool_call: 'tools', subagent: 'tools', tool_result: 'tools', error: 'errors',
  };
  const actions = new Set(['tool_call', 'file_read', 'file_write', 'shell', 'subagent']);
  const boilerplate = /^\s*(?:<(?:environment_context|permissions instructions|developer_instructions|app-context|environment_details)>|# AGENTS\.md instructions|You are Codex,\s|You are an AI assistant accessed via)/i;

  function asText(value) {
    if (value == null) return '';
    if (typeof value !== 'object') return String(value);
    if (Array.isArray(value)) return value.slice(0, 3).map(asText).join(' ');
    for (const key of ['message', 'text', 'content', 'stderr', 'error', 'stdout', 'output', 'result', 'summary']) {
      if (value[key] && typeof value[key] !== 'boolean') return asText(value[key]);
    }
    return '';
  }

  function preview(value) {
    const text = asText(value).trim();
    if (/^[\[{]/.test(text) && text.length < 100000) {
      try {
        const parsed = JSON.parse(text);
        if (parsed && typeof parsed === 'object') return asText(parsed).slice(0, 480);
      } catch { /* A command or a log line can start with a bracket. */ }
    }
    if (/^\{\s*["']/.test(text) || /^data:\S+;base64,/.test(text)) return '';
    return text.slice(0, 480).replace(/\s+/g, ' ');
  }

  function commandText(input) {
    const value = input?.CommandLine ?? input?.cmd ?? input?.command ?? input?.shell_command ?? input?.action?.command ?? input;
    if (Array.isArray(value)) return value.join(' ');
    if (typeof value !== 'string') return '';
    // Some Codex rollouts wrap a shell invocation in a tools.exec_command call.
    const calls = value.matchAll(/\bexec_command\(\s*\{[^}]*?["']?\bcmd["']?\s*:\s*(?:String\.raw)?(["'\x60])((?:\\[\s\S]|(?!\1)[^\\])*)\1/g);
    const lines = [];
    for (const cmd of calls) {
      let line = cmd[2];
      if (!cmd[0].includes('String.raw')) {
        if (cmd[1] === '"') {
          try { line = JSON.parse('"' + line + '"'); } catch { /* Keep the literal argument. */ }
        } else {
          line = line.replace(/\\([\\'"\x60])/g, '$1');
        }
      }
      lines.push(line);
    }
    return lines.length ? lines.join('\n') : value;
  }

  function command(input) {
    const value = commandText(input);
    const wrapped = value.match(/\btools\.([\w]+)\(/);
    if (wrapped) return wrapped[1];
    // Skip a leading encoding setting in the one-line preview only.
    return preview(value.replace(/^\s*\$env:PYTHON(?:UTF8|IOENCODING)\s*=[^;\r\n]+[;\r\n]+\s*/i, '')) || preview(value);
  }

  function outputText(output) {
    if (Array.isArray(output) && output.length && output.every(v => typeof v?.text === 'string')) {
      return output.map(v => v.text).join('\n');
    }
    return output;
  }

  function shortPath(value, limit = 62) {
    const path = String(value || '');
    if (path.length <= limit) return path;
    const name = path.split(/[\\/]/).pop();
    const tail = name.length > limit - 5 ? name.slice(0, 10) + '…' + name.slice(13 - limit) : name;
    return path.slice(0, Math.min(20, limit - tail.length - 2)) + '…/' + tail;
  }

  function description(e) {
    const input = e.input;
    switch (e.kind) {
      case 'prompt': return preview(input);
      case 'assistant': return preview(e.output);
      case 'shell': return command(input) || e.tool || e.name;
      case 'file_read':
      case 'file_write':
        return shortPath(e.path || input?.path || input?.file_path ||
          (typeof input === 'string' && input.match(/^\*\*\* (?:Add|Delete|Update) File: (.+)$/m)?.[1])) ||
          preview(input?.pattern ?? input?.query) || e.tool || e.name;
      case 'error': return preview(e.output || input) || e.name;
      case 'unknown': return e.name;
      default: return e.tool || e.name || preview(input);
    }
  }

  function isSystem(e) {
    const meta = e.metadata || {};
    if (e.kind === 'unknown' || ['developer', 'system'].includes(meta.role ?? meta.cursor_role)) return true;
    if (['turn_duration', 'reasoning', 'token_count', 'turn_context', 'session_meta'].includes(meta.record_role)) return true;
    if (meta.block_type === 'thinking' || meta.opencode_kind === 'thinking') return true;
    if (e.kind === 'prompt' || e.kind === 'assistant') return boilerplate.test(asText(e.input || e.output));
    return false;
  }

  function failure(e) {
    return e.kind === 'error' || /^(?:failed|error|failure)$/i.test(e.status || '') ||
      (e.kind === 'tool_result' && /^Process exited with code (?!0\b)-?\d+/im.test(asText(e.output)));
  }

  function resultPreview(output, failed) {
    const body = asText(output).trim();
    if (!body || body.startsWith('{"')) return preview(output);
    const clean = body
      .replace(/^Created At: [^\n]+\n(?:Completed At: [^\n]+\n)?/, '')
      .replace(/^Command exited with code -?\d+\.\s*Command output:\s*/, '')
      .replace(/^Script (?:completed|failed)\b[\s\S]{0,300}?Output:\s*/, '')
      .replace(/^(?:(?:Chunk ID: [^\r\n]+|Wall time: [\d.]+ seconds|Process exited with code -?\d+|Original token count: \d+)\s*)+Output:\s*/, '');
    if (failed) {
      const reason = clean.match(/^.*(?:\bfailed\b|\berror\b|exception|denied|not found|no such file|失败|错误).*$/im);
      if (reason) return preview(reason[0]);
    }
    return preview(clean);
  }

  // New traces carry per-invocation paths. An explicit empty list excludes
  // failed calls. Fall back only for earlier traces with dedicated read events.
  function access(e) {
    const reads = e.metadata?.read_paths ?? (e.kind === 'file_read' && e.path ? [e.path] : []);
    const writes = e.metadata?.write_paths ?? (e.kind === 'file_write' && e.path ? [e.path] : []);
    return {reads, writes};
  }

  function fileStats(rows, cursor, accesses) {
    const files = new Map();
    for (let index = 0; index < cursor && index < rows.length; index++) {
      const paths = access(rows[index]);
      if (accesses) {
        const hits = accesses.get(index) || [];
        for (const a of hits) {
          if (!a.counted || a.end >= cursor) continue;
          if (!files.has(a.path)) files.set(a.path, {path:a.path, reads:0, writes:0, hits:0});
          const f = files.get(a.path);
          f.lastIndex = Math.max(f.lastIndex ?? 0, a.end);
          f.hits++;
          f[a.mode+'s']++;
        }
        continue;
      }
      for (const kind of ['reads', 'writes']) {
        for (const path of paths[kind]) {
          if (!files.has(path)) files.set(path, {path, reads: 0, writes: 0, hits: 0});
          const file = files.get(path);
          file.lastIndex = index;
          file.hits++;
          file[kind]++;
        }
      }
    }
    return [...files.values()].sort((a, b) => b.hits - a.hits);
  }

  // Keep the clock separate from the monotonic replay offsets. Missing records
  // may share an offset with a neighbor, but they have no time of their own.
  function instantOf(value) {
    if (typeof value !== 'string') return null;
    const parts = /^(\d{4})-(\d\d)-(\d\d)[T ]\d\d:\d\d/.exec(value);
    if (!parts) return null;
    const [, year, month, day] = parts;
    if (+month < 1 || +month > 12 || +day < 1 || +day > new Date(Date.UTC(+year, +month, 0)).getUTCDate()) return null;
    const instant = Date.parse(value.replace(' ', 'T'));
    return Number.isFinite(instant) ? instant : null;
  }

  const pad = n => String(n).padStart(2, '0');
  function clockParts(instant, utc, precise = false) {
    if (instant == null || !Number.isFinite(instant)) return null;
    const date = new Date(instant);
    const offset = utc ? 0 : -date.getTimezoneOffset();
    // Get the offset for this instant, not today's offset. Runs can span DST.
    const iso = new Date(instant + offset * 60000).toISOString();
    const zone = utc ? 'UTC' : 'UTC' + (offset < 0 ? '-' : '+') +
      pad(Math.floor(Math.abs(offset) / 60)) + ':' + pad(Math.abs(offset) % 60);
    return {date: iso.slice(0, 10), text: iso.slice(11, precise ? 23 : 19), zone};
  }

  function timeAxis(review, width, utc) {
    const {start, duration, rows} = review;
    if (!rows.length) return [];
    if (start == null) {
      const steps = Math.min(rows.length - 1, 6, Math.max(1, Math.floor(width / 86)));
      return Array.from({length: steps + 1}, (_, i) => ({
        text: '#' + (1 + Math.round((rows.length - 1) * i / (steps || 1))),
      }));
    }
    if (!duration) return [clockParts(start, utc, start % 1000 !== 0)];
    const precise = duration < 1000;
    const space = precise ? 140 : 106;
    let divisions = Math.min(6, Math.max(1, Math.floor(width / space)));
    // Prefer whole-second ticks for short sessions like the nine-second demo.
    if (duration < 60000) {
      divisions = Math.min(divisions, Math.floor(duration / (precise ? 1 : 1000)));
      if (!precise && duration % 1000 === 0) {
        const equal = [6, 5, 4, 3, 2].find(n => n <= divisions && duration % (1000 * n) === 0);
        if (equal) divisions = equal;
      }
    }
    return Array.from({length: divisions + 1}, (_, i) =>
      clockParts(start + Math.round(duration * i / divisions), utc, precise));
  }

  function build(rows, summary) {
    const failed = Array.isArray(summary.failure_indices) ? new Set(summary.failure_indices) : null;
    const pending = new Map(), reads = new Map(), messages = new Map();
    // A provider may reuse a parent ID in another branch. Prefer the backend's
    // correlated operation over a second, less precise match in the browser.
    const ledger = Array.isArray(summary.calls) && Array.isArray(summary.accesses);
    const matches = new Map(), files = new Map();
    if (ledger) {
      for (const c of summary.calls) {
        if (c.end !== c.index) matches.set(c.end, c.index);
        if (c.launch != null && c.launch !== c.index) matches.set(c.launch, c.index);
      }
      for (const a of summary.accesses) {
        if (!a.counted) continue;
        if (!files.has(a.index)) files.set(a.index, {reads:[], writes:[]});
        files.get(a.index)[a.mode+'s'].push(a.path);
      }
    }
    const steps = [], system = [], checkpoints = [];
    let start = null;
    rows.forEach((e, index) => {
      const instant = instantOf(e.ts);
      if (start == null && instant != null) start = instant - (e.offset_ms || 0);
      const problem = failed ? failed.has(index) : failure(e);
      const step = {
        index, event: e, instant, failed: problem, lane: lanes[e.kind] || 'system',
        text: description(e), offset: e.offset_ms || 0, repeat: false,
        files: ledger ? files.get(index) || {reads:[], writes:[]} : access(e), repeatedPaths: [],
      };
      if (e.metadata?.record_role === 'task_complete') {
        step.lane = 'messages';
        step.text = preview(e.output);
      }
      if (ledger && Object.hasOwn(summary.replicas || {}, index)) {
        system.push({...step,system:true,duplicate:true,lane:'system',text:e.name});
        return;
      }
      const key = ledger ? matches.get(index) ?? index : e.parent_id && JSON.stringify([e.session_id, e.parent_id]);
      if ((ledger ? matches.has(index) : key && e.kind === 'tool_result') && pending.has(key)) {
        const call = pending.get(key);
        call.result = step;
        if (e.metadata?.launch) call.launch = step;
        else pending.delete(key);
        checkpoints.push(index);
        return;
      }
      if ((ledger || key) && actions.has(e.kind)) pending.set(key, step);
      // Codex can publish the same turn as both an event and a response item.
      // Keep both records, but move the duplicate into the system filter.
      let auxiliary = isSystem(e);
      if (!auxiliary && e.source === 'codex' && step.lane === 'messages') {
        const k = JSON.stringify([e.session_id, e.kind === 'prompt' ? 'prompt' : 'assistant']);
        const last = messages.get(k);
        const role = e.metadata?.record_role;
        const text = e.input || e.output;
        if (last && text && role && last.role !== role && last.text === text && index - last.index <= 6) {
          auxiliary = true;
          step.duplicate = true;
        } else {
          messages.set(k, {role, text, index});
        }
      }
      if (auxiliary && !problem) {
        step.lane = 'system';
        step.system = true;
        // Never put setup payloads, account IDs or injected instructions in a preview.
        step.text = e.name;
        system.push(step);
        return;
      }
      for (const path of step.files.reads) {
        if (!reads.has(e.session_id)) reads.set(e.session_id, new Map());
        const session = reads.get(e.session_id);
        if (session.has(path)) step.repeatedPaths.push(path);
        session.set(path, (session.get(path) || 0) + 1);
      }
      step.repeat = step.repeatedPaths.length > 0;
      if (problem && step.lane === 'system') step.lane = 'errors';
      steps.push(step);
      checkpoints.push(index);
    });
    if (!checkpoints.length) system.forEach(s => checkpoints.push(s.index));
    const duration = rows.at(-1)?.offset_ms || 0;
    return {rows, steps, system, checkpoints, start, duration, timed: duration > 0, reads};
  }

  // Evidence uses event indices, including launch and return records folded
  // into their call. Keep system copies distinct from that call.
  function evidenceIndex(review) {
    if (!review.evidence) {
      const lookup = new Map();
      for (const list of [review.steps,review.system]) for (const step of list) {
        for (const index of [step.index,step.launch?.index,step.result?.index]) {
          if (Number.isInteger(index)) lookup.set(index,step);
        }
      }
      review.evidence = lookup;
    }
    return review.evidence;
  }

  function visible(step, cursor) {
    const result = step.result?.index < cursor ? step.result : step.launch?.index < cursor ? step.launch : null;
    const waiting = step.result && !result && !step.failed;
    return {
      ...step, result, launch: step.launch?.index < cursor ? step.launch : null, failed: step.failed || Boolean(result?.failed),
      output: result ? result.event.output : step.event.output,
      status: waiting ? 'running' : result?.event.status || step.event.status,
      ms: result?.event.duration_ms || step.event.duration_ms,
    };
  }

  function select(review, cursor, filter = 'actions', query = '', scope = null) {
    const list = filter === 'system' ? review.system : review.steps;
    const needle = query.trim().toLowerCase();
    return list.filter(s => {
      if (s.index >= cursor) return false;
      const result = s.result?.index < cursor ? s.result : s.launch?.index < cursor ? s.launch : null;
      if (filter === 'failed' && !s.failed && !result?.failed) return false;
      if (filter === 'repeat' && !s.repeat) return false;
      if (scope?.type === 'tool' && (!actions.has(s.event.kind) || (s.event.tool || s.event.name) !== scope.value)) return false;
      if (scope?.type === 'group' && !scope.value.has(s.index)) return false;
      if (scope?.type === 'file' && !s.files.reads.includes(scope.value) && !s.files.writes.includes(scope.value)) return false;
      if (!needle) return true;
      return [s.text, s.event.name, s.event.tool, s.event.path, s.event.kind, result?.event.path,
        ...s.files.reads, ...s.files.writes,
        asText(s.event.input), asText(s.event.output), asText(result?.event.output)]
        .some(v => v && String(v).toLowerCase().includes(needle));
    });
  }

  // Keep each clickable group at least 25 px wide. Busy lanes use four narrow
  // bars per group, so gaps stay visible without requiring pin-point clicks.
  function tracks(review, width) {
    const out = new Map();
    const events = review.steps.length ? review.steps : review.system;
    const scale = review.timed ? review.duration : Math.max(1, review.rows.length - 1);
    const spacing = 25 / Math.max(1, width);
    for (const s of events) {
      if (!out.has(s.lane)) out.set(s.lane, {count: 0, peak: 0, marks: []});
      out.get(s.lane).count++;
    }
    for (const line of out.values()) {
      if (line.count > Math.max(6, width / 46)) line.slots = Math.max(1, Math.floor(width / 25));
    }
    for (const s of events) {
      const line = out.get(s.lane);
      const pos = (review.timed ? s.offset : s.index) / scale;
      const slot = line.slots && Math.min(line.slots - 1, Math.floor(pos * line.slots));
      let mark = line.marks.at(-1);
      const failed = Boolean(s.failed || s.result?.failed);
      if (!mark || (line.slots ? mark.slot !== slot : pos - mark.pos >= spacing)) {
        mark = {pos: line.slots ? slot / line.slots : pos, slot, focus: s, items: [], failed: false};
        if (line.slots) mark.bins = Array.from({length: 4}, () => ({count: 0, failed: false, repeat: false}));
        line.marks.push(mark);
      }
      if (!mark.failed && (failed || (s.repeat && !mark.focus.repeat))) mark.focus = s;
      mark.items.push(s);
      mark.failed ||= failed;
      if (line.slots) {
        const bin = mark.bins[Math.min(3, Math.floor((pos * line.slots - slot) * 4))];
        bin.count++;
        bin.failed ||= failed;
        bin.repeat ||= s.repeat;
        line.peak = Math.max(line.peak, bin.count);
      }
    }
    return out;
  }

  return {build, evidenceIndex, select, visible, tracks, timeAxis, clockParts, instantOf, fileStats, resultPreview, preview, shortPath, commandText, outputText};
})();

if (typeof module !== 'undefined') module.exports = Review;
