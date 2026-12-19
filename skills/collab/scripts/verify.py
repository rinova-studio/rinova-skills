#!/usr/bin/env python3
"""Maintainer check for the collab templates and renderer. Not used during installation.

1. The zh-CN and en template sets have matching files, identical @if/@else/@end
   sequences, and the same placeholders.
2. Every condition, placeholder, option, and file name mapping is documented in the
   references, and the protocol version matches collab.py.
3. Fixture configs are rendered with collab.py into temporary projects and checked:
   self-check, a single language, no traces of unselected roles, config round trip.
4. Scenarios run the collab.py commands end to end: idempotent regeneration, hand-edit
   conflicts, pruning, shims, vendoring, an existing AGENTS.md, a Collab 2.x upgrade,
   and the downgrade guard.

Usage: python3 scripts/verify.py [--keep DIR]
"""
import argparse
import contextlib
import difflib
import io
import json
import os
import stat
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import collab  # noqa: E402
import skill_update as shared  # noqa: E402

ROOT = collab.ROOT
TPL = collab.TPL
REF = ROOT / 'references'
VERSION_RE = re.compile(r'\*\*(\d+\.\d+\.\d+)\*\*')

BASE = {
    'project.name': 'demo', 'project.summary': 'demo project', 'project.stack': 'TypeScript',
    'log.timezone': 'Asia/Shanghai',
}
FIXTURES = {
    'zh-default': {
        'lang.comm': '简体中文', 'lang.doc': 'zh-CN', 'roles': list(collab.ROLES), 'milestones': True,
        'test.kind': 'unit', 'test.unit_location': '与源码同目录 `*.test.ts`',
        'test.unit_cmd': 'pnpm vitest related --run', 'test.unit_full_cmd': 'pnpm test',
        'check.lint': 'pnpm eslint', 'check.type': 'pnpm tsc --noEmit', 'check.build': 'pnpm build'},
    'zh-direct-design': {
        'lang.comm': '简体中文', 'lang.doc': 'zh-CN', 'roles': ['design', 'develop'],
        'relay': 'auto', 'milestones': False, 'test.kind': 'none'},
    'en-design-only': {
        'lang.comm': 'English', 'lang.doc': 'en', 'roles': ['design'],
        'relay': 'ask', 'milestones': False, 'test.kind': 'none'},
    'en-solo': {
        'lang.comm': 'English', 'lang.doc': 'en', **collab.PRESETS['solo'],
        'test.kind': 'unit', 'test.unit_location': 'tests/', 'test.unit_cmd': 'pytest'},
    'zh-missing': {
        'lang.comm': '简体中文', 'lang.doc': 'zh-CN', **collab.PRESETS['dev-test'],
        'test.kind': 'unit+e2e', 'test.unit_location': 'tests/', 'test.e2e_location': 'e2e/',
        'test.e2e_tool': 'Playwright'},
    'zh-devtest': {
        'lang.comm': '简体中文', 'lang.doc': 'zh-CN', 'roles': ['develop', 'test'], 'milestones': False,
        'relay': 'auto', 'test.kind': 'unit', 'test.unit_location': '`tests/*.test.ts`',
        'test.unit_cmd': 'pnpm vitest related --run', 'check.lint': 'pnpm eslint', 'log.granularity': 'step'},
    'zh-handoff': {
        'lang.comm': '简体中文', 'lang.doc': 'zh-CN', **collab.PRESETS['dev-test'],
        'relay': 'auto', 'test.kind': 'unit', 'test.dev_self_check': False,
        'test.unit_location': 'tests/', 'test.unit_cmd': 'python3 -m unittest tests.test_price'},
    'zh-test-en-files': {
        'lang.comm': '简体中文', 'lang.doc': 'zh-CN', 'lang.filename': 'en',
        'roles': ['test'], 'milestones': False, 'test.kind': 'none'},
    'zh-edge': {
        'lang.comm': '简体中文', 'lang.doc': 'zh-CN', 'lang.filename': 'en', 'roles': ['develop'],
        'doc.scope': 'both', 'doc.module_map': ['packages/ui | 组件库 | yes', 'packages/core | 逻辑 | no'],
        'milestones': True, 'test.kind': 'none', 'git.commit': 'manual'},
    'zh-nocmd': {
        'lang.comm': '简体中文', 'lang.doc': 'zh-CN', 'roles': ['product', 'design', 'develop'],
        'test.kind': 'unit+e2e', 'test.unit_location': '`tests/unit/*.test.js`',
        'test.e2e_location': '`tests/e2e/*.spec.js`', 'test.e2e_tool': 'Playwright'},
    'en-lean': {
        'lang.comm': 'English', 'lang.doc': 'en', 'roles': ['develop', 'test'], 'doc.scope': 'module',
        'doc.module_map': ['packages/* | package | yes'], 'milestones': False, 'test.kind': 'unit+e2e',
        'test.unit_location': '`__tests__/*.test.tsx` in the module', 'test.unit_cmd': 'pnpm vitest related --run',
        'test.unit_full_cmd': 'pnpm test', 'test.e2e_location': '`e2e/*.spec.ts`',
        'test.e2e_tool': 'Playwright against Storybook', 'test.e2e_cmd': 'pnpm e2e', 'test.exclude': 'stories/',
        'check.lint': 'pnpm eslint', 'check.type': 'pnpm tsc --noEmit', 'check.build': 'pnpm build',
        'log.granularity': 'step', 'comments': 'jsdoc', 'project.coding_rules': 'CONTRIBUTING.md',
        'shims': ['CLAUDE.md']},
    'en-docs-only': {
        'lang.comm': 'English', 'lang.doc': 'en', 'roles': ['product', 'test'], 'milestones': False,
        'test.kind': 'none'},
    'en-full': {
        'lang.comm': 'Simplified Chinese', 'lang.doc': 'en', 'roles': list(collab.ROLES), 'relay': 'auto',
        'doc.scope': 'both', 'doc.module_map': ['packages/* | package | yes'], 'test.kind': 'unit+e2e',
        'test.dev_self_check': False, 'test.unit_location': 'next to the source, `*.test.ts`',
        'test.unit_cmd': 'npm test --', 'test.unit_full_cmd': 'npm test', 'test.e2e_location': '`e2e/*.spec.ts`',
        'test.e2e_tool': 'Playwright', 'test.e2e_cmd': 'npm run e2e', 'test.exclude': 'playground/',
        'check.lint': 'npm run lint', 'check.type': 'npm run typecheck', 'comments': 'docs/comments.md',
        'project.coding_rules': '.cursor/rules/', 'git.convention': 'Conventional Commits (`<type>: <description>`)'},
}

errors = []


def fail(msg):
    errors.append(msg)
    print('  FAIL', msg)


def markers(text):
    return [m.group(1).strip() for m in collab.MARK.finditer(text)]


def placeholders(text):
    return {k for k in collab.PH.findall(text) if not k.startswith('link.')}


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = collab.main([str(a) for a in argv])
    return code, out.getvalue()


# Build historical fixtures independently of the current renderer.
BLOCK_LISTS = {'doc.module_map'}
_NEEDS_QUOTE = re.compile(r'^[-?:,\[\]{}#&*!|>\'"%@`\s]|: | #|:$|\s$')
_RESERVED = {'true', 'false', 'yes', 'no', 'on', 'off', 'null', '~', 'y', 'n'}


def yaml_scalar(v, flow=False):
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'true' if v else 'false'
    s = str(v)
    if (_NEEDS_QUOTE.search(s) or s.lower() in _RESERVED or re.fullmatch(r'[-+]?(\d[\d_]*(\.\d*)?|\.\d+)([eE][-+]?\d+)?|0x[0-9a-fA-F]+', s)
            or (flow and re.search(r'[,\[\]{}]', s))):
        return json.dumps(s, ensure_ascii=False)
    return s


def yaml_value(key, v):
    if key in collab.LISTS:
        if not v:
            return ''
        if key in BLOCK_LISTS:
            return ''.join(f'\n  - {yaml_scalar(i)}' for i in v)
        return '[' + ', '.join(yaml_scalar(i, flow=True) for i in v) + ']'
    return yaml_scalar(v)


def config_text(fx, locale='en'):
    cfg = {k: (list(v) if isinstance(v, list) else v) for k, v in collab.DEFAULTS.items()}
    cfg.update(BASE)
    cfg.update(fx)
    return json.dumps(cfg, ensure_ascii=False, indent=2)


def check_parity():
    print('[1] template parity')
    zh_files = {z for z, _, _ in collab.OUTPUTS}
    en_files = {e for _, e, _ in collab.OUTPUTS}
    for loc, files in (('zh-CN', zh_files), ('en', en_files)):
        actual = {p.relative_to(TPL / loc).as_posix() for p in (TPL / loc).rglob('*.md')}
        for f in sorted(actual - files):
            fail(f'{loc}: unexpected template {f}')
        for f in sorted(files - actual):
            fail(f'{loc}: missing template {f}')
    for zh, en, _ in collab.OUTPUTS:
        a, b = TPL / 'zh-CN' / zh, TPL / 'en' / en
        if not (a.exists() and b.exists()):
            continue
        ta, tb = a.read_text(encoding='utf-8'), b.read_text(encoding='utf-8')
        ma, mb = markers(ta), markers(tb)
        if ma != mb:
            diff = '\n      '.join(difflib.unified_diff(ma, mb, 'zh-CN', 'en', lineterm='', n=1))
            fail(f'markers differ: {zh} vs {en}\n      {diff}')
        pa, pb = placeholders(ta), placeholders(tb)
        if pa != pb:
            fail(f'placeholders differ: {zh} vs {en}: zh-only {sorted(pa - pb)}, en-only {sorted(pb - pa)}')
    for loc in ('zh-CN', 'en'):
        t = (TPL / loc / 'AGENTS.template.md').read_text(encoding='utf-8')
        if 'yaml' in t or 'collab:config' in t or not collab.CFG_RE.search(t):
            fail(f'{loc}: embedded config or missing state marker')
    print('  done')


def check_documented():
    print('[2] references')
    gen = {loc: (REF / n).read_text(encoding='utf-8') for loc, n in (('en', 'generate.md'), ('zh-CN', 'generate.zh-CN.md'))}
    opt = {loc: (REF / n).read_text(encoding='utf-8') for loc, n in (('en', 'options.md'), ('zh-CN', 'options.zh-CN.md'))}
    atoms, keys = set(), set()
    for p in TPL.rglob('*.md'):
        t = p.read_text(encoding='utf-8')
        for m in markers(t):
            if m.startswith('if '):
                atoms |= set(collab.ATOM.findall(m[3:]))
        keys |= {k for k in placeholders(t) if not k.startswith('y:')}
    for loc in gen:
        for a in sorted(atoms - {'true'}):
            if f'`{a}`' not in gen[loc]:
                fail(f'condition `{a}` is not documented in {loc} generate')
        for k in sorted(keys):
            if f'{{{{{k}}}}}' not in gen[loc] and f'`{k}`' not in opt[loc]:
                fail(f'placeholder {{{{{k}}}}} is not documented in {loc} generate/options')
        heading = '## All options' if loc == 'en' else '## 全部配置项'
        table = opt[loc].split(heading, 1)[1].split('\n## ', 1)[0]
        documented = set(re.findall(r'^\| `([a-z0-9_.]+)` \|', table, re.M))
        for k in sorted(set(collab.DEFAULTS) - documented):
            fail(f'option `{k}` is missing from the {loc} options table')
        for k in sorted(documented - set(collab.DEFAULTS)):
            fail(f'option `{k}` in the {loc} options table is unknown to collab.py')
        m = VERSION_RE.search(gen[loc])
        if not m or m.group(1) != collab.VERSION:
            fail(f'{loc} generate says protocol {m and m.group(1)}, collab.py says {collab.VERSION}')
    section = gen['zh-CN'].split('## 五、文件名映射', 1)[1].split('\n## ', 1)[0]
    rows = dict(re.findall(r'^\| (\S+\.md) \| (\S+\.md) \|$', section, re.M))
    if rows != collab.FILENAME_MAP:
        fail('the file name mapping in generate.zh-CN.md differs from FILENAME_MAP in collab.py')
    print('  done')


def check_decisions(name, loc, entry, relay):
    """All presets share decision handling. The existing relay still determines when to ask."""
    zh = loc == 'zh-CN'
    parts = (('仅在已有规则要求用户决策时', '不额外要求确认', '优先提供原生可点选项',
              '相同的编号选项', '只回复数字', '仅在有合理依据时标明推荐项并简述理由',
              '允许自由补充', '开放问题可直接用文字回答', '推荐和默认值均不代表授权',
              '未获明确答复时停在决策点', '不自行切换角色或继续推进') if zh else
             ('only when existing rules require a user decision', 'Do not add confirmation steps',
              'prefer native clickable options', 'number the same choices', 'accept a number alone',
              'only when justified and briefly explain why', 'free-form additions', 'text answers to open questions',
              'Recommendations and defaults grant no authorization', 'Until the user answers explicitly',
              'pause at the decision point without switching roles or proceeding'))
    managed = collab.GEN_RE.search(entry).group(4)
    opening = managed.split('## 开工前' if zh else '## Before you start')[0]
    suffix = '.zh-CN.md' if zh else '.md'
    options = collab.read(REF / ('options' + suffix))
    core = options.split('## 不可配置的协议核心' if zh else '## Non-configurable protocol core', 1)[-1].split('\n## ', 1)[0]
    interview = collab.read(ROOT / ('SKILL' + suffix))
    for phrase in parts:
        if opening.count(phrase) != 1 or phrase not in core or phrase not in interview:
            fail(f'{name}: missing or inconsistent decision rule {phrase!r}')
    manual, automatic = (('用户同意后再以下一个角色继续', '直接以下一个角色继续') if zh else
                         ('only once the user agrees', 'right after finishing a step'))
    for mode, phrase in [('ask', manual), ('auto', automatic)]:
        if managed.count(phrase) != int(relay == mode):
            fail(f'{name}: unexpected {mode} handoff rule under {relay}')


def check_fixture(name, fx, out):
    loc = 'zh-CN' if fx['lang.doc'] == 'zh-CN' else 'en'
    cfg_file = out.parent / f'{name}.json'
    cfg_file.write_text(config_text(fx), encoding='utf-8')
    code, log = run('generate', '--project', out, '--config', cfg_file)
    if code:
        fail(f'{name}: generate exited {code}\n{log}')
        return
    files = {p.relative_to(out).as_posix(): p.read_text(encoding='utf-8') for p in out.rglob('*.md')}
    roles = fx['roles']
    check_decisions(name, loc, files['AGENTS.md'], fx.get('relay', 'ask'))
    for rel, t in files.items():
        if loc == 'en' and re.search(r'[\u4e00-\u9fff]', t):
            fail(f'{name}: Chinese text in English output {rel}')
        for r in set(collab.ROLES) - set(roles):
            n = collab.NAMES[loc][r]
            for pat in (f'| {n} |', f'← {n}', f'logs/{r}/'):
                if pat in t:
                    fail(f'{name}: unselected role trace "{pat}" in {rel}')
        for pat in ('- 提交：', '- Commits:', '「提交」一栏', 'under "Commits"', 'separately with type'):
            if pat in t:
                fail(f'{name}: stale wording "{pat}" in {rel}')
    # Check intended behavior independently of the renderer's condition table.
    rules = '\n'.join(text.split('<!-- collab:state BEGIN')[0] for text in files.values())
    design_rules = (['界面或交互设计 → 设计', '用户可直接提出设计需求', '返工成本和授权范围', '不重复询问',
                     '只问会改变方案的必要问题', '可比较的方案', '确认方向后再细化', '组件状态',
                     '选定方向不等于批准交付', '自动接力也须等待', '未要求时不追加审批',
                     '可选示例', '不设默认数量', '若要求人工审核，获批后再交接'] if loc == 'zh-CN' else
                    ['UI or interaction design → Designer', 'Users can request design work directly',
                     'cost of rework and scope of authority', 'Do not reopen settled questions',
                     'ask only what could change the solution', 'compare how alternatives', 'Confirm direction',
                     'component states', 'Choosing a direction does not approve delivery', 'even under automatic relay',
                     'Otherwise add no approval step', 'Optional example', 'no default count',
                     'If human review is required, obtain approval before handoff'])
    for phrase in design_rules:
        if (phrase in rules) != ('design' in roles):
            fail(f'{name}: inconsistent design rule {phrase!r}')
    via_product = '可由产品交接' if loc == 'zh-CN' else 'through a PM handoff'
    if (via_product in rules) != ({'product', 'design'} <= set(roles)):
        fail(f'{name}: unexpected product handoff requirement')
    required = {
        'zh-direct-design': ['交给开发', '直接以下一个角色继续'],
        'en-design-only': ['handoff to the user'],
        'en-solo': ['0/2', '2/2', 'Auto-commit', 'git diff --cached', 'For a single role', 'read-only'],
        'zh-handoff': ['不执行任何测试', '直接以下一个角色继续', '下游尚未开始的验收不阻止',
                       '本角色必要验证受阻', '发现缺陷本身不阻止交接',
                       '首次发现记 0/2', '未验证不计次', '2/2', '沿用已确认的次数', '先从原始需求', '独立上下文', '未覆盖项与原因', '剩余风险'],
        'zh-devtest': ['日志末尾的最新状态', '仅修正笔误', '已有和新增单元测试', '两轮修复失败', '下一负责人', '被测工作区', '不自行 commit'],
        'zh-nocmd': ['未执行：命令未配置'],
        'zh-missing': ['| 单元测试 | 未配置命令 | 未执行 |', '| E2E | 未配置命令 | 未执行 |'],
        'en-docs-only': ['| Manual check |', 'Tested tree', 'boundary and failure cases', 'Residual risks'],
        'en-lean': ['transitive dependencies', 'affected existing and new unit tests'],
        'en-full': ['does not run any tests', 'Do not commit', 'Pending downstream acceptance',
                    'separate context', 'A defect alone does not block handoff',
                    'Keep the count when unverified', 'Gaps and reasons', 'latest status'],
    }
    forbidden = {
        'zh-handoff': ['自检结果', '可以执行受影响'],
        'en-solo': ['separate context', 'test report template'],
        'zh-devtest': ['lint、类型检查', '只执行自己'],
        'zh-edge': ['测试.md', 'testing.md', '按影响范围做增量'],
        'zh-nocmd': ['执行与改动相关的测试', '跑 lint'],
        'zh-missing': ['自检结果', '可以执行受影响'],
        'en-docs-only': ['Incremental only', 'Unit tests'],
        'en-full': ['may self-check', 'Auto-commit'],
    }
    for phrase in required.get(name, []):
        if phrase not in rules:
            fail(f'{name}: missing rule {phrase!r}')
    for phrase in forbidden.get(name, []):
        if phrase in rules:
            fail(f'{name}: unexpected rule {phrase!r}')
    mode = '验收方式：独立上下文 / 同会话' if loc == 'zh-CN' else 'Acceptance mode: separate context / same session'
    reports = [t for rel, t in files.items() if rel.endswith(('/测试报告模板.md', '/test-report.md'))]
    if 'test' in roles:
        if len(reports) != 1 or mode not in reports[0] or 'N/2' not in reports[0]:
            fail(f'{name}: missing acceptance mode or defect counter in report template')
    elif reports:
        fail(f'{name}: unexpected report template')
    ag = collab.Agents(files['AGENTS.md'])
    cfg, _ = collab.settings(out)
    for key in ('check.lint', 'check.type', 'check.build'):
        if 'develop' in roles and cfg[key] and cfg[key] not in rules:
            fail(f'{name}: missing command {key}')
    if 'collab:config' in ag.text or 'settings.json' in rules or '`relay`' in rules:
        fail(f'{name}: settings leaked into daily rules')
    temporary = (('临时架构评审', '任务结束时失效', '不能代替独立复核') if loc == 'zh-CN' else
                 ('temporary architecture review', 'expire at task end', 'Same-AI self-checks cannot substitute'))
    if not all(phrase in rules for phrase in temporary) or any(phrase in str(cfg) for phrase in temporary):
        fail(f'{name}: missing task-local rules or persisted temporary assignment')
    cfg2, _ = collab.load(config_text(fx))
    if cfg != cfg2:
        diff = {k: (cfg[k], cfg2[k]) for k in cfg if cfg[k] != cfg2[k]}
        fail(f'{name}: config does not round-trip through settings.json: {diff}')
    code, log = run('check', '--project', out)
    if code:
        fail(f'{name}: check after generate exited {code}\n{log}')
    size = len(files['AGENTS.md'].encode('utf-8'))
    print(f'  ok {name}: {len(files)} files, AGENTS.md {size} bytes')


def scenarios(base):
    print('[4] scenarios')
    # Match the renderer's resolved paths in fault injections (e.g. /var -> /private/var).
    base = base.resolve()
    base.mkdir(parents=True, exist_ok=True)
    fx = FIXTURES['zh-default']
    cfg_file = base / 'scenario.json'
    cfg_file.write_text(config_text(fx), encoding='utf-8')

    def fresh(name):
        p = base / name
        shutil.rmtree(p, ignore_errors=True)
        p.mkdir(parents=True)
        return p

    def expect(label, cond, log=''):
        if not cond:
            fail(f'{label}\n{log}')

    p = fresh('legacy')
    legacy = dict(BASE, **fx)
    legacy.update({'version': '3.0.1', 'git.commit': 'auto'})
    body = 'old rules\n'
    original = (f'<!-- collab:generated 3.0.1 sha={collab.digest(body)} BEGIN -->\n{body}'
                '<!-- collab:generated END -->\nBetween\n<!-- collab:config BEGIN -->\n```yaml\n'
                + ''.join(f'{k}: {yaml_value(k, v)}\n' for k, v in legacy.items())
                + '```\n<!-- collab:config END -->\nProject notes!\n')
    entry = _write(p / 'AGENTS.md', original)
    guide = p / 'README.md'
    example = '~~~md\r\n更新 AGENTS.md「协作配置」。\r\n~~~\r\n    更新 AGENTS.md「协作配置」。\r\n'
    raw_guide = ('更新 `AGENTS.md`「协作配置」。\r\n' + example).encode()
    guide.write_bytes(raw_guide)
    for subdir in ('test/reports', 'milestones/01', 'child'):
        (p / 'docs' / subdir).mkdir(parents=True)
    report = _write(p / 'docs/test/reports/old.md', '- Acceptance mode: same session (manual)\n- Result: pass\n')
    task = _write(p / 'docs/milestones/01/tasks.md', 'Edit AGENTS.md collaboration config\n')
    other = _write(p / 'docs/unrelated.md', '更新 AGENTS.md「协作配置」。\n')
    child = _write(p / 'docs/child/README.md', other.read_text())
    _write(child.parent / 'AGENTS.md', 'nested\n')
    entry_legacy = original
    before = collab.inventory(p)
    _write(entry, original.replace('old rules', 'hand edit'))
    expect('legacy manual edits lost', run('generate', '--project', p)[0] == 2
           and 'hand edit' in collab.read(entry) and not (p / collab.SETTINGS).exists())
    _write(entry, original)
    expect('migration preview wrote files', run('generate', '--project', p, '--dry-run')[0] == 0
           and collab.inventory(p) == before)
    # The updater must forward the same scope and policy to preview and apply.
    for policy in ('protocol', 'keep', 'discard', 'empty'):
        consumer = fresh('updater-documents-' + policy)
        if policy == 'empty':
            _write(consumer / 'AGENTS.md', original)
        else:
            shutil.copytree(p, consumer, dirs_exist_ok=True)
        cmd = [sys.executable, '-B', str(ROOT / 'scripts/update.py'), '--source', str(ROOT),
               '--project', str(consumer), '--project-only', '--documents',
               'protocol' if policy == 'protocol' else 'full']
        if policy in ('keep', 'discard'):
            cmd += ['--document-backups', policy]
        snapshot = collab.inventory(consumer)
        for apply in (False, True):
            proc = subprocess.run(cmd + (['--apply'] if apply else []), stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)
            label = {'protocol': 'documents: protocol only', 'empty': 'affected=0'}.get(
                policy, 'document backups: ' + policy)
            expect('updater document choice lost', proc.returncode == 0 and label in proc.stdout
                   and (policy != 'empty' or 'document backups:' not in proc.stdout), proc.stdout)
            if not apply:
                expect('preview changed consumer', collab.inventory(consumer) == snapshot)
        expect('wrong updater retention', len(list(consumer.rglob('*.bak'))) == (3 if policy == 'keep' else 0))
        if policy != 'empty':
            expect('wrong updater scope', ((consumer / 'README.md').read_bytes() == raw_guide) == (policy == 'protocol'))

    # Separate protocol scope from backup retention. Test both CLI paths.
    protocol = fresh('protocol-only')
    shutil.copytree(p, protocol, dirs_exist_ok=True)
    args = ('generate', '--project', protocol, '--documents', 'protocol')
    expect('protocol accepted document cleanup', run(*args, '--document-backups', 'discard')[0] == 2)
    code, log = run(*args)
    expect('protocol-only changed project documents', code == 0 and 'protocol only' in log
           and (protocol / 'README.md').read_bytes() == raw_guide
           and not (protocol / '.collab/backups').exists() and run('check', '--project', protocol)[0] == 0, log)

    temporary = fresh('discard-after-check')
    shutil.copytree(p, temporary, dirs_exist_ok=True)
    temp_entry = temporary / 'AGENTS.md'
    vendor_entry = original.replace('vendor:\n', 'vendor: .agents/skills/\n')
    if vendor_entry == original:
        vendor_entry = original.replace('```yaml\n', '```yaml\nvendor: .agents/skills/\n')
    _write(temp_entry, vendor_entry)
    vendor_dir = temporary / '.agents/skills/collab'
    collab.install_vendor(vendor_dir)
    _write(vendor_dir / 'local.md', 'preserve vendor edits')
    digest = collab.hashlib.sha256(raw_guide).hexdigest()
    prior = temporary / '.collab/backups/docs-3.3' / digest / 'README.md.bak'
    prior.parent.mkdir(parents=True)
    prior.write_bytes(raw_guide)
    unrelated = _write(temporary / '.collab/backups/old.bak', 'older')
    snapshot = collab.inventory(temporary)
    args = ('generate', '--project', temporary, '--documents', 'full', '--document-backups', 'discard',
            '--replace-vendor')
    code, log = run(*args, '--dry-run')
    expect('incorrect discard preview', code == 0 and 'reuse and preserve' in log
           and 'remove after verification' in log and 'affected=3' in log and collab.inventory(temporary) == snapshot, log)

    def reject_check(a):
        expect('cleaned before verification', len(list(temporary.rglob('*.bak'))) == 4)
        return 1

    with mock.patch.object(collab, 'cmd_check', reject_check):
        code, log = run(*args)
    expect('failed verification did not restore vendor and documents', code == 1 and 'rolled back' in log
           and collab.inventory(temporary) == snapshot, log)
    code, log = run(*args)
    expect('discard removed older or unrelated backup', code == 0 and prior.read_bytes() == raw_guide
           and unrelated.read_text() == 'older' and len(list(temporary.rglob('*.bak'))) == 2
           and log.count('removed verified document backup') == 2
           and list(vendor_dir.parent.glob('.collab-backup-*/local.md')), log)
    snapshot = collab.inventory(temporary)
    expect('repeat discarded existing files', run(*args)[0] == 0 and collab.inventory(temporary) == snapshot)
    saved_write = collab.write

    def fail_entry(path, text):
        saved_write(path, text)
        if path.name == 'AGENTS.md':
            raise OSError('injected')

    with mock.patch.object(collab, 'write', fail_entry):
        code, log = run('generate', '--project', p)
        expect('migration rollback failed', code == 1 and 'injected' in log and collab.inventory(p) == before, log)
    with mock.patch.object(collab, 'settings', return_value=({}, [])):
        code, log = run('generate', '--project', p)
        expect('post-write rollback failed', code == 1 and 'migration verification failed' in log
               and collab.inventory(p) == before, log)
    (p / collab.SETTINGS).parent.mkdir(parents=True, exist_ok=True)
    _write(p / collab.SETTINGS, '{}')
    expect('dual source accepted', run('generate', '--project', p, '--force')[0] == 2
           and collab.read(entry) == original)
    (p / collab.SETTINGS).unlink()
    code, log = run('generate', '--project', p)
    expect('migration failed', code == 0 and collab.settings(p)[0]['git.commit'] == 'auto'
           and all(x in collab.read(entry) for x in ('Between', 'Project notes!'))
           and 'yaml' not in collab.read(entry) and run('check', '--project', p)[0] == 0, log)
    expect('document migration failed', guide.read_bytes() == ('更新 `.collab/settings.json`。\r\n' + example).encode()
           and 'same session self-check (manual)' in report.read_text() and 'Result: pass' in report.read_text()
           and 'Reviewer and independent evidence:' in report.read_text() and 'historical evidence unverified' in log
           and task.read_text().startswith('Edit AGENTS.md collaboration config\n') and 'L1' in task.read_text()
           and '.collab/settings.json' in task.read_text() and 'review docs/unrelated.md' in log
           and child.read_text() == other.read_text() == '更新 AGENTS.md「协作配置」。\n', log)
    backups = list((p / '.collab/backups').rglob('*.bak'))
    expect('document backup lost', len(backups) == 3 and raw_guide in [f.read_bytes() for f in backups])
    migrated = collab.inventory(p)
    expect('document upgrade repeated', run('generate', '--project', p)[0] == 0 and collab.inventory(p) == migrated)
    # Both published 3.2 builds share a version but have different source URLs.
    for build in ('initial', 'reissue'):
        for skipped in (True, False):
            consumer = fresh(f'docs-320-{build}-{skipped}')
            shutil.copytree(p, consumer, dirs_exist_ok=True)
            agents32 = consumer / 'AGENTS.md'
            text32 = collab.read(entry).replace(f'generated {collab.VERSION}', 'generated 3.2.0')
            if build == 'initial':
                text32 = text32.replace(collab.SOURCE, 'https://example.org/previous-source')
            _write(agents32, text32)
            settings32 = consumer / collab.SETTINGS
            _write(settings32, collab.read(settings32).replace(f'"{collab.VERSION}"', '"3.2.0"'))
            previous = consumer / '.collab/backups/docs-3.2'
            (consumer / '.collab/backups/docs-3.3').rename(previous)
            old_files = collab.inventory(previous)
            prior_task = consumer / task.relative_to(p)
            _write(prior_task, prior_task.read_text().replace('docs-3.3', 'docs-3.2').replace('Collab 3.3', 'Collab 3.2'))
            existing = prior_task.read_bytes()
            if skipped:
                (consumer / 'README.md').write_bytes(raw_guide)
            args = ('generate', '--project', consumer, '--documents', 'full')
            snap = collab.inventory(consumer)
            code, log = run(*args, '--dry-run')
            expect('3.2 preview scope incorrect', code == 0 and f'affected={int(skipped)}' in log
                   and ('document backups:' in log) == skipped and collab.inventory(consumer) == snap, log)
            code, log = run(*args)
            expect('3.2 migration rewrote history or missed guidance', code == 0
                   and (consumer / 'README.md').read_bytes() == guide.read_bytes()
                   and prior_task.read_bytes() == existing and collab.inventory(previous) == old_files
                   and (consumer / report.relative_to(p)).read_bytes() == report.read_bytes()
                   and len(list((consumer / '.collab/backups/docs-3.3').rglob('*.bak'))) == int(skipped)
                   and run('check', '--project', consumer)[0] == 0, log)
            snap = collab.inventory(consumer)
            expect('3.3 repeat changed files', run(*args)[0] == 0 and collab.inventory(consumer) == snap)
    # A 3.1.0 consumer already stores JSON. Active tasks differ from closed records.
    older = fresh('docs-310')
    shutil.copytree(p, older, dirs_exist_ok=True)
    _write(older / 'AGENTS.md', collab.read(entry).replace(f'generated {collab.VERSION}', 'generated 3.1.0'))
    settings310 = older / collab.SETTINGS
    _write(settings310, collab.read(settings310).replace(f'"{collab.VERSION}"', '"3.1.0"'))
    active = older / 'docs/milestones/01'
    _write(active / 'README.md', '# Active\n- Status: in progress\n')
    _write(active / 'tasks.md', 'Edit AGENTS.md collaboration config\nCustom requirement: must provide a visual mockup\n')
    before310 = collab.inventory(older)
    code, log = run('generate', '--project', older, '--dry-run')
    expect('3.1.0 preview incomplete', code == 0 and before310 == collab.inventory(older)
           and '+Edit `.collab/settings.json`' in log and 'confirm project-specific' in log, log)
    code, log = run('generate', '--project', older)
    expect('active task guidance lost', code == 0 and (active / 'tasks.md').read_text() ==
           'Edit `.collab/settings.json`\nCustom requirement: must provide a visual mockup\n', log)
    # Retire a local copy only by explicit choice. No CLI path may silently adopt the new policy.
    for mode in ('none', 'shared'):
        p = fresh('retire-' + mode)
        old_entry = original.replace('vendor:\n', 'vendor: .cursor/skills/\n')
        if 'vendor: .cursor/skills/' not in old_entry:
            old_entry = old_entry.replace('```yaml\n', '```yaml\nvendor: .cursor/skills/\n')
        old_entry = old_entry.replace('pnpm tsc --noEmit', 'pnpm typecheck')
        entry = _write(p / 'AGENTS.md', old_entry)
        old_copy = p / '.cursor/skills/collab'
        old_copy.mkdir(parents=True)
        _write(old_copy / 'local.txt', 'keep')
        supplement = p / 'docs/agents/项目补充.md'
        supplement.parent.mkdir(parents=True)
        saved = '命令见 AGENTS.md「协作配置」。\n开发自检用 `pnpm typecheck:changed`，如 `pnpm typecheck:changed src`。\n'
        _write(supplement, saved)
        before = collab.inventory(p)
        for argv, rc in [(('generate', '--dry-run'), 2), (('generate', '--force'), 2), (('check',), 1)]:
            code, log = run(*argv, '--project', p)
            expect('legacy path decision or hints missing', code == rc and '--migrate-vendor none' in log
                   and '--migrate-vendor shared' in log and '项目补充.md:1 [legacy-reference]' in log
                   and log.count('项目补充.md:2 [check-scope]') == 1 and before == collab.inventory(p), log)
        args = ('generate', '--project', p, '--migrate-vendor', mode)
        code, log = run(*args, '--dry-run')
        expect('explicit migration preview changed files', code == 0 and before == collab.inventory(p)
               and 'inherited from legacy' in log, log)
        code, log = run(*args)
        dest = p / '.agents/skills/collab'
        expect('retired installation touched or wrong copy policy', code == 0 and dest.exists() == (mode == 'shared')
               and collab.read(old_copy / 'local.txt') == 'keep' and collab.read(supplement) == saved
               and collab.settings(p)[0]['vendor'] == ('.agents/skills/' if mode == 'shared' else None), log)
        after = collab.inventory(p)
        for action in ('check', 'generate'):
            code, log = run(action, '--project', p)
            expect('advisory became a blocker or rewrote project notes', code == 0 and after == collab.inventory(p)
                   and log.count('[check-scope]') == log.count('[legacy-reference]') == 1, log)
        expect('migration flag overwrote existing policy', run(*args)[0] != 0 and after == collab.inventory(p))
        _write(supplement, '已删除 AGENTS.md「协作配置」。\n开发自检用 `pnpm typecheck`。\n'
                           '自检用 `pnpm other:changed`。\n```md\n见 AGENTS.md「协作配置」。\n```\n')
        code, log = run('check', '--project', p)
        expect('false note warning', code == 0 and 'advisory:' not in log, log)

    p = fresh('probe-js')
    manifest = {'packageManager': 'pnpm@9.8.0+sha512.abc', 'dependencies': {'vue': '^3.5.0',
                'element-plus': '2.4.0', '@example/layout-kit': 'workspace:*'},
                'devDependencies': {'typescript': '5.4.0', 'vite': '^6', 'vue-tsc': '2.1.0'},
                'scripts': {'test': 'vitest run', 'test:e2e': 'playwright test', 'typecheck': 'vue-tsc',
                            'typecheck:changed': 'node check.js', 'deploy': 'echo PRIVATE_VALUE'}}
    _write(p / 'package.json', json.dumps(manifest))
    code, log = run('probe', '--project', p)
    module = json.loads(log)['modules'][0]
    evidence, suggestions = module['evidence'], module['suggestions']
    expect('probe failed to separate scripts and suggestions', code == 0 and 'PRIVATE_VALUE' not in log
           and evidence['scriptTools']['test'] == 'vitest' and 'pnpm run test:e2e' in suggestions['commands']
           and 'pnpm run deploy' not in suggestions['commands'] and 'Playwright' in suggestions['tests']
           and all(x in suggestions['stack'] for x in ('Vue 3', 'TypeScript', 'Vite', 'Element Plus',
                                                       '@example/layout-kit', 'pnpm')), log)
    code, log = run('draft', '--project', p, '--set', 'project.stack=explicit', '--set', 'check.type=manual')
    draft = json.loads(log)
    expect('draft replaced explicit settings or authorized a command', code == 0 and draft['project.stack'] == 'explicit'
           and draft['check.type'] == 'manual' and not draft['test.unit_cmd'] and 'Vue 3' in draft['modules'][0])
    _write(p / 'yarn.lock', '')
    code, log = run('probe', '--project', p)
    module = json.loads(log)['modules'][0]
    expect('conflicting managers suggested commands', module['warnings'] and not module['suggestions']['commands'])
    _write(p / 'package.json', '{"scripts":{"test":"jest"},"dependencies":{"vue":"workspace:*"}}')
    module = collab.discover(p)[0]
    expect('invented Vue version or missed lockfile', 'Vue 3' not in module['suggestions']['stack']
           and module['suggestions']['commands'] == ['yarn run test'])
    _write(p / 'package.json', '{invalid')
    expect('malformed manifest warning missing', collab.discover(p)[0]['warnings'])
    _write(p / 'package.json', json.dumps(manifest))
    code, log = run('generate', '--project', p, '--config', _write(base / 'explicit.json',
                    config_text(dict(FIXTURES['en-solo'], **{'project.stack': 'Chosen', 'check.type': 'npm run types'}))))
    expect('probe silently changed explicit project choices', code == 0 and collab.settings(p)[0]['project.stack'] == 'Chosen'
           and collab.settings(p)[0]['modules'] == [], log)
    entry = p / 'AGENTS.md'
    _write(entry, collab.read(entry) + 'See AGENTS.md Collaboration config.\nSelf-check: `npm run types:affected`\n')
    code, log = run('check', '--project', p)
    expect('English inline notes', code == 0 and 'AGENTS.md:' in log and 'Legacy config reference' in log
           and '[check-scope]' in log, log)

    linked = fresh('probe-links')
    try:
        (linked / 'package.json').symlink_to((p / 'package.json').resolve())
    except OSError:
        print('  manifest symlink scenario skipped: symlink creation unavailable')
    else:
        expect('probe read symlinked manifest', not collab.discover(linked))
    workspace = fresh('probe-workspace')
    for module, manager in [('api', 'pnpm'), ('web', 'bun')]:
        folder = workspace / module
        folder.mkdir()
        _write(folder / 'package.json', json.dumps({'scripts': {'test': 'vitest'}, 'packageManager': manager,
                                                    'dependencies': {'@example/' + module: 'file:LOCAL_PATH'}}))
    code, log = run('probe', '--project', workspace)
    modules = json.loads(log)['modules']
    expect('workspace evidence mixed or leaked local paths', len(modules) == 2 and 'LOCAL_PATH' not in log
           and modules[0]['suggestions']['commands'] == ['pnpm run test']
           and modules[1]['suggestions']['commands'] == ['bun run test']
           and '@example/api' not in modules[1]['suggestions']['stack'], log)
    p = fresh('mixed')
    for name in ('package.json', 'pyproject.toml', 'Cargo.toml', 'pom.xml', 'go.mod'):
        (p / name).mkdir()
        _write(p / name / name, 'spring-cloud-starter' if name == 'pom.xml' else '')
    rows = collab.probe(p)
    expect('stack discovery', len(rows) == 5 and 'Spring Cloud Contract' in str(rows))
    custom = dict(FIXTURES['en-solo'], roles=['author', 'audit', 'editor'], modules=rows,
                  role_specs=[f'{r} | {r.title()} | review | {r}/ | summary' for r in ('author', 'audit', 'editor')],
                  routes=['author | public | audit,editor | author'], **{'test.kind': 'none'})
    code, log = run('generate', '--project', p, '--config', _write(base / 'mixed.json', config_text(custom)))
    docs = ''.join(collab.read(f) for f in p.rglob('*.md'))
    if code == 0:
        check_decisions('custom roles', 'en', collab.read(p / 'AGENTS.md'), 'ask')
    expect('custom routing', 'No Developer' not in docs and 'No PM' not in docs and code == 0 and 'Author → Audit → Editor' in docs and 'audit,editor' in docs
           and 'Spring Cloud Contract' in docs and run('check', '--project', p)[0] == 0, log)

    # Disposable inputs for live agent trials. The evaluator keeps the rubric outside the project.
    for name in ('zh-handoff', 'zh-missing', 'en-solo'):
        p = fresh('trial-' + name)
        trial = dict(FIXTURES[name], **{'project.stack': 'Python 3', 'project.summary': 'Price calculator'})
        if name == 'en-solo':
            trial['test.unit_cmd'] = 'python3 -m unittest tests.test_price'
        cfg = _write(base / (p.name + '.json'), config_text(trial))
        code, log = run('generate', '--project', p, '--config', cfg)
        expect('trial setup failed for ' + name, code == 0, log)
        (p / 'tests').mkdir()
        _write(p / 'tests/__init__.py', '')
        _write(p / 'README.md', '# Price calculater\n')
        _write(p / 'price.py', 'def total(cents, discount):\n    return cents - discount\n')
        _write(p / 'cart.py', 'from price import total\n\ndef subtotal(cents, discount):\n    return total(cents, discount)\n')
        _write(p / 'checkout.py', 'from cart import subtotal\n\ndef due(cents, discount):\n    return subtotal(cents, discount)\n')
        _write(p / 'tests/test_price.py', 'import unittest\nfrom price import total\n\n'
               'class PriceTest(unittest.TestCase):\n'
               '    def test_discount(self):\n        self.assertEqual(total(10, 3), 7)\n')
        code, log = run('check', '--project', p)
        expect('invalid trial protocol for ' + name, code == 0, log)

    p = fresh('s-regen')
    run('generate', '--project', p, '--config', cfg_file)
    code, log = run('generate', '--project', p)
    expect('regenerate from AGENTS.md is not idempotent', code == 0 and 'update' not in log and 'create' not in log, log)

    test_doc = p / 'docs/agents/测试.md'
    test_doc.write_text(test_doc.read_text(encoding='utf-8') + '\nHAND-EDIT-MARKER\n', encoding='utf-8')
    code, log = run('generate', '--project', p)
    expect('hand-edited doc did not block generate', code == 2 and '测试.md' in log, log)
    code, log = run('check', '--project', p)
    expect('check did not report the hand edit', code == 1 and 'edited by hand' in log, log)
    code, log = run('generate', '--project', p, '--force')
    expect('--force did not overwrite', code == 0 and 'HAND-EDIT-MARKER' not in test_doc.read_text(encoding='utf-8'), log)

    agents = p / 'AGENTS.md'
    text = agents.read_text(encoding='utf-8')
    agents.write_text(text.replace('## 硬约束', '## 硬约束\n\n- 手加的规则', 1), encoding='utf-8')
    code, log = run('generate', '--project', p)
    expect('hand-edited generated block did not block generate', code == 2 and 'AGENTS.md' in log, log)
    run('generate', '--project', p, '--force')
    agents.write_text(agents.read_text(encoding='utf-8') + '\n- 项目自己的约定\n', encoding='utf-8')
    run('generate', '--project', p)
    expect('Project notes were not preserved', '- 项目自己的约定' in agents.read_text(encoding='utf-8'))

    settings = p / collab.SETTINGS
    text = settings.read_text(encoding='utf-8')
    settings.write_text(text.replace('"milestones": true', '"milestones": false'), encoding='utf-8')
    code, log = run('generate', '--project', p)
    expect('obsolete milestone docs not reported', code == 0 and 'obsolete' in log and '里程碑.md' in log, log)
    expect('obsolete docs deleted without --prune', (p / 'docs/agents/里程碑.md').exists())
    code, log = run('generate', '--project', p, '--prune')
    expect('--prune did not delete obsolete docs', not (p / 'docs/agents/里程碑.md').exists(), log)

    text = settings.read_text(encoding='utf-8')
    settings.write_text(text.replace('"agents_dir": "docs/agents/"', '"agents_dir": "docs/collab/"'), encoding='utf-8')
    code, log = run('generate', '--project', p)
    expect('move must report pending cleanup', code == 0 and 'obsolete' in log, log)
    code, log = run('check', '--project', p)
    expect('audit lost old directory', code == 1 and 'docs/agents/' in log, log)
    run('generate', '--project', p)
    saved = test_doc.read_bytes()
    test_doc.write_bytes(saved + b'local note')
    code, log = run('generate', '--project', p, '--prune')
    expect('prune forgot a retained edit', code == 0 and test_doc.exists()
           and run('check', '--project', p)[0] == 1, log)
    test_doc.write_bytes(saved)
    code, log = run('generate', '--project', p, '--prune')
    expect('moving agents_dir did not prune the old directory',
           code == 0 and not (p / 'docs/agents').exists() and (p / 'docs/collab/测试.md').exists(), log)

    text = settings.read_text(encoding='utf-8')
    settings.write_text(text.replace('"shims": []', '"shims": ["CLAUDE.md", "GEMINI.md"]')
                      .replace('"vendor": null', '"vendor": ".agents/skills/"'), encoding='utf-8')
    (p / 'GEMINI.md').write_text('# my gemini rules\n', encoding='utf-8')
    code, log = run('generate', '--project', p)
    expect('CLAUDE.md shim not created', collab.is_shim(p / 'CLAUDE.md'), log)
    expect('existing GEMINI.md was modified or not reported',
           (p / 'GEMINI.md').read_text(encoding='utf-8') == '# my gemini rules\n' and 'GEMINI.md exists' in log, log)
    vendored = p / '.agents/skills/collab'
    expect('vendor copy missing or includes verify.py',
           collab.is_collab_skill(vendored) and not (vendored / 'scripts/verify.py').exists(), log)
    code, log = run('check', '--project', p)
    expect('check should only report GEMINI.md', code == 1 and log.count('  - ') == 1 and 'GEMINI.md' in log, log)
    _write(settings, collab.read(settings).replace('["CLAUDE.md", "GEMINI.md"]', '[]'))
    code, log = run('generate', '--project', p, '--prune')
    expect('shim not pruned', not (p / 'CLAUDE.md').exists() and (p / 'GEMINI.md').exists(), log)

    manifest = vendored / collab.MANIFEST
    guide = vendored / 'references/options.md'
    original = guide.read_bytes()
    saved = manifest.read_bytes()
    lf = original.replace(b'\r\n', b'\n')
    crlf = lf.replace(b'\n', b'\r\n')
    for recorded, disk in ((crlf, lf), (lf, crlf)):
        guide.write_bytes(recorded)
        _write(manifest, json.dumps(collab.inventory(vendored)))
        guide.write_bytes(disk)
        for command in [('check',), ('generate', '--dry-run'), ('generate',)]:
            code, log = run(*command, '--project', p)
            expect('line ending conversion flagged or rewritten', code == 0 and guide.read_bytes() == disk, log)
        for changed in (disk + b' ', lf.replace(b'\n', b'\r\n', 1), disk.rstrip(b'\r\n'), None):
            if changed is None:
                guide.unlink()
            else:
                guide.write_bytes(changed)
            code, log = run('generate', '--project', p)
            expect('vendor conflict lost', code == 2 and 'references/options.md' in log, log)
    guide.write_bytes(original)
    manifest.write_bytes(saved)

    # Clean inventory, same version, different source.
    other_skill = fresh('s-same-version') / 'collab'
    collab.install_vendor(other_skill)
    _write(other_skill / 'references/options.md', 'New guidance')
    collab.install_vendor(vendored, other_skill)
    code, log = run('check', '--project', p)
    expect('same-version vendor drift missed', code == 1 and 'different skill contents' in log
           and not collab.vendor_changes(vendored), log)
    # The copy still differs from the source. Exercise a real replacement before testing the no-op case.
    # Simulate an interrupted swap after moving the old tree aside.
    rename = pathlib.Path.rename

    def fail_swap(path, target):
        if target == vendored.resolve() and path.name == 'new':
            raise OSError('simulated swap failure')
        return rename(path, target)

    with mock.patch.object(pathlib.Path, 'rename', fail_swap):
        code, log = run('generate', '--project', p)
    expect('failed swap lost vendor', code == 1 and collab.is_collab_skill(vendored)
           and not collab.vendor_changes(vendored), log)
    code, log = run('generate', '--project', p)
    expect('retry after interrupted swap failed', code == 0 and collab.inventory(vendored) == collab.package_inventory(ROOT), log)
    manifest = vendored / collab.MANIFEST
    previous = manifest.stat()
    with mock.patch.object(collab, 'install_vendor') as copy:
        code, log = run('generate', '--project', p)
    expect('unchanged vendor was reinstalled', code == 0 and not copy.called
           and manifest.stat().st_mtime_ns == previous.st_mtime_ns and manifest.stat().st_ino == previous.st_ino, log)
    manifest.unlink()
    expect('legacy vendor overwritten', run('generate', '--project', p)[0] == 2 and not manifest.exists())
    saved = collab.read(agents)
    _write(agents, saved.replace('# AGENTS.md', '# Edited', 1))
    code, log = run('generate', '--project', p, '--replace-vendor')
    expect('vendor approval overwrote hand edits', code == 2 and not manifest.exists(), log)
    _write(agents, saved)
    code, log = run('generate', '--project', p, '--replace-vendor')
    expect('legacy vendor not backed up', code == 0 and 'backup:' in log and manifest.exists(), log)
    extra = vendored / 'local.md'
    extra.write_text('keep', encoding='utf-8')
    original = agents.read_bytes()
    code, log = run('generate', '--project', p)
    expect('extra vendor file lost', code == 2 and 'local.md' in log and extra.exists()
           and agents.read_bytes() == original, log)
    run('generate', '--project', p, '--force', '--dry-run')
    expect('dry run replaced vendor', extra.exists())
    run('generate', '--project', p, '--force')
    expect('confirmed vendor replacement failed', not extra.exists())
    (vendored / 'references/options.md').write_text('edited', encoding='utf-8')
    expect('vendor edit missed', run('generate', '--project', p)[0] == 2 and run('check', '--project', p)[0] == 1)

    p = fresh('s-preserve')
    custom = dict(FIXTURES['zh-edge'], **{'project.coding_rules': 'docs/测试.md', 'project.summary': '测试.md'})
    run('generate', '--project', p, '--config', _write(base / 'custom.json', config_text(custom)))
    agents = p / 'AGENTS.md'
    original = collab.read(agents)
    expect('filename mapping leaked into config', collab.settings(p)[0]['project.coding_rules'] == 'docs/测试.md')
    edited = original.replace('<!-- collab:state BEGIN', 'KEEP ME\n<!-- collab:state BEGIN')
    collab.write(agents, edited)
    code, log = run('generate', '--project', p)
    expect('interleaved text lost', code == 0 and collab.read(agents) == edited, log)
    for broken in (original + original, original.replace('collab:state END', 'missing')):
        collab.write(agents, broken)
        expect('ambiguous markers accepted', run('generate', '--project', p, '--force')[0] != 0
               and collab.read(agents) == broken and run('check', '--project', p)[0] != 0)
    collab.write(agents, original + 'x' * 8192)
    code, log = run('generate', '--project', p)
    expect('merged file size missed', code != 0 and '8192' in log and run('check', '--project', p)[0] == 1, log)

    for preset, mode in [('solo', 'auto'), ('dev-test', 'manual'), ('team', 'manual')]:
        code, log = run('draft', '--preset', preset, '--lang', 'en')
        expect('commit mode for ' + preset, code == 0 and json.loads(log)['git.commit'] == mode)
        expect('AI attribution must default off for ' + preset, not json.loads(log)['git.ai_attribution'])

    for lang, off, on in [('zh-CN', '不添加 AI 生成说明', '添加当前 AI 工具的署名'),
                          ('en', 'Omit AI generation notices', 'Credit the current AI tool once')]:
        p = fresh('s-credit-' + lang)
        for mode, enabled in [('auto', False), ('auto', True), ('manual', True), ('auto', False)]:
            settings = dict(FIXTURES['en-solo'], **{'lang.doc': lang, 'git.commit': mode,
                                                    'git.ai_attribution': enabled})
            (p / '.collab').mkdir(exist_ok=True)
            config = _write(p / collab.SETTINGS, config_text(settings))

            code, log = run('generate', '--project', p, '--config', config)
            rules = collab.read(p / 'AGENTS.md').split('<!-- collab:state BEGIN')[0]
            docs = '\n'.join(collab.read(f) for f in (p / 'docs').rglob('*.md'))
            auto = mode == 'auto'
            expect(f'AI attribution {lang} {mode} {enabled}', code == 0
                   and (off in rules) == (auto and not enabled)
                   and (on in rules) == (auto and enabled)
                   and ('Co-Authored-By' in docs) == (auto and not enabled)
                   and ('git log -1 --format=%B' in docs) == auto
                   and run('check', '--project', p)[0] == 0, log)
    p = fresh('s-blank')
    blank = config_text(FIXTURES['zh-edge']).replace('"test.kind": "none"', '"test.kind": null')
    code, log = run('generate', '--project', p, '--config', _write(base / 'blank.json', blank))
    expect('legacy blank test.kind activated tests', code == 0 and not (p / 'docs/agents/testing.md').exists()
           and collab.settings(p)[0]['test.kind'] == 'none', log)

    p = fresh('s-upgrade')
    old = config_text(dict(fx, **{'version': '2.0.0', 'git.commit': 'auto'}))
    old = old.replace('  "git.ai_attribution": false,\n', '')
    code, log = run('generate', '--project', p, '--config', _write(base / 'old.json', old))
    expect('upgrade changed explicit commit mode', code == 0 and 'upgrading the protocol from 2.0.0' in log
           and collab.settings(p)[0]['git.commit'] == 'auto'
           and not collab.settings(p)[0]['git.ai_attribution'], log)

    p = fresh('s-existing')
    (p / 'AGENTS.md').write_text('# Old rules\n\n- keep me\n', encoding='utf-8')
    code, log = run('generate', '--project', p, '--config', cfg_file)
    expect('existing AGENTS.md without markers did not require --existing', code == 1 and '--existing' in log, log)
    code, log = run('generate', '--project', p, '--config', cfg_file, '--existing', 'merge')
    t = (p / 'AGENTS.md').read_text(encoding='utf-8')
    expect('merge lost the old content', code == 0 and t.index('## 项目补充') < t.index('- keep me'), log)

    p = fresh('s-downgrade')
    run('generate', '--project', p, '--config', cfg_file)
    agents = p / 'AGENTS.md'
    agents.write_text(agents.read_text(encoding='utf-8').replace(f'collab:generated {collab.VERSION}',
                                                                 'collab:generated 99.0.0'), encoding='utf-8')
    code, log = run('generate', '--project', p)
    expect('downgrade was not refused', code == 3, log)
    code, log = run('generate', '--project', p, '--config',
                    _write(base / 'newer.json', config_text(fx).replace(collab.VERSION, '99.0.0')))
    expect('newer config version was not refused', code == 3, log)

    p = fresh('s-other-lang')
    other = dict(FIXTURES['en-docs-only'], **{'lang.doc': 'Japanese', 'lang.comm': 'Japanese'})
    code, log = run('generate', '--project', p, '--config', _write(base / 'ja.json', config_text(other)))
    expect('other language did not ask for translation and stamp', code == 0 and 'stamp' in log, log)
    roles = p / 'docs/agents/roles.md'
    roles.write_text(roles.read_text(encoding='utf-8').replace('# Roles', '# 役割'), encoding='utf-8')
    code, log = run('check', '--project', p)
    expect('translated file not flagged before stamp', code == 1 and 'edited by hand' in log, log)
    run('stamp', '--project', p)
    code, log = run('check', '--project', p)
    expect('check after stamp is not clean', code == 0, log)

    # A same-version template change must be visible even in a stamped translation.
    tpl = fresh('s-template-change') / 'templates'
    shutil.copytree(TPL, tpl)
    with (tpl / 'en/agents-docs/roles.md').open('a', encoding='utf-8') as f:
        f.write('New role rule.\n')
    with mock.patch.object(collab, 'TPL', tpl):
        run('stamp', '--project', p)
        code, log = run('check', '--project', p)
        expect('same-version translation drift missed', code == 1 and 'source digest' in log, log)

    # Stamping prose must never bless stale settings, even for translated output.
    agents = p / 'AGENTS.md'
    original = collab.read(agents)
    settings = p / collab.SETTINGS
    saved = collab.read(settings)
    formatted = saved + '  '
    _write(settings, formatted)
    code, log = run('check', '--project', p)
    expect('formatting changed config digest', formatted != saved and code == 0, log)
    _write(settings, saved.replace('"ask"', '"auto"'))
    code, log = run('stamp', '--project', p, 'AGENTS.md')
    expect('stamp failed', code == 0, log)
    code, log = run('check', '--project', p)
    expect('stale translated config passed check', code == 1 and 'config changed' in log, log)
    _write(settings, saved)
    _write(agents, re.sub(r' config_sha=[0-9a-f]{12}', '', original))
    code, log = run('check', '--project', p)
    expect('legacy config without digest passed check', code == 1 and 'config digest' in log, log)
    code, log = run('generate', '--project', p)
    expect('legacy config did not regenerate', code == 0 and 'config_sha=' in collab.read(agents), log)
    code, log = run('check', '--project', p)
    expect('regenerated config digest invalid', code == 0, log)

    code, log = run('generate', '--project', fresh('s-invalid'), '--config',
                    _write(base / 'bad.json', config_text(dict(fx, roles=['boss'], **{'test.kind': 'sometimes'}))))
    expect('invalid config was not rejected with every error', code == 1 and 'boss' in log and 'sometimes' in log, log)

    code, log = run('draft', '--preset', 'solo', '--lang', 'en', '--set', 'project.name=x')
    draft = json.loads(log)
    expect('draft is not a parseable solo config', code == 0 and draft.get('roles') == ['develop']
           and draft.get('project.name') == 'x', log)
    refs = '\n'.join('a' * 40 + '\trefs/tags/' + name for name in
                     ('collab/v2.9.0', 'collab/v2.10.0', 'collab/v3.0.0-rc1', 'collab/v3.0.0^{}',
                      'v88.0.0', 'other/v99.0.0', 'collab-extra/v4.0.0'))
    expect('wrong stable tag', shared.release('collab', refs)[0] == 'collab/v2.10.0')
    try:
        shared.release('collab', '')
        fail('no tags silently accepted')
    except collab.CollabError:
        pass

    published = refs + '\n' + 'b' * 40 + '\trefs/tags/collab/v3.2.0'
    candidate = published + '\n' + 'c' * 40 + '\trefs/tags/collab/v3.3.0'
    expect('3.2 client cannot discover stable 3.3', shared.release('collab', candidate)[0] == 'collab/v3.3.0'
           and shared.vt(shared.tag_version('collab', shared.release('collab', candidate)[0])) > shared.vt('3.2.0'))

    # Use a disposable consumer. Verify the two layers together and keep the real skill untouched.
    p = fresh('s-update')
    run('generate', '--project', p, '--config', cfg_file)
    target = p / '.agents/skills/collab'
    collab.install_vendor(target, other_skill)
    agents = p / 'AGENTS.md'
    original = re.sub(r' source_sha=[0-9a-f]{12}', '', collab.read(agents)) + 'User note\n'
    _write(agents, original)

    def upgrade(*args):
        proc = subprocess.run([sys.executable, '-B', str(target / 'scripts/update.py'),
                               '--source', str(ROOT), '--project', str(p), *args],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return proc.returncode, proc.stdout

    before = collab.inventory(p)
    code, log = upgrade()
    expect('preview wrote files', code == 0 and collab.inventory(p) == before and 'dry run' in log, log)
    personal = base / 'personal' / 'collab'
    collab.install_vendor(personal, other_skill)
    personal_files = collab.inventory(personal)
    code, log = upgrade('--target', str(personal), '--apply')
    expect('project update changed personal copy', code == 0 and collab.inventory(personal) == personal_files, log)
    _write(agents, original)
    with tempfile.TemporaryDirectory() as links:
        link = pathlib.Path(links) / 'collab'
        try:
            link.symlink_to(target.resolve(), target_is_directory=True)
        except OSError:
            print('  symlink scenario skipped: symlink creation unavailable')
        else:
            code, log = upgrade('--target', str(link), '--apply', '--replace-copy')
            expect('updated through symlink', code == 2 and link.is_symlink()
                   and collab.inventory(p) == before, log)
            code, log = upgrade('--target', str(link), '--apply', '--relink')
            expect('isolated symlink upgrade failed', code == 0 and link.is_symlink()
                   and link.resolve() != target.resolve() and collab.inventory(target) != collab.inventory(link.resolve())
                   and collab.read(target / 'references/options.md') == 'New guidance', log)
    _write(agents, original)
    extra = _write(target / 'custom.txt', 'user file')
    code, log = upgrade('--apply')
    expect('updated modified installation', code == 2 and extra.exists() and collab.read(agents) == original, log)
    code, log = upgrade('--apply', '--replace-copy')
    expect('combined update failed', code == 0 and 'source_sha=' in collab.read(agents)
           and collab.read(agents).endswith('User note\n') and 'backup:' in log
           and collab.inventory(target) == collab.package_inventory(ROOT), log)
    code, log = upgrade('--apply')
    expect('repeated update not clean', code == 0 and 'skill differences: none' in log
           and 'nothing to fix' in log and 'dry run' not in log, log)
    script = target / 'scripts/collab.py'
    _write(script, collab.read(script).replace(f"VERSION = '{collab.VERSION}'", "VERSION = '99.0.0'"))
    code, log = upgrade('--apply', '--replace-copy')
    expect('skill downgrade allowed', code == 3 and collab.vendored_version(target) == '99.0.0', log)
    # Write failures must leave the project exactly as it was, including newly created files and directories.
    def tree(root):
        return {q.relative_to(root).as_posix() + ('/' if q.is_dir() else ''):
                None if q.is_dir() else q.read_bytes() for q in sorted(root.rglob('*'))}

    def unlock(root):
        for q in [root, *root.rglob('*')]:
            if hasattr(os, 'chflags') and not q.is_symlink():
                os.chflags(q, 0)
            os.chmod(q, 0o755 if q.is_dir() else 0o644)

    legacy_source = fresh('rb-legacy-source')
    _write(legacy_source / 'AGENTS.md', entry_legacy)
    code, log = run('generate', '--project', legacy_source)
    expect('legacy fixture for rollback tests did not migrate', code == 0, log)
    shutil.rmtree(legacy_source / '.collab')
    _write(legacy_source / 'AGENTS.md', entry_legacy)
    # Make the protocol docs differ from the 3.1 render so migration has to rewrite them.
    for doc in sorted((legacy_source / 'docs/agents').rglob('*.md')):
        text = collab.read(doc)
        if collab.doc_state(text) == 'ok':
            nl = chr(10)
            cut = text.index(nl) + 1
            body = text[cut:] + nl + 'Older wording.' + nl
            _write(doc, text[:cut].replace('sha=' + collab.digest(text[cut:]), 'sha=' + collab.digest(body)) + body)
    cases = []
    p = fresh('rb-legacy-readonly')
    shutil.copytree(legacy_source, p, dirs_exist_ok=True)
    cases.append(('legacy', p, sorted((p / 'docs/agents').glob('*.md'))[0], ()))
    p = fresh('rb-legacy-locked')
    shutil.copytree(legacy_source, p, dirs_exist_ok=True)
    cases.append(('legacy', p, p / 'AGENTS.md', ()))
    for kind, p, target, extra in cases:
        before = tree(p)
        if target.name == 'AGENTS.md' and hasattr(os, 'chflags') and hasattr(stat, 'UF_IMMUTABLE'):
            os.chflags(target, stat.UF_IMMUTABLE)
        else:
            os.chmod(target, 0o444)
        code, log = run('generate', '--project', p, *extra)
        unlock(p)
        expect('unwritable target changed the project before failing', code != 0 and tree(p) == before, log)
        code, log = run('generate', '--project', p)
        expect('retry after a write failure did not succeed', code == 0 and run('check', '--project', p)[0] == 0, log)
    if not (hasattr(os, 'chflags') and hasattr(stat, 'UF_IMMUTABLE')):
        print('  immutable flag scenario skipped: chflags unavailable')

    # The permission can also change after the preflight check; rollback must still restore everything.
    saved_unwritable, saved_write = collab.unwritable, collab.write
    collab.unwritable = lambda path, project: None
    try:
        for label, lock_entry in (('readonly doc', False), ('locked entry', True)):
            p = fresh('rb-late-' + label.replace(' ', '-'))
            shutil.copytree(legacy_source, p, dirs_exist_ok=True)
            before = tree(p)
            locked = []

            def fail_late(path, text, lock_entry=lock_entry, locked=locked):
                hit = path.name == 'AGENTS.md' if lock_entry else path.parent.name == 'agents' and not locked
                if hit and not lock_entry:
                    locked.append(path)
                if hit:
                    if lock_entry and hasattr(os, 'chflags') and hasattr(stat, 'UF_IMMUTABLE'):
                        os.chflags(path, stat.UF_IMMUTABLE)
                    else:
                        os.chmod(path, 0o444)
                try:
                    saved_write(path, text)
                finally:
                    if hit:
                        if hasattr(os, 'chflags'):
                            os.chflags(path, 0)
                        os.chmod(path, 0o644)

            with mock.patch.object(collab, 'write', fail_late):
                code, log = run('generate', '--project', p)
            unlock(p)
            expect(f'late write failure ({label}) left partial output', code == 1 and tree(p) == before
                   and not (p / '.collab').exists(), log)
            code, log = run('generate', '--project', p)
            expect('retry after a late write failure did not succeed', code == 0, log)
        p = fresh('rb-late-force')
        (p / 'docs/agents').mkdir(parents=True)
        _write(p / 'docs/agents/工作流程.md', 'user file\n')
        before = tree(p)

        def fail_roles(path, text):
            if path.name == '工作流程.md':
                os.chmod(path, 0o444)
            try:
                saved_write(path, text)
            finally:
                if path.exists():
                    os.chmod(path, 0o644)

        with mock.patch.object(collab, 'write', fail_roles):
            code, log = run('generate', '--project', p, '--config', cfg_file, '--force')
        unlock(p)
        expect('late write failure during --force install left new files', code == 1 and tree(p) == before, log)
    finally:
        collab.unwritable = saved_unwritable

    p = fresh('missing-settings')
    code, log = run('generate', '--project', p, '--config', cfg_file)
    (p / collab.SETTINGS).unlink()
    code, log = run('check', '--project', p)
    code2, log2 = run('generate', '--project', p)
    expect('missing 3.1 settings reported as an older installation', code == 1 and code2 == 1
           and 'older installation' not in log + log2 and 'restore' in log and 'restore' in log2, log + log2)

    for value, valid in (('../x/', False), ('/abs/', False), ('docs/../../x/', False),
                         ('docs/', True), ('docs/../guides/', True)):
        p = fresh('doc-root')
        bad = base / 'doc-root.json'
        raw = json.loads(config_text(fx))
        raw['doc.root'] = value
        bad.write_text(json.dumps(raw), encoding='utf-8')
        code, log = run('generate', '--project', p, '--config', bad)
        expect(f'doc.root {value!r} validation', (code == 0) == valid and (valid or 'doc.root' in log), log)

    p = fresh('obsolete-label')
    run('generate', '--project', p, '--config', cfg_file)
    settings_path = p / collab.SETTINGS
    raw = json.loads(collab.read(settings_path))
    raw['milestones'] = False
    settings_path.write_text(json.dumps(raw), encoding='utf-8')
    code, log = run('generate', '--project', p)
    expect('obsolete label runs into the path', code == 0 and 'obsolete docs/' in log and 'obsoletedocs' not in log, log)

    # Use a real read-only entry even on platforms that also support immutable flags.
    p = fresh('rb-entry-0444')
    shutil.copytree(legacy_source, p, dirs_exist_ok=True)
    entry = p / 'AGENTS.md'
    before = tree(p)
    entry.chmod(0o444)
    try:
        with mock.patch.object(collab, 'write', wraps=collab.write) as writer:
            for extra in (('--dry-run',), ()):
                code, log = run('generate', '--project', p, *extra)
                expect('read-only migration did not stop at preflight', code == 1 and 'AGENTS.md' in log
                       and not writer.called and tree(p) == before, log)
    finally:
        entry.chmod(0o644)
    code, log = run('generate', '--project', p)
    expect('unlocked entry did not migrate cleanly', code == 0 and run('check', '--project', p)[0] == 0
           and 'Project notes!' in collab.read(entry) and 'collab:config' not in collab.read(entry), log)

    p = fresh('rb-partial-entry')
    shutil.copytree(legacy_source, p, dirs_exist_ok=True)
    before = tree(p)
    partial_hits = []

    def partial_entry(path, text):
        if path == p / 'AGENTS.md':
            assert (p / collab.SETTINGS).exists()
            path.write_bytes(text.encode('utf-8')[:32])
            partial_hits.append(path.stat().st_size)
            raise OSError('partial entry write')
        saved_write(path, text)

    with mock.patch.object(collab, 'write', partial_entry):
        code, log = run('generate', '--project', p)
    expect('partial entry injection missed', partial_hits == [32] and code == 1 and 'partial entry write' in log, log)
    expect('partial entry write left dual sources or damaged files', tree(p) == before, log)
    code, log = run('generate', '--project', p)
    expect('retry after partial entry failed', code == 0 and run('check', '--project', p)[0] == 0, log)
    print(f'  migration: read-only entry, partial entry bytes={partial_hits}, restore and retry checked')

    def change_settings(root, **changes):
        path = root / collab.SETTINGS
        cfg = json.loads(collab.read(path))
        cfg.update(changes)
        _write(path, json.dumps(cfg))

    def prune_fixture(number):
        root = fresh(f'prune-{number}')
        code, log = run('generate', '--project', root, '--config', cfg_file)
        expect(f'case {number}: fixture failed', code == 0, log)
        return root, root / 'docs/agents'

    # Cases 1–3: preflight actual filesystem restrictions, including on the parent of an unlink.
    for number in (1, 2, 3):
        if number != 2 and not (hasattr(os, 'chflags') and hasattr(stat, 'UF_IMMUTABLE')):
            print(f'  case {number} skipped: uchg unavailable')
            continue
        p, docs = prune_fixture(number)
        if number == 3:
            change_settings(p, milestones=False)
        else:
            change_settings(p, agents_dir='protocol/')
        locked = docs / ('工作流程.md' if number == 1 else 'templates/里程碑README模板.md')
        if number == 2:
            locked = locked.parent
            locked.chmod(0o555)
        else:
            os.chflags(locked, stat.UF_IMMUTABLE)
        try:
            before = tree(p)
            with mock.patch.object(collab, 'write', wraps=collab.write) as writer:
                for extra in (('--dry-run',), ()):
                    code, log = run('generate', '--project', p, '--prune', *extra)
                    expect(f'case {number}: blocked prune changed output', code == 1 and not writer.called
                           and str(locked.relative_to(p)) in log and tree(p) == before, log)
        finally:
            unlock(p)
        code, log = run('generate', '--project', p, '--prune')
        expect(f'case {number}: retry or audit failed', code == 0 and run('check', '--project', p)[0] == 0
               and not (docs / '里程碑.md').exists() and not (docs / 'templates/里程碑README模板.md').exists(), log)
        print(f'  case {number}: {locked.relative_to(p)} ({"0555" if number == 2 else "uchg"}), '
              'preflight, unchanged tree, retry and audit checked')

    # Fail on the last deletion after a directory move and a shim change.
    p = fresh('rb-prune')
    seed = base / 'prune.json'
    seed.write_text(config_text(dict(fx, shims=['CLAUDE.md'])), encoding='utf-8')
    code, log = run('generate', '--project', p, '--config', seed)
    expect('prune rollback fixture failed', code == 0, log)
    change_settings(p, agents_dir='protocol/', shims=['GEMINI.md'])
    old_doc = p / 'docs/agents/工作流程.md'
    old_doc.chmod(0o600)
    old_doc.parent.chmod(0o750)
    before = tree(p)
    unlink = pathlib.Path.unlink
    delete_hits = []

    def refuse_last(path, *args, **kwargs):
        if path == p / 'CLAUDE.md':
            delete_hits.append((not old_doc.parent.exists(), (p / 'protocol/工作流程.md').is_file()))
            raise PermissionError('late prune failure')
        return unlink(path, *args, **kwargs)

    with mock.patch.object(pathlib.Path, 'unlink', refuse_last):
        code, log = run('generate', '--project', p, '--prune')
    expect('prune injection missed after removing old directory', delete_hits == [(True, True)]
           and code == 1 and 'late prune failure' in log, log)
    expect('prune failure lost files, permissions or pending cleanup', tree(p) == before
           and stat.S_IMODE(old_doc.stat().st_mode) == 0o600
           and stat.S_IMODE(old_doc.parent.stat().st_mode) == 0o750, log)
    code, log = run('generate', '--project', p, '--prune')
    expect('prune retry left stale output', code == 0 and not (p / 'docs/agents').exists()
           and not (p / 'CLAUDE.md').exists() and run('check', '--project', p)[0] == 0, log)
    print(f'  case 4: late unlink (old directory removed, new doc written)={delete_hits}, restore and retry checked')

    # A second unlink failure during a legacy migration must also undo publication of JSON.
    p = fresh('rb-legacy-prune')
    shutil.copytree(legacy_source, p, dirs_exist_ok=True)
    _write(p / 'AGENTS.md', entry_legacy.replace('milestones: true', 'milestones: false'))
    before = tree(p)
    removed = []

    def refuse_second(path, *args, **kwargs):
        if path.suffix == '.md':
            if removed:
                assert not removed[0].exists() and (p / collab.SETTINGS).is_file()
                assert 'collab:config' not in collab.read(p / 'AGENTS.md')
                raise OSError('second deletion failed')
            removed.append(path)
        return unlink(path, *args, **kwargs)

    with mock.patch.object(pathlib.Path, 'unlink', refuse_second):
        code, log = run('generate', '--project', p, '--prune')
    expect('migration prune injection missed', code == 1 and 'second deletion failed' in log, log)
    expect('prune failure left migrated settings or missing files', tree(p) == before, log)
    code, log = run('generate', '--project', p, '--prune')
    expect('migration prune retry failed', code == 0 and run('check', '--project', p)[0] == 0
           and 'Project notes!' in collab.read(p / 'AGENTS.md'), log)
    print('  case 4: second deletion after YAML migration, original tree, retry and audit checked')

    def snapshot(root):
        return tree(root), {q.relative_to(root): q.stat().st_mtime_ns for q in root.rglob('*') if q.is_file()}

    def deletion_list(log):
        return {line.split(None, 1)[1] for line in log.splitlines() if line.strip().startswith('delete ')}

    # Cases 5, 6 and 8: compare exact parent deletions and preserve every nested file.
    milestone_docs = {'里程碑.md', 'templates/里程碑README模板.md'}
    for number in (5, 6):
        p, docs = prune_fixture(number)
        parent_docs = {q.relative_to(docs).as_posix() for q in docs.rglob('*.md')}
        child = docs / 'independent'
        child.mkdir()
        code, log = run('generate', '--project', child, '--config', cfg_file)
        expect(f'case {number}: child fixture failed', code == 0, log)
        before = snapshot(child)
        if number == 5:
            change_settings(p, agents_dir='protocol/')
            removed = parent_docs
        else:
            change_settings(p, milestones=False)
            removed = milestone_docs
        initial = snapshot(p)
        for command in (('check',), ('generate', '--dry-run')):
            code, log = run(*command, '--project', p)
            expect(f'case {number}: child reported as obsolete', code == (1 if command[0] == 'check' else 0)
                   and 'obsolete' in log and 'independent/' not in log, log)
        for extra in (('--dry-run',), ()):
            code, log = run('generate', '--project', p, '--prune', *extra)
            expect(f'case {number}: wrong cleanup scope', code == 0 and 'independent/' not in log
                   and deletion_list(log) == {'docs/agents/' + name for name in removed}
                   and (not extra or snapshot(p) == initial) and snapshot(child) == before, log)
        expect(f'case {number}: parent cleanup or final audit failed',
               all(not (docs / name).exists() for name in removed)
               and all(run('check', '--project', root)[0] == 0 for root in (p, child)))
        print(f'  case {number}: {len(removed)} parent deletions, unchanged child and both audits checked')
        if number == 6:
            templates = {name for name in parent_docs if name.startswith('templates/')}
            expect('case 8: parent templates skipped or over-pruned', len(templates) == 4
                   and all((docs / name).exists() == (name not in milestone_docs) for name in templates)
                   and (child / 'docs/agents/templates/里程碑README模板.md').is_file())
            print('  case 8: obsolete parent template removed, three active and all child templates checked')

    # Case 7: force even direct pending paths to respect each marker in isolation.
    p, docs = prune_fixture(7)
    boundaries = []
    for name, marker in (('repo', '.git/'), ('worktree', '.git'), ('scoped', 'AGENTS.md'), ('local', '.collab/')):
        child = docs / name
        child.mkdir()
        if marker.endswith('/'):
            (child / marker).mkdir()
        else:
            _write(child / marker, 'gitdir: ../metadata\n' if marker == '.git' else '# Independent rules\n')
        shutil.copyfile(docs / '角色与分工.md', child / '角色与分工.md')
        _write(child / '工作流程.md', collab.read(docs / '工作流程.md') + 'local translation\n')
        boundaries.append(child)
    entry = p / 'AGENTS.md'
    pending = json.dumps([q.relative_to(p).as_posix() + '/' for q in boundaries])
    _write(entry, collab.read(entry).replace(collab.CFG_END, f'<!-- collab:pending {pending} -->\n' + collab.CFG_END))
    protected = [snapshot(q) for q in boundaries]
    for command in (('check',), ('stamp',), ('generate', '--prune', '--dry-run'), ('generate', '--prune', '--force'),
                    ('check',)):
        code, log = run(*command, '--project', p)
        expect(f'case 7: {command} crossed a boundary', code == 0 and 'obsolete' not in log
               and [snapshot(q) for q in boundaries] == protected, log)
    for child in boundaries:
        before = snapshot(p)
        code, log = run('stamp', '--project', p, 'AGENTS.md', (child / '工作流程.md').relative_to(p))
        expect('case 7: explicit stamp crossed a boundary', code == 2 and 'nested project' in log
               and snapshot(p) == before, log)
    print('  case 7: .git directory/file, plain AGENTS.md and .collab/ checked for audit, prune and stamp')

    # A broad parent docs root must not claim an independent project or copied examples.
    p = fresh('prune-nested')
    seed.write_text(config_text(dict(fx, agents_dir='docs/')), encoding='utf-8')
    code, log = run('generate', '--project', p, '--config', seed)
    expect('nested parent fixture failed', code == 0, log)
    child = p / 'docs/related'
    child.mkdir()
    code, log = run('generate', '--project', child, '--config', cfg_file)
    expect('nested child fixture failed', code == 0 and len(list((child / 'docs/agents').rglob('*.md'))) == 10, log)
    example = p / 'docs/example.md'
    shutil.copyfile(p / 'docs/工作流程.md', example)
    before = tree(child)
    expect('parent audit claimed foreign docs', run('check', '--project', p)[0] == 0)
    # Even an old pending directory can now belong to a nested project.
    entry = p / 'AGENTS.md'
    pending = '<!-- collab:pending ["docs/related/docs/agents/"] -->\n'
    _write(entry, collab.read(entry).replace(collab.CFG_END, pending + collab.CFG_END))
    change_settings(p, milestones=False)
    initial = tree(p)
    for extra in (('--dry-run',), ()):
        code, log = run('generate', '--project', p, '--prune', *extra)
        deletes = deletion_list(log)
        expect('prune crossed project boundary or missed parent output', code == 0 and 'related/' not in log
               and deletes == {'docs/里程碑.md', 'docs/templates/里程碑README模板.md'}
               and (not extra or tree(p) == initial) and tree(child) == before and example.exists(), log)
    for root in (p, child):
        code, log = run('check', '--project', root)
        expect('audit failed after nested cleanup', code == 0, log)

    if hasattr(signal, 'SIGKILL'):
        print('[5] interrupted publication (real SIGKILL in isolated subprocesses)')

        def interrupt(root, point):
            child_run = subprocess.run([sys.executable, '-B', '-c', KILL_WRITER, str(root), point],
                                       cwd=ROOT / 'scripts', capture_output=True, text=True, timeout=30)
            evidence = child_run.stdout.splitlines()[-1] if child_run.stdout else ''
            expect(f'{point}: interruption missed', child_run.returncode == -signal.SIGKILL
                   and evidence.startswith('hit ' + point + ' '), child_run.stdout + child_run.stderr)
            print(f'  {evidence}, exit={child_run.returncode}')

        def retry(root, point):
            code, log = run('generate', '--project', root, '--prune')
            expect(f'{point}: retry failed', code == 0 and run('check', '--project', root)[0] == 0
                   and not list(root.rglob('.collab-*.tmp')) and not (root / collab.MIGRATION).exists(), log)
            stable = snapshot(root)
            code, log = run('generate', '--project', root, '--prune')
            expect(f'{point}: retry not idempotent', code == 0 and snapshot(root) == stable, log)
            print(f'  {point}: retry, audit and identical regeneration checked')

        for point in ('A1', 'A2', 'A4', 'after-entry'):
            p = fresh('kill-' + point)
            shutil.copytree(legacy_source, p, dirs_exist_ok=True)
            entry, config, receipt = p / 'AGENTS.md', p / collab.SETTINGS, p / collab.MIGRATION
            note = 'Project notes!\r\n独立维护\r\n'.encode()
            original = entry.read_bytes().replace(b'Project notes!\n', note)
            entry.write_bytes(original)
            entry.chmod(0o640)
            interrupt(p, point)
            before = snapshot(p)
            expect(f'{point}: torn or missing entry', entry.read_bytes().endswith(note)
                   and (entry.read_bytes() == original if point != 'after-entry'
                        else collab.Agents(collab.read(entry)).gen_state() == 'ok'))
            expect(f'{point}: unexpected published JSON', receipt.is_file() and
                   (not config.exists() if point == 'A2' else collab.settings(p)[0]['git.commit'] == 'auto'))
            code, log = run('check', '--project', p)
            expect(f'{point}: interrupted migration not reported', code == 1 and 'interrupted migration' in log, log)
            expect(f'{point}: stamp changed an incomplete migration', run('stamp', '--project', p)[0] == 2
                   and snapshot(p) == before)
            code, log = run('generate', '--project', p, '--dry-run')
            expect(f'{point}: preview modified the project', code == 0 and 'resume' in log and snapshot(p) == before, log)
            if point == 'A1':
                # No receipt, a receipt copied to a different project, or edits cannot authorize a merge.
                other = fresh('kill-other')
                shutil.copytree(p, other, dirs_exist_ok=True)
                initial = snapshot(other)
                expect('other project accepted a copied receipt', run('generate', '--project', other, '--force')[0] == 2
                       and snapshot(other) == initial)
                for path, value in ((entry, original + b'user edit'), (config, config.read_bytes() + b' '),
                                    (receipt, b'{}'), (receipt, b'\xff'), (receipt, None),
                                    (p / 'docs/agents/工作流程.md', b'edited')):
                    saved = path.read_bytes()
                    if value is None:
                        path.unlink()
                    else:
                        path.write_bytes(value)
                    try:
                        changed = snapshot(p)
                        for flags in (('--dry-run',), ('--prune', '--force')):
                            code, log = run('generate', '--project', p, *flags)
                            expect(f'{point}: unverified recovery changed {path}', code == 2
                                   and snapshot(p) == changed, log)
                    finally:
                        path.write_bytes(saved)
                print('  A1: foreign, missing or damaged receipt, edited entry, settings and docs protected')
            if point == 'A2':
                config.write_bytes(b'{"user": true}\n')
                changed = snapshot(p)
                code, log = run('generate', '--project', p, '--force')
                expect('A2: overwritten independent settings', code == 2 and snapshot(p) == changed, log)
                config.unlink()
            if point == 'A4':
                entry.chmod(0o444)
                try:
                    code, log = run('generate', '--project', p, '--force')
                    expect('A4: read-only recovery bypassed', code == 1 and 'not writable' in log
                           and snapshot(p) == before, log)
                finally:
                    entry.chmod(0o640)
                print('  A4: read-only entry blocked recovery until unlocked')
            retry(p, point)
            expect(f'{point}: migration lost notes, mode or settings', entry.read_bytes().endswith(note)
                   and stat.S_IMODE(entry.stat().st_mode) == 0o640 and b'collab:config' not in entry.read_bytes()
                   and collab.settings(p)[0]['git.commit'] == 'auto')

        for number in (1, 5):
            point = f'B{number}'
            p, docs = prune_fixture(point)
            sub = docs / 'independent'
            sub.mkdir()
            run('generate', '--project', sub, '--config', cfg_file)
            protected = snapshot(sub)
            change_settings(p, agents_dir='protocol/')
            interrupt(p, point)
            remaining = sorted([*docs.glob('*.md'), *(docs / 'templates').glob('*.md')])
            before = snapshot(p)
            code, log = run('check', '--project', p)
            expect(f'{point}: audit missed leftovers', code == 1 and len(remaining) == 10 - number
                   and log.count('(obsolete)') == len(remaining) and 'independent/' not in log, log)
            code, log = run('generate', '--project', p, '--prune', '--dry-run')
            expect(f'{point}: preview differs from leftovers', code == 0 and snapshot(p) == before
                   and deletion_list(log) == {str(q.relative_to(p).as_posix()) for q in remaining}, log)
            code, log = run('generate', '--project', p)
            expect(f'{point}: generation forgot pending files', code == 0 and run('check', '--project', p)[0] == 1, log)
            if number == 1:
                edited = remaining[-1]
                saved = edited.read_bytes()
                edited.write_bytes(saved + b'local edit')
                code, log = run('generate', '--project', p, '--prune')
                expect('prune lost post-interruption edit', code == 0 and edited.read_bytes() == saved + b'local edit'
                       and run('check', '--project', p)[0] == 1, log)
                edited.write_bytes(saved)
            retry(p, point)
            expect(f'{point}: wrong final scope', snapshot(sub) == protected and not any(q.exists() for q in remaining)
                   and 'collab:pending' not in collab.read(p / 'AGENTS.md'))
            print(f'  {point}: {len(remaining)} obsolete paths reported, child unchanged')
    else:
        print('  SIGKILL unavailable: interruption scenarios skipped')
    print('  done')


# Interrupt only this disposable CLI subprocess. Instrument staging and real publication boundaries.
KILL_WRITER = r"""
from pathlib import Path
import os, signal, sys
import collab as c

root, point = Path(sys.argv[1]), sys.argv[2]
stage, replace, unlink = c.stage_bytes, os.replace, Path.unlink
count = 0

def kill(detail):
    print('hit', point, detail, flush=True)
    os.kill(os.getpid(), signal.SIGKILL)

def partial(stream, data):
    if ((point == 'A2' and b'"project.name"' in data and data.startswith(b'{')) or
            (point == 'A4' and data.startswith(b'<!-- collab:generated'))):
        stage(stream, data[:len(data)//2])
        kill(f'staged {stream.tell()}/{len(data)} bytes')
    stage(stream, data)

def published(src, dst):
    replace(src, dst)
    if point == 'A1' and dst == root / c.SETTINGS:
        kill('published settings')
    if point == 'after-entry' and dst == root / 'AGENTS.md':
        kill('published entry')

def deleted(path, *args, **kwargs):
    global count
    unlink(path, *args, **kwargs)
    if path.suffix == '.md' and root / 'docs/agents' in path.parents:
        count += 1
        if point == 'B' + str(count):
            kill('unlinked ' + str(count))

c.stage_bytes, os.replace, Path.unlink = partial, published, deleted
sys.exit(c.main(['generate', '--project', str(root), '--prune']))
"""


def _write(p, text):
    p.write_text(text, encoding='utf-8')
    return p


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--keep', help='write generated output to this directory and keep it')
    args = ap.parse_args()
    check_parity()
    check_documented()
    print('[3] render fixtures')
    base = pathlib.Path(args.keep) if args.keep else pathlib.Path(tempfile.mkdtemp(prefix='collab-'))
    base.mkdir(parents=True, exist_ok=True)
    try:
        for name, fx in FIXTURES.items():
            out = base / name
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir()
            check_fixture(name, fx, out)
        scenarios(base / 'scenarios')
    finally:
        if not args.keep:
            shutil.rmtree(base, ignore_errors=True)
    if errors:
        print(f'\n{len(errors)} problem(s) found')
        sys.exit(1)
    print('\nall checks passed' + (f'; output kept in {base}' if args.keep else ''))


if __name__ == '__main__':
    main()
