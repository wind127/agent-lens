"""Show a version change at a stable reference without disclosing revision labels."""
import unittest

from agent_lens import effects
from agent_lens.effect_view import sections
from test_effects import study


class EffectViewTests(unittest.TestCase):
    def test_same_reference_reports_revision_change_without_renumbering(self):
        for kind, field, zh, en in (
            ('workflow', 'step_id', '工作流版本变更，步骤编号仍为 7',
             'Workflow version changed. Step number remains 7.'),
            ('rule', 'rule_line', '规则版本变更，行号仍为 7',
             'Rule version changed. Line number remains 7.'),
        ):
            plan = study(kind=kind)
            change = plan['changes'][0]
            for side in ('before', 'after'):
                change[side].update(triggered=True, **{field: 7, kind + '_revision': 'private-' + side})
            data = effects.summarize(plan, [])
            for lang, expected in (('zh', zh), ('en', en)):
                with self.subTest(kind=kind, lang=lang):
                    decision = next(row for row in sections(data, lang) if row['kind'] == 'decision')
                    text = ' '.join(decision['lines'])
                    self.assertIn(expected, text)
                    self.assertIn('v1 → v2', text)
                    self.assertNotIn('private-', text)
