"""Де лежить стан сайту — одне правило для всіх інструментів експлуатації.

    каталог стану = PBT_DATA_DIR, інакше <сайт>/data
    база заявок   = LEAD_DB, інакше <каталог стану>/leads.db

Те саме правило має сервер (server/app.py: DATA, DB); їхню згоду тримає tests/test_ops_state_path.py. До 12.12 правило
було переписане в кожному інструменті, і три з шести (restore, outbox_health, readiness) не знали про PBT_DATA_DIR:
на живій копії, де задано лише PBT_DATA_DIR, вони дивились у <сайт>/data/leads.db — не в живу базу.
Читати ці дві змінні деінде в ops/ не можна — лише через state_dir() і lead_db().
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def state_dir(environ=None):
    environ = os.environ if environ is None else environ
    return Path(environ.get('PBT_DATA_DIR') or ROOT / 'data')


def lead_db(environ=None):
    environ = os.environ if environ is None else environ
    return Path(environ.get('LEAD_DB') or state_dir(environ) / 'leads.db')
