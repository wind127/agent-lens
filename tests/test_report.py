import tempfile
import unittest
from pathlib import Path

from agent_lens.analyze import analyze, compare
from agent_lens.report import export_report
from agent_lens.schema import load_events

ROOT = Path(__file__).resolve().parents[1]


class ReportTests(unittest.TestCase):
    def test_behavior_aggregates_do_not_embed_dependency_contents(self):
        root = ROOT / 'examples'
        events = load_events(root / 'rule-review.jsonl')
        summary = analyze(events, root / 'rule-project', include_context=True,
                          dependency_files=tuple(Path('review') / f for f in ('SKILL.md','check.py','settings.json')))
        with tempfile.TemporaryDirectory() as tmp:
            output = export_report(Path(tmp) / 'review.html', events, summary)
            body = output.read_text(encoding='utf-8')
        self.assertIn('已确认主因', body)
        self.assertIn('4/5', body)
        self.assertIn('10 分钟内恢复', body)
        self.assertNotIn('require_source', body)

    def test_non_code_reports_follow_the_same_metric_and_verdict(self):
        for scenario, side, expected in [('writing', 'after', '2 call'), ('writing', 'omitted', 'Unknown / 未知'),
                                        ('experiment', 'after', '300 ms'), ('experiment', 'drift', 'Unknown / 未知')]:
            events = [load_events(ROOT / 'examples' / f'{scenario}-{name}.jsonl') for name in ('before', side)]
            comparison = compare(*(analyze(trace, include_context=True) for trace in events))
            with tempfile.TemporaryDirectory() as tmp:
                page = export_report(Path(tmp) / 'review.html', events[1], comparison['after'], comparison, 'Review')
                body = page.read_text(encoding='utf-8')
            self.assertNotIn('Coverage / 覆盖率', body)
            self.assertIn('严格减量　' + expected, body)
            self.assertIn('验收 通过 → ' + ('通过' if side == 'after' else '失败'), body)

    def test_reduction_does_not_establish_quality_preservation(self):
        events = [load_events(ROOT / 'examples' / f'retest-{side}.jsonl') for side in ('before', 'after')]
        comparison = compare(*(analyze(trace, include_context=True) for trace in events))
        self.assertTrue(comparison['verification']['verified'])
        with tempfile.TemporaryDirectory() as tmp:
            page = export_report(Path(tmp) / 'review.html', events[1], comparison['after'], comparison, 'Review')
            body = page.read_text(encoding='utf-8')
        self.assertIn('Quality preservation is unknown', body)
        self.assertIn('成果质量是否保持仍未知', body)

    def test_report_is_self_contained_and_contains_replay_and_compare(self):
        before_events = load_events(ROOT / 'examples/revisions/before.jsonl')
        after_events = load_events(ROOT / 'examples/revisions/after.jsonl')
        comparison = compare(
            analyze(before_events, ROOT / 'examples/revisions/before-project'),
            analyze(after_events, ROOT / 'examples/revisions/after-project'),
        )
        with tempfile.TemporaryDirectory() as tmp:
            output = export_report(Path(tmp) / 'review.html', after_events, comparison['after'], comparison, 'Shareable review')
            text = output.read_text(encoding='utf-8')
        self.assertIn('<!doctype html>', text)
        self.assertIn('AGENTS.md and run comparison', text)
        self.assertIn('Replay', text)
        self.assertIn('const rows=', text)
        self.assertNotIn('https://fonts.', text)


if __name__ == '__main__':
    unittest.main()
