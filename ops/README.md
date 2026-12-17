# Експлуатація

`make ops-install` запускають із живої копії `~/plainbud-site` за окремим дозволом власника; `ops/systemd/` — директиви збігаються з живими user-юнітами (звірено 11.12.2026; коментарі в репо — документація). Нові юніти — лише `plainbud-*`: `pbt-*` належить еталону живої CRM. User-юніти використовують цей робочий каталог. Інсталятор перевіряє робочі каталоги системи перед перезапуском, перезапускає `pbt-site.service` на 127.0.0.1:4180 і вмикає таймери після підтвердження активного сервісу. Сторож здоров’я запускається щохвилини, резервне копіювання бази двічі на добу.

Сторож здоров'я (`ops/health.py`) робить три спроби й перезапускає сервіс лише тоді, коли той мовчить або каже про
зламану базу в кожній із них (код 1). Брак місця на диску (код 2) перезапуском не лікується: сторож пише це в журнал
і сервіс не чіпає.

Сторож здоров'я не запускається, доки існує
`~/.local/state/pbt-power-guard/stopped.json`: це durable marker навмисної
батарейної зупинки PBT CRM. Після відновлення живлення power guard видаляє
marker, і наступний tick таймера автоматично повертає звичайний health-check.

Публічний доступ — за реверс-проксі з TLS (Caddy/nginx) або Tailscale Funnel; юніт виставляє `TRUST_PROXY=1`
(довіряти `X-Forwarded-*` лише від loopback). Канали доставки заявок — `config/env.template`.

Ліміт ідентичностей для захисту форми має два обмежені рівні: `RATE_IP_CAP`
(типово 8192) і `RATE_OVERFLOW_CAP` (типово 32768). Історія квот зберігається
до завершення її вікна, зокрема добового; коли обидва рівні заповнені,
запити нових ідентичностей отримують HTTP 429 до звільнення місця. Збільшення
цих значень підвищує верхню межу пам’яті процесу. Підбирати значення слід
за доступною пам’яттю і виміряним навантаженням; це не захист від усіх DoS.

Where the state lives is one rule for the server and every tool here (`ops/statepath.py`): state directory = `PBT_DATA_DIR`, else `<site>/data`; lead database = `LEAD_DB`, else `<state directory>/leads.db`. Without `--db`, `restore.py`, `outbox_health.py` and `readiness.py` act on that database.

A second server on the same `LEAD_DB` refuses to start (`single_process_guard`), and restore holds the same kernel lock; a second concurrent backup exits 2. Measured sandbox limits, readiness, drills and rollback: `docs/ASSURANCE.md`.

## Ремонт черги доставки

`ops/outbox_repair.py` (без `--apply` — лише звіт у лічильниках):

- `backfill --channel webhook [--after-id N]` — додає в чергу заявки, прийняті до того, як канал налаштували. Запускати
  після підключення CRM; чи слати туди старі заявки — рішення власника.
- `redrive --channel webhook` — повертає в чергу остаточні відмови (`failed`), наприклад після 401 від приймача під час
  його розгортання.

Сервер зупиняти не треба; повтор команди нічого не змінює.

## Строк зберігання заявок (B7)

Сайт — не сховище (рішення власника 17.12.2026). `python3 ops/retention.py` — звіт; `--apply` — виконати:
заявка, збереження якої CRM підтвердила квитанцією (`outbox.crm_ref` — `id` з тіла 2xx `{"ok":true,"id":N}`, CRM
відповідає лише після commit), і яку жоден канал не чекає, видаляється через 7 днів після `delivered_at` з надгробком
(`lead_tombstones`: id сайту, номер CRM, час — без персональних даних; `ops/restore_drill.py` не рахує їх розривом).
Голий 2xx без квитанції — лише транспорт: така заявка не видаляється, а впродовж `LEAD_RETENTION_DAYS` після доставки
щодня дошлеться ще раз (CRM ідемпотентна за id сайту й відповість квитанцією `new:false`); далі — вручну
`python3 ops/outbox_requeue.py --receipt --apply` (повтор з `attempts=1`, тож `new:false` стане квитанцією). Квитанція — лише точний `{"ok":true,"id":N,"new":bool}`; `new:false` на
першій спробі (чужа база, колізія dev/live) не приймається одразу — лише на повторі через добу (затримка, не бар'єр:
справжній захист від чужого тіла — 409 CRM на розбіжність); номер CRM, що вже трапився в іншої заявки чи в надгробку,
блокує видалення й дає WARN і код 3.
Недоставлені не видаляються ніколи (інваріант «заявка або в CRM, або на сайті» — `tests/test_lead_never_lost.py`);
старші за `LEAD_RETENTION_DAYS` (типово 30) — WARN і код 3 (юніт «failed»). `BEGIN IMMEDIATE`, `PRAGMA secure_delete=ON`.

## Продакшен (системний менеджер, Caddy, ACME)

`ops/deploy/deploy.py` — розгортання на Ubuntu 24.04 LTS, відкат, smoke (`ops/deploy/smoke.py`); юніти — `ops/systemd/system/`.
Без фактів власника (`PBT_DOMAIN`, `PBT_AUTHORIZED_SHA`) відмовляє з кодом 2. Процедура — `docs/DEPLOY_RUNBOOK.md`.
