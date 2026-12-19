"""Паспортні характеристики парку (рев'ю 19.12: «JCB JS220LC і Volvo EC240 — однакові 22 т / 11 л»; Volvo EC240
насправді 23,5–26,1 т). Кожне значення нижче звірено з першоджерелом виробника; на сайті лишається значення клієнта,
якщо воно в паспортному діапазоні, інакше — найближча межа діапазону (мінімальна поправка; docs/PROVENANCE.md).

Умови спростування: (1) маса/стріла моделі з реєстру поза діапазоном виробника; (2) витрата палива без знаменника
(«11 л» — за годину? за зміну?); (3) дві різні моделі мають однаковий набір характеристик (копіпаст)."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLEET = {u['id']: u for u in json.loads((ROOT / 'data' / 'catalog.json').read_text(encoding='utf-8'))['fleet']}

# id → (характеристика, мін, макс, джерело виробника)
VERIFIED = {
    'e-1': ('Маса', 21.75, 22.5, 'JCB JS220LC: 21 904–22 490 кг (JCB spec sheet; CEG)'),
    'e-2': ('Маса', 23.5, 26.1, 'Volvo EC240 23,5–25,5 т; EC240B 25,2–26,1 т (volvoce.com, product archive)'),
    'e-3': ('Маса', 29.3, 31.6, 'Doosan DX300LC 29,3 т; DX300LC-5 31 191 кг (брошура Doosan); DX300LC-7K 31,6 т'),
    'b-1': ('Маса', 19.97, 24.06, 'Cat D6T 19 969–22 039 кг (Tier 3, cat.com); 21 382–24 060 кг (Tier 4F брошура)'),
    'nav-2': ('Маса', 22.8, 23.5, 'Doosan DL400 22,8–23,5 т (Lectura 2006–2009; специфікація лоту 2008–2013)'),
    'dor-3': ('Маса', 19.7, 25.15, 'Vögele SUPER 1800-3 … 2100-3 з плитою AB 500: 19,70–25,15 т (Wirtgen ProdProg 2021, брошура)'),
    'e-4': ('Маса', 47.3, 53.1, 'Volvo EC480D 47 300–53 100 кг (volvoce.com/asia)'),
    'b-2': ('Маса', 16.9, 19.76, 'SEM816D 16 900 кг … DS 19 760 кг (semmachinery.com)'),
    'b-3': ('Маса', 28.1, 30.67, 'Komatsu D85EX-15E0 28,1 т; D85EX-18 30,67 т (komatsu.com)'),
    'b-4': ('Маса', 16.5, 19.46, 'Komatsu D61EX-15 16,52–16,89 т; D61EX-24 18,52 т; D61PX-24 19,46 т'),
    'dor-1': ('Маса', 15.07, 15.37, 'SEM919 15 070 кг (база), 15 370 кг з ROPS (semmachinery.com; SEM919/921/922 PDF)'),
    'ak-2': ('Довжина стріли', 11.0, 41.0, 'LT 1055/1: основна стріла 11,0–41,0 м (специфікація LT 1055/1)'),
    'ak-3': ('Довжина стріли', 11.6, 44.5, 'XCMG QY70K-I: 11,6–44,5 м (cranepedia)'),
    'ak-4': ('Довжина стріли', 12.3, 66.0, 'Liebherr LTM 1120-4.1: телескоп 12,3–66 м (Liebherr PDF)'),
    # друга звірка 19.12 (особисто, PDF виробників): заміна витрат палива без підстави на паспортні величини
    'nav-1': ('Маса', 26.2, 26.22, 'Cat 972K: експлуатаційна маса 26 212 кг; GP-ківш 4,8 м³ (Cat 972K spec sheet, Zeppelin)'),
    'nav-3': ('Глибина копання', 4.72, 5.97, 'JCB 3CX: 4,72–4,75 м стандарт, 5,97 м Extradig (JCB 3CX brochure); маса 7 370 кг (std dipper, GP shovel)'),
    'dm-2': ('Маса', 46.38, 46.39, 'Sandvik QJ340 (= Extec C-12+): 46 384 кг (лист даних Sandvik)'),
    'nav-4': ('Висота підйому', 12.89, 13.78, 'JCB 540-140 Hi-Viz: 12,89 м / 13,78 м (стабілізатори прибрані / виставлені); макс. 4 000 кг (JCB brochure)'),
}
# Нечислові або складені величини — точний рядок, звірений із джерелом.
EXACT = {
    ('nav-1', 'Місткість ковша'): '4,8\u00a0м³',
    ('nav-3', 'Маса'): '7,4\u00a0т',
    ('nav-4', 'Вантажопідйомність'): '4\u00a0т',
    ('dm-3', 'Вантажопідйомність'): '1,6\u00a0т',   # Gehl SL7800: ROC 3 600 lb = 1 633 кг (Construction Equipment 2001; Lectura 1 632 кг)
    ('dm-4', 'Потужність'): '275\u00a0к.с.',        # Prinoth Raptor 300: 275 HP (prinoth.com, Raptor 300 New Generation)
    ('dm-1', 'Тип'): 'щокова', ('dm-1', 'Хід'): 'гусеничний',   # видно на фото картки (кожух маховика, гусениці)
    ('dm-3', 'Хід'): 'колісний', ('dm-4', 'Хід'): 'гусеничний',   # видно на фото картки
    ('dm-2', 'Продуктивність'): 'до\u00a0400\u00a0т/год',          # Sandvik QJ340 (C-12+): 400 MTPH
}


def num(v):
    m = re.match(r'^(\d+(?:,\d+)?)\s*(?:т|м)$', v)
    assert m, v
    return float(m.group(1).replace(',', '.'))


def spec(uid, k):
    vals = [s['v'] for s in FLEET[uid]['specs'] if s['k'] == k]
    assert len(vals) == 1, (uid, k, FLEET[uid]['specs'])
    return vals[0]


def test_verified_models_are_within_the_manufacturer_range():
    out = [(uid, FLEET[uid]['name'], spec(uid, k), f'{lo}–{hi}', src) for uid, (k, lo, hi, src) in VERIFIED.items()
           if not lo - .05 <= num(spec(uid, k)) <= hi + .05]   # ±0,05: на сайті — до десятих
    assert out == [], out


def test_fuel_consumption_always_has_a_unit_per_hour():
    bare = [(u['id'], s['v']) for u in FLEET.values() for s in u['specs'] if 'палив' in s['k'].lower()
            and not re.fullmatch(r'\d+(?:,\d+)?\s*л/год', s['v'])]
    assert bare == [], bare


def test_fuel_values_without_a_plausible_basis_are_not_published():
    """19.12: Doosan DL400 «10 л/год» (нижче легкого режиму машини того ж класу за Caterpillar Performance Handbook 46)
    і Vögele «7 л/год» (клас 145 кВт, модель невідома) — без підстави; замість них паспортна маса або нічого."""
    fuel = {uid: [s['v'] for s in FLEET[uid]['specs'] if 'палив' in s['k'].lower()] for uid in ('nav-2', 'dor-3')}
    assert fuel == {'nav-2': [], 'dor-3': []}, fuel


def test_no_two_models_share_an_identical_spec_set():
    seen = {}
    dup = []
    for u in FLEET.values():
        key = tuple((s['k'], s['v']) for s in u['specs'])
        if len(key) >= 2 and key in seen:
            dup.append((seen[key], u['id'], key))
        seen.setdefault(key, u['id'])
    assert dup == [], dup


def test_long_reach_figures_are_named_reach_not_boom():
    """Повний виліт довгої стріли (15–17 м) — не «довжина стріли» (сама стріла 8,6–10,7 м)."""
    pe = [u for uid, u in FLEET.items() if uid.startswith('pe-')]
    assert pe and all(any(s['k'] == 'Виліт стріли' for s in u['specs']) for u in pe), [u['specs'] for u in pe]


def test_exact_specs_match_the_manufacturer_documents():
    bad = {key: spec(*key) for key, want in EXACT.items() if spec(*key) != want}
    assert bad == {}, bad
