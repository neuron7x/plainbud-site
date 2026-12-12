#!/usr/bin/env python3
"""Сторож здоров'я сайту. Код виходу каже, що робити далі, а не лише «погано»:

  0  /api/health відповів 200 {ok: true}
  1  сервіс мовчить або каже, що зламана база, — у КОЖНІЙ спробі поспіль: перезапуск доречний
  2  сервіс відповідає й сам каже, що на диску немає місця ({disk: false}): перезапуск місця не додасть, а лише
     скине квоти в пам'яті й обірве живі відповіді — потрібна людина

Спроб HEALTH_TRIES (типово 3), кожна до HEALTH_TIMEOUT_S (5 с), між ними HEALTH_PAUSE_S (5 с). До 12.12 вирішувала одна
проба. Вона ділить чергу з'єднань із трафіком, тож коротке перевантаження (усі потоки зайняті на кілька секунд) давало
перезапуск, а перезапуск скидав квоти — сторож підсилював перевантаження, яке мав лікувати.
"""
import json, os, sys, time, urllib.error, urllib.request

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


def main():
    verdict = 'down'
    for attempt in range(1, max(1, TRIES) + 1):
        verdict, why = probe()
        if verdict == 'ok':
            print('health OK')
            return 0
        print(f'health FAIL {attempt}/{TRIES}: {why}', file=sys.stderr)
        if attempt < TRIES:
            time.sleep(PAUSE_S)
    return 2 if verdict == 'disk' else 1


if __name__ == '__main__':
    sys.exit(main())
