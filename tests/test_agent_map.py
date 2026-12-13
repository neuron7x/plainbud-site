"""Карта репозиторію (docs/MAP.md) — перший документ для агента, що бачить репозиторій уперше. Карта, яка відстала
від коду, гірша за її відсутність: до 12.12 README називав 1 файл сервера з 6 і 4 тести зі 152, а AGENTS.md і статут
казали «злиття — не розгортання», хоча автодеплой викочує зелений main наживо. Тому карта під тестом у ДВА боки:
кожен названий шлях існує, і кожен файл перелічених тек названий."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = re.compile(r'`((?:tools|tests|server|docs|config|content|data|web|ops|assurance|artifacts|\.github)/[^`\s]*|AGENTS\.md|Makefile)`')
LISTED = ('server/*.py', 'web/*.html', 'web/karta/*.html', 'web/js/*', 'ops/*.py', 'ops/*.sh', 'ops/*.md', 'ops/deploy/*', 'ops/geo/*',
          'tools/*.py', 'tools/ci/*', 'docs/*.md', 'docs/geo/*.md', 'docs/design/*.md', 'docs/drafts/*.md')


def text(name):
    path = ROOT / name
    assert path.is_file(), f'{name} відсутній'
    return path.read_text(encoding='utf-8')


def test_every_path_named_in_the_map_exists():
    paths = sorted({p for p in PATH.findall(text('docs/MAP.md')) if '*' not in p})
    assert len(paths) >= 150, len(paths)
    missing = [p for p in paths if not (ROOT / p).exists()]
    assert not missing, missing


def test_every_file_of_the_listed_directories_is_named_in_the_map():
    doc = text('docs/MAP.md')
    files = sorted({p.relative_to(ROOT).as_posix() for glob in LISTED for p in ROOT.glob(glob) if p.is_file()})
    assert len(files) >= 130, len(files)
    unnamed = [f for f in files if f'`{f}`' not in doc]
    assert not unnamed, unnamed                                              # новий файл — новий рядок у карті
    workflows = sorted(p.name for p in (ROOT / '.github' / 'workflows').glob('*.yml'))
    assert workflows and [w for w in workflows if f'`{w}`' not in doc] == [], workflows


def test_every_document_has_a_status_in_the_map():
    status = text('docs/MAP.md').split('## 12. Статус документів', 1)
    assert len(status) == 2, 'розділ 12 зник'
    docs = sorted(p.relative_to(ROOT).as_posix() for glob in ('docs/*.md', 'docs/*/*.md') for p in ROOT.glob(glob))
    assert [d for d in docs if f'`{d}`' not in status[1]] == []
    assert all(status[1].count(f'`{d}`') == 1 for d in docs), 'документ має рівно один статус'


def test_the_map_stays_short_enough_to_be_read_whole():
    lines = text('docs/MAP.md').splitlines()
    assert 120 <= len(lines) <= 220, len(lines)
    assert max(map(len, lines)) <= 900, max(map(len, lines))


def test_agents_canon_and_readme_point_to_the_map_and_tell_the_truth_about_merging():
    agents, canon, readme, doc = text('AGENTS.md'), text('docs/CANON.md'), text('README.md'), text('docs/MAP.md')
    for name, body in (('AGENTS.md', agents), ('docs/CANON.md', canon), ('README.md', readme)):
        assert '`docs/MAP.md`' in body, name
    # злиття в main викочується наживо автодеплоєм — це мусить бути сказано там, де агент читає правила
    assert (ROOT / 'ops/local_autodeploy.py').is_file()
    for name, body in (('AGENTS.md', agents), ('docs/MAP.md', doc)):
        assert 'Злиття в `main` — це розгортання' in body and '`ops/local_autodeploy.py`' in body, name
    assert 'Злитий PR — не розгортання' not in canon and 'не наслідок злиття' not in canon
    # правило гілок — як на практиці й у правилах GitHub, а не «лише codex/*»
    for name, body in (('AGENTS.md', agents), ('docs/CANON.md', canon)):
        assert 'codex/' not in body and 'будь-яка назва, крім `main`' in body, name
    # число повторів доставки в правилах дорівнює типовому значенню в коді
    assert (ROOT / 'server/outbox.py').is_file(), 'server/outbox.py відсутній'
    default = re.search(r"^DELIVERY_MAX_ATTEMPTS = int\(ENV\('DELIVERY_MAX_ATTEMPTS'\) or (\d+)\)$", text('server/outbox.py'), re.M)
    assert default, 'DELIVERY_MAX_ATTEMPTS у server/outbox.py'
    assert f'до {default.group(1)} разів (`DELIVERY_MAX_ATTEMPTS`)' in agents


def test_the_gate_order_and_generators_in_the_map_are_the_real_ones():
    doc, makefile = text('docs/MAP.md'), text('Makefile')
    gate = re.search(r'^gate:([^#\n]*)', makefile, re.M).group(1).split()
    stated = re.search(r'`make gate` = `(.+?)`', doc)
    assert stated and [t.strip() for t in stated.group(1).split('→')] == gate    # порядок гейту — як у Makefile
    for tool in ('data_build', 'contacts_build', 'fallback_build', 'asset_version', 'sky', 'crane', 'dom_sinks'):
        source = text(f'tools/{tool}.py')
        assert "'--write'" in source and f'`tools/{tool}.py`' in doc.split('## 7.', 1)[1].split('## 8.', 1)[0], tool
