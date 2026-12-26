"""The bytes attributed to one file must not make a whole batch look removable."""
import copy
import json
from pathlib import Path
import unittest

from agent_lens.analyze import analyze
from agent_lens.preflight import inspect_run
from agent_lens.schema import Event, load_events
from agent_lens.verification import verify

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def batch(*pairs, status='ok'):
    pairs = pairs or [('a.txt', 'alpha'), ('b.txt', 'beta')]
    return Event('', 'session', '', 'file_read', tool='read_files', status=status,
                 input={'paths': [p for p, _ in pairs]},
                 output={'files': [dict(path=p, content=t, complete=True) for p, t in pairs]})


def view(*rows):
    return analyze(rows, include_context=True)


class BatchReturns(unittest.TestCase):
    def test_reversed_outputs_preserve_identity_and_count_one_call(self):
        first = batch(('a.txt', '甲'), ('b.txt', 'text'))
        second = copy.deepcopy(first)
        second.output['files'].reverse()
        summary = view(first, second)
        self.assertEqual(['same_text', 'same_text'], [a['reason'] for a in summary['accesses'][2:]])
        m = summary['context']['insights']['metrics']
        self.assertEqual((1, 7), (m['candidate_calls'], m['candidate_bytes']))
        self.assertEqual([1], m['evidence']['candidate_calls'])
        public, _ = inspect_run([first, second])
        self.assertEqual(4, public['attributed_reads'])
        self.assertNotIn('a.txt', json.dumps(public))

    def test_mixed_batch_retains_file_evidence_but_not_savings(self):
        report = view(batch(), batch(('a.txt', 'alpha'), ('b.txt', 'updated')))
        unchanged, changed = report['accesses'][2:]
        self.assertEqual('same_text', unchanged['reason'])
        self.assertIn('mixed_batch', unchanged['tags'])
        self.assertEqual('changed_text', changed['reason'])
        self.assertEqual(5, unchanged['duplicate_bytes'])
        self.assertFalse(unchanged['candidate'])
        self.assertEqual(0, report['context']['insights']['metrics']['candidate_calls'])

    def test_incomplete_ambiguous_and_mislabeled_returns(self):
        for edit in (
            lambda f: f.pop(), lambda f: f.append(dict(f[1])), lambda f: f[1].update(path='a.txt'),
            lambda f: f[1].update(path='other.txt'), lambda f: f[0].update(complete=1),
            lambda f: f[0].pop('complete'), lambda f: f[1].update(truncated=True),
            lambda f: f[1].update(status='error'), lambda f: f[1].update(content=''),
            lambda f: f[0].update(offset=2),
            lambda f: f[1].update(content='... output truncated'), lambda f: f[1].update(content=7),
        ):
            other = batch()
            edit(other.output['files'])
            summary = view(batch(), other)
            self.assertFalse(any(r['candidate'] for r in summary['accesses']))
            self.assertFalse(any(r.get('attributed') for r in summary['accesses'][2:]))

    def test_flat_output_and_wrapped_calls_are_not_split_by_position(self):
        for output in ('alpha\nbeta', '==> a.txt <==\nalpha\n==> b.txt <==\nbeta', ['alpha','beta']):
            first = batch()
            first.output = output
            public, _ = inspect_run([first, copy.deepcopy(first)])
            self.assertEqual(0, public['attributed_reads'])
            self.assertEqual({'multiple_reads': 2}, public['blockers'])
        wrapped = batch()
        wrapped.kind, wrapped.input = 'shell', {'cmd': 'cat a.txt b.txt; echo done'}
        self.assertEqual(0, inspect_run([wrapped, copy.deepcopy(wrapped)])[0]['attributed_reads'])

    def test_partial_requests_and_shell_results_are_never_whole_files(self):
        for extra in ({'StartLine': 2}, {'offset': 5}, {'limit': 8}, {'range': '1-2'}):
            row = batch()
            row.input.update(extra)
            self.assertEqual(0, inspect_run([row, copy.deepcopy(row)])[0]['attributed_reads'])
        row = batch()
        row.kind, row.input = 'shell', {'cmd': 'head a.txt b.txt'}
        self.assertEqual(0, inspect_run([row, copy.deepcopy(row)])[0]['attributed_reads'])

    def test_reject_inconsistent_envelopes(self):
        for field in ({'status': 'error'}, {'complete': False}, {'exception': 'failed'},
                      {'error': 'io'}, {'truncated': True}, {'exit_code': 1}):
            row = batch()
            row.output.update(field)
            self.assertEqual(0, inspect_run([batch(), row])[0]['candidates'])

    def test_relative_names_respect_the_recorded_session_directory(self):
        context = Event('', 'session', '', metadata={'record_role': 'turn_context', 'cwd': '/repo'})
        second = batch()
        for item in second.output['files']:
            item['path'] = '/repo/' + item['path']
        public, _ = inspect_run([context, batch(), second])
        self.assertEqual((4, 1), (public['attributed_reads'], public['candidates']))

    def test_a_resolved_batch_is_not_a_blocker_for_a_later_partial_read(self):
        partial = Event('', 'session', '', 'file_read', status='ok', path='a.txt',
                        input={'StartLine': 2, 'EndLine': 2}, output='partial')
        public, _ = inspect_run([batch(), partial])
        self.assertEqual({'range': 1}, public['blockers'])
        self.assertEqual({'no_marker': 1}, public['unknown_context'])
        self.assertEqual(1, public['turns'][0]['unknown_without_marker'])

    def test_explicit_paths_on_separate_result_only(self):
        rows = []
        for key in ('call-1', 'call-2'):
            e = batch()
            result = Event('', 'session', '', 'tool_result', status='ok', parent_id=key, output=e.output)
            e.parent_id = key
            e.output = ''
            rows.extend([e, result])
        self.assertEqual(1, inspect_run(rows)[0]['candidates'])
        rows[-1].metadata['truncated'] = True
        self.assertEqual(0, inspect_run(rows)[0]['candidates'])

    def test_retest_requires_all_baseline_read_targets(self):
        def log(name, reads):
            events = load_events(EXAMPLES/f'retest-{name}.jsonl')
            for e in reads:
                e.session_id = events[0].session_id
            events[1:4 if name=='before' else 2] = reads
            return view(*events)['context']['insights']
        old = log('before', [batch(), batch()])
        current = log('after', [batch()])
        self.assertTrue(verify(old['baseline'], current['baseline'])['verified'])
        missing = log('after', [batch(('b.txt','beta'), ('c.txt','extra'))])
        self.assertFalse(verify(old['baseline'], missing['baseline'])['comparable'])
        for card in old['cards']:
            if card.get('path') in ('a.txt','b.txt') and card['code'] in ('repeat_return','redundant_read'):
                pair = verify(old['baseline'],missing['baseline'],card['id'])
                self.assertEqual(card['path']=='b.txt',pair['verified'])
        opaque = batch()
        opaque.output = 'combined'
        after = log('after',[opaque])
        self.assertFalse(verify(old['baseline'], after['baseline'])['verified'])
        extra = batch(('a.txt', 'alpha'), ('b.txt', 'beta'), ('c.txt', 'new'))
        mixed = log('after', [batch(), extra])
        self.assertFalse(verify(old['baseline'], mixed['baseline'])['comparable'])
        heads = [Event('', 'session', '', 'shell', tool='exec_command', status='ok',
                       input={'cmd': 'head -n 1 ' + name}, output='first line')
                 for name in ('a.txt', 'b.txt')]
        partial = log('after', heads)
        self.assertFalse(verify(old['baseline'], partial['baseline'])['verified'])

    def test_same_path_after_a_checkpoint_is_not_a_candidate(self):
        reset = Event('', 'session', '', metadata={'record_role':'compacted'})
        first = batch()
        self.assertEqual(0, inspect_run([first, reset, batch()])[0]['candidates'])
        first.output = 'opaque'
        public, _ = inspect_run([first, reset, batch()])
        self.assertEqual(2, public['unknown_context']['context_restore'])
        self.assertEqual(0,public['unknown_context'].get('no_marker',0))
