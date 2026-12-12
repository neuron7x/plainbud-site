"""Шар дорожніх ознак (ops/geo/roads.py): теги OSM проїзної лінії — дослівно, без домислів; збірка атомарна й fail-closed."""
import json
import sqlite3

import pytest

import ops.geo.roads as R

OPL = [
    'w882849313 v7 dV c1 t2026-11-30T10:00:00Z i5 uМапер%20%1 Thighway=primary,name=вулиця%20%Соборності,surface=asphalt,lanes=3,maxspeed=50 Nn1,n2,n3',
    'w100 Thighway=secondary,bridge=yes,maxweight=30%20%t,maxheight=4.5,surface=concrete:plates,smoothness=bad Nn4,n5',
    'w101 Thighway=track,tracktype=grade3,surface=ground,ford=no,toll=no Nn6,n7',
    'w108 Thighway=trunk,ref=%41c%-03,name=Харківське%20%шосе Nn1,n2',                         # лише номер дороги — рядок є
    'w109 Thighway=tertiary,ref=%41e%-171604;%421%-170101,surface=asphalt Nn3,n4',            # кілька номерів — дослівно
    'w102 Thighway=residential,name=без%20%корисних%20%тегів Nn8,n9',                        # жодного ключа з переліку — рядка немає
    'w103 Thighway=footway,surface=paving_stones Nn1,n9',                                     # не проїзна — рядка немає
    'w104 Tbuilding=yes,surface=asphalt Nn1,n2',                                              # не дорога
    'w105 Thighway=service,bridge=no,tunnel=no Nn1,n2',                                       # лише «no» — ознак немає
    'w106 Thighway=tertiary,maxwidth=' + '9' * 60 + ' Nn1,n2',                                # довге значення обрізається
    'n5 v1 dV Thighway=primary,surface=asphalt x34.5 y49.5',                                  # вузол, не лінія
    'wabc Thighway=primary,surface=asphalt Nn1',                                              # зламаний ідентифікатор
    'w107 v1 dV Nn1,n2',                                                                      # без тегів
    '',
]


def test_only_drivable_ways_keep_only_listed_tags_verbatim_and_no_means_absent():
    got = dict(R.rows(OPL))
    assert got == {
        882849313: {'surface': 'asphalt', 'lanes': '3', 'maxspeed': '50'},
        100: {'bridge': 'yes', 'maxweight': '30 t', 'maxheight': '4.5', 'surface': 'concrete:plates', 'smoothness': 'bad'},
        101: {'tracktype': 'grade3', 'surface': 'ground'},
        106: {'maxwidth': '9' * R.MAX_VALUE},
        108: {'ref': 'М-03'},
        109: {'ref': 'О-171604;С-170101', 'surface': 'asphalt'},
    }
    assert 'name' not in R.KEYS and 'highway' not in R.KEYS                    # назви й клас дає рушій; тут лише ознаки
    assert 'ref' in R.KEYS                    # номер дороги: державна (М, Н, Р, Т) чи місцева (О, С) — межа 40 т чи 24 т


@pytest.mark.parametrize('raw, plain', [('30%20%t', '30 t'), ('a%2c%b%3d%c%25%', 'a,b=c%'), ('%456%', 'і'), ('без%змін', 'без%змін'),
                                        ('%ffffff%', '%ffffff%'), ('%zz%', '%zz%')])
def test_opl_escapes_decode_and_anything_else_stays_as_written(raw, plain):
    assert R.unescape(raw) == plain


def test_build_is_atomic_reports_counts_and_refuses_a_thin_layer_keeping_the_old_file(tmp_path):
    out = tmp_path / 'roads.sqlite'
    report = R.build(OPL, out)                                                  # поріг перевіряється нижче окремо
    assert report['roads'] == 6 and report['by_key']['ref'] == 2 and report['by_key']['surface'] == 3 and report['by_key']['bridge'] == 1 and report['by_key']['toll'] == 0
    with sqlite3.connect(out) as db:
        assert dict(db.execute('SELECT key, value FROM meta')) == {'schema': R.SCHEMA, 'rows': '6', 'keys': ','.join(R.KEYS)}
        assert json.loads(db.execute('SELECT tags FROM road WHERE id = 100').fetchone()[0])['maxweight'] == '30 t'
        assert db.execute('SELECT id FROM road ORDER BY id').fetchall() == [(100,), (101,), (106,), (108,), (109,), (882849313,)]
    before = out.read_bytes()
    with pytest.raises(ValueError, match='менше за поріг 7'):
        R.build(OPL, out, minimum=7)
    assert out.read_bytes() == before and not list(tmp_path.glob('*.part'))    # стара база ціла, сміття немає
    assert R.build(OPL, out, minimum=6) == report                              # повтор, рівно на порозі, — той самий звіт


def test_cli_reads_stdin_prints_the_report_and_fails_closed(tmp_path, monkeypatch, capsys):
    import io
    monkeypatch.setattr('sys.stdin', io.StringIO('\n'.join(OPL)))
    assert R.main(['--out', str(tmp_path / 'r.sqlite'), '--min', '4']) == 0
    assert json.loads(capsys.readouterr().out)['roads'] == 6
    monkeypatch.setattr('sys.stdin', io.StringIO('\n'.join(OPL)))
    assert R.main(['--out', str(tmp_path / 'r2.sqlite')]) == 1                 # типовий поріг — уся Україна
    assert 'менше за поріг 100000' in capsys.readouterr().err and not (tmp_path / 'r2.sqlite').exists()
