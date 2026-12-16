#!/usr/bin/env python3
"""Сітка кандидатів кодування відео сайту (прогін 1, рішення PI 16.12): кодек × якість × роздільність проти еталону
«4K-майстер → ціль, zscale lanczos, 10 біт, без втрат». Біжить ЛИШЕ на раннері GitHub (workflow media), не локально.

    media_grid.py --uhd DIR --field DIR --clip hero-wide --out OUT

Для кожної роздільності кліпу:
  еталон  — майстер → zscale lanczos → yuv420p10le, FFV1 (без втрат);
  «було»  — нинішній файл сайту (web/media/video), якщо роздільність збігається;
  x264    — 8 біт (зниження 10→8 з error-diffusion дизером проти смуг), CRF 16/19/22, preset slow, aq-mode 3;
  av1     — SVT-AV1 10 біт, CRF 22/28/34, preset 5;
  vp9     — libvpx-vp9 profile 2 (10 біт), CRF 24/30/36, -b:v 0;
  720-оригінал — «чесний 720p без SR» (лише стоп-кадри: інший грейд — VMAF проти грейдованого еталона некоректний).
Метрики по кадрах (libvmaf v0.6.1 + float_ssim): середнє, 1-й перцентиль, мінімум; розмір, Мбіт/с. Стоп-кадри: 3 кадри
з найбільшим рухом еталона (integer_motion2), кроп 1:1 центру, JPEG q2. Звіт — <out>/<clip>.json.
"""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
CLIPS = {
    # кліп: (майстер у uhd/, оригінал у field/, від, до, [(ширина, висота, нинішній файл сайту)])
    'hero-wide': ('field-water-wide', 'video_31@30-11-2026_11-41-48.mp4', 7.2, 24.0,
                  [(1920, 1080, 'hero-wide'), (1280, 720, 'hero-wide-720')]),
    'hero-tall': ('field-water-tall', 'video_32@30-11-2026_11-41-48.mp4', 11.5, 28.3, [(1080, 1920, 'hero-tall'), (720, 1280, None)]),
    'job-zemlia': ('field-earth', 'video_12@30-11-2026_11-41-47.mp4', 6.0, 12.0, [(1280, 720, 'job-zemlia')]),
    'job-trans': ('field-trailer', 'video_13@30-11-2026_11-41-47.mp4', 18.0, 24.0, [(1280, 720, 'job-trans')]),
}
GRID = {
    'x264': [16, 19, 22],
    'av1': [22, 28, 34],
    'vp9': [24, 30, 36],
}
FF = ['ffmpeg', '-v', 'error', '-y', '-nostdin']


def run(cmd):
    subprocess.run(cmd, check=True)


def frames(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries',
                          'stream=nb_read_frames', '-of', 'csv=p=0', str(path)], capture_output=True, text=True, check=True)
    return int(out.stdout.strip())


def encode(src, codec, q, out):
    if codec == 'x264':
        run(FF + ['-i', str(src), '-vf', 'zscale=dither=error_diffusion,format=yuv420p', '-c:v', 'libx264', '-preset', 'slow',
                  '-tune', 'film', '-crf', str(q), '-x264-params', 'aq-mode=3', '-fps_mode', 'passthrough', '-movflags', '+faststart',
                  '-an', str(out)])
    elif codec == 'av1':
        run(FF + ['-i', str(src), '-pix_fmt', 'yuv420p10le', '-c:v', 'libsvtav1', '-preset', '5', '-crf', str(q),
                  '-g', '240', '-an', str(out)])
    else:
        run(FF + ['-i', str(src), '-pix_fmt', 'yuv420p10le', '-c:v', 'libvpx-vp9', '-profile:v', '2', '-crf', str(q), '-b:v', '0',
                  '-row-mt', '1', '-cpu-used', '2', '-deadline', 'good', '-an', str(out)])


def vmaf(dist, ref, log):
    """VMAF v0.6.1 і NEG (без «виграшу» від підрізкості), float_ssim, CAMBI (смуги: 0 — немає, ≈5 — помітно) по кадрах."""
    models = 'version=vmaf_v0.6.1\\:name=vmaf|version=vmaf_v0.6.1neg\\:name=vmaf_neg'
    # Кадр до кадру за НОМЕРОМ, не за міткою часу: MKV/WebM (мс) і MP4 (точні) інакше розходяться — прогін 1 дав
    # H.264 p1 ≈ 4 при 33 Мбіт/с (зсунуті пари), тоді як VP9/AV1 у тому ж контейнері, що й еталон, — ні.
    graph = ('[0:v]format=yuv420p10le,settb=1/30,setpts=N[d];[1:v]format=yuv420p10le,settb=1/30,setpts=N[r];'
             f"[d][r]libvmaf=log_fmt=json:log_path={log}:n_threads=4:model='{models}':feature='name=float_ssim|name=cambi'")
    run(FF + ['-i', str(dist), '-i', str(ref), '-lavfi', graph, '-f', 'null', '-'])
    per = json.loads(Path(log).read_text())['frames']
    v = sorted(f['metrics']['vmaf'] for f in per)
    neg = [f['metrics']['vmaf_neg'] for f in per]
    s = [f['metrics']['float_ssim'] for f in per]
    cambi = [f['metrics']['cambi'] for f in per]
    motion = [f['metrics'].get('integer_motion2', 0.0) for f in per]
    return {'vmaf_mean': round(statistics.fmean(v), 2), 'vmaf_p1': round(v[max(0, len(v) // 100 - 1)], 2),
            'vmaf_min': round(v[0], 2), 'vmaf_neg_mean': round(statistics.fmean(neg), 2), 'ssim_mean': round(statistics.fmean(s), 4),
            'cambi_mean': round(statistics.fmean(cambi), 2), 'cambi_max': round(max(cambi), 2), 'frames': len(per)}, motion


def keyframes(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'frame=key_frame', '-of', 'csv=p=0',
                          str(path)], capture_output=True, text=True, check=True).stdout.split()
    return [i for i, k in enumerate(out) if k.startswith('1')]


def pair_ssim(path, i, j):
    graph = (f"[0:v]select='eq(n\\,{i})',setpts=PTS-STARTPTS[a];[1:v]select='eq(n\\,{j})',setpts=PTS-STARTPTS[b];[a][b]ssim=stats_file=-")
    out = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(path), '-i', str(path), '-filter_complex', graph,
                          '-frames:v', '1', '-f', 'null', '-'], capture_output=True, text=True, check=True).stdout
    return float(out.split('All:')[1].split()[0])


def temporal(path, n):
    """«Пульсація» на ключових кадрах і стик циклу: SSIM переходу / медіана SSIM сусідніх переходів (1,0 — непомітно).
    16.12 на сайті: межі GOP 0,886/0,906 при сусідах ≈0,97 (ratio ≈0,92) — звідси стеля стику #222."""
    ratios = []
    for k in (k for k in keyframes(path) if 1 < k < n - 1):
        ratios.append(pair_ssim(path, k - 1, k) / statistics.median([pair_ssim(path, k - 2, k - 1), pair_ssim(path, k, k + 1)]))
    seam = pair_ssim(path, n - 1, 0) / statistics.median([pair_ssim(path, n - 2, n - 1), pair_ssim(path, 0, 1)])
    return {'gop_ratio_min': round(min(ratios), 3) if ratios else None, 'seam_ratio': round(seam, 3)}


ALIGN_MIN = 0.7


def img_ssim(a, b):
    out = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(a), '-i', str(b), '-lavfi', '[0:v][1:v]ssim=stats_file=-',
                          '-f', 'null', '-'], capture_output=True, text=True, check=True).stdout
    return float(out.split('All:')[1].split()[0])


def still(path, n, w, h, out):
    """Стоп-кадр 1:1 (кроп центру) у JPEG. Невдача не валить метрики, а повертається як False — звіт її показує.
    16.12 прогін 1: на картках mjpeg-енкодер відмовив («Error while opening encoder») — явний yuvj420p і перевірка,
    що кадр справді вийшов."""
    cw, ch = min(w, 640), min(h, 640)
    done = subprocess.run(FF + ['-i', str(path), '-vf', f"select='eq(n\\,{n})',crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})/2,format=yuvj420p",
                                '-frames:v', '1', '-q:v', '2', str(out)], capture_output=True, text=True)
    return done.returncode == 0 and out.is_file() and out.stat().st_size > 0


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--uhd', type=Path, required=True)
    a.add_argument('--field', type=Path, required=True)
    a.add_argument('--clip', choices=CLIPS, required=True)
    a.add_argument('--out', type=Path, required=True)
    o = a.parse_args(argv)
    master, original, start, end, sizes = CLIPS[o.clip]
    o.out.mkdir(parents=True, exist_ok=True)
    report = {'clip': o.clip, 'master': f'{master}.mp4', 'sizes': []}
    for w, h, current in sizes:
        tag = f'{o.clip}-{w}x{h}'
        ref = o.out / f'{tag}-ref.mkv'
        run(FF + ['-i', str(o.uhd / f'{master}.mp4'), '-vf', f'zscale={w}:{h}:filter=lanczos,format=yuv420p10le',
                  '-c:v', 'ffv1', '-level', '3', '-an', str(ref)])
        n = frames(ref)
        dur = n / 30
        rows, motion = [], None
        candidates = []
        if current and (ROOT / 'web/media/video' / f'{current}.mp4').is_file():
            candidates += [('було-h264', ROOT / 'web/media/video' / f'{current}.mp4'), ('було-vp9', ROOT / 'web/media/video' / f'{current}.webm')]
        for codec, qs in GRID.items():
            for q in qs:
                ext = 'mp4' if codec == 'x264' else ('mkv' if codec == 'av1' else 'webm')
                out = o.out / f'{tag}-{codec}-{q}.{ext}'
                encode(ref, codec, q, out)
                candidates.append((f'{codec}-{q}', out))
        for name, path in candidates:
            if frames(path) != n:
                rows.append({'name': name, 'note': f'кадрів {frames(path)} ≠ {n} еталона — не порівнюється'})
                continue
            m, mot = vmaf(path, ref, o.out / f'{tag}-{name}.vmaf.json')
            m.update(temporal(path, n))
            motion = motion or mot
            size = path.stat().st_size
            rows.append({'name': name, **m, 'bytes': size, 'mbps': round(size * 8 / dur / 1e6, 2)})
        picks = sorted(range(len(motion)), key=lambda i: -motion[i])
        chosen = []
        for i in picks:
            if all(abs(i - c) > 30 for c in chosen):
                chosen.append(i)
            if len(chosen) == 3:
                break
        chosen = [i for i in chosen if 0 <= i < n]
        missing = []
        for i in chosen:
            for name, path in [('еталон', ref), *candidates]:
                if not still(path, i, w, h, o.out / f'{tag}-f{i}-{name}.jpg'):
                    missing.append(f'f{i}-{name}')
            # «Чесний 720p без SR»: оригінал того самого проміжку, масштабований до ЦІЛІ (lanczos) — той самий прямокутник,
            # що в еталона; вирівнювання перевіряється (SSIM кропу з еталоном ≥ ALIGN_MIN), інакше кадр не йде у звіт
            # (прогін 1, f102 hero-wide: інша ділянка й масштаб — порівняння 1:1 було невалідним).
            orig = o.out / f'{tag}-original.mp4'
            if not orig.exists():
                run(FF + ['-ss', str(start), '-to', str(end), '-i', str(o.field / original), '-vf', f'scale={w}:{h}:flags=lanczos',
                          '-fps_mode', 'passthrough', '-c:v', 'libx264', '-crf', '12', '-an', str(orig)])
            shot, ref_shot = o.out / f'{tag}-f{i}-720-оригінал-без-SR.jpg', o.out / f'{tag}-f{i}-еталон.jpg'
            if not still(orig, i, w, h, shot):
                missing.append(f'f{i}-720-оригінал')
            elif ref_shot.is_file() and img_ssim(shot, ref_shot) < ALIGN_MIN:
                shot.unlink()
                missing.append(f'f{i}-720-оригінал (не вирівняний з еталоном, SSIM < {ALIGN_MIN})')
        report['sizes'].append({'size': f'{w}x{h}', 'frames': n, 'stills': chosen, 'stills_missing': missing, 'rows': rows})
        for f in o.out.glob(f'{tag}-ref.mkv'):
            f.unlink()                                  # еталон без втрат великий; майстри в артефактах не лишаються
    (o.out / f'{o.clip}.json').write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report, ensure_ascii=False)[:2000])
    return 0


if __name__ == '__main__':
    sys.exit(main())
