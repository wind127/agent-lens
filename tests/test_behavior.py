"""Exercise trigger provenance and exclusions through the public analyzer."""
import io
import json
import unittest
from pathlib import Path

from agent_lens.advisor import evidence
from agent_lens.analyze import analyze
from agent_lens.schema import load_events, read_events

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
PROJECT = EXAMPLES / 'rule-project'
FILES = tuple(Path('review') / name for name in ('SKILL.md', 'check.py', 'settings.json'))


def analyze_rows(*rows):
    body = '\n'.join(json.dumps({'session_id':'sample', 'status':'ok', **row}) for row in rows)
    events = read_events(io.StringIO(body), Path('example.jsonl'))
    return analyze(events, PROJECT, dependency_files=FILES, include_context=True)


class BehaviorTests(unittest.TestCase):
    def test_chain_is_static_and_does_not_extend_model_input(self):
        data = analyze(load_events(EXAMPLES / 'rule-review.jsonl'), PROJECT,
                       dependency_files=FILES, include_context=True)
        report = data['attribution']
        self.assertEqual(['unknown','rule','rule','task','rule'], [c['reason'] for c in report['calls']])
        self.assertEqual((1,3,1), tuple(report['totals'][k] for k in ('rule_reads','direct_reads','indirect_reads')))
        self.assertEqual(4, report['coverage']['confirmed'])
        self.assertEqual(0, data['context']['insights']['metrics']['candidate_calls'])
        self.assertEqual(29, report['totals']['duplicate_bytes'])
        for name in ('rule_dependencies','SKILL.md','settings.json','require_source','source.md'):
            self.assertNotIn(name, json.dumps(evidence(data['context'])))

    def test_earlier_result_must_be_complete_and_available(self):
        a = dict(kind='file_read',path='x.md',output='text',ts='2026-01-01T00:00:00Z')
        b = dict(a,ts='2026-01-01T00:00:00.100Z')
        for changes in (dict(duration_ms=800), dict(output=dict(content='text',complete=False)),
                        dict(output=[dict(content='text',complete=False)]),
                        dict(output=dict(content='text',status='error')),
                        dict(output=dict(content='text',truncated=True))):
            with self.subTest(changes=changes):
                data = analyze_rows({**a, **changes}, b)
                self.assertFalse(data['attribution']['calls'][1]['candidate'])
                self.assertEqual(0, data['context']['insights']['metrics']['candidate_calls'])
        self.assertTrue(analyze_rows(dict(a,duration_ms=100), b)['attribution']['calls'][1]['candidate'])

    def test_paired_reads_use_the_start_time_and_available_duration(self):
        a = dict(kind='file_read', parent_id='first', path='x.md', ts='2026-01-01T00:00:00Z')
        b = dict(kind='tool_result', parent_id='first', output='abc')
        c = dict(kind='file_read', path='x.md', ts='2026-01-01T00:00:01Z', output='abc')
        for call, receipt in ((dict(a, duration_ms=2000), b), (a,dict(b,duration_ms=2000)),
                              (dict(a,ts='2026-01-01T00:00:02Z'),dict(b,ts=a['ts']))):
            self.assertFalse(analyze_rows(call,receipt,c)['attribution']['calls'][1]['candidate'])

    def test_paired_cancellation_on_call_never_enters_eligible_usage(self):
        call = dict(kind='file_read', parent_id='r', path='x.md', status='cancelled', duration_ms=500,
                    tokens_in=7, metadata=dict(cancelled_before_dispatch=True))
        receipt = dict(kind='tool_result', parent_id='r', status='cancelled')
        report = analyze_rows(call,receipt)['attribution']
        self.assertEqual(0, report['coverage']['eligible'])
        self.assertIsNone(report['coverage']['rate'])
        self.assertIsNone(report['totals']['tokens'])
        self.assertIsNone(report['totals']['tool_ms'])

    def test_result_reference_does_not_hide_a_later_call_timestamp(self):
        rows = [json.loads(line) for line in (EXAMPLES/'rule-review.jsonl').read_text(encoding='utf8').splitlines()]
        rule = dict(rows[1], ts='2026-01-01T09:00:03Z', parent_id='r')
        receipt = dict(id='receipt', kind='tool_result', session_id=rule['session_id'],
                       parent_id='r', output=rule.pop('output'), ts='2026-01-01T09:00:01Z')
        for key in ('rules', 'receipt'):
            rows[2]['metadata']['trigger']['event_id'] = key
            data = analyze_rows(rows[0],rule,receipt,rows[2])
            self.assertEqual('unknown',data['attribution']['calls'][1]['reason'])

    def test_trigger_cannot_use_an_unfinished_inline_read(self):
        events = load_events(EXAMPLES / 'rule-review.jsonl')
        events[1].duration_ms = 1500
        data = analyze(events, PROJECT, dependency_files=FILES)
        self.assertEqual('unknown', data['attribution']['calls'][1]['reason'])

    def test_historical_skill_can_have_a_condition_absent_from_the_current_file(self):
        for accepted in (False,True):
            events = load_events(EXAMPLES / 'rule-review.jsonl')
            events[2].output = 'If approved, inspect [the checker](check.py).'
            if accepted:
                events[3].metadata['condition_met'] = True
            data = analyze(events, PROJECT, dependency_files=FILES)
            self.assertEqual('rule' if accepted else 'unknown',data['attribution']['calls'][2]['reason'])

    def test_result_review_and_replay_conflict(self):
        prompt = dict(id='p',kind='prompt',input='Read x',metadata=dict(target='x.md',kind='task'))
        a = dict(id='first',kind='file_read',path='x.md',output='abc')
        b = dict(id='again',kind='file_read',path='x.md',parent_id='attempt')
        c = dict(kind='tool_result',parent_id='attempt',output='abc',
                 metadata=dict(required_review=True,trigger=dict(kind='task',event_id='p')))
        actual = analyze_rows(prompt,a,b,c)
        self.assertTrue(actual['attribution']['calls'][1]['recheck'])
        self.assertEqual(0, actual['context']['insights']['metrics']['candidate_calls'])
        duplicate = dict(c,metadata=dict(trigger=dict(kind='correction',event_id='p')))
        result = analyze_rows(prompt,a,b,c,duplicate)['attribution']['calls'][1]
        self.assertEqual(('unknown','conflict'), (result['reason'],result['evidence']))
        self.assertEqual(['correction', 'task'], result['clues'])
        self.assertIn(4, result['events'])

    def test_command_in_a_different_working_directory_is_not_the_referenced_script(self):
        rows = [json.loads(line) for line in (EXAMPLES/'rule-review.jsonl').read_text(encoding='utf8').splitlines()]
        script = dict(rows[3],kind='shell',tool='shell',input=dict(cmd='python review/check.py'),path='',output='done')
        self.assertEqual('rule',analyze_rows(*rows[:3],script)['attribution']['calls'][-1]['reason'])
        context = dict(kind='unknown',session_id=script['session_id'],
                       metadata=dict(record_role='turn_context',cwd='/outside'))
        self.assertEqual('unknown',analyze_rows(*rows[:3],context,script)['attribution']['calls'][-1]['reason'])
