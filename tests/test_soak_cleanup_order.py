"""tools/runtime_soak.py: сервер зупиняється ДО прибирання тимчасової теки. CI #275 (17.12.2026): `return report` усередині
`with TemporaryDirectory` видаляв теку, поки живий сервер ще писав у неї (WAL SQLite) — OSError «Directory not empty»
замінював справжній результат прогону (той самий «uncaught_OSError» без трасування з #262). Відтворення: замість
сервера — процес, що безперервно створює файли в теці бази; прогін обривається на першій заявці. Без правки виняток
прибирання (OSError) підміняє справжню причину; з правкою процес зупинено до прибирання — летить саме причина."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import runtime_soak as soak  # noqa: E402

WRITER = ('import pathlib, sys, itertools\n'
          'd = pathlib.Path(sys.argv[1])\n'
          'for i in itertools.count():\n'
          '    (d / f"w{i % 400}").write_bytes(b"x" * 64)\n')


class Stop(Exception):
    pass


def test_server_is_stopped_before_the_temp_dir_is_removed(monkeypatch):
    def launch(env, port):
        return subprocess.Popen([sys.executable, '-c', WRITER, str(Path(env['LEAD_DB']).parent)])

    def lead(base, n):
        import time
        time.sleep(.3)                                   # письменник встигає наповнити теку
        raise Stop('прогін обірвано навмисно')

    monkeypatch.setattr(soak, 'launch', launch)
    monkeypatch.setattr(soak, 'lead', lead)
    cfg = soak.json.loads(soak.CONFIG.read_text())
    for _ in range(3):                                   # гонка ймовірнісна без правки — три спроби
        raised = None
        try:
            soak.exercise('smoke', 1, 'test', cfg)
        except BaseException as exc:                     # noqa: BLE001 — перевіряється саме тип винятку
            raised = exc
        assert isinstance(raised, Stop), f'прибирання теки підмінило причину: {raised!r}'
