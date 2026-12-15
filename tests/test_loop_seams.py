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
