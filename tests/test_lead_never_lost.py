"""Інваріант власника 17.12.2026: «не може бути, що заявки нема ні в CRM, ні на сайті» — перевірено перебором.
tests/lead_model.py ганяє справжній код доставки, строку зберігання й ручних інструментів (requeue, redrive,
backfill) під модельним годинником і сценарієм каналів; після КОЖНОЇ події — I1 (повна в CRM або повна на сайті),
I2 (жоден канал не отримав неповне тіло). Межі моделі — у docstring tests/lead_model.py.
Обмежена перевірка моделі (не доведення для всіх довжин): УСІ послідовності з 3 подій після прийому (17³ = 4913) + 300 випадкових по 40 подій із
фіксованими зернами 0…299 — детерміновано й відтворювано. Покриття друкується, щоб «0 порушень» не означало
«нічого не перевірили»."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def model(tmp_path, *args):
    env = {'PATH': '/usr/bin:/bin', 'PBT_DATA_DIR': str(tmp_path), 'LEAD_DB': str(tmp_path / 'l.db'), 'DELIVERY_WORKER': '0',
           'PBT_ENV_FILE': '/dev/null', 'LEAD_WEBHOOK_URL': 'http://127.0.0.1:9/hook', 'LEAD_WEBHOOK_SECRET': 'sec',
           'TELEGRAM_BOT_TOKEN': '1:a', 'TELEGRAM_CHAT_ID': '1'}
    out = subprocess.run([sys.executable, str(ROOT / 'tests' / 'lead_model.py'), *args], capture_output=True, text=True,
                         env=env, cwd=tmp_path, timeout=900)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize('args,sequences', [(('--mode', 'exhaustive', '--depth', '3'), 17 ** 3),
                                            (('--mode', 'random', '--count', '300', '--length', '40'), 300)])
def test_a_lead_is_always_complete_in_the_crm_or_on_the_site(tmp_path, args, sequences):
    r = model(tmp_path, *args)
    assert r['sequences'] == sequences
    cov = r['coverage']
    assert cov['crm_received'] and cov['deleted_from_site'] and cov['failed_rows'] and cov['kept_undelivered'], cov   # шляхи пройдено
    assert r['violations'] == [], r['violations']
