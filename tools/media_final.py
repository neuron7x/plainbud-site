#!/usr/bin/env python3
"""Прогін 2 — фінальне кодування героя за рішенням PI «А+» (16.12): 30 fps, довгий цикл, безшовний стик. Лише раннер.

    media_final.py --uhd DIR --clip wide|tall --codec av1|av1fgs|hevc|h264 --out DIR

1. Точка повтору: кадр k у вікні 14–17 с, найближчий за SSIM до кадру 0 (проксі 640 px); цикл = кадри 0..k-1.
2. Стик: YDIF(останній→перший) проти YDIF сегмента; якщо > p95 або > 1,7 × медіани — кросфейд FADE_S (кадри після k
   перетікають у початок), не довше 0,5 с (довше дає двоїння).
3. Джерело (еталон): майстер → ціль (zscale lanczos, 10 біт) → часовий денойз hqdn3d (лише часова складова, без
   різкості) → FFV1. VMAF-NEG і CAMBI міряють втрату кодування ПРОТИ НЬОГО (а не копіювання SR-шуму).
4. CRF — бісекцією під ціль: VMAF-NEG ≥ 93 (tall — phone model) і CAMBI ≤ 3, найбільший CRF, що проходить (менший файл).
   Один ключовий кадр на старті, keyint = довжина циклу, без scenecut, закритий GOP — пульсації немає за побудовою.
5. Фінал: файл, розмір, Мбіт/с, VMAF-NEG сер./p1, CAMBI сер./макс, YDIF стику до/після кодування, ключові кадри.
"""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys

CLIPS = {'wide': ('field-water-wide', 1920, 1080, False), 'tall': ('field-water-tall', 720, 1280, True)}
FPS, WIN, FADE_S, YDIF_RATIO = 30, (14.0, 17.0), 0.4, 1.7
TARGET_NEG, TARGET_P1, DIP, TARGET_CAMBI = 93.0, 88.0, 3.0, 3.0
COLOR = ['-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv']
MOBILE_BUDGET = 7_100_000
ZIN = 'matrixin=709:transferin=709:primariesin=709:rangein=limited:matrix=709:transfer=709:primaries=709'   # явний вхідний простір для всіх zscale (smoke 2c: «no path between colorspaces» на файлах без тегів)
CRF = {'av1': (18, 50), 'av1fgs': (18, 50), 'hevc': (14, 36), 'h264': (12, 32)}
FF = ['ffmpeg', '-v', 'error', '-y', '-nostdin']


def run(cmd, **kw):
    """Як check=True, але текст помилки ffmpeg — у винятку (прогін 2/1: «CalledProcessError» без причини)."""
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        sys.exit(f'команда впала ({r.returncode}): {" ".join(map(str, cmd))[:300]}\n{r.stderr.strip()[-1500:]}')
    return r


def frames(path):
    return int(run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries', 'stream=nb_read_frames',
                    '-of', 'csv=p=0', str(path)]).stdout.strip())


def pick_loop(master, n):
    """k у вікні WIN, SSIM(кадр k, кадр 0) максимальний (проксі 640 px)."""
    # Запас на кросфейд: після k мають бути FADE_S·FPS кадрів майстра (прогін 2f: tall обрав 502 з 504 — переходу не стало).
    lo, hi = int(WIN[0] * FPS), min(int(WIN[1] * FPS), n - 1 - int(FADE_S * FPS))
    graph = (f"[0:v]scale=640:-2,settb=1/{FPS},setpts=N,split[a][b];[a]trim=start_frame={lo}:end_frame={hi + 1},settb=1/{FPS},setpts=N[c];"
             f"[b]trim=end_frame=1,loop=loop={hi - lo}:size=1:start=0,settb=1/{FPS},setpts=N[z];[c][z]ssim=stats_file=-")
    out = run(FF + ['-i', str(master), '-filter_complex', graph, '-f', 'null', '-']).stdout
    vals = [float(x.split('All:')[1].split()[0]) for x in out.splitlines() if 'All:' in x]
    best = max(range(len(vals)), key=vals.__getitem__)
    return lo + best, round(vals[best], 4)


def ydif(path):
    """YDIF кожного кадру проти попереднього (signalstats) — масив по кадрах, кадр 0 = 0."""
    out = run(FF + ['-i', str(path), '-vf', 'signalstats,metadata=print:key=lavfi.signalstats.YDIF:file=-', '-f', 'null', '-']).stdout
    return [float(x.split('=')[1]) for x in out.splitlines() if 'YDIF=' in x]


def seam_ydif(path, n):
    """YDIF переходу «останній кадр → перший» (як у циклі плеєра)."""
    graph = (f"[0:v]settb=1/{FPS},setpts=N,split[a][b];[a]trim=start_frame={n - 1}:end_frame={n},settb=1/{FPS},setpts=N[l];"
             f"[b]trim=end_frame=1,settb=1/{FPS},setpts=N[f];[l][f]concat=n=2:v=1,signalstats,"
             "metadata=print:key=lavfi.signalstats.YDIF:file=-")
    out = run(FF + ['-i', str(path), '-filter_complex', graph, '-f', 'null', '-']).stdout
    return [float(x.split('=')[1]) for x in out.splitlines() if 'YDIF=' in x][-1]


def pair_ssim(path, i, j):
    graph = (f"[0:v]settb=1/{FPS},setpts=N,split[a][b];[a]trim=start_frame={i}:end_frame={i + 1},settb=1/{FPS},setpts=N[x];"
             f"[b]trim=start_frame={j}:end_frame={j + 1},settb=1/{FPS},setpts=N[y];[x][y]ssim=stats_file=-")
    out = run(FF + ['-i', str(path), '-filter_complex', graph, '-f', 'null', '-']).stdout
    return float(out.split('All:')[1].split()[0])


def seam_stats(path):
    """Ворота 1: YDIF(стик) ≤ p95 сегмента (і ≤ 1,7 × медіани); SSIM(останній, 0) ≥ медіани SSIM сусідніх кадрів."""
    n = frames(path)
    seg = ydif(path)[1:]
    s = seam_ydif(path, n)
    p95, med = statistics.quantiles(seg, n=20)[18], statistics.median(seg)
    neigh = statistics.median(pair_ssim(path, p, p + 1) for p in (round(k * (n - 2) / 9) for k in range(10)))
    ss = pair_ssim(path, n - 1, 0)
    return {'seam_ydif': round(s, 3), 'seg_p95': round(p95, 3), 'seg_median': round(med, 3), 'seam_ssim': round(ss, 4),
            'neigh_ssim_median': round(neigh, 4), 'seam_ok': s <= p95 and s <= YDIF_RATIO * med and ss >= neigh}


def source(master, w, h, k, fade, out, denoise=True):
    """Цикл 0..k-1 (+ кросфейд кадрів k..k+m у початок) → ціль → часовий денойз → FFV1 10 біт."""
    base = f'zscale={w}:{h}:filter=lanczos:{ZIN},format=yuv420p10le,settb=1/{FPS},setpts=N'
    if fade:
        m = int(fade * FPS)
        graph = (f"[0:v]{base},split=3[s1][s2][s3];[s1]trim=start_frame={k}:end_frame={k + m},settb=1/{FPS},setpts=N[tail];"
                 f"[s2]trim=end_frame={m},settb=1/{FPS},setpts=N[head];[s3]trim=start_frame={m}:end_frame={k},settb=1/{FPS},setpts=N[rest];"
                 f"[tail][head]xfade=transition=fade:duration={fade}:offset=0[seam];[seam][rest]concat=n=2:v=1")
    else:
        graph = f"[0:v]{base},trim=end_frame={k},settb=1/{FPS},setpts=N"
    if denoise:
        graph += ',hqdn3d=0:0:3:3'
    run(FF + ['-i', str(master), '-filter_complex', graph, '-c:v', 'ffv1', '-level', '3'] + COLOR + ['-an', str(out)])


def encode(src, codec, crf, n, out, preset):
    gop = str(n)
    if codec.startswith('av1'):
        params = f'keyint={n}:scd=0' + (':film-grain=10:film-grain-denoise=1' if codec == 'av1fgs' else '')
        cmd = ['-pix_fmt', 'yuv420p10le', '-c:v', 'libsvtav1', '-preset', str(preset), '-crf', str(crf), '-g', gop,
               '-svtav1-params', params]
    elif codec == 'hevc':
        cmd = ['-pix_fmt', 'yuv420p10le', '-c:v', 'libx265', '-preset', 'slow', '-crf', str(crf), '-tag:v', 'hvc1',
               '-x265-params', f'keyint={n}:min-keyint={n}:scenecut=0:open-gop=0:log-level=error']
    else:
        cmd = ['-vf', f'zscale={ZIN}:dither=error_diffusion,format=yuv420p', '-c:v', 'libx264', '-preset', 'slow', '-tune', 'film',
               '-crf', str(crf), '-x264-params', f'keyint={n}:min-keyint={n}:scenecut=0:aq-mode=3']
    # CFR рівно 30 (ворота 5): джерело FFV1/MKV має мітки в мс — cfr вирівнює їх без дублів/пропусків (кількість кадрів
    # звіряється окремо); passthrough разом із -r суперечливі.
    run(FF + ['-i', str(src)] + cmd + COLOR + ['-fps_mode', 'cfr', '-r', str(FPS), '-movflags', '+faststart', '-an', str(out)])


def measure(dist, ref, phone, log):
    neg = 'version=vmaf_v0.6.1neg\\:name=neg' + ('\\:enable_transform=true' if phone else '')   # як у media_grid (прогін 1b)
    graph = (f'[0:v]format=yuv420p10le,settb=1/{FPS},setpts=N[d];[1:v]format=yuv420p10le,settb=1/{FPS},setpts=N[r];'
             f"[d][r]libvmaf=log_fmt=json:log_path={log}:n_threads=4:model='{neg}':feature='name=cambi'")
    run(FF + ['-i', str(dist), '-i', str(ref), '-lavfi', graph, '-f', 'null', '-'])
    per = json.loads(Path(log).read_text())['frames']
    v = sorted(f['metrics']['neg'] for f in per)
    c = [f['metrics']['cambi'] for f in per]
    return {'neg_mean': round(statistics.fmean(v), 2), 'neg_p1': round(v[max(0, len(v) // 100 - 1)], 2), 'neg_min': round(v[0], 2),
            'cambi_mean': round(statistics.fmean(c), 2), 'cambi_max': round(max(c), 2)}


def passes(m):
    """Ворота 2 і 3 наказу PI: середнє ≥ 93, 1 %-low ≥ 88, мінімум кадру ≥ середнє − 3 (без провалів), CAMBI ≤ 3 скрізь."""
    return (m['neg_mean'] >= TARGET_NEG and m['neg_p1'] >= TARGET_P1 and m['neg_min'] >= m['neg_mean'] - DIP
            and m['cambi_max'] <= TARGET_CAMBI)


def rgb_frames(path, idx, w=160, h=90, transform=''):
    """Кадри idx як RGB24 (BT.709, limited → full) малого розміру — для ΔE2000."""
    sel = '+'.join(f'eq(n\\,{i})' for i in idx)
    raw = subprocess.run(FF[:-1] + ['-i', str(path), '-vf', f"settb=1/{FPS},setpts=N,{transform}select='{sel}',"
                                    f'zscale={w}:{h}:{ZIN}:range=full,format=rgb24',
                                    '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'], check=True, capture_output=True).stdout
    size = w * h * 3
    return [raw[i * size:(i + 1) * size] for i in range(len(raw) // size)]


def _lab(r, g, b):
    def lin(c):
        c /= 255.0
        return ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92
    r, g, b = lin(r), lin(g), lin(b)
    x, y, z = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b, (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def de2000(l1, l2):
    """CIEDE2000 (Sharma, Wu, Dalal 2005)."""
    import math
    L1, a1, b1 = l1; L2, a2, b2 = l2
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2)
    Cm = (C1 + C2) / 2
    G = 0.5 * (1 - math.sqrt(Cm ** 7 / (Cm ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360
    h2p = math.degrees(math.atan2(b2, a2p)) % 360
    dLp, dCp = L2 - L1, C2p - C1p
    dh = 0 if C1p * C2p == 0 else (h2p - h1p if abs(h2p - h1p) <= 180 else h2p - h1p - 360 if h2p - h1p > 180 else h2p - h1p + 360)
    dHp = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dh / 2))
    Lm, Cmp = (L1 + L2) / 2, (C1p + C2p) / 2
    hm = h1p + h2p if C1p * C2p == 0 else ((h1p + h2p) / 2 if abs(h1p - h2p) <= 180 else (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2)
    T = 1 - 0.17 * math.cos(math.radians(hm - 30)) + 0.24 * math.cos(math.radians(2 * hm)) + 0.32 * math.cos(math.radians(3 * hm + 6)) - 0.20 * math.cos(math.radians(4 * hm - 63))
    SL = 1 + 0.015 * (Lm - 50) ** 2 / math.sqrt(20 + (Lm - 50) ** 2)
    SC, SH = 1 + 0.045 * Cmp, 1 + 0.015 * Cmp * T
    RT = -2 * math.sqrt(Cmp ** 7 / (Cmp ** 7 + 25 ** 7)) * math.sin(math.radians(60 * math.exp(-((hm - 275) / 25) ** 2)))
    return math.sqrt((dLp / SL) ** 2 + (dCp / SC) ** 2 + (dHp / SH) ** 2 + RT * (dCp / SC) * (dHp / SH))


def delta_e(master_frames, final_frames):
    """Середній ΔE2000 по пікселях 10 рівномірних кадрів (ворота 4: ≤ 1,0)."""
    total, count = 0.0, 0
    for fa, fb in zip(master_frames, final_frames):
        for p in range(0, len(fa), 3):
            total += de2000(_lab(fa[p], fa[p + 1], fa[p + 2]), _lab(fb[p], fb[p + 1], fb[p + 2]))
            count += 1
    return round(total / count, 3) if count else None


def faststart(path):
    """moov перед mdat серед атомів верхнього рівня."""
    data, i, order = path.read_bytes(), 0, []
    while i + 8 <= len(data):
        size, kind = int.from_bytes(data[i:i + 4], 'big'), data[i + 4:i + 8].decode('latin-1')
        order.append(kind)
        if size < 8:
            break
        i += size
    return 'moov' in order and 'mdat' in order and order.index('moov') < order.index('mdat')


def probe(path):
    out = run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
               'stream=codec_tag_string,color_space,color_primaries,color_transfer,color_range,r_frame_rate,avg_frame_rate',
               '-of', 'json', str(path)]).stdout
    return json.loads(out)['streams'][0]


def frames_after(path, vf):
    out = run(['ffmpeg', '-v', 'info', '-nostdin', '-i', str(path), '-vf', vf, '-f', 'null', '-']).stderr
    import re
    found = re.findall(r'frame=\s*(\d+)', out)
    return int(found[-1]) if found else None


def poster(final, out):
    run(FF + ['-i', str(final), '-vf', 'select=eq(n\\,0)', '-frames:v', '1', '-c:v', 'libaom-av1', '-still-picture', '1',
              '-crf', '18', '-pix_fmt', 'yuv420p', str(out)])
    graph = f'[0:v]select=eq(n\\,0)[a];[1:v]scale=iw:ih[b];[a][b]ssim=stats_file=-'
    res = run(FF + ['-i', str(final), '-i', str(out), '-lavfi', graph, '-frames:v', '1', '-f', 'null', '-']).stdout
    return round(float(res.split('All:')[1].split()[0]), 4)


def stills(master_scaled, final, n, fast, w, h, out_prefix):
    """Ворота 8: 2× кроп «майстер | фінал» у мить стику (кадр n−1 і 0) і в кадрі з найшвидшим рухом."""
    cw, ch = (480, 270) if w > h else (270, 480)
    cw, ch = min(cw, w), min(ch, h)                     # smoke 320×180 / локальна синтетика — кроп не більший за кадр
    made = []
    for tag, i in (('стик-кінець', n - 1), ('стик-початок', 0), ('рух', fast)):
        o = Path(f'{out_prefix}-{tag}-f{i}.jpg')
        graph = (f"[0:v]settb=1/{FPS},setpts=N,select=eq(n\\,{i}),crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})/2,scale=iw*2:ih*2:flags=neighbor[a];"
                 f"[1:v]settb=1/{FPS},setpts=N,select=eq(n\\,{i}),crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})/2,scale=iw*2:ih*2:flags=neighbor[b];"
                 f"[a][b]hstack,format=yuvj420p")
        r = subprocess.run(FF + ['-i', str(master_scaled), '-i', str(final), '-filter_complex', graph, '-frames:v', '1', '-q:v', '2',
                                 str(o)], capture_output=True)
        made.append(o.name if r.returncode == 0 else f'НЕ ВИЙШЛО: {o.name}')
    return made


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--uhd', type=Path, required=True)
    a.add_argument('--clip', choices=CLIPS, required=True)
    a.add_argument('--codec', choices=CRF, required=True)
    a.add_argument('--out', type=Path, required=True)
    a.add_argument('--smoke', action='store_true',
                   help='швидка перевірка всього ланцюжка на синтетиці 320×180 (секунди) — перед справжнім прогоном')
    o = a.parse_args(argv)
    o.out.mkdir(parents=True, exist_ok=True)
    master_name, w, h, phone = CLIPS[o.clip]
    master = o.uhd / f'{master_name}.mp4'
    if o.smoke:
        w, h = (320, 180) if w > h else (180, 320)
        master = o.out / 'smoke-master.mp4'
        run(FF + ['-f', 'lavfi', '-i', f'testsrc2=s={w * 2}x{h * 2}:r={FPS}:d=17.5', '-pix_fmt', 'yuv420p', '-c:v', 'libx264',
                  '-crf', '18'] + COLOR + [str(master)])
        CRF[o.codec] = (CRF[o.codec][1], CRF[o.codec][1])              # 1 крок бісекції — лише синтаксис і ланцюжок
    n_master = frames(master)
    k, k_ssim = pick_loop(master, n_master)
    tag = f'hero-{o.clip}-{o.codec}'
    src = o.out / f'{tag}-src.mkv'
    source(master, w, h, k, 0, src)
    before = seam_stats(src)
    fade = 0
    if not before['seam_ok'] and k + int(FADE_S * FPS) <= n_master:
        fade = FADE_S
        source(master, w, h, k, fade, src)
    after_src = seam_stats(src)
    n = frames(src)
    ydif_src = ydif(src)
    lo, hi = CRF[o.codec]
    best = hi if o.smoke else None                    # smoke: фінал і всі ворота проходять ланцюжок, навіть якщо ціль не досягнута
    trail = []                                         # шлях бісекції: CRF → метрики (чому зупинилась саме тут)
    while lo <= hi:                                  # найбільший CRF, що досягає цілі (бісекція, preset 6 — пошук)
        mid = (lo + hi) // 2
        trial = o.out / f'{tag}-probe.mp4'
        encode(src, o.codec, mid, n, trial, 6)
        m = measure(trial, src, phone, o.out / f'{tag}-probe.json')
        trail.append({'crf': mid, **m, 'mbps': round(trial.stat().st_size * 8 / (n / FPS) / 1e6, 2), 'pass': passes(m)})
        if passes(m):
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
        trial.unlink()
    report = {'clip': o.clip, 'codec': o.codec, 'size': f'{w}x{h}', 'loop_frame': k, 'loop_s': round(k / FPS, 3),
              'loop_ssim_to_frame0': k_ssim, 'fade_s': fade, 'seam_src_before': before, 'seam_src': after_src, 'crf': best,
              'trail': trail}
    if best is not None:
        ext = 'mp4'
        final = o.out / f'{tag}.{ext}'
        encode(src, o.codec, best, n, final, 4 if o.codec.startswith('av1') else 6)
        m = measure(final, src, phone, o.out / f'{tag}.vmaf.json')
        keys = run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'frame=key_frame', '-of', 'csv=p=0',
                    str(final)]).stdout.split()
        size = final.stat().st_size
        kf = [i for i, x in enumerate(keys) if x.startswith('1')]
        ref = o.out / f'{tag}-ref.mkv'                   # той самий цикл БЕЗ денойзу — «майстер» для кольору й стоп-кадрів
        source(master, w, h, k, fade, ref, denoise=False)
        idx = [round(i * (n - 1) / 9) for i in range(10)]
        de = delta_e(rgb_frames(ref, idx), rgb_frames(final, idx))
        # Зсув кольору/гами без текстури: ΔE середніх кольорів блоків 16×16 (кадри 160×90 → 10×5 блоків), проти майстра й
        # проти денойзованого джерела — щоб відділити вплив кодування від впливу препроцесу (ворота 4 — поріг ставить аудитор).
        de_block = delta_e(rgb_frames(ref, idx, 10, 6), rgb_frames(final, idx, 10, 6))
        de_vs_src = delta_e(rgb_frames(src, idx), rgb_frames(final, idx))
        pr = probe(final)
        sf = seam_stats(final)
        fast = max(range(1, n), key=lambda i: ydif_src[i])
        pst = o.out / f'{tag}-poster.avif'
        poster_ssim = poster(final, pst)
        gates = {
            '1_стик': sf['seam_ok'] and fade <= 0.5,
            '2_без_пульсації': kf == [0] and m['neg_min'] >= m['neg_mean'] - DIP,
            '3_якість': m['neg_mean'] >= TARGET_NEG and m['neg_p1'] >= TARGET_P1 and m['cambi_max'] <= TARGET_CAMBI,
            '4_колір': (pr.get('color_space'), pr.get('color_primaries'), pr.get('color_transfer'), pr.get('color_range')) == ('bt709', 'bt709', 'bt709', 'tv')
                       and de is not None and de <= 1.0,
            '5_рух': pr.get('r_frame_rate') == f'{FPS}/1' and pr.get('avg_frame_rate') == f'{FPS}/1' and frames(final) == n
                     and frames_after(final, 'mpdecimate') == frames_after(src, 'mpdecimate'),
            '6_доставка': faststart(final) and (o.codec != 'hevc' or pr.get('codec_tag_string') == 'hvc1') and poster_ssim >= 0.98
                          and (not phone or size + pst.stat().st_size <= MOBILE_BUDGET),
        }
        report.update({**m, 'bytes': size, 'mbps': round(size * 8 / (n / FPS) / 1e6, 2), 'keyframes': kf, 'seam_final': sf, 'frames': n,
                       'delta_e2000': de, 'delta_e2000_block': de_block, 'delta_e2000_vs_denoised': de_vs_src, 'probe': pr, 'poster_ssim': poster_ssim, 'poster_bytes': pst.stat().st_size,
                       'stills': stills(ref, final, n, fast, w, h, o.out / tag), 'gates': gates, 'all_pass': all(gates.values())})
        ref.unlink()
    src.unlink()
    if o.smoke:
        print(f'SMOKE OK {tag}: ланцюжок пройшов (числа синтетики не мають сенсу)')
        return 0
    (o.out / f'{tag}.json').write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
