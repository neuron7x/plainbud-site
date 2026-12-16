"""Політика конфіденційності (рішення власника 15.12.2026; ЗУ «Про захист персональних даних» 2297-VI, звірено з
zakon.rada.gov.ua). Інваріант фальсифікації: те, що політика обіцяє, мусить бути правдою системи — строк у тексті
дорівнює строку, з яким працює юніт видалення; плейсхолдерів немає; повідомлення стоїть під кожною формою."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def page():
    path = ROOT / 'web' / 'privacy' / 'index.html'
    assert path.is_file(), 'сторінки політики конфіденційності немає'
    return path.read_text(encoding='utf-8')


def test_policy_has_no_placeholders_and_names_the_legal_basis_and_terms():
    PAGE = page()
    assert not re.search(r'\[__\]|\[дата|\[назва', PAGE), 'плейсхолдер у публічній політиці'
    for part in ('ЄДРПОУ 45318076', 'ст. 11 ч. 1 п. 3', '12 місяців', '30 календарних днів', 'Редакція від'):
        assert part in PAGE, part


def test_the_stated_retention_term_is_the_one_the_deletion_unit_enforces():
    PAGE = page()
    unit_path = ROOT / 'ops' / 'systemd' / 'plainbud-site-retention.service'
    assert unit_path.is_file(), 'юніта автовидалення немає — політика обіцяла б неправду'
    unit = unit_path.read_text(encoding='utf-8')
    days = int(re.search(r'LEAD_RETENTION_DAYS=(\d+)', unit).group(1))
    months = int(re.search(r'зберігаємо (\d+) місяц', PAGE).group(1))
    assert days == 365 and months == 12 and 'retention.py --apply' in unit           # обіцянка = поведінка
    template = (ROOT / 'config' / 'env.template').read_text(encoding='utf-8')     # оточення VPS (system-юніти) — той самий строк
    assert re.search(r'^LEAD_RETENTION_DAYS=(\d+)$', template, re.M).group(1) == str(days)
    install = (ROOT / 'ops' / 'install.sh').read_text(encoding='utf-8')
    assert 'plainbud-site-retention.timer' in install                                 # юніт справді ставиться наживо


def test_every_lead_form_carries_the_notice_with_a_working_link():
    home = (ROOT / 'web' / 'index.html').read_text(encoding='utf-8')
    karta = (ROOT / 'web' / 'karta' / 'index.html').read_text(encoding='utf-8')
    assert '<a href="privacy/">Дані — лише для відповіді на заявку</a>' in home       # бюджет критичного шляху 110 КБ: посилання саме несе мету
    assert 'лише для відповіді на заявку' in karta and '<a href="../privacy/">Політика конфіденційності</a>' in karta
    assert 'погоджуєтесь' not in home + karta              # підстава — ст. 11 ч. 1 п. 3, не згода; ст. 12 ч. 2 — повідомлення


def test_privacy_page_is_wcag22aa_clean(page_factory):
    pg = page_factory(path='/privacy/', bypass_csp=True)
    assert pg.title().startswith('Політика конфіденційності')
    pg.add_script_tag(path=str(ROOT / 'tests' / 'vendor' / 'axe.min.js'))
    res = pg.evaluate('axe.run(document, {runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}})')
    bad = [(v['id'], v['impact'], [n['target'] for n in v['nodes']][:3]) for v in res['violations']]
    assert not bad, bad
