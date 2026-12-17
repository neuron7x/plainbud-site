#!/usr/bin/env python3
"""Build the ПЛЕЙНБУД identity: slab wordmark + chamfered ПБ monogram (owner decision 17.12.2026, variant 1).

Run: python3 tools/logo.py
Geometry is drawn on a module grid (m = 1; stroke 4m, cap height 20m, 45° cuts), taken verbatim from concept C
«Шов» that the owner chose after an audit of six concepts: a royal chamfered tile with a steel П and a gold Б
split by a 4m seam, and the slab wordmark «ПЛЕЙНБУД» in steel. Gold is the single warm colour.
Vector sources are written next to the rasters (SVG) so the mark scales cleanly.
Rendering: cairosvg (vector → raster), Pillow (encode), ffmpeg/libvpx-vp9 (transparent looping wave: a soft
lift passes through the letters in 1.6 s, then 4.4 s of rest; first/last frame = the static mark).
No network, no stock artwork, no claim of trademark status. The display font stays the site's Tektur (recorded
in the manifest); the share card text uses Onest outlines.
"""
from __future__ import annotations
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile

import cairosvg
import fontTools
import numpy as np
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont
from PIL import Image, __version__ as pillow_version

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.reference_palette import palette  # noqa: E402  одне джерело кольорів бренду й сайту

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'web/media/logo'
FONT = ROOT / 'web/fonts/Tektur-var-cyrillic.woff2'
WORDMARK = 'ПЛЕЙНБУД'
HERO_SIZE, VIDEO_SIZE = (960, 352), (720, 264)
NAV_HEIGHT = 62                      # 2× of the 31 px CSS slot
FRAMES, FPS = 180, '30'             # 6 с циклу: хвиля 1,6 с + спокій 4,4 с; перший і останній кадр = статичний знак
WAVE_FRAMES, WAVE_AMP = 48, 0.9     # хвиля: 48 кадрів, амплітуда 0,9 m (≈ 4,5 % висоти літери) — «не переусердствувати»
# 09.12.2026 ітерація бренду 1: знак, іконки й картка поширення — у тій самій нічній палітрі, що й сайт.
# Золото словесного знака — єдиний теплий колір бренду; усе інше — ролі зразка замовника.
_R = palette()
BLUE, INK, GOLD, PAPER = _R['accent'], _R['night'], '#FDC501', '#F5F5F2'
ONEST = ROOT / 'web/fonts'


def _rgb(hex_colour):
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


INK_RGB = _rgb(INK)

# ── Ідентичність 17.12.2026 (рішення власника: варіант 1 «Золото») ─────────────────────────────────────────────
# Монограма «ПБ» — плитка з фаскою 45°, П сталева, Б золота, проміжок-шов між ними; слово «ПЛЕЙНБУД» — плити з
# одним правилом форми (зріз 45° зліва-зверху й справа-знизу), дашок Й. Геометрія — дослівно з концепту C «Шов»
# (модуль m = 1, штрих 4m, висота літери 20m), обраного власником після аудиту 6 концептів (Claude / Gemini).
ROYAL, STEEL = _R['royal'], '#EEF2F8'
TILE = 'M0,8L8,0L38,0L38,30L30,38L0,38Z'                                # плитка 38×38 m, фаска 8m
LETTER_P = 'M4,11L6,9L18,9L18,29L14,29L14,13L8,13L8,29L4,29Z'
LETTER_B = 'M22,9L34,9L34,13L26,13L26,17L34,17L34,27L32,29L22,29ZM26,21L30,21L30,25L26,25Z'
WORD = (('П', 'M46,2L48,0L60,0L60,18L58,20L56,20L56,4L50,4L50,20L46,20Z'),
        ('Л', 'M66,2L68,0L77,0L77,18L75,20L73,20L73,4L70,4L66,20L62,20L66,4Z'),
        ('Е', 'M81,2L83,0L92,0L92,4L85,4L85,8L91,8L91,12L85,12L85,16L92,16L92,18L90,20L81,20Z'),
        ('Й', 'M94,2L96,0L98,0L98,12L104,0L108,0L108,18L106,20L104,20L104,8L98,20L94,20Z'),
        ('Н', 'M112,2L114,0L116,0L116,8L122,8L122,0L126,0L126,18L124,20L122,20L122,12L116,12L116,20L112,20Z'),
        ('Б', 'M130,2L132,0L142,0L142,4L134,4L134,8L142,8L142,18L140,20L130,20ZM134,12L138,12L138,16L134,16Z'),
        ('У', 'M144,0L148,0L151,6L154,0L158,0L148,20L144,20L149,10Z'),
        ('Д', 'M159,2L161,0L170,0L170,22L168,24L166,24L166,20L158,20L158,24L154,24L154,16L156,16L159,4ZM163,4L166,4L166,16L160,16Z'))
BREVE = 'M96,-3L104,-3L106,-6L98,-6Z'                                   # дашок Й — у тій самій вертикальній групі, що Й
LOCKUP_BOX = (0, -9, 170, 38)                                           # x, y, w, h у модулях
WORD_BOX = (44, -7, 128, 32)
CAP = 20                                                                # висота літери, m


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _mark_body(tile=ROYAL, p=STEEL, b=GOLD, lift=(0.0, 0.0), glint=0.0):
    """Монограма в координатах 0..38. lift — зсув П/Б по вертикалі (m) для хвилі; glint 0..1 — висвітлення Б."""
    gold = _mix(b, '#FFFFFF', glint * .35)
    return (f'<path d="{TILE}" fill="{tile}"/>'
            f'<path transform="translate(0,{-lift[0]:.3f})" d="{LETTER_P}" fill="{p}"/>'
            f'<path transform="translate(0,{-lift[1]:.3f})" d="{LETTER_B}" fill="{gold}" fill-rule="evenodd"/>')


def _word_body(fill=STEEL, breve=STEEL, lifts=None):
    lifts = lifts or [0.0] * len(WORD)
    out = []
    for (ch, d), dy in zip(WORD, lifts):
        extra = f'<path d="{BREVE}"/>' if ch == 'Й' else ''
        out.append(f'<g transform="translate(0,{-dy:.3f})" fill="{fill}"><path d="{d}" fill-rule="evenodd"/>'
                   f'{extra.replace("<path ", f"<path fill={chr(34)}{breve}{chr(34)} ")}</g>')
    return ''.join(out)


def _mix(a, b, t):
    ca, cb = _rgb(a), _rgb(b)
    return '#' + ''.join(f'{round(x + (y - x) * t):02X}' for x, y in zip(ca, cb))


def svg_box(box, body, scale=10):
    x, y, w, h = box
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x} {y} {w} {h}" width="{w * scale}" '
            f'height="{h * scale}">{body}</svg>')


def svg(w, h, body, defs=''):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f'<defs>{defs}</defs>{body}</svg>')


def lockup_body(word=STEEL, breve=STEEL, tile=ROYAL, lifts=None, glint=0.0):
    lifts = lifts or [0.0] * (2 + len(WORD))
    return (f'<g transform="translate(0,-9)">{_mark_body(tile=tile, lift=(lifts[0], lifts[1]), glint=glint)}</g>'
            + _word_body(word, breve, lifts[2:]))


def wordmark_svg():
    return svg_box(WORD_BOX, _word_body()), (WORD_BOX[2] * 10, WORD_BOX[3] * 10)


def mark_svg():
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 38 38" width="1000" height="1000">{_mark_body()}</svg>'


def lockup_svg(fill=STEEL, tile=ROYAL):
    """Монограма + слово. fill — колір слова (на світлій шапці — чорнило, дашок теж)."""
    return svg_box(LOCKUP_BOX, lockup_body(word=fill, breve=fill, tile=tile)), (LOCKUP_BOX[2] * 10, LOCKUP_BOX[3] * 10)


def render(svg_text, width=None, height=None):
    data = cairosvg.svg2png(bytestring=svg_text.encode(), output_width=width, output_height=height)
    return Image.open(io.BytesIO(data)).convert('RGBA')


def fit_on_canvas(image, size, margin):
    """Scale into size minus margin (px), centred, transparent canvas."""
    w, h = size
    k = min((w - 2 * margin) / image.width, (h - 2 * margin) / image.height)
    scaled = image.resize((round(image.width * k), round(image.height * k)), Image.Resampling.LANCZOS)
    canvas = Image.new('RGBA', size)
    canvas.alpha_composite(scaled, ((w - scaled.width) // 2, (h - scaled.height) // 2))
    return canvas


def square_icon(size):
    """Opaque icon: the chamfered tile sits on a full ink square with an 8 % field — corners stay ink (iOS rounds
    them and would otherwise clip the tile; no black corners)."""
    image = Image.new('RGBA', (size, size), INK)
    inner = max(1, round(size * .84))
    off = (size - inner) // 2
    image.alpha_composite(render(mark_svg(), inner, inner), (off, off))
    return image.convert('RGB')


def night(size):
    """Share-card ground = the site's night: void → night → floor (172°), azure glow at the right edge and
    a thin luminous arc in the top-right corner (the section motif). Linear-light blending, no banding."""
    w, h = size
    lin = lambda c: (np.array(_rgb(c), float) / 255) ** 2.2
    y, x = np.mgrid[0:h, 0:w].astype(float)
    t = np.clip((y / h) * .9 + (x / w) * .1, 0, 1)[..., None]
    void, nite, floor = lin(_R['void']), lin(_R['night']), lin(_R['floor'])
    base = np.where(t < .46, void + (nite - void) * (t / .46), nite + (floor - nite) * ((t - .46) / .54))
    glow = np.exp(-(((x - w * 1.02) / (w * .16)) ** 2 + ((y - h * .52) / (h * .46)) ** 2))[..., None]
    base = base + (lin(_R['azure']) - base) * glow * .85
    r = np.hypot(x - w * 1.1, y + h * .7)
    arc = np.exp(-((r - h * .98) / 2.2) ** 2)[..., None] * .55
    base = base + (lin('#7FA3FF') - base) * arc
    rgb = np.clip(base, 0, 1) ** (1 / 2.2) * 255
    return Image.fromarray(np.rint(rgb).astype(np.uint8)).convert('RGBA')


def text_svg(text, weight, size_px, fill, x, baseline, tracking=0.0):
    """Onest (OFL) outlines as SVG paths: Cyrillic glyphs from the cyrillic subset, the rest from latin."""
    fonts = [TTFont(ONEST / f'Onest-{weight}-{subset}.woff2') for subset in ('cyrillic', 'latin')]
    upm = fonts[0]['head'].unitsPerEm
    k = size_px / upm
    out, pen_x = [], 0.0
    for ch in text:
        font = next((f for f in fonts if ord(ch) in f.getBestCmap()), None)
        if font is None:
            raise SystemExit(f'Onest has no glyph for {ch!r}')
        glyphs, name = font.getGlyphSet(), font.getBestCmap()[ord(ch)]
        pen = SVGPathPen(glyphs)
        glyphs[name].draw(pen)
        out.append(f'<path transform="translate({x + pen_x * k:.2f},{baseline}) scale({k:.5f},{-k:.5f})" d="{pen.getCommands()}"/>')
        pen_x += font['hmtx'][name][0] + tracking * upm
    return f'<g fill="{fill}">{"".join(out)}</g>', pen_x * k


def share_card(lk_svg):
    """1200×630 card for Viber/Telegram/Facebook previews: lockup, one descriptor line, phone.
    Text is outlines (no system fonts), sub-text colour is the site's verified secondary role."""
    w, h = 1200, 630
    card = night((w, h))
    lockup = render(lk_svg, width=2000)
    lockup = lockup.crop(lockup.getbbox())
    k = min((w - 236) / lockup.width, 200 / lockup.height)
    lockup = lockup.resize((round(lockup.width * k), round(lockup.height * k)), Image.Resampling.LANCZOS)
    card.alpha_composite(lockup, (118, 160))                     # один лівий край із текстом нижче
    business = json.loads((ROOT / 'config/business.json').read_text(encoding='utf-8'))
    phone = business['contacts']['phone']
    phone = f'{phone[3:6]} {phone[6:9]} {phone[9:11]} {phone[11:13]}'
    line, _ = text_svg('Спецтехніка · матеріали · трал · укриття', 500, 40, _R['text'], 0, 0)   # усі 4 напрямки (власник 17.12)
    region, _ = text_svg(f'Полтава · {len(business["regions"])} областей', 400, 30, _R['sub'], 0, 0)
    tel, tel_w = text_svg(phone, 700, 34, _R['text'], 0, 0, tracking=.02)
    body = (f'<g transform="translate(118,440)">{line}</g><g transform="translate(118,488)">{region}</g>'
            f'<rect x="118" y="530" width="56" height="4" fill="{BLUE}"/>'
            f'<g transform="translate({w - 118 - tel_w:.1f},488)">{tel}</g>')
    card.alpha_composite(render(svg(w, h, body), w, h))
    return card


def nav_inline_svg():
    """Знак шапки, вбудований у web/index.html: кожна літера — окрема група .lw1…lw10 для CSS-хвилі (затримки в
    site.css, бо CSP забороняє inline style), Б — .lb (відблиск), сталь — .pw, плитка — .pt (на світлій суцільній
    шапці CSS перефарбовує їх у чорнило замість другої картинки). aria-hidden: назву несе aria-label посилання."""
    w = round(31 * LOCKUP_BOX[2] / LOCKUP_BOX[3])
    mono = (f'<g transform="translate(0,-9)"><path class="pt" d="{TILE}" fill="{ROYAL}"/>'
            f'<g class="lw lw1"><path class="pw" d="{LETTER_P}" fill="{STEEL}"/></g>'
            f'<g class="lw lw2"><path class="lb" d="{LETTER_B}" fill="{GOLD}" fill-rule="evenodd"/></g></g>')
    word = ''.join(f'<g class="lw lw{k + 3}"><path class="pw" d="{d}" fill="{STEEL}" fill-rule="evenodd"/>'
                   + (f'<path class="pw" d="{BREVE}" fill="{STEEL}"/>' if ch == 'Й' else '') + '</g>'
                   for k, (ch, d) in enumerate(WORD))
    return (f'<svg class="brand__logo" viewBox="{" ".join(map(str, LOCKUP_BOX))}" width="{w}" height="31" '
            f'aria-hidden="true" focusable="false">{mono}{word}</svg>')


def wave_lifts(index):
    """Підйом кожного елемента (П, Б монограми, 8 літер) у кадрі index: гладка хвиля зліва направо, потім спокій.
    Огинальна sin² гарантує нуль на початку й наприкінці — шов циклу невидимий."""
    n = 2 + len(WORD)
    if index >= WAVE_FRAMES:
        return [0.0] * n, 0.0
    t = index / (WAVE_FRAMES - 1)                          # 0..1
    lifts = []
    for k in range(n):
        phase = t * (1 + .55) - k / (n - 1) * .55            # хвиля біжить: кожен наступний елемент — із запізненням
        lifts.append(WAVE_AMP * (np.sin(np.pi * np.clip(phase, 0, 1)) ** 2))
    glint = float(np.sin(np.pi * np.clip(t * 1.55, 0, 1)) ** 2)   # золото Б спалахує, коли хвиля проходить монограму
    return lifts, glint


def animation_frame(index, size):
    lifts, glint = wave_lifts(index)
    frame = svg_box(LOCKUP_BOX, lockup_body(lifts=lifts, glint=glint))
    return fit_on_canvas(render(frame, width=size[0] * 2), size, 8)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if not FONT.is_file():
        raise SystemExit(f'Missing versioned font: {FONT.relative_to(ROOT)}')
    wm_svg, (wm_w, wm_h) = wordmark_svg()
    lk_svg, (lk_w, lk_h) = lockup_svg()
    mk_svg = mark_svg()
    (OUT / 'plainbud-wordmark.svg').write_text(wm_svg + '\n', encoding='utf-8')
    (OUT / 'plainbud-lockup.svg').write_text(lk_svg + '\n', encoding='utf-8')
    (OUT / 'plainbud-mark.svg').write_text(mk_svg + '\n', encoding='utf-8')
    (OUT / 'plainbud-nav.svg').write_text(nav_inline_svg() + '\n', encoding='utf-8')   # вбудовується в шапку web/index.html

    # Hero slot (960×352 intrinsic): повний знак (монограма + слово).
    hero = fit_on_canvas(render(lk_svg, width=HERO_SIZE[0] * 2), HERO_SIZE, 8)
    hero.save(OUT / 'plainbud-logo.png', optimize=True)
    hero.save(OUT / 'plainbud-logo.webp', 'WEBP', lossless=True, method=6, exact=True)

    # Navigation: one lockup, 31 px tall in CSS. The text name is no longer repeated next to it.
    nav_w = round(lk_w * NAV_HEIGHT / lk_h)
    nav = render(lk_svg, width=nav_w * 2).resize((nav_w, NAV_HEIGHT), Image.Resampling.LANCZOS)
    nav.save(OUT / 'plainbud-logo-nav.webp', 'WEBP', lossless=True, method=6, exact=True)
    # Світла суцільна шапка: окремої «чорнильної» картинки більше немає — вбудований SVG перефарбовує CSS.

    for size, name in ((32, 'favicon.png'), (180, 'apple-touch-icon.png'), (512, 'icon-512.png')):
        square_icon(size).save(OUT / name, optimize=True)

    og = share_card(lk_svg)
    og.convert('RGB').save(OUT / 'og-plainbud.jpg', quality=92, subsampling=0, optimize=True)

    with tempfile.TemporaryDirectory(prefix='plainbud-brand-') as folder:
        temp = Path(folder)
        for i in range(FRAMES):
            animation_frame(i, VIDEO_SIZE).save(temp / f'{i:04d}.png')
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-fflags', '+bitexact', '-framerate', FPS,
                        '-i', str(temp / '%04d.png'), '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuva420p',
                        '-b:v', '0', '-crf', '28', '-auto-alt-ref', '0', '-row-mt', '0', '-threads', '1',
                        '-g', str(FRAMES), '-flags:v', '+bitexact', '-map_metadata', '-1', '-an',
                        '-fflags', '+bitexact',
                        str(OUT / 'plainbud-logo.webm')], check=True)

    names = ['plainbud-logo.png', 'plainbud-logo.webp', 'plainbud-logo-nav.webp',
             'plainbud-logo.webm',
             'favicon.png', 'apple-touch-icon.png', 'icon-512.png', 'og-plainbud.jpg',
             'plainbud-wordmark.svg', 'plainbud-lockup.svg', 'plainbud-mark.svg', 'plainbud-nav.svg']
    outputs = {}
    for name in names:
        path = OUT / name
        item = {'sha256': digest(path), 'bytes': path.stat().st_size}
        if path.suffix == '.webm':
            item.update(width=VIDEO_SIZE[0], height=VIDEO_SIZE[1], frames=FRAMES, fps=FPS,
                        alpha=True, playback='once after load; wave 1.6 s + rest; static first/last frame')
        elif path.suffix != '.svg':
            with Image.open(path) as image:
                item.update(width=image.width, height=image.height, mode=image.mode)
        outputs[name] = item
    manifest = {'schema': 'plainbud-brand-assets-v2', 'brand': WORDMARK,
                'status': 'User-authorized custom wordmark and monogram; no official trademark status asserted',
                'construction': {'wordmark': 'slab letters on module m: stroke 4m, cap 20m, 45° cut top-left and '
                                             'bottom-right, steel #EEF2F8, Й breve in the same group',
                                 'monogram': 'royal chamfered tile 38m (45° 8m), steel П and gold Б separated by a '
                                             '4m seam (owner decision 17.12.2026, variant 1 «Золото»)'},
                'generation_command': 'python3 tools/logo.py', 'generator_sha256': digest(__file__),
                'font': {'path': str(FONT.relative_to(ROOT)), 'sha256': digest(FONT), 'license': 'SIL OFL 1.1'},
                'toolchain': {'pillow': pillow_version, 'numpy': np.__version__,
                              'fonttools': fontTools.version, 'cairosvg': cairosvg.__version__,
                              'ffmpeg': subprocess.check_output(['ffmpeg', '-version'], text=True).splitlines()[0]},
                'palette': {'blue': BLUE, 'ink': INK, 'gold': GOLD, 'paper': PAPER, 'royal': ROYAL, 'steel': STEEL},
                'outputs': outputs}
    (OUT / 'plainbud-brand-manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'nav': [nav_w, NAV_HEIGHT], 'wordmark_units': [wm_w, wm_h]}, ensure_ascii=False))


if __name__ == '__main__':
    main()
