import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path

from agent_lens.analyze import analyze, compare
from agent_lens.cli import main
from agent_lens.report import export_report
from agent_lens.schema import load_events

ROOT = Path(__file__).resolve().parents[1]


class ReportTests(unittest.TestCase):
    def test_outputs_cannot_replace_the_selected_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'trace.jsonl'
            original = (ROOT / 'examples/demo.jsonl').read_bytes()
            second = ROOT / 'examples/demo.jsonl'
            for args in (['report', str(source), '--output', str(source)],
                         ['report', str(second), '--before', str(source), '--output', str(source)],
                         ['analyze', str(source), '--normalized', str(source)]):
                source.write_bytes(original)
                with self.subTest(command=args[0]), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        main(args)
                    self.assertEqual(error.exception.code, 2)
                    self.assertEqual(source.read_bytes(), original)

    def test_effect_decisions_link_to_checks_without_private_content_or_edits(self):
        from agent_lens.preflight import preflight
        from agent_lens.pairing import load_plan
        from agent_lens.report import write_effect_report
        folder = ROOT/'examples/effects'
        policy = ROOT/'examples/rule-project'
        files = [p for p in policy.rglob('*') if p.is_file()]
        originals = {p: p.read_bytes() for p in files}
        def paths(stage):
            return [folder/f'rule-{stage}-{i}.jsonl' for i in (1,2,3)]
        after = paths('after')
        def report():
            return preflight(paths('before'), after, pair_plan=load_plan(folder/'rule-pairs.json'),
                             effect_plan=load_plan(folder/'rule-plan.json', effects=True))['effects']
        with tempfile.TemporaryDirectory() as tmp:
            for suffix, decision, detail in (('after', '收益未证实', '总费用上升'),
                                              ('regression', '恢复原方案', '质量退化超出容差')):
                after[2] = folder/f'rule-{suffix}-3.jsonl'
                page = Path(tmp)/(suffix+'.html')
                data = report()
                write_effect_report(data, page, 'zh')
                source = page.read_text(encoding='utf8')
                for term in (decision, detail, '规则行 1', '保留全部必查项', '配对 #3', 'href="#pair-3"', 'USD'):
                    self.assertIn(term, source)
                for secret in ('sample-v1','sources.md','example-model','source-policy','AGENTS.md'):
                    self.assertNotIn(secret, source)
                with self.assertRaises(ValueError):
                    write_effect_report(data, page)
                self.assertEqual(source, page.read_text(encoding='utf8'))
        self.assertEqual(originals,{p:p.read_bytes() for p in files})

    def test_three_new_profiles_share_their_verdict_and_units(self):
        for name, reduction, detail, reason in (
            ('analysis', 400, '分析完整性 1/2', '漏掉指定分析问题或子组'),
            ('literature', 200, '来源覆盖 1/2', '漏检指定来源'),
            ('office', 400, '格式合规 2/3', '模板必填字段未通过核查'),
        ):
            with self.subTest(name=name):
                for body in self.pair(name):
                    self.assertIn(f'{reduction} ms', body)
                    self.assertIn('专属验收', body)
                for body in self.pair(name, 'omitted'):
                    self.assertIn('工具执行评分', body)
                    self.assertIn(detail, body)
                    self.assertIn(reason, body)
                    self.assertIn('验收 通过 → 失败', body)
                english = self.pair(name, lang='en')[1]
                self.assertIn('Scenario checks', english)
                self.assertNotRegex(english, r'[\u4e00-\u9fff]')
                self.assertNotIn('补充效果证据', self.pair(name)[0])

    def test_reports_distinguish_search_and_redelivery_counts(self):
        for body in self.pair('literature'):
            self.assertIn('通过 1 · 失败 0 · 待核实 0', body)
            self.assertIn('翻页 1 · 更新 1 · 扩大范围 0', body)
            self.assertNotIn('召回率', body)
        for body in self.pair('custom'):
            self.assertIn('仅自定义清单', body)
        for body in self.pair('office'):
            self.assertIn('新要求 0 · 新模板 0', body)

    def test_old_pair_is_not_reported_as_verified(self):
        rows = load_events(ROOT / 'examples/writing-after.jsonl')
        summary = analyze(rows, include_context=True)
        result = compare(summary, summary)
        result['verification'] = {'verified': True, 'metrics': result['verification']['metrics']}
        page = self.render(rows, summary, result)
        self.assertIn('旧版结果，请用当前版本重新分析。', page)
        self.assertNotIn('本次复测已验证', page)

    def test_report_keeps_event_text_and_placeholders_inert(self):
        rows = load_events(ROOT / 'examples/writing-after.jsonl')
        rows[1].path = '__ROWS__</script><script>unexpected()</script>'
        page = self.render(rows, analyze(rows, include_context=True), title=rows[1].path)
        self.assertIn('__ROWS__&lt;/script&gt;', page)
        self.assertNotIn('<script>unexpected()', page)

    def render(self, events, summary, comparison=None, title='Review'):
        with tempfile.TemporaryDirectory() as tmp:
            output = export_report(Path(tmp) / 'review.html', events, summary, comparison, title)
            return output.read_text(encoding='utf-8')

    def pair(self, scenario, side='after', lang='zh'):
        paths = [ROOT / 'examples' / f'{scenario}-{suffix}.jsonl' for suffix in ('before', side)]
        events = [load_events(path) for path in paths]
        result = compare(*(analyze(rows, include_context=True) for rows in events))
        output = io.StringIO()
        with redirect_stdout(output):
            main(['compare', *map(str, paths), '--lang', lang])
        return self.render(events[1], result['after'], result), output.getvalue()

    def test_writing_without_coverage(self):
        for text in self.pair('writing'):
            self.assertIn('论文写作', text)
            self.assertIn('代码覆盖率不适用', text)
            self.assertIn('保留 1/1', text)
            self.assertIn('3 → 1 次', text)
        rows = load_events(ROOT / 'examples/writing-after.jsonl')
        summary = analyze(rows, include_context=True)
        self.assertIn('代码覆盖率不适用', self.render(rows, summary))
        info = summary['context']['insights']
        self.assertFalse(info['turns'][0]['quality']['code_required'])
        del info['quality']
        self.assertIn('旧版结果，请用当前版本重新分析。', self.render(rows, summary))

    def test_mixed_missing_test(self):
        for text in self.pair('mixed', 'omitted'):
            self.assertIn('论文写作', text)
            self.assertIn('软件开发', text)
            self.assertIn('测试目标未配对', text)
            self.assertIn('验收 通过 → 失败', text)
            self.assertIn('92', text)
            self.assertNotIn('代码覆盖率不适用', text)
        rows = load_events(ROOT / 'examples/mixed-omitted.jsonl')
        summary = analyze(rows, include_context=True)
        quality = summary['context']['insights']['quality']
        self.assertEqual(quality['state'], 'failed')
        self.assertIn('required_cases', quality['missing'])
        self.assertIn('缺少必测用例', self.render(rows, summary))

    def test_experiment_scope_metric(self):
        rows = load_events(ROOT / 'examples/experiment-before.jsonl')
        info = analyze(rows, include_context=True)['context']['insights']
        self.assertEqual(info['cards'], [])
        self.assertEqual(info['quality']['missing'], [])
        for text in self.pair('experiment'):
            self.assertIn('科学实验', text)
            self.assertIn('1200 → 900 ms', text)
            self.assertIn('300 ms', text)
        self.assertIn('Scientific experiments', self.pair('experiment', lang='en')[1])

    def test_dependency_source_link(self):
        root = ROOT / 'examples'
        rows = load_events(root / 'rule-review.jsonl')
        padding = [replace(rows[4], id=f'pad-{i}', metadata={}) for i in range(42)]
        rows[1:1] = padding + [replace(rows[0], id='new-task')]
        summary = analyze(rows, root / 'rule-project', include_context=True,
                          dependency_files=('review/SKILL.md', 'review/check.py'))
        body = self.render(rows, summary)
        self.assertIn('id="rule-2-1"', body)
        self.assertIn('href="#rule-2-1"', body)
        self.assertIn('review/SKILL.md L1', body)
        self.assertIn('data-step="46">T2 · #47', body)
        self.assertIn('已确认触发', body)
        self.assertIn('待核实', body)
        self.assertIn(1, [ref['line'] for ref in summary['agents_md'][0]['references']])

    def test_report_cli_follows_only_the_current_project_allowlist(self):
        root = ROOT / 'examples'
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            output = Path(tmp) / 'local.html'
            args = ['report', str(root / 'rule-review.jsonl'), '--project', str(root / 'rule-project'),
                    '--output', str(output)]
            self.assertEqual(main(args), 0)
            self.assertNotIn('href="#rule-2-1"', output.read_text(encoding='utf8'))
            self.assertEqual(main([*args, '--dependency-file', 'review/SKILL.md',
                                   '--dependency-file', 'review/check.py']), 0)
            self.assertIn('href="#rule-2-1"', output.read_text(encoding='utf8'))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([*args, '--after-project', str(root), '--dependency-file', 'review/SKILL.md'])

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
