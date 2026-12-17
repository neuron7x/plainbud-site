# Запуск у прод — ранок після покупки домену й VPS

Одна команда з ноутбука власника: `ops/deploy/launch.sh`. Повний регламент і відкат — `docs/DEPLOY_RUNBOOK.md`.

## Що потрібно на вході

| Що | Вимога | Як перевіряє скрипт |
|---|---|---|
| Домен | куплено; A-запис `<домен>` і `www.<домен>` → IPv4 VPS, TTL 300 | `getent ahostsv4` до 30 хв, інакше вада «DNS» |
| VPS | Ubuntu 24.04, ≥ 2 ГБ RAM (≥ 1,9 ГБ видно ОС), ≥ 10 ГБ вільного диска, відкриті 22/80/443 | крок 2: `/etc/os-release`, `/proc/meminfo`, `df` |
| Доступ | root по SSH-ключу (пароль не потрібен і буде вимкнений) | крок 2 (`BatchMode`); `harden.sh` відмовляє без ключа в `authorized_keys` |
| Секрети | файл 0600, напр. `~/.config/plainbud-site/launch.env`: `LEAD_WEBHOOK_SECRET=…` (дає CRM, не в чат), за бажанням `TELEGRAM_BOT_TOKEN=…`, `TELEGRAM_CHAT_ID=…` | крок 0: права 600 і наявність секрету |

DNS у панелі реєстратора: `A @ <IPv4>`, `A www <IPv4>` (AAAA — лише якщо VPS має IPv6), TTL 300; CAA `0 issue "letsencrypt.org"`.
Перевірка поширення вручну: `getent ahostsv4 <домен>` і `getent ahostsv4 www.<домен>` → обидва дають IPv4 VPS.

## Канал сайт ↔ CRM через приватну мережу (рекомендовано CRM, 16.12)

- VPS приєднується до tailnet: `--tailscale-key <файл 0600>` (ключ авторизації видає PI; лише файлом, на VPS знищується
  `shred`); вебхук заявок — на tailnet-ім'я CRM: `--webhook https://<tailnet-ім'я CRM>/api/v1/site/leads`; logistics/v1 —
  CRM перемикає `PBT_SITE_LOGISTICS_URL` на сайт після GO, секрет `LOGISTICS_SECRET` — у тому ж файлі секретів.
- Перевірка (крок 3а): з VPS `curl` вебхука CRM дає HTTP-відповідь (без підпису — очікувано 4xx), не 000.
- Доступу до вебхука CRM ззовні tailnet бути не повинно — це налаштування CRM (`tailscale serve` замість Funnel для цього
  шляху); перевіряє CRM. Funnel для людей не чіпаємо. `tailscale up --auth-key=file:…` [не перевірено на версії VPS].
- Без `--tailscale-key` — вебхук через Funnel `https://pbt.taile5d24a.ts.net` (працює сьогодні).

## Тривога доставки заявок

Таймер `pbt-site-outbox-alert` (5 хв, `ops/outbox_alert.py`): недоставлених заявок > 0 довше 15 хв → Telegram власнику з
кількістю; повтор не частіше разу на годину; стало 0 → одне коротке «доставлено». Лише агрегати, без даних клієнтів;
без `TELEGRAM_*` у секретах — мовчить. Тест із фейковим токеном — `tests/test_ops_alert.py`.

## Команда

```sh
ops/deploy/launch.sh --domain plainbud.com.ua --ip <IPv4> --secrets ~/.config/plainbud-site/launch.env \
  [--tailscale-key ~/.config/plainbud-site/tskey --webhook https://<tailnet-ім'я CRM>/api/v1/site/leads]
```

## Кроки й перевірки

| # | Крок | Вимірювана перевірка | Час [оцінка] |
|---|---|---|---|
| 1 | DNS | `<домен>` і `www` резолвляться рівно в IPv4 VPS | 0–30 хв (реєстратор/TTL) |
| 2 | VPS | Ubuntu 24.04, RAM ≥ 1900 МБ, диск ≥ 10 ГБ, root по ключу | < 1 хв |
| 3 | Код + загартування | `harden.sh`: `sshd -T` → passwordauthentication no, permitrootlogin without-password; ufw active, deny incoming, ALLOW 22/80/443; `fail2ban-client status sshd`; `APT::Periodic::Unattended-Upgrade "1"` | 2–3 хв |
| 4 | Факти й секрети | `deploy.py check` = 0; `/etc/pbt-site/env` 0600: `LEAD_WEBHOOK_URL=https://pbt.taile5d24a.ts.net/api/v1/site/leads`, секрет — лише з файлу, файл секретів знищено (`shred`) | < 1 хв |
| 5 | Розгортання | `deploy.py install`: health ≤ 30 с, smoke PASS; збій → автовідкат | 2–4 хв |
| 6 | Відкат перевірено | install попереднього SHA → install поточного → `rollback --to` попереднього (≤ 300 с) → install поточного; `deploy.py status` | 2–3 хв |
| 7 | Карта | `ops/geo/install.py --system` (≈ 2,2 ГБ з релізу `geo-*`) | 5–10 хв |
| 8 | Рішення | `cutover_check.py` → **GO** (DNS, TLS ≥ 30 днів + SAN з www, HTTP→HTTPS, HSTS, health, заголовки, `/api/lead` 405, canonical, www → домен) | 1–10 хв (видача сертифіката) |

Разом: **≈ 15–25 хв** без очікування DNS; з DNS — до ≈ 55 хв [оцінка].

## Після GO (окремо)

1. `config/business.json` → `"url": "https://<домен>"`, `tools/contacts_build.py --write`, `tools/data_build.py --write`,
   `tools/asset_version.py --write` — один PR (canonical, og:url, sitemap, robots; тести вже залежать від стану url).
   Крок 8 скрипта пропускає лише `canonical` (`--skip canonical`, видно у висновку як «ПРОПУЩЕНО»); після злиття PR і
   автодеплою (≤ 5 хв) — повний `cutover_check.py --domain … --ip … --www` без пропусків → **GO**.
2. Секрет `UPTIME_URL=https://<домен>/` у репозиторії → зовнішній монітор `uptime.yml` кожні 15 хв.
3. Контрольна заявка через форму — лише за погодженням із CRM; `ops/outbox_health.py` → delivered.
4. Сигнал CRM: «сайт GO» — перемкнути `PBT_SITE_LOGISTICS_URL` і зняти Funnel :10000 з ноутбука.
