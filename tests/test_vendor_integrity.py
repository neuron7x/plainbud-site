"""Вендорені бібліотеки карти (web/vendor) — байт у байт ті, що записано в docs/PROVENANCE.md (аудит 13.12, M4: хеші були
записані, але ніхто їх не звіряв). Змінений файл без нового запису походження — червоне; новий файл без запису — теж."""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROW = re.compile(r'^\| `(web/vendor/[^`]+)` \| [^|]+ \| `([0-9a-f]{64})` \|$', re.M)


def test_every_vendored_file_matches_its_recorded_sha256_and_none_is_unrecorded():
    rows = dict(ROW.findall((ROOT / 'docs' / 'PROVENANCE.md').read_text(encoding='utf-8')))
    assert len(rows) >= 4, rows
    files = {p.relative_to(ROOT).as_posix() for p in (ROOT / 'web' / 'vendor').iterdir() if p.is_file() and not p.name.startswith('LICENSE-')}
    assert files == set(rows), {'без запису': sorted(files - set(rows)), 'запис без файла': sorted(set(rows) - files)}
    wrong = {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in rows
             if hashlib.sha256((ROOT / f).read_bytes()).hexdigest() != rows[f]}
    assert not wrong, wrong
