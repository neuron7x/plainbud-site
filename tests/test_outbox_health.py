"""Нагляд черги доставки заявок (ops/outbox_health.py, таймер plainbud-outbox-health): failed > 0 або pending старіше
межі → rc ≠ 0 (юніт лишається failed = тривога). Інакше канал заявок падав би мовчки (К0, 15.12)."""
import sqlite3
import subprocess
import sys
from pathlib import Path

from test_leads import LEAD, srv  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


def _health(db, *extra, max_failed=0, max_pending_age_s=3600):
    p = subprocess.run([sys.executable, str(ROOT / 'ops' / 'outbox_health.py'), '--db', str(db),
                        '--max-pending-age-s', str(max_pending_age_s), '--max-failed', str(max_failed), *extra],
                       capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout


def test_failed_delivery_raises_the_alarm_and_clean_queue_is_ok(srv):  # noqa: F811
    s = srv(LEAD_WEBHOOK_URL='http://127.0.0.1:1/x', LEAD_WEBHOOK_SECRET='x' * 16, DELIVERY_WORKER='0')
    assert s.post(LEAD, 'k-health-000001')[0] == 201                         # заявка → рядок outbox (pending, свіжий)
    rc, out = _health(s.db)
    assert rc == 0 and '"ok": true' in out, out                             # чисто: pending свіжий, failed 0 → тихо
    con = sqlite3.connect(s.db); con.execute("UPDATE outbox SET status='failed'"); con.commit(); con.close()
    rc, out = _health(s.db)
    assert rc != 0 and '"ok": false' in out and '"failed": 1' in out, (rc, out)   # failed=1 → тривога (rc≠0)


def test_pending_older_than_the_limit_raises_the_alarm(srv):  # noqa: F811
    s = srv(LEAD_WEBHOOK_URL='http://127.0.0.1:1/x', LEAD_WEBHOOK_SECRET='x' * 16, DELIVERY_WORKER='0')
    assert s.post(LEAD, 'k-health-000002')[0] == 201
    con = sqlite3.connect(s.db); con.execute("UPDATE leads SET created = created - 7200"); con.commit(); con.close()
    rc, _ = _health(s.db, max_pending_age_s=3600)                            # pending 2 год > 1 год → тривога
    assert rc != 0


def test_lead_accepted_without_a_webhook_row_raises_the_alarm(srv):  # noqa: F811
    """Ops-аудит 18.12: env-файл вебхука зник (EnvironmentFile=-…) → заявка з outbox=local, клієнт отримав 201, а в CRM
    вона не піде ніколи. Ні pending, ні failed її не бачать; --require-webhook — бачить одразу."""
    s = srv(DELIVERY_WORKER='0')                                                # вебхук не налаштовано
    assert s.post(LEAD, 'k-health-000003')[0] == 201
    rc, out = _health(s.db, '--require-webhook')
    assert rc == 1 and '"leads_without_webhook": 1' in out and '"ok": false' in out, (rc, out)
    rc, out = _health(s.db)                                                     # без вимоги — лише число в звіті
    assert rc == 0 and '"leads_without_webhook": 1' in out, (rc, out)


def test_lead_with_a_webhook_row_satisfies_the_requirement(srv):  # noqa: F811
    s = srv(LEAD_WEBHOOK_URL='http://127.0.0.1:1/x', LEAD_WEBHOOK_SECRET='x' * 16, DELIVERY_WORKER='0')
    assert s.post(LEAD, 'k-health-000004')[0] == 201
    rc, out = _health(s.db, '--require-webhook')
    assert rc == 0 and '"leads_without_webhook": 0' in out, (rc, out)


def test_live_units_require_the_webhook():
    for unit in ('ops/systemd/plainbud-outbox-health.service', 'ops/systemd/system/pbt-site-outbox-health.service'):
        assert '--require-webhook' in (ROOT / unit).read_text(encoding='utf-8'), unit


def test_required_webhook_on_a_schema_without_channels_is_unknown_not_ok(tmp_path):
    db = tmp_path / 'leads.db'
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE leads(id INTEGER PRIMARY KEY, created TEXT);"
                      "CREATE TABLE outbox(id INTEGER PRIMARY KEY, lead_id INTEGER, status TEXT, next_at REAL);")
    con.close()
    rc, out = _health(db, '--require-webhook')
    assert rc == 2 and 'webhook_routing_unavailable' in out, (rc, out)
