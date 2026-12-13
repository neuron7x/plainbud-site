"""Кожен файл шрифту завантажується один раз (аудит фронтенду 13.12, Ф4б): IBM Plex Sans 400, 500 і 600 були одним і тим самим
змінним файлом під трьома адресами — браузер тягнув 154 КБ, з них 77 КБ дублікату на критичному шляху карти."""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_two_font_faces_point_at_files_with_identical_bytes():
    css = (ROOT / 'web' / 'css' / 'fonts.css').read_text(encoding='utf-8')
    urls = sorted(set(re.findall(r'url\(\.\./fonts/([^)?]+)', css)))
    assert len(urls) >= 8, urls
    seen = {}
    for name in urls:
        digest = hashlib.sha256((ROOT / 'web' / 'fonts' / name).read_bytes()).hexdigest()
        seen.setdefault(digest, []).append(name)
    dupes = [names for names in seen.values() if len(names) > 1]
    assert not dupes, f'той самий файл під різними адресами: {dupes}'
    on_disk = {p.name for p in (ROOT / 'web' / 'fonts').glob('*.woff2')}
    assert on_disk == set(urls), {'не підключені': sorted(on_disk - set(urls))}
