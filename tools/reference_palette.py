#!/usr/bin/env python3
"""Синя тема — кольори інтерфейсу один в один із зразка замовника (02.12.2026, «ось такі кольори один в один треба»).

Зразок: docs/design/customer-reference-20261202.jpeg (sha256 закріплено). Кожна роль — середній колір квадрата
(2·half+1)² px навколо закріпленої точки; «accent» — найнасиченіший синій піксель у літерах «Black Friday».
Ролі тексту перевіряються порогами WCAG 2.2 на кожній поверхні: основний ≥ 7:1 (AAA), другорядний ≥ 4,5:1 (AA),
чистий акцент — лише декоративна графіка (без вимог контрасту), білий на плитках ≥ 4,5:1; «accent-hi» — акцент, освітлений в OKLab до 4,5:1 на найсвітлішій
поверхні, для дрібного тексту й посилань. Результат — блок CSS між маркерами в web/css/site.css (тема «Сталь»).
Запуск: python3 tools/reference_palette.py [--write|--check]
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from sky import contrast, enc, hexc, lin_to_oklab, oklab_to_lin  # noqa: E402

REF = ROOT / 'docs' / 'design' / 'customer-reference-20261202.jpeg'
REF_SHA256 = 'e865b1c226396e8aeaf0c1b074a9214167fb1e18eab4873facb2a48a7993790e'
CSS = ROOT / 'web' / 'css' / 'site.css'
BEGIN, END = '/* ref:begin — згенеровано tools/reference_palette.py, руками не правити */', '/* ref:end */'
P = ':is(:root[data-theme="sky"],:root:not([data-theme]))'

# роль → (x, y, half) у пікселях зразка 1254×1254
POINTS = {
    'void':   (40, 40, 30),      # темний лівий верхній кут
    'night':  (15, 850, 12),     # тло ліворуч
    'indigo': (630, 435, 12),    # тло в центрі
    'floor':  (600, 1235, 15),   # світіння внизу
    'royal':  (550, 720, 20),    # заливка освітленої картки
    'rim':    (44, 600, 3),      # контур картки
    'azure':  (1227, 420, 20),   # світіння праворуч
    'icon-a': (105, 555, 12),    # плитка іконки, світлий край
    'cobalt': (205, 665, 12),    # плитка іконки, темний край
    'btn-top': (1020, 600, 4),   # біла кнопка, верх
    'btn-bot': (1020, 668, 4),   # біла кнопка, низ
}
ACCENT_BOX = (370, 815, 820, 870)        # літери «Black Friday»
SURFACES = ('void', 'night', 'indigo', 'floor', 'royal')
TEXT, SUB = '#FFFFFF', '#C6CEE8'
LIFT = 0.09   # ΔL OKLab для поверхонь; 02.12 власник: «синій світліший, але в міру» (0,06); 19.12: «чуть-чуть світліший» (0,09) — відтінок і хрома зразка ті самі          # основний; другорядний — холодний нейтральний з відтінком тла


def dec(v):
    v /= 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def sample():
    if hashlib.sha256(REF.read_bytes()).hexdigest() != REF_SHA256:
        sys.exit(f'зразок {REF} змінено: sha256 не збігається')
    from PIL import Image
    im = Image.open(REF).convert('RGB')
    out = {}
    for role, (x, y, h) in POINTS.items():
        raw = im.crop((x - h, y - h, x + h + 1, y + h + 1)).tobytes()
        n = len(raw) // 3
        out[role] = hexc(tuple(enc(sum(dec(v) for v in raw[i::3]) / n) for i in range(3)))   # середнє в лінійному світлі
    raw = im.crop(ACCENT_BOX).tobytes()
    px = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
    out['accent'] = hexc(tuple(v / 255 for v in max(px, key=lambda p: p[2] - max(p[0], p[1]))))
    return out


def lighten_to(hexs, surface, need):
    """Найменше підняття світлості OKLab (відтінок і хрома ті самі), за якого контраст із surface ≥ need.
    Fail-closed: якщо поріг недосяжний до L = 1 (білого), — ValueError, а не нескінченний цикл (аудит 2, D11)."""
    lab = lin_to_oklab(tuple(dec(int(hexs[i:i + 2], 16)) for i in (1, 3, 5)))
    L = lab[0]
    while contrast(out := hexc(tuple(enc(v) for v in oklab_to_lin((L, lab[1], lab[2])))), surface) < need:
        L += 0.005
        if L > 1:
            raise ValueError(f'lighten_to: контраст {need}:1 з {surface} недосяжний для {hexs} навіть за L = 1')
    return out


def palette():
    r = sample()
    for k in SURFACES:
        lab = lin_to_oklab(tuple(dec(int(r[k][i:i + 2], 16)) for i in (1, 3, 5)))
        r[k] = hexc(tuple(enc(v) for v in oklab_to_lin((lab[0] + LIFT, lab[1], lab[2]))))
    lightest = max((r[k] for k in SURFACES), key=lambda h: contrast('#000000', h))
    r['accent-hi'] = lighten_to(r['accent'], lightest, 4.5)
    r['text'], r['sub'] = TEXT, SUB
    return r


def rgba(hexs, a):
    return 'rgba({},{},{},{:g})'.format(*(int(hexs[i:i + 2], 16) for i in (1, 3, 5)), a)


def css_block(r):
    tok = [f'--r-{k}:{v}' for k, v in r.items()] + [
        f"--a-night:linear-gradient(172deg,{r['void']} 0%,{r['night']} 46%,{r['indigo']} 82%,{r['floor']} 100%)",
        f"--a-royal:linear-gradient(165deg,{r['void']} 0%,{r['indigo']} 55%,{r['floor']} 100%)",
        f"--a-aurora:radial-gradient(14% 42% at 101% 52%,{rgba(r['azure'], .95)},{rgba(r['azure'], .32)} 45%,{rgba(r['azure'], 0)} 78%),"
        f"radial-gradient(46% 20% at 50% 103%,{rgba(r['azure'], .75)},{rgba(r['floor'], .35)} 50%,{rgba(r['floor'], 0)} 80%)",
        f"--a-vignette:radial-gradient(80% 70% at 0% 0%,{rgba(r['void'], .85)},{rgba(r['void'], 0)} 70%)",
        f"--a-limb-cap:linear-gradient(180deg,{r['void']} 0%,{rgba(r['night'], 0)} 100%)",
        # 09.12.2026 власник: «клітинок щоб не було» — два прозорі шари замість сітки (кількість шарів фону та сама)
        "--a-grid-d:linear-gradient(transparent,transparent),linear-gradient(transparent,transparent)",
        "--a-grid-l:var(--a-grid-d)", "--a-sun:var(--a-aurora)", "--a-dusk:none", f"--a-rise:{r['night']}",
        f"--w-ice-0:{r['night']}", f"--w-ice:{r['royal']}", f"--w-ice-2:{r['indigo']}", f"--w-pool:{r['night']}",
        f"--w-deep:{r['royal']}", f"--w-abyss:{r['void']}",
    ]
    lines = [BEGIN, f"/* зразок {REF.name}, sha256 {REF_SHA256[:16]}…; ролі один в один, текст перевірено порогами WCAG 2.2 */",
             P + '{' + ';'.join(tok) + '}', END]
    return '\n'.join(lines)


def audit(r):
    bad = []
    for s in SURFACES:
        for name, col, need in (('text', r['text'], 7.0), ('sub', r['sub'], 4.5), ('accent-hi', r['accent-hi'], 4.5)):
            if contrast(col, r[s]) < need:
                bad.append(f'{name} {col} на {s} {r[s]}: {contrast(col, r[s]):.2f} < {need}')
    for k in ('icon-a', 'cobalt'):                     # білий текст на «пігулках» і перемикачах
        if contrast(r['text'], r[k]) < 4.5:
            bad.append(f'білий на {k} {r[k]}: {contrast(r["text"], r[k]):.2f} < 4.5')
    if contrast(r['btn-bot'], '#050C26') < 7:
        bad.append('текст кнопки на білій кнопці < 7:1')
    return bad


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    r = palette(); block = css_block(r); bad = audit(r)
    for k, v in r.items():
        print(f'{k:9} {v}  ' + '  '.join(f'{s}:{contrast(v, r[s]):.1f}' for s in SURFACES))
    for b in bad:
        print('ПОРУШЕННЯ:', b)
    if '--write' in sys.argv or '--check' in sys.argv:
        s = CSS.read_text(encoding='utf-8')
        if s.count(BEGIN) != 1 or s.count(END) != 1:
            sys.exit('у site.css немає рівно однієї пари маркерів ref')
        a, b = s.index(BEGIN), s.index(END) + len(END)
        if '--check' in sys.argv:
            if s[a:b] != block or bad:
                sys.exit('блок ref у site.css не відповідає tools/reference_palette.py — запустіть --write')
        elif bad:
            sys.exit('палітра не пройшла перевірку — не записано')
        else:
            CSS.write_text(s[:a] + block + s[b:], encoding='utf-8')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
