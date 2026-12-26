"""Synthetic calls only. No graph or trace path is opened."""
import json
import io
import unittest
from pathlib import Path

from agent_lens.analyze import analyze
from agent_lens.attribution import attribute
from agent_lens.instructions import Instructions
from agent_lens.schema import Event, read_events


def event(key, kind='file_read', *, meta=None, sid='private-session', **fields):
    fields.setdefault('status', 'ok')
    return Event(key, sid, fields.pop('ts', ''), kind, metadata=meta or {}, **fields)


def graph():
    nodes = [dict(id=name, path=name, kind=kind, bytes=123, status='parsed') for name, kind in (
        ('AGENTS.md', 'rule'), ('docs/a.md', 'prompt'), ('docs/b.md', 'prompt'),
        ('check.py', 'script'), ('inner.md', 'reference'))]
    edges = [dict(source='AGENTS.md', line=n, target=t, relation='reference', status='parsed')
             for n, t in enumerate(('docs/a.md', 'docs/b.md', 'check.py'), 1)]
    edges.append(dict(source='check.py', line=1, target='inner.md', relation='reference', status='parsed'))
    return dict(nodes=nodes, edges=edges)


def trigger(kind='rule', key='load', *lines):
    value = dict(kind=kind, event_id=key)
    if kind == 'rule':
        value['rule_ref'] = [dict(file='AGENTS.md', line=n) for n in lines or (1,)]
    return value


def load(**fields):
    return event('load', path='AGENTS.md', output='read docs/a.md\nread docs/b.md\nrun check.py', **fields)


def view(*events, project=None, refs=None):
    return attribute(events, analyze(events), graph() if refs is None else refs, project=project)


class AttributionTests(unittest.TestCase):
    def test_rework_tracks_interleaved_deliveries_by_target(self):
        def deliver(name):
            return event('sent-' + name,'assistant',path=name,meta=dict(delivery=True))

        a, b = deliver('a.md'), deliver('b.md')
        note = event('issue','prompt',meta=dict(kind='correction',target=['a.md','b.md']))
        changes = [event(name,'file_write',path=name,meta=dict(trigger=trigger('correction','issue')))
                   for name in ('a.md','b.md')]
        self.assertEqual([4],view(a,note,changes[0],b,a)['rework_indices'])
        self.assertEqual([4],view(a,b,note,changes[0],a)['rework_indices'])
        self.assertEqual([5,6],view(a,b,note,*changes,b,a,a)['rework_indices'])
        batch = event('last','assistant',meta=dict(delivery=True,target=['a.md','b.md']))
        self.assertEqual([5],view(a,b,note,*changes,batch,b,a)['rework_indices'])

    def test_duplicate_correction_after_normalization_counts_once(self):
        note = dict(id='note',kind='prompt',metadata=dict(kind='correction',target='a.md'))
        rows = [dict(kind='assistant',metadata=dict(delivery=True)),note,note,
                dict(kind='file_write',status='ok',path='a.md',metadata=dict(trigger=trigger('correction','note'))),
                dict(kind='assistant',metadata=dict(delivery=True))]
        report = analyze(read_events(io.StringIO(json.dumps(rows)),Path('input.json')))['attribution']
        self.assertEqual((1,1,'correction'), (report['corrections'],report['rework'],report['calls'][0]['reason']))

    def test_unread_or_contradicted_rule_lines_are_unknown(self):
        for output in ('unrelated','read docs/b.md'):
            source = event('load',path='AGENTS.md',output=output)
            self.assertTrue(all(rule['state']=='unknown' for rule in view(source)['by_rule']))

    def test_one_call_two_rules(self):
        names = ['docs/a.md', 'docs/b.md']
        batch = event('batch', input={'paths': names}, tokens_in=12, tokens_out=2, meta=dict(
            model='private-model', injected_bytes=9, trigger=trigger('rule', 'load', 1, 2),
            billing=dict(model='private-model', amount=0.15, rate_version='r1',
                         currency='USD', cache_relation='none')),
            output={'files': [dict(path=p, content='甲', complete=True) for p in reversed(names)]})
        result = view(load(), batch)
        row, group = result['calls'][1], result['by_reason']['rule']
        self.assertEqual((1, 2, 2), (group['calls'], group['reads'], len(row['rules'])))
        self.assertTrue(all(r['confirmed'] for r in row['rules']))
        self.assertEqual((14, 0.15, 6, 9), tuple(group[k] for k in
            ('tokens', 'cost', 'return_bytes', 'injected_bytes')))
        self.assertEqual((1, 0.15), (result['totals']['shared_calls'], result['totals']['cost']))
        self.assertEqual((1, 2), (result['totals']['rule_reads'], result['totals']['direct_reads']))
        for rule in result['by_rule'][:2]:
            self.assertEqual((1, 1, 1, None), tuple(rule[k] for k in ('calls','sessions','shared_calls','cost')))
        self.assertEqual(0.5, result['coverage']['rate'])
        self.assertEqual(2, sum(r['calls'] for r in result['by_reason'].values()))
        for private in ('private', 'AGENTS.md', 'docs/', 'check.py', '甲'):
            self.assertNotIn(private, json.dumps(result, ensure_ascii=False))

    def test_reference_only(self):
        result = view(load(), event('read', path='docs/a.md', output='text'))
        row = result['calls'][1]
        self.assertEqual(('unknown', 'clue', False), (row['reason'], row['evidence'], row['rules'][0]['confirmed']))
        self.assertEqual(('unknown', 1), (result['by_rule'][0]['state'], result['by_rule'][0]['missing']))
        self.assertEqual('not_triggered', result['by_rule'][1]['state'])
        self.assertEqual('unknown', view()['by_rule'][0]['state'])

    def test_followup_vs_correction(self):
        rows = []
        for kind in ('task', 'followup', 'correction'):
            rows.append(event(kind, 'prompt', input='private', meta=dict(kind=kind, target='out.md')))
            rows.append(event(kind+'-call', 'file_write', path='out.md', meta=dict(trigger=trigger(kind, kind))))
        result = view(*rows)
        self.assertEqual(['task','followup','correction'], [r['reason'] for r in result['calls']])
        self.assertEqual((1, 1, 0), tuple(result[k] for k in ('followups','corrections','rework')))
        self.assertEqual(1, result['coverage']['rate'])

    def test_cancellation_and_missing_usage(self):
        cancel = event('x', status='cancelled', tokens_in=30, duration_ms=8,
                       meta=dict(cancelled_before_dispatch=True))
        empty = view(cancel)
        self.assertIsNone(empty['coverage']['rate'])
        self.assertEqual(0, empty['totals']['calls'])
        more = view(cancel, event('y', status='cancelled'), event('z', status=''))
        self.assertEqual((3, 1, 2, 0), tuple(more['coverage'][k] for k in
                         ('attempts','cancelled_before_dispatch','eligible','rate')))
        for field in ('cost','tokens','activity_ms','tool_ms','injected_bytes'):
            self.assertIsNone(more['totals'][field])

    def test_overlap_and_untimed(self):
        result = view(event('a', ts='2026-01-01T00:00:00Z', duration_ms=800),
                      event('b', ts='2026-01-01T00:00:00.500Z', duration_ms=700), event('c'))
        m = result['by_reason']['unknown']
        self.assertEqual((1500, 1200, 2, 2, 3), tuple(m[k] for k in
                         ('tool_ms','activity_ms','timed','measured','calls')))

    def test_context_is_not_disk_size(self):
        row = event('run', 'shell', input={'cmd':'python check.py'}, meta=dict(trigger=trigger('rule','load',3)))
        report = view(load(), row)
        self.assertEqual('rule', report['calls'][1]['reason'])
        self.assertEqual(123, report['totals']['rule_bytes'])
        self.assertEqual(0, report['totals']['indirect_reads'])
        for k in ('tokens', 'return_bytes', 'injected_bytes'):
            self.assertIsNone(report['by_reason']['rule'][k])
        self.assertEqual(1, view(event('i', path='inner.md', output='data'))['totals']['indirect_reads'])

    def test_rework_by_delivery(self):
        delivered = event('sent', 'assistant', meta={'delivery':True})
        note = event('issue', 'prompt', meta=dict(kind='correction', target='draft.md'))
        changes = [event(str(i), 'file_write', path='draft.md',
                         meta=dict(trigger=trigger('correction','issue'))) for i in range(3)]
        redelivery = event('new', 'assistant', meta=dict(delivery=True))
        result = view(delivered, note, note, *changes, redelivery)
        self.assertEqual((1, 1), (result['corrections'], result['rework']))
        self.assertEqual(0, view(delivered, note, redelivery)['rework'])
        self.assertEqual(0, view(note, *changes, redelivery)['rework'])
        self.assertEqual(0, view(delivered, note, *changes)['rework'])


    def test_conflicts_and_untrusted_references(self):
        prompt = event('p','prompt', meta=dict(kind='task', target='docs/a.md'))
        match = event('read', path='docs/a.md', meta={'trigger':[trigger(), trigger('task','p')]})
        result = view(prompt, load(), match)
        row = result['calls'][-1]
        self.assertEqual(('unknown','conflict'), (row['reason'],row['evidence']))
        self.assertEqual([0,1,2], row['events'])
        self.assertEqual(0, result['by_reason']['rule']['calls'])
        match.metadata['trigger'] = trigger()
        for rows in ((match, load()), (load(sid='other'), match), (load(status='error'),match),
                     (load(meta=dict(branch_id='b')), match), (load(meta=dict(truncated=True)), match),
                     (load(), event('x', path='other/docs/a.md', meta={'trigger':trigger()}))):
            self.assertEqual(0, view(*rows)['coverage']['confirmed'])
        for bad in ([], {}, 5, None, {'kind':[]}, {'kind':'rule','event_id':['bad']},
                    {'kind':'rule','event_id':'load','rule_ref':{'file':'AGENTS.md','line':True}}):
            match.metadata['trigger'] = bad
            self.assertEqual(0, view(load(), match)['coverage']['confirmed'])

    def test_rule_scope_and_explicit_absolute_project(self):
        project = Instructions(Path('/repo'))
        source = load()
        source.path = '/repo/AGENTS.md'
        target = event('read', path='/repo/docs/a.md', meta={'trigger':trigger()})
        self.assertEqual(1, view(source,target,project=project)['coverage']['confirmed'])
        target = event('read', path='/other/docs/a.md', meta={'trigger':trigger()})
        self.assertEqual(0, view(source,target,project=project)['coverage']['confirmed'])
        refs = graph()
        refs['edges'][0]['negative'] = True
        self.assertEqual(0, view(load(), event('r',path='docs/a.md',meta={'trigger':trigger()}),
                                 refs=refs)['coverage']['confirmed'])

    def test_review_and_reuse_are_independent_of_trigger(self):
        first = event('a',path='docs/a.md',output='text')
        second = event('b',path='docs/a.md',output='text',meta=dict(trigger=trigger()))
        result = view(load(),first,second)
        self.assertEqual(1, result['totals']['candidate_calls'])
        second.metadata['required_review'] = True
        result = view(load(),first,second)
        self.assertEqual((True,4,False), tuple(result['calls'][-1][k] for k in
                                               ('recheck','duplicate_bytes','candidate')))
        self.assertEqual(0, result['totals']['candidate_calls'])

    def test_recovery_requires_exact_target_and_scope(self):
        broken = event('fail','shell',status='error',input={'cmd':'pytest a.py'},output='1 failed')
        for name, reason in [('b.py','unknown'),('a.py','recovery')]:
            follow = event('retry','shell',input={'cmd':'pytest '+name}, output='1 passed',
                           meta={'trigger':trigger('recovery','fail')})
            self.assertEqual(reason, view(broken,follow)['calls'][1]['reason'])

    def test_prompt_requires_explicit_target_and_current_turn(self):
        note = event('u','prompt',input='test',meta=dict(target='a.py'))
        follow = event('read',path='a.py',meta={'trigger':trigger('task','u')})
        self.assertEqual('task',view(note,follow)['calls'][-1]['reason'])
        self.assertEqual('unknown',view(note,event('c'),event('q','prompt'),follow)['calls'][-1]['reason'])
        for bad in ('other.py',None):
            note.metadata['target'] = bad
            self.assertEqual('unknown',view(note,follow)['calls'][-1]['reason'])


    def test_malformed_incomplete_or_media_returns_are_not_counted(self):
        for output, meta in [(dict(files=[{}]), {}), (['a', {}], {}), ('text truncated', {}),
                             ('x', dict(media=True)), (dict(content='x', truncated=True), {}),
                             (dict(content='x', complete=False), {}), (['binary'], dict(media_digest='hash', media=True))]:
            row = event('file',path='docs/a.md', output=output, meta=meta)
            report = view(row)
            self.assertIsNone(report['totals']['return_bytes'])
            self.assertEqual(0, report['totals']['direct_reads'])

    def test_rule_text_conditions_and_missing_results(self):
        refs = graph()
        refs['edges'][0]['condition'] = 'conditional'
        target = event('r',path='docs/a.md',output='content',meta=dict(trigger=trigger()))
        self.assertEqual(0, view(load(),target,refs=refs)['coverage']['confirmed'])
        target.metadata['condition_met'] = True
        self.assertEqual(1, view(load(),target,refs=refs)['coverage']['confirmed'])
        for text in ('read docs/b.md','no longer applies',''):
            source = event('load',path='AGENTS.md',output=text)
            self.assertEqual(0, view(source,target)['coverage']['confirmed'])
        instructions = Instructions(Path('/repo'), documents=[dict(name='AGENTS.md',lines=['review docs/a.md'])])
        self.assertEqual(0, view(load(),target,project=instructions)['coverage']['confirmed'])
        pending = event('x',path='docs/a.md',status='',parent_id='running',meta=dict(trigger=trigger()))
        self.assertEqual(0, view(load(),pending)['coverage']['confirmed'])

    def test_rework_excludes_different_artifacts(self):
        note = event('issue','prompt',meta=dict(kind='correction',target='draft.md'))
        change = event('edit','file_write',path='draft.md',meta=dict(trigger=trigger('correction','issue')))
        for before,after,expected in [('draft.md','else.md',0),('else.md','draft.md',0),('draft.md','draft.md',1)]:
            source = event('first','assistant',path=before,meta={'delivery':True})
            result = event('last','assistant',meta=dict(delivery=True,target=after))
            self.assertEqual(expected, view(source,note,change,result)['rework'])

    def test_retry_must_have_confirmed_failure_and_same_command(self):
        for cmd,output,status,follow in [
            ('python build.py','Error: copied','', 'python build.py'),
            ('python -c "open(\'a.txt\')"',"FileNotFoundError: no such file: 'a.txt'",
             'error','python -c "open(\'src/a.txt\')"')]:
            failed = event('fail','shell',status=status,input={'cmd':cmd},output=output)
            next_call = event('retry','shell',input={'cmd':follow},output='Command output: text',
                              meta={'trigger':trigger('recovery','fail')})
            self.assertEqual('unknown', view(failed,next_call)['calls'][-1]['reason'])

    def test_contradictory_usage_and_partial_billing_are_unknown(self):
        for meta in (dict(usage_basis='snapshot'),dict(usage_basis='older_or_reset'),
                     dict(usage_role='CHECKPOINT')):
            self.assertIsNone(view(event('call',tokens_in=8,meta=meta))['totals']['tokens'])
        billed = event('b',tokens_in=20,meta=dict(billing_conflict=True,model='m',
            billing=dict(amount=3.4,currency='USD',model='m',rate_version='r',cache_relation='none')))
        self.assertIsNone(view(billed)['totals']['cost'])


    def test_skill_trigger_needs_observed_skill_and_exact_line(self):
        refs = graph()
        refs['nodes'][1]['kind'] = 'skill'
        refs['edges'].append(dict(source='docs/a.md', line=2, target='docs/b.md', relation='reference',
                                  status='parsed'))
        t = dict(kind='rule', event_id='skill', rule_ref=dict(file='docs/a.md',line=2))
        read = event('read',path='docs/b.md',output='content',meta=dict(trigger=t))
        for body,expected in [('recheck b.md','unknown'),('first\nrecheck b.md','rule')]:
            source = event('skill',path='docs/a.md',output=body)
            result = view(source,read,refs=refs)['calls'][1]
            self.assertEqual(expected, result['reason'])
            self.assertEqual(expected=='rule', result['recheck'])

    def test_result_only_billing_and_reference_deduplication(self):
        start = event('a', path='AGENTS.md', parent_id='first')
        result = event('load','tool_result',parent_id='first',output='read docs/a.md')
        second = event('b', path='docs/a.md', parent_id='second')
        receipt = event('c','tool_result',parent_id='second',output='data',tokens_in=9,tokens_out=2,
                        meta=dict(trigger=[trigger(),trigger()], cached_input_tokens=5))
        report = view(start,result,second,receipt,receipt)
        self.assertEqual((2,1), tuple(report['coverage'][k] for k in ('attempts','confirmed')))
        row = report['calls'][1]
        self.assertEqual((11,5,4,False), tuple(row[k] for k in
                         ('tokens','cache_read_tokens','return_bytes','shared')))
        self.assertEqual(1,len(row['rules']))
        self.assertEqual(11,report['by_rule'][0]['tokens'])

    def test_review_rule_matching_is_not_a_trigger(self):
        review = event('load',path='AGENTS.md',output='recheck docs/a.md')
        first = event('a',path='docs/a.md',output='body')
        second = event('b',path='docs/a.md',output='body')
        self.assertTrue(view(review,first,second)['calls'][-1]['candidate'])
        second.metadata['trigger'] = trigger()
        row = view(review,first,second)['calls'][-1]
        self.assertTrue(row['recheck'])
        self.assertFalse(row['candidate'])
