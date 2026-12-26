import io
import json
import unittest
from pathlib import Path

from agent_lens.analyze import analyze
from agent_lens.schema import error_signal, execution_failed, load_events, read_events


def snapshot(**values):
    return {"type": "event_msg", "payload": {"type": "token_count", "info": values}}


def usage(response, **values):
    return {"type": "token_usage_record", "payload": {"response_id": response, **values}}


def parse(*rows):
    return read_events(io.StringIO(json.dumps(rows)), Path("uploaded.json"))


class UsageTests(unittest.TestCase):
    def test_replicated_receipts_keep_verified_response_increments_once(self):
        def receipt(tokens, response='r'):
            return dict(kind='tool_result', parent_id='op', response_id=response, status='ok',
                        tokens_in=tokens, output='text', metadata=dict(model='m', billing_expected_records=1,
                            billing=dict(model='m', amount=0.15, rate_version='v1', currency='USD',
                                         cache_relation='none')))
        start = dict(kind='file_read', parent_id='op', path='a.md')
        for readings in ((7,9), (9,7), (7,7), (7,9,9,12,12), (0,9)):
            with self.subTest(readings=readings):
                events = parse(start, *(receipt(t) for t in readings))
                growth = max(readings) > readings[0]
                report = analyze(events, include_context=True)
                self.assertEqual({i:1 for i in range(2,len(events))}, report['replicas'])
                self.assertEqual((1,1,max(readings)), tuple(report[k] for k in ('tool_calls','tool_results','tokens')))
                info = report['context']['insights']
                tables = report['attribution']
                for metrics in (tables['calls'][0], tables['totals'], tables['by_reason']['unknown'],
                                info['metrics'], info['turns'][0]['metrics']):
                    self.assertEqual((max(readings),0.15), (metrics['tokens'],metrics['cost']))
                for level in (info, info['turns'][0]):
                    bill = level['baseline']['billing']
                    self.assertEqual((1,1,'0.15'), tuple(bill[k] for k in
                                     ('usage_records','billed_records','subtotal')))
                    self.assertEqual('unknown' if growth else 'complete', bill['state'])
                self.assertEqual(max(readings), analyze(events)['tokens'])
        # A distinct response is not an incremental replay of the original receipt.
        self.assertEqual(7, analyze(parse(start,receipt(7),receipt(9,'other')))['tokens'])

    def test_cache_and_output_growth_on_duplicate_tool_result(self):
        def receipt(cached, output):
            return dict(kind='tool_result',parent_id='op',response_id='r',status='ok',output='text',
                        tokens_in=8,tokens_out=output,metadata=dict(
                            model='m',billing_expected_records=1,cache_relation='included',
                            cached_input_tokens=cached,billing=dict(model='m',amount=0.15,
                            rate_version='r1',currency='USD',cache_relation='included')))
        start = dict(kind='file_read',parent_id='op',path='a.md')
        events = parse(start,receipt(1,1),receipt(4,1),receipt(4,3),receipt(4,3))
        report = analyze(events,include_context=True)
        totals = report['attribution']['totals']
        self.assertEqual((8,3,4,11,0.15), tuple(totals[k] for k in
                         ('input_tokens','output_tokens','cache_read_tokens','tokens','cost')))
        self.assertEqual(4,report['token_usage']['cached_input_tokens'])
        base = report['context']['insights']['baseline']
        self.assertEqual([2,3],base['evidence']['usage_updates'])
        self.assertEqual('unknown',base['billing']['state'])

    def test_response_growth_keeps_token_delta_without_rebilling(self):
        def billed(kind, tokens, response='r1', amount=0.15):
            return dict(kind=kind, parent_id='op', response_id=response, tokens_in=tokens,
                        status='ok', path='a.md', output='text' if kind == 'tool_result' else '',
                        metadata=dict(model='m', billing_expected_records=1, billing=dict(
                            model='m', amount=amount, rate_version='v1', currency='USD', cache_relation='none')))
        for response,amount,expected,price in [('r1',0.15,9,0.15),('r2',0.15,16,0.30),('r1',0.4,9,None)]:
            with self.subTest(response=response, amount=amount):
                events = parse(billed('file_read',7), billed('tool_result',9,response,amount))
                report = analyze(events, include_context=True)
                info = report['context']['insights']
                tables = report['attribution']
                for metrics in (tables['calls'][0],tables['totals'],tables['by_reason']['unknown'],info['metrics']):
                    self.assertEqual((expected,price), (metrics['tokens'],metrics['cost']))
                if response == 'r1':
                    bill = info['baseline']['billing']
                    self.assertEqual((1,'0.15'), (bill['billed_records'],bill['subtotal']))
                    self.assertNotEqual('complete', bill['state'])
                    self.assertIsNone(bill['basis'])

    def test_conflicting_replica_invoice_blocks_attribution(self):
        def receipt(amount):
            return dict(kind='tool_result',parent_id='op',status='ok',output='text',tokens_in=4,
                        metadata=dict(model='m', billing=dict(model='m',amount=amount,rate_version='v1',
                                                             currency='USD',cache_relation='none')))
        start = dict(kind='file_read',parent_id='op',path='a.md')
        for amount,expected in [(0.1,0.1),(0.2,None)]:
            result = analyze(parse(start,receipt(0.1),receipt(amount)))['attribution']
            self.assertEqual((4,expected),(result['totals']['tokens'],result['totals']['cost']))

    def test_missing_fields_are_distinct_from_zero_or_null_marker(self):
        for missing,expected in [(['output_tokens','cache_read_tokens'],(None,None)),
                                 (None,(0,0)),([], (0,0))]:
            row = dict(kind='file_read',status='ok',path='a.md',tokens_in=7,tokens_out=0,
                       metadata=dict(usage_missing=missing,cache_read_tokens=0))
            report = analyze(parse(row))['attribution']
            for table in (report['totals'],report['calls'][0]):
                self.assertEqual(expected, (table['output_tokens'],table['cache_read_tokens']))
                self.assertEqual(7, table['input_tokens'])

    def test_total_only_snapshots_are_reconciled_without_inventing_a_breakdown(self):
        lump = snapshot(total_token_usage={"total_tokens": 10})
        split = snapshot(total_token_usage={"input_tokens": 9, "output_tokens": 2, "total_tokens": 11})
        result = analyze(parse(lump, lump))
        self.assertEqual(result["tokens"], 10)
        self.assertEqual(result["token_usage"]["unsplit_tokens"], 10)
        result = analyze(parse(lump, lump, split))
        self.assertEqual(result["tokens"], 11)
        self.assertEqual(result["token_usage"]["unsplit_tokens"], 0)
        self.assertEqual(analyze(parse(lump, usage("r", usage={"input_tokens": 9})))["tokens"], 9)

    def test_claude_same_message_in_different_sessions_and_early_empty_usage(self):
        def row(sid, value):
            return {"type": "assistant", "sessionId": sid, "message": {
                "id": "same", "content": "hi", "usage": {"input_tokens": value}}}
        self.assertEqual(analyze(parse(row("a", 0), row("a", 3), row("a", 3), row("b", 3)))["tokens"], 6)

    def test_thread_records_supersede_legacy_snapshots_and_include_compactions(self):
        events = load_events(Path(__file__).parent / "fixtures/usage-codex.jsonl")
        self.assertEqual([e.tokens_in + e.tokens_out for e in events], [0, 0, 110, 85, 0, 20, 0, 0])
        self.assertEqual(sum(e.metadata.get("cached_input_tokens", 0) for e in events), 132)
        self.assertEqual(analyze(events)["tokens"], 215)
        self.assertEqual(events[0].metadata["session_title"], "Fixture")
        self.assertEqual(events[0].metadata["originator"], "Codex Desktop")
        self.assertEqual(events[2].metadata["model"], "example")
        self.assertEqual(events[3].input["thread_token_usage"]["input_tokens"], 180)

    def test_legacy_cumulative_counts_never_count_the_same_snapshot_twice(self):
        part = {"input_tokens": 12, "output_tokens": 3, "cached_input_tokens": 9}
        first = snapshot(total_token_usage=part, last_token_usage=part)
        second = snapshot(total_token_usage={k: 2 * v for k, v in part.items()}, last_token_usage=part)
        events = parse(first, first, second, first, second, snapshot())
        self.assertEqual([e.tokens_in for e in events], [12, 0, 12, 0, 0, 0])
        self.assertEqual([e.tokens_out for e in events], [3, 0, 3, 0, 0, 0])
        self.assertEqual(sum(e.metadata.get("cached_input_tokens", 0) for e in events), 18)

    def test_legacy_increment_only_is_additive_and_can_be_followed_by_snapshot(self):
        old = snapshot(last_token_usage={"input_tokens": 12, "output_tokens": 3})
        events = parse(old, old, snapshot(total_token_usage={"input_tokens": 24, "output_tokens": 6}))
        self.assertEqual([e.tokens_in + e.tokens_out for e in events], [15, 15, 0])

    def test_deduplication_is_scoped_to_session_and_response_not_token_amount(self):
        part = {"input_tokens": 12, "output_tokens": 3}
        one = usage("r1", session_id="one", usage=part)
        two = usage("r2", session_id="one", usage=part)
        other = usage("r1", session_id="two", usage=part)
        events = parse(one, other, one, two, other)
        self.assertEqual([e.tokens_in + e.tokens_out for e in events], [15, 15, 0, 15, 0])

    def test_pasted_excerpt_without_session_meta_does_not_create_a_phantom_session(self):
        old = snapshot(total_token_usage={"input_tokens": 100, "output_tokens": 3})
        thread = usage("r1", thread_id="one", thread_token_usage={"input_tokens": 120, "output_tokens": 4})
        for records in ((old, thread, old), (thread, old)):
            events = parse(*records)
            self.assertEqual({e.session_id for e in events}, {"one"})
            self.assertEqual(sum(e.tokens_in + e.tokens_out for e in events), 124)

    def test_thread_totals_and_legacy_only_sessions_remain_independent(self):
        old = snapshot(total_token_usage={"input_tokens": 2})
        events = parse({"type": "session_meta", "payload": {"id": "A"}}, old,
                       {"type": "session_meta", "payload": {"id": "B"}}, old,
                       usage("r1", usage={"input_tokens": 2}, thread_token_usage={"input_tokens": 20}),
                       usage("r2", usage={"input_tokens": 7}),
                       usage("r3", thread_token_usage={"input_tokens": 30}))
        self.assertEqual([e.tokens_in for e in events], [0, 2, 0, 0, 20, 7, 3])

    def test_metadata_from_supported_adapters_skips_tool_arguments(self):
        events = parse({"type": "custom-title", "customTitle": "Local example"},
                       {"type": "assistant", "message": {"model": "claude-test", "content": "Hi"}},
                       {"kind": "llm-text", "modelID": "opencode-test"},
                       {"type": "response_item", "payload": {"type": "function_call", "name": "shell",
                                                             "arguments": {"model": "not-a-model"}}})
        self.assertEqual(events[0].source, "claude_code")
        self.assertEqual(events[0].metadata["session_title"], "Local example")
        self.assertEqual(events[1].metadata["model"], "claude-test")
        self.assertEqual(events[2].metadata["model"], "opencode-test")
        self.assertNotIn("model", events[3].metadata)


class ToolOutcomeTests(unittest.TestCase):
    header = "Script completed\nWall time: 0.5 seconds\nOutput:\n"

    def test_codex_text_blocks_and_script_output_have_authoritative_exit_codes(self):
        for code in (0, 1, -1):
            body = json.dumps({"exit_code": code, "output": "Error example"})
            for value in (self.header + body,
                          {"type": "input_text", "text": body},
                          [{"type": "input_text", "text": self.header}, {"type": "input_text", "text": body}],
                          [{"text": f"Chunk ID: x\nWall time: 0.1 seconds\nProcess exited with code {code}\nOutput:\nError"}]):
                with self.subTest(code=code, value=value):
                    self.assertIs(execution_failed(value), code != 0)
                    self.assertIs(error_signal(value), code != 0)
        self.assertTrue(execution_failed([{"text": '{"exit_code":0}'}, {"text": '{"exit_code":1}'}]))

    def test_nested_examples_are_not_exit_headers(self):
        for value in ('Example:\nProcess exited with code 1', 'Example: {"exit_code": 1}',
                      self.header + 'Here is an example:\n{"exit_code": 1}',
                      self.header + '{"output": "Process exited with code 1"}',
                      {"output": [{"text": "Process exited with code 1"}]},
                      {"output": '{"exit_code": 1}'}, {"exit_code": "unknown"}):
            with self.subTest(value=value):
                self.assertIsNone(execution_failed(value))
                self.assertFalse(error_signal(value))
        self.assertFalse(error_signal([{"text": self.header}, {"text": '{"exit_code":0}'}, {"text": "Error fixture"}]))
        self.assertTrue(error_signal([{"text": self.header}, {"text": "Traceback (most recent call last):"}]))
