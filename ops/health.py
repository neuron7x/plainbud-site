#!/usr/bin/env python3
"""Сторож здоров'я сайту. Код виходу каже, що робити далі, а не лише «погано»:

  0  /api/health відповів 200 {ok: true}
  1  сервіс мовчить або каже, що зламана база, — у КОЖНІЙ спробі поспіль: перезапуск доречний
  2  сервіс відповідає й сам каже, що на диску немає місця ({disk: false}): перезапуск місця не додасть, а лише
     скине квоти в пам'яті й обірве живі відповіді — потрібна людина
  3  сайт здоровий, але юніти plainbud-* з репо не встановлені на хості довше за UNITS_DRIFT_GRACE_S (злите ≠ працює,
     15.12: таймер нагляду черги годинами не стояв наживо). Перезапуск не лікує — юніт падає, тривога тим самим каналом.
     pbt-site.service не рахується: ім'я тримає CRM. Без UNITS_DRIFT_GRACE_S перевірка вимкнена.

Спроб HEALTH_TRIES (типово 3), кожна до HEALTH_TIMEOUT_S (5 с), між ними HEALTH_PAUSE_S (5 с). До 12.12 вирішувала одна
проба. Вона ділить чергу з'єднань із трафіком, тож коротке перевантаження (усі потоки зайняті на кілька секунд) давало
перезапуск, а перезапуск скидав квоти — сторож підсилював перевантаження, яке мав лікувати.
"""
import json, os, sys, time, urllib.error, urllib.request
from pathlib import Path

URL = os.environ.get('HEALTH_URL', 'http://127.0.0.1:4180/api/health')
TRIES = int(os.environ.get('HEALTH_TRIES') or 3)
TIMEOUT_S = float(os.environ.get('HEALTH_TIMEOUT_S') or 5)
PAUSE_S = float(os.environ.get('HEALTH_PAUSE_S') or 5)


def probe():
    """'ok' | 'disk' (відповів: немає місця) | 'down' (мовчить, не JSON або зламана база) і короткий опис для журналу."""
    try:
        try:
            with urllib.request.urlopen(URL, timeout=TIMEOUT_S) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:                   # 503 з тілом — сервіс відповів, читаємо, на що скаржиться
            status, raw = e.code, e.read()
        checks = json.loads(raw)
        if status == 200 and checks.get('ok') is True:
            return 'ok', 'OK'
        return ('disk' if checks.get('disk') is False else 'down'), f'HTTP {status} db={checks.get("db")} disk={checks.get("disk")}'
    except Exception as e:  # noqa: BLE001 — будь-яка інша відмова = сервіс мовчить
        return 'down', type(e).__name__


def units_alarm():
    """Опис тривоги або None. Розбіжність рахує та сама функція, що й автодеплой; «відколи» — mtime його запису units_drift
    (запис змінюється лише зі зміною набору). Немає запису — автодеплой ще не бачив: вироку немає."""
    grace = os.environ.get('UNITS_DRIFT_GRACE_S')
    if not grace:
        return None
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    from local_autodeploy import units_drift
    checkout = Path(os.environ.get('UNITS_CHECKOUT') or here.parent)
    unit_dir = Path(os.environ.get('UNITS_DIR') or Path.home() / '.config' / 'systemd' / 'user')
    mark = Path(os.environ.get('UNITS_MARK') or Path.home() / '.local' / 'state' / 'pbt-site-deploy' / 'units_drift')
    drift = [u for u in units_drift(checkout, unit_dir) if u.startswith('plainbud-')]
    if not drift or not mark.exists():
        return None
    age = time.time() - mark.stat().st_mtime
    return f'юніти не встановлені {int(age)} с: {", ".join(drift)}' if age >= float(grace) else None


def main():
    verdict = 'down'
    for attempt in range(1, max(1, TRIES) + 1):
        verdict, why = probe()
        if verdict == 'ok':
            alarm = units_alarm()
            if alarm:
                print(f'health OK, але {alarm}', file=sys.stderr)
                return 3
            print('health OK')
            return 0
        print(f'health FAIL {attempt}/{TRIES}: {why}', file=sys.stderr)
        if attempt < TRIES:
            time.sleep(PAUSE_S)
    return 2 if verdict == 'disk' else 1


if __name__ == '__main__':
    sys.exit(main())
