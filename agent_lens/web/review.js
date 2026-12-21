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
    const value = input?.cmd ?? input?.command ?? input?.shell_command ?? input?.action?.command ?? input;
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
    return e.kind === 'error' || /^(?:failed|error|failure|cancelled|canceled)$/i.test(e.status || '') ||
      (e.kind === 'tool_result' && /^Process exited with code (?!0\b)-?\d+/im.test(asText(e.output)));
  }

  function resultPreview(output, failed) {
    const body = asText(output).trim();
    if (!body || body.startsWith('{"')) return preview(output);
    const clean = body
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

  function fileStats(rows, cursor) {
    const files = new Map();
    for (const e of rows.slice(0, cursor)) {
      const paths = access(e);
      for (const kind of ['reads', 'writes']) {
        for (const path of paths[kind]) {
          if (!files.has(path)) files.set(path, {path, reads: 0, writes: 0, hits: 0});
          const file = files.get(path);
          file.hits++;
          file[kind]++;
        }
      }
    }
    return [...files.values()].sort((a, b) => b.hits - a.hits);
  }

  function build(rows, summary) {
    const failed = Array.isArray(summary.failure_indices) ? new Set(summary.failure_indices) : null;
    const pending = new Map(), reads = new Map(), messages = new Map();
    const steps = [], system = [], checkpoints = [];
    rows.forEach((e, index) => {
      const problem = failed ? failed.has(index) : failure(e);
      const step = {
        index, event: e, failed: problem, lane: lanes[e.kind] || 'system',
        text: description(e), offset: e.offset_ms || 0, repeat: false,
        files: access(e), repeatedPaths: [],
      };
      if (e.metadata?.record_role === 'task_complete') {
        step.lane = 'messages';
        step.text = preview(e.output);
      }
      const key = e.parent_id && JSON.stringify([e.session_id, e.parent_id]);
      if (key && e.kind === 'tool_result' && pending.has(key)) {
        const call = pending.get(key);
        call.result = step;
        pending.delete(key);
        checkpoints.push(index);
        return;
      }
      if (key && actions.has(e.kind)) pending.set(key, step);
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
    return {rows, steps, system, checkpoints, duration, timed: duration >= 100, reads};
  }

  function visible(step, cursor) {
    const result = step.result?.index < cursor ? step.result : null;
    const waiting = step.result && !result && !step.failed;
    return {
      ...step, result, failed: step.failed || Boolean(result?.failed),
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
      const result = s.result?.index < cursor ? s.result : null;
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

  // Clamp nearby points into a single clickable group on narrow or very busy tracks.
  function tracks(review, width) {
    const out = new Map();
    const events = review.steps.length ? review.steps : review.system;
    const scale = review.timed ? review.duration : Math.max(1, review.rows.length - 1);
    const spacing = 25 / Math.max(1, width);
    for (const s of events) {
      if (!out.has(s.lane)) out.set(s.lane, {count: 0, marks: []});
      const line = out.get(s.lane);
      line.count++;
      const pos = (review.timed ? s.offset : s.index) / scale;
      const last = line.marks.at(-1);
      const failed = s.failed || s.result?.failed;
      if (last && pos - last.pos < spacing) {
        last.items.push(s);
        if (failed && !last.failed) { last.focus = s; last.failed = true; }
      } else {
        line.marks.push({pos, items: [s], focus: s, failed});
      }
    }
    return out;
  }

  return {build, select, visible, tracks, fileStats, resultPreview, preview, shortPath, commandText, outputText};
})();

if (typeof module !== 'undefined') module.exports = Review;
