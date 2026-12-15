"""Стики циклів відео сайту (15.12): після останнього кадру має йти кадр, не різкіший за звичайний перехід між
сусідніми кадрами (tools/seam_check.py). На main перший екран — SSIM стику 0,34 при нормі 0,98: стрибок кожні 17 с;
картки — 0,34–0,73. Лік — tools/media.py: хвіст джерела перетікає в початок (LOOP_TAIL), одне покоління втрат."""
import subprocess
import sys
from pathlib import Path

import pytest

import tools.seam_check as sc
import tools.media as media

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize('name', sc.LOOPED)
def test_published_loop_has_no_visible_jump(name):
    r = sc.measure(sc.VIDEO / f'{name}.mp4')
    assert r['ok'], r


def test_seam_stage_keeps_the_loop_length_and_closes_it(tmp_path):
    """Сам механізм на штучному кліпі, що рухається: довжина циклу та сама, стик ≈ звичайний сусідній перехід."""
    src, out = tmp_path / 'src.mp4', tmp_path / 'out.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=30:duration=4',
                    '-c:v', 'libx264', '-qp', '0', '-pix_fmt', 'yuv420p', str(src)], check=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(src), '-filter_complex', media.seam_filter(2.0), '-map', '[v]',
                    '-c:v', 'libx264', '-qp', '0', '-pix_fmt', 'yuv420p', '-r', '30', str(out)], check=True)
    r = sc.measure(out)
    assert r['frames'] == 60 and r['ok'], r


def test_hero_starts_from_its_poster_frame():
    """Постер першого екрана — кадр із HERO_POSTER_TIME; відео мусить стартувати з нього ж, а не з 0 с (стрибок кадру
    в мить старту: SSIM постер↔0 с = 0,33, ↔ 7,2 с = 0,98 на main 15.12). Одне число в двох місцях — тут їх звірено."""
    import re
    js = (ROOT / 'web' / 'js' / 'site.js').read_text(encoding='utf-8')
    m = re.search(r'const HERO_POSTER_S = ([\d.]+);', js)
    assert m and float(m.group(1)) == media.HERO_POSTER_TIME, 'старт відео героя не збігається з кадром постера'
    assert "restoreVideoPosition(video, HERO_POSTER_S)" in js


def _gray(path):
    import numpy as np
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vf', 'scale=80:45,format=gray', '-f', 'rawvideo', '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 45, 80).astype(float)


def test_parts_inside_a_clip_flow_into_each_other(tmp_path):
    """job-lis склеєно з двох шматків: жорсткий стрибок посеред 4,5-с циклу (кадр 80 — єдиний поодинокий сплеск
    яскравості серед кліпів, 15.12). Склейка — перехід JOIN с; тривалість та сама (частини беруться з запасом).
    Міра (перевірена на синтетиці 15.12): найбільший крок кадру навколо склейки / повна зміна через неї —
    перехід JOIN 0,13; перехід в один кадр 0,84; жорстка склейка 1,06. Поріг 0,35. Друга частина — інверсія першої,
    щоб зміна через склейку була великою й однозначною."""
    import numpy as np
    a, b, out = tmp_path / 'a.mp4', tmp_path / 'b.mp4', tmp_path / 'out.mp4'
    for vf, path, dur in (('null', a, 2.0 + media.JOIN), ('negate', b, 2.0 + media.LOOP_TAIL)):
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=30', '-t', str(dur),
                        '-vf', vf, '-c:v', 'libx264', '-qp', '0', '-pix_fmt', 'yuv420p', str(path)], check=True)
    graph = media.join_filter([2.0 + media.JOIN, 2.0 + media.LOOP_TAIL]) + ';' + media.seam_filter(4.0).replace('[0:v]', '[j]', 1)
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(a), '-i', str(b), '-filter_complex', graph, '-map', '[v]',
                    '-c:v', 'libx264', '-qp', '0', '-pix_fmt', 'yuv420p', '-r', '30', str(out)], check=True)
    assert sc.measure(out)['frames'] == 120                                      # тривалість та сама
    f = _gray(out)
    total = np.abs(f[75] - f[45]).mean()
    worst = max(np.abs(f[i + 1] - f[i]).mean() for i in range(45, 75))
    assert worst / total <= 0.35, round(worst / total, 3)
