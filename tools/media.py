#!/usr/bin/env python3
"""Відео сайту з локальних оригіналів ПЛЕЙНБУД і TikTok @poltavabudtehnika, лише FFmpeg.
references/ (не версіюється; імена → docs/PROVENANCE.md):
  compilation.mp4 = 7589580903878380856   sunset.mp4 = 7688658909661334805
  amph3.mp4 = 7625991020492098837 (три смуги)  longreach.mp4 = 7579201889854606604   trailer.mp4 = 7638993833958722837
  night.mp4 = 7600714811185401108   winter.mp4 = 7588156683126459659
Вихід: web/media/video/<name>.mp4 + .webm + .webp (постер).
Кодування (25.11.2026): шматки — проміжні без втрат (qp 0), тож фінальний файл має одне покоління втрат, а не два;
H.264 і VP9 — у два проходи на цільовому бітрейті. Кропи TikTok з вихідних кадрів 576×1024 прибирають написи.
Якщо є references/sr/<name>.mp4 (tools/sr.py, Real-ESRGAN ×2) — беремо його, кропи множимо на 2.
SR не відновлює доказово справжні деталі; розмір виходу не є роздільністю оригінальної зйомки."""
import argparse
from hashlib import sha256
import json
import subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / 'references'
RESTORED_REF = REF / 'restored'
RESTORED_SCALE = 2
OUT = ROOT / 'web' / 'media' / 'video'
X264 = ['-c:v', 'libx264', '-threads', '2', '-preset', 'slow', '-tune', 'film', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', '-r', '30']
VP9 = ['-c:v', 'libvpx-vp9', '-threads', '2', '-row-mt', '1', '-tile-columns', '2', '-an', '-r', '30']


def src(name):
    """(шлях, множник кропу): SR-версія ×2, якщо є, інакше оригінал."""
    if name in FIELD_SOURCES:
        return str(RESTORED_REF / f'{name}.mp4'), RESTORED_SCALE
    sr = REF / 'sr' / f'{name}.mp4'
    if sr.exists():
        return str(sr), 2
    p = REF / f'{name}.mp4'
    if not p.exists():
        sys.exit(f'немає {p} — див. docs/PROVENANCE.md')
    return str(p), 1


def k_crop(crop, k):
    return ':'.join(str(int(v) * k) for v in crop.split(':'))


LUT = ROOT / 'config' / 'pbt-look.cube'   # tools/lut.py; після SR кадри чисті — look на 90 % (було 75 % через блоковий шум)
GRADE = ('normalize=blackpt=black:whitept=white:smoothing=24:independence=0:strength=0.5,split[a][b];'
         f'[b]lut3d=file={LUT}:interp=tetrahedral[g];[a][g]blend=all_mode=normal:all_opacity=0.9,hqdn3d=0.8:0.8:2:2,unsharp=13:13:0.18:5:5:0')   # SR вже дає край; cas + clarity 0.30 давали ореоли й «акварель» (огляд 08.10)
FIELD_COLOR = ['-colorspace', 'bt709', '-color_trc', 'bt709', '-color_primaries', 'bt709', '-color_range', 'tv']


def seg(name, ss, to, vf, out):
    path, _ = src(name)
    field = name in FIELD_SOURCES
    # Польовий майстер уже обрізаний до задокументованого фрагмента й має Rec.709.
    filters = vf if field else f'{vf},{GRADE}'
    trim = [] if field else ['-ss', str(ss), '-to', str(to)]
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-threads', '2', '-filter_complex_threads', '1', *trim, '-i', path,
                    '-filter_complex', filters, '-c:v', 'libx264', '-threads', '2', '-preset', 'ultrafast', '-qp', '0',
                    '-pix_fmt', 'yuv420p', '-an', '-r', '30', *(FIELD_COLOR if field else ()), str(out)], check=True)


def poster(name):
    """Кадр з готового кліпу в тих самих пропорціях."""
    hero = name.startswith('hero-')
    timestamp = HERO_POSTER_TIME if hero else 0.4
    resize = ['-vf', r'scale=min(1120\,iw):-2:flags=lanczos', '-filter_threads', '1'] if hero else []
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-threads', '1', '-ss', str(timestamp),
                    '-i', str(OUT / f'{name}.mp4'), '-frames:v', '1', '-threads', '1', *resize,
                    '-c:v', 'libwebp', '-quality', '74' if hero else '80', str(OUT / f'{name}.webp')], check=True)


def build(name, parts, scale, cap):
    """parts: [(джерело, від, до, crop у пікселях оригіналу)] → склейка → mp4 + webm + постер; cap — стеля бітрейту, Мбіт/с."""
    with tempfile.TemporaryDirectory(prefix='plainbud-site-media-') as td:
        for i, (s, a, b, crop) in enumerate(loop_parts(parts)):
            f = Path(td) / f'{i:02d}.mp4'
            _, factor = src(s)
            resize = f'scale={scale}:flags=lanczos'
            if s in FIELD_SOURCES and factor == 3:
                resize = f'zscale={scale}:filter=lanczos:dither=error_diffusion,format=yuv420p'
            seg(s, a, b, f'crop={k_crop(crop, factor)},{resize},setsar=1', f)
        segs = [Path(td) / f'{i:02d}.mp4' for i in range(len(parts))]
        lengths = [b - a for _, a, b, _ in loop_parts(parts)]
        # склейка частин і стик циклу — без втрат (qp 0), тож фінальне кодування лишається єдиним поколінням втрат
        total = sum(b - a for _, a, b, _ in parts)
        looped = Path(td) / 'looped.mp4'
        inputs = [arg for p in segs for arg in ('-i', str(p))]
        graph = join_filter(lengths) + ';' + seam_filter(total).replace('[0:v]', '[j]', 1)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-threads', '2', *inputs,
                        '-filter_complex', graph, '-map', '[v]', '-c:v', 'libx264', '-preset', 'ultrafast',
                        '-qp', '0', '-pix_fmt', 'yuv420p', '-an', '-r', '30', str(looped)], check=True)
        base = ['ffmpeg', '-v', 'error', '-y', '-threads', '2', '-i', str(looped)]
        color = FIELD_COLOR if all(s in FIELD_SOURCES for s, *_ in parts) else []
        kh, kv = TARGET_KBPS.get(name, (round(cap * 970), round(cap * 740)))
        h264 = base + X264 + color + ['-b:v', f'{kh}k', '-maxrate', f'{round(kh * 1.65)}k', '-bufsize', f'{kh * 3}k', '-passlogfile', str(Path(td) / 'x264')]
        subprocess.run(h264 + ['-pass', '1', '-f', 'null', '/dev/null'], check=True)
        subprocess.run(h264 + ['-pass', '2', str(OUT / f'{name}.mp4')], check=True)
        vp9 = base + VP9 + color + ['-deadline', 'good', '-cpu-used', '3' if color else '1', '-auto-alt-ref', '1', '-lag-in-frames', '25', '-b:v', f'{kv}k',
                            '-passlogfile', str(Path(td) / 'vp9')]
        subprocess.run(vp9 + ['-pass', '1', '-f', 'null', '/dev/null'], check=True)
        subprocess.run(vp9 + ['-pass', '2', str(OUT / f'{name}.webm')], check=True)
        if POSTERS:
            poster(name)
    sizes = {ext: round((OUT / f'{name}.{ext}').stat().st_size / 1024) for ext in ('mp4', 'webm', 'webp') if (OUT / f'{name}.{ext}').exists()}
    print(name, sizes)


W = '576:324:0:350'            # ландшафтна смуга з портретного кадру
HERO_POSTER_TIME = 7.2
# Середня панель amph3 займає y=353…669; старий y=340 захоплював сусідню панель.
PROOF_AMPH_CROP = '552:310:12:356'
FIELD_SOURCES = {
    'field-earth': ('video_12@30-11-2026_11-41-47.mp4', 'e63cbe8b1c3615d005e983168f6ca2ca58cd993d8d66024bdae867ac603b8766', (1280, 720)),
    'field-trailer': ('video_13@30-11-2026_11-41-47.mp4', 'f2e1adcee711d473aee765709ba18e3641d3081db9afa7442a82e59f0b00e8b8', (1280, 720)),
    'field-water-wide': ('video_31@30-11-2026_11-41-48.mp4', '4d2e9869a0766c834de696319de2d7f12e9c052409e02221138bdedbc746a14b', (1280, 720)),
    'field-water-tall': ('video_32@30-11-2026_11-41-48.mp4', '0ffa35c4f4394920b0a51021732da4998accb5a01c14b8928ceeb17c2730211e', (720, 1280)),
}
HERO_WIDE = [('field-water-wide', 7.2, 24.0, '1280:720:0:0')]
JOB, J = '960:540', 1.6
BUILDS = {
    'hero-wide': (HERO_WIDE, '1920:1080', 4.4),
    'hero-wide-720': (HERO_WIDE, '1280:720', 2.43),
    'hero-tall': ([('field-water-tall', 11.5, 28.3, '720:1280:0:0')], '1080:1920', 3.1),
    'job-voda': ([('compilation', 36.0, 40.0, W)], JOB, J),
    'job-zemlia': ([('field-earth', 6.0, 12.0, '1280:720:0:0')], '1280:720', 1.84),
    'job-trans': ([('field-trailer', 18.0, 24.0, '1280:720:0:0')], '1280:720', 1.84),
    'job-lis': ([('compilation', 12.0, 14.5, W), ('compilation', 16.0, 18.0, W)], JOB, J),
    'job-demont': ([('compilation', 3.0, 9.0, '576:324:0:300')], JOB, J),
    'proof-amph': ([('amph3', 0.5, 6.5, PROOF_AMPH_CROP)], JOB, J),
    'proof-long': ([('longreach', 2.0, 8.0, '480:270:48:350')], JOB, J),
    'proof-trailer': ([('trailer', 2.0, 8.0, '576:324:0:180')], JOB, J),
    'proof-night': ([('night', 2.0, 8.0, '480:270:48:352')], JOB, J),
    'proof-winter': ([('winter', 1.0, 7.0, '480:270:48:352')], JOB, J),
    'proof-sunset': ([('sunset', 2.0, 8.0, '576:324:0:330')], JOB, J),
}


POSTERS = True
# Стик циклу (15.12): кліпи на сайті крутяться (loop), а останній кадр не схожий на перший — SSIM стику на main
# 0,34 (перший екран), 0,34–0,73 (картки): стрибок кадру кожні 4–17 с. Лік — хвіст самого джерела: кадри одразу
# ПІСЛЯ кінця циклу плавно перетікають у перші кадри (fade LOOP_TAIL с). Тоді після останнього кадру йде кадр, що
# в джерелі й був наступним, — стик безперервний, як у «Масштабі» (0,89–0,99). Тривалість циклу та сама.
LOOP_TAIL = 0.8


JOIN = 0.3   # склейка частин усередині кліпу (job-lis: два шматки компіляції) — перехід, не стрибок посеред циклу


def loop_parts(parts):
    """Частини з запасом джерела: кожна, крім останньої, довша на JOIN (перехід до наступної), остання — на LOOP_TAIL
    (перехід стику циклу). Видима тривалість кожної частини та сама, що в BUILDS."""
    *head, (source, a, b, crop) = parts
    return [*((s_, a_, round(b_ + JOIN, 3), c_) for s_, a_, b_, c_ in head), (source, a, round(b + LOOP_TAIL, 3), crop)]


def join_filter(lengths):
    """Частини довжин lengths (с, з запасами) → [j]: сусідні перетікають за JOIN с; одна частина — як є."""
    if len(lengths) == 1:
        return '[0:v]null[j]'
    chain, prev, at = [], '[0:v]', 0.0
    for i, n in enumerate(lengths[:-1]):
        at += n - JOIN                                        # кінець видимої частини i на спільній шкалі
        out = '[j]' if i == len(lengths) - 2 else f'[x{i}]'
        chain.append(f'{prev}[{i + 1}:v]xfade=transition=fade:duration={JOIN}:offset={round(at, 3)}{out}')
        prev = out
    return ';'.join(chain)


def seam_filter(total):
    """[0:v] довжиною total + LOOP_TAIL → [v] довжиною total: перші LOOP_TAIL с — перехід хвіст → початок."""
    t, d = round(total, 3), LOOP_TAIL
    return (f'[0:v]split=3[a][b][c];[a]trim=start={t}:end={t + d},setpts=PTS-STARTPTS[tail];'
            f'[b]trim=start=0:end={d},setpts=PTS-STARTPTS[head];[c]trim=start={d}:end={t},setpts=PTS-STARTPTS[rest];'
            f'[tail][head]xfade=transition=fade:duration={d}:offset=0[seam];[seam][rest]concat=n=2:v=1:a=0,format=yuv420p[v]')
# цільовий бітрейт (кбіт/с) = розмір попереднього файлу: якість порівнюється на тому самому бюджеті ваги
TARGET_KBPS = {'hero-wide': (4180, 3480), 'hero-tall': (2750, 2440),
               'job-zemlia': (1750, 1470), 'job-trans': (1750, 1470),
               'job-voda': (1815, 1370), 'job-lis': (1722, 1812), 'job-demont': (1648, 1426), 'proof-amph': (1760, 1419), 'proof-long': (1707, 1149), 'proof-night': (1239, 745), 'proof-winter': (1606, 1583), 'proof-sunset': (526, 634)}


def check_restored(cuts):
    manifest = json.loads((RESTORED_REF / 'manifest.json').read_text(encoding='utf-8'))
    scale = manifest.get('scale', 2)
    if type(scale) is not int or scale not in (2, 3):
        raise ValueError('Масштаб польового майстра має бути ×2 або ×3')
    for name, start, end in sorted(cuts):
        filename, source_sha, (width, height) = FIELD_SOURCES[name]
        path = Path(src(name)[0])
        item = manifest['clips'][name]
        expected = {'source': filename, 'source_sha256': source_sha, 'start': start, 'end': end,
                    'width': width * scale, 'height': height * scale, 'frames': round((end - start) * 30),
                    'file': path.name, 'bytes': path.stat().st_size, 'sha256': digest(path)}
        if any(item.get(key) != value for key, value in expected.items()):
            raise ValueError(f'{path}: джерело, межі або SHA-256 майстра не збігаються')
    return scale


def digest(path):
    digest_value = sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest_value.update(block)
    return digest_value.hexdigest()


def main():
    global REF, RESTORED_REF, RESTORED_SCALE, OUT, POSTERS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-dir', type=Path, default=REF, help='тека вихідних кліпів, лише читання')
    parser.add_argument('--restored-dir', type=Path, help='тека майстрів і manifest.json (типово restored у --reference-dir)')
    parser.add_argument('--only', nargs='+', choices=BUILDS, help='генерувати лише названі кліпи')
    parser.add_argument('--out-dir', type=Path, default=OUT, help='куди писати (за замовчуванням web/media/video)')
    parser.add_argument('--no-posters', action='store_true', help='не перезаписувати постери .webp (їхні sha256 закріплено)')
    parser.add_argument('--posters-only', action='store_true', help='постери з готових mp4 без перекодування відео')
    args = parser.parse_args()
    REF = args.reference_dir.resolve()
    RESTORED_REF = args.restored_dir.resolve() if args.restored_dir else REF / 'restored'
    OUT = args.out_dir.resolve()
    POSTERS = not args.no_posters
    names = args.only or BUILDS
    if not args.posters_only:
        cuts = {(source, start, end) for name in names for source, start, end, _ in loop_parts(BUILDS[name][0]) if source in FIELD_SOURCES}
        if cuts:
            try:
                RESTORED_SCALE = check_restored(cuts)
            except (KeyError, OSError, TypeError, ValueError) as error:
                parser.error(str(error))
    OUT.mkdir(parents=True, exist_ok=True)
    for name in names:
        if args.posters_only:
            poster(name)
        else:
            build(name, *BUILDS[name])
    print('→', OUT, 'разом КБ:', round(sum(f.stat().st_size for f in OUT.iterdir()) / 1024))


if __name__ == '__main__':
    main()
