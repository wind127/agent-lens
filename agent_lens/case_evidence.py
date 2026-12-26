"""Executed case identity, separate from command identity and pass counts."""
from __future__ import annotations

from hashlib import sha256
import re

from .accounting import bi
from .boundaries import runner_text, single_summary

# Keep pytest parameter values, module paths, and class names distinct.
_PYTEST = re.compile(r'(?P<id>\S.*?::.+?)[ \t]+(?P<status>[A-Z]+)(?:[ \t]+\[\s*\d+%\])?')
_XDIST = re.compile(r'\[gw\d+\]\s+(?:\[\s*\d+%\]\s+)?(?P<status>[A-Z]+)\s+(?P<id>\S.*?::.+)')
_UNIT = re.compile(r'(\w+) \(([\w.]+)\)(?: \.\.\. (.+))?')


def _verbose(text, runner):
    lines = text.splitlines()
    for i, raw in enumerate(lines):
        line = raw.strip()
        if runner == 'pytest' and '::' in line:
            match = (_XDIST if line.startswith('[gw') else _PYTEST).fullmatch(line)
            if match:
                yield match['id'], match['status'] == 'PASSED'
            elif line.startswith('[gw') or '.py::' in line:
                # Unparsed or truncated case rows cannot be overridden by metadata.
                yield '', False
        elif runner == 'unittest' and (match := _UNIT.fullmatch(line)):
            # Python 3.10 prints (module.Class), newer versions include the method.
            method, owner, outcome = match.groups()
            if outcome is None:
                # A method docstring moves the status to the next line.
                following = lines[i+1] if i+1 < len(lines) else ''
                outcome = following.rpartition(' ... ')[2] if ' ... ' in following else ''
            yield owner if owner.endswith('.' + method) else owner + '.' + method, outcome == 'ok'


def case_fingerprints(result, test):
    """Only the paired result may supply a list. Never store case names in a baseline."""
    count = test['count']
    if not count or test['basis'] != 'runner':
        return None, 'missing'
    text = runner_text(result.output)
    if not single_summary(text):
        return None, 'invalid'
    rows = list(_verbose(text, test['runner']))
    observed = [name for name, passed in rows]
    if rows and test['status'] == 'ok' and not all(passed for _, passed in rows):
        return None, 'invalid'
    if not observed and 'test_ids' not in result.metadata:
        return None, 'missing'
    ids = result.metadata.get('test_ids', observed)
    if (not isinstance(ids, list) or len(ids) != count
            or not all(isinstance(x, str) and x and x == x.strip() and x.isprintable() for x in ids)
            or len(set(ids)) != count or (observed and sorted(observed) != sorted(ids))):
        return None, 'invalid'
    # Preserve the observed order so the UI can point to an omitted case without
    # disclosing its name. Order itself has no bearing on the comparison.
    return [sha256(x.encode('utf8')).hexdigest() for x in (observed or ids)], None


def check_cases(old, new):
    """Added tests are fine. They cannot replace missing baseline cases."""
    def detail(state, en, zh, retained=None, removed=None, added=None):
        return dict(state=state, retained=retained, removed=removed, added=added, label=bi(en, zh))

    if any(item.get('case_issue') == 'invalid' for item in (old, new)):
        return detail('invalid', 'Case lists are incomplete, repeated or inconsistent. Check every attempt.',
                      '用例清单不完整、重复或有冲突，请核对每次执行。')
    if not old or not new:
        return detail('missing', 'Cannot compare cases without both targets.', '测试目标未配对，无法核对用例。')
    if not all(item.get('case_ids') for item in (old, new)):
        return detail('missing', 'Case IDs unavailable. Capture verbose results or metadata.test_ids on both runs.',
                      '缺少可核对的用例标识。请在两次运行中保留详细测试输出或 metadata.test_ids。')
    for item in (old, new):
        ids = item['case_ids']
        if (not isinstance(ids, list) or not all(isinstance(x, str) and re.fullmatch('[0-9a-f]{64}', x) for x in ids)
                or len(ids) != item['count'] or len(set(ids)) != len(ids)):
            return detail('invalid', 'Invalid case fingerprints. Recompute both logs.', '用例指纹无效，请重算两份日志。')
    before, after = set(old['case_ids']), set(new['case_ids'])
    kept, lost, added = len(before & after), len(before - after), len(after - before)
    state = 'changed' if lost else 'expanded' if added else 'same'
    en = f'{kept} retained, {lost} missing, {added} added'
    zh = f'保留 {kept} 个用例，缺少 {lost} 个，新增 {added} 个。'
    if lost:
        index = next(i for i, x in enumerate(old['case_ids'], 1) if x not in after)
        en += f'. First omission at position {index} in the baseline case list.'
        zh += f'首个缺项在基线清单第 {index} 项。'
    return detail(state, en, zh, kept, lost, added)
