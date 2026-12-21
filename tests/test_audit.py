"""Reconstructed CLI/terminal pair. All arguments, identifiers and values are synthetic."""
import io
import json
import unittest
from pathlib import Path

from agent_lens.schema import Event, read_events, load_events
from agent_lens.analyze import analyze

FIX = Path(__file__).parent / 'fixtures'


def parse(*rows):
    return read_events(io.StringIO('\n'.join(json.dumps(r) for r in rows)), Path('unit.jsonl'), 'antigravity')


def plan(*args, **fields):
    return dict(type='PLANNER_RESPONSE', tool_calls=[
        dict(name='run_command' if 'CommandLine' in a else 'read_file', args=a) for a in args], **fields)


def result(text, **fields):
    return dict(type='GENERIC', status=fields.pop('status','DONE'), content=text, **fields)


class TraceAudit(unittest.TestCase):
    def test_terminal_reconstruction(self):
        events = load_events(FIX / 'antigravity-cli.jsonl', 'antigravity')
        s = analyze(events)
        self.assertEqual((s['raw_records'], s['tool_calls'], s['tool_results'], s['notifications']), (16, 6, 6, 2))
        self.assertEqual(s['failures'], 2)
        self.assertEqual(s['commands']['error'], 1)
        self.assertEqual(s['commands']['ok'], 1)
        self.assertEqual(s['files'][0], dict(path='d:\\demo\\表 a.md', count=3, reads=2, writes=1))
        self.assertEqual(s['accesses'][2]['replacements'], 2)
        self.assertEqual(s['accesses'][3]['reason'], 'post_write')
        self.assertEqual(s['tokens'], 94)
        self.assertEqual(s['token_usage']['cache_read_tokens'], 134)
        self.assertEqual(s['token_usage']['checkpoint_tokens'], 9)
        self.assertIsNone(s['token_usage']['billable_tokens'])
        self.assertEqual(s['activity']['tool_ms'], 10000)
        self.assertGreaterEqual(len(s['phases']), 2)
        self.assertEqual(s['recoveries'][0]['state'], 'recovered')
        terminal = (FIX / 'terminal-redacted.txt').read_text('utf8')
        for e in events:
            if e.kind == 'shell':
                self.assertIn(e.input['CommandLine'], terminal)
            if e.kind.startswith('file_'):
                self.assertIn(e.input['Path'], terminal)

    def test_partial_ambiguous_and_isolated(self):
        ev = parse(plan({'Path':'a'}, {'Path':'b'}), result('Showing lines 1-1 of 1\none'),
                   plan({'CommandLine':'x'}, session_id='b'), result('Command exited with code 1.'))
        self.assertTrue(all(not e.parent_id for e in ev if e.kind == 'tool_result'))
        self.assertEqual(len(analyze(ev)['unmatched']), 5)

    def test_explicit_out_of_order_beats_position(self):
        p = plan({'CommandLine':'a'}, {'CommandLine':'b'})
        for c, label in zip(p['tool_calls'], ('a','b')):
            c['id'] = label
        ev = parse(p, result('text', call_id='b', exit_code=7), result('Command exited with code 0.\nCommand exited with code 1.', call_id='a'))
        self.assertEqual([(r.parent_id,r.status) for r in ev[2:]], [('b','error'),('a','ok')])
        self.assertEqual(analyze(ev)['failures'], 1)

    def test_cancel(self):
        s = analyze(parse(plan({'CommandLine':'x'}),result('Tool is running as a background task with task id: a/task-7',status='RUNNING'),
                          dict(type='SYSTEM_MESSAGE',content='Task id "a/task-7" was canceled with result:\nTool execution was canceled')))
        self.assertEqual((s['commands']['cancelled'],s['failures']), (1,0))
        self.assertIsNone(s['commands']['success_rate'])

    def test_usage_identity(self):
        s = analyze(parse(*(plan(step_index=n, input_tokens=4, cache_write_tokens=8) for n in (20, 19, 20))))
        self.assertEqual(s['tokens'],8)
        self.assertEqual(s['token_usage']['cache_write_tokens'],16)
        self.assertIsNone(s['token_usage']['cache_read_tokens'])

    def test_ranges(self):
        rows = []
        for a,b,body in [(1,3,'x'),(4,6,'x'),(5,8,'y'),(5,8,'y'),(5,8,'z')]:
            rows.extend([plan({'Path':'x','StartLine':a,'EndLine':b}),result(f'Showing lines {a}-{b} of 8\n{body}')])
        s = analyze(parse(*rows))
        self.assertEqual([a['reason'] for a in s['accesses']],['first','distinct_lines','overlap','same_text','changed_text'])

    def test_no_payload_or_output_as_target(self):
        e = parse(dict(type='PLANNER_RESPONSE', tool_calls=[dict(name='edit_file',args={'Target':'x.png','Content':'b.txt'})]),
                  result('Made 1 replacement in c.txt'))
        self.assertEqual(analyze(e)['files'],[])
        self.assertFalse(e[0].path)

    def test_normal_work_vs_stall(self):
        normal = [Event(str(i),'x','','file_read',tool='read',path=f'{i}.py',status='ok') for i in range(14)]
        self.assertEqual(analyze(normal)['rationality_score'],100)
        stuck = [Event(str(i),'x','','shell',tool='run',input='test',status='error') for i in range(3)]
        self.assertLess(analyze(stuck)['rationality_score'],analyze(stuck[:1])['rationality_score'])

    def test_parallel_clock(self):
        data = parse(plan({'Path':'a'}, {'Path':'b'},created_at='2025-05-01T00:00:00Z'),
                     *(result(f'Created At: 2025-05-01T00:00:0{i}Z\nCompleted At: 2025-05-01T00:00:06Z\nShowing lines 1-2 of 2\nok') for i in (2,3)))
        self.assertTrue(data[0].ts.endswith('02Z'))
        self.assertEqual(analyze(data)['activity']['tool_ms'],4000)
