# Розгортання в продакшен — runbook

Стан: **PRODUCTION HOLD** (`docs/PRODUCTION_HOLD.md`). Цей документ не знімає HOLD; він робить запуск після рішень
власника однією перевіреною процедурою. Секретів тут немає й не буде.

Ціль: чистий VPS з Ubuntu 24.04 LTS (кандидат — Hetzner або подібний; хост не обрано), системний менеджер
(R3), Caddy з автоматичним ACME (B4), сервіс на `127.0.0.1:4180`.

## 1. Матриця готовності

| Вимога | Є в коді | Бракує | Хто закриває |
|---|---|---|---|
| Окрема ідентичність, ізоляція ФС (R3, NET-08) | `ops/systemd/system/pbt-site.service`: DynamicUser `pbt-site`, ProtectSystem=strict, лише StateDirectory на запис; exposure 1.1 | `sandbox_probe.py --manager system` на цільовому хості | агент — зроблено; оператор — проба на хості |
| Ідемпотентне розгортання | `ops/deploy/deploy.py install` | — | агент — зроблено |
| TLS, домен, проксі (B4) | `ops/deploy/Caddyfile.template`, перевірка домену fail-closed | домен, DNS A/AAAA, відкриті 80/443 | **власник** |
| Дозвіл на SHA (D1) | `PBT_AUTHORIZED_SHA` у `deploy.env`; install без збігу → код 2 | запис дозволу | **власник** |
| Заголовки безпеки без дублів | застосунок ставить усі (`SEC_HEADERS`, HSTS 2 роки + `includeSubDomains` з main, аудит 2); Caddy — жодного, лише прибирає `Server` | власник має знати: `includeSubDomains` вимагає HTTPS на кожному піддомені домену | агент — зроблено; власник — підтвердити щодо піддоменів |
| Бекап | `pbt-site-backup.timer` 03:00/15:00, 14 знімків | копія поза хостом (R1) | **власник** (провайдер) |
| Строк зберігання (B7) | `pbt-site-retention.timer` 04:30, `LEAD_RETENTION_DAYS=30` | юридичне оформлення політики | власник + юрист |
| Ротація журналів | logrotate `server.log` (тиждень × 5, ≤ 50 МБ), journald ≤ 500 МБ / 1 міс | — | агент — зроблено |
| Відкат ≤ 5 хв | `deploy.py rollback`, автоматичний відкат при збої health/smoke | — | агент — зроблено |
| Перевірка процедури | `.github/workflows/deploy-e2e.yml` (чистий Ubuntu 24.04, systemd) | — | агент — зроблено |
| Карта на сервері | юніт `plainbud-geo.service` (ставить `deploy.py`), дані — `python3 ops/geo/install.py --system` від root після install; без даних карта відповідає 503, сайт працює | реліз `geo-*` на хості | агент — за дозволом D1 |
| Smoke | `ops/deploy/smoke.py` | robots.txt / sitemap.xml: з доменом smoke їх вимагає, а файлів ще немає | агент — після B4 (генератор із `business.json`) |
| Канал доставки (B3) | outbox + HMAC; smoke відмовляє в тестовій заявці, якщо канал налаштовано | канал, секрет, авторизований живий тест | **власник** |
| Відновлення на іншому хості (R2) | `ops/restore_drill.py` | RPO/RTO, другий хост | власник + оператор |
| SLO (S1) | `/api/health`, сторож щохвилини | прийнятий SLO до вимірювання | **власник** |
| Брандмауер, SSH (CIS 3.x, 5.x) | — | порт SSH, ключі, ufw — факти хоста | оператор (кроки нижче) |

## 2. Що дає власник (передумови)

1. Хост: Ubuntu 24.04 LTS, root-доступ по SSH-ключу, публічна IPv4 (і IPv6, якщо є).
2. Домен (B4) і DNS-записи A/AAAA на хост. Порти 80 і 443 відкриті з інтернету (ACME HTTP-01 / TLS-ALPN-01).
3. Дозвіл D1: повний 40-символьний SHA з `main`.
4. Необов'язково: адреса для ACME-акаунта.
5. Пізніше (B3): канал доставки і секрети — лише у файл `/etc/pbt-site/env` на хості, ніколи в репозиторій.

Файл фактів `/etc/pbt-site/deploy.env` (власність root, режим 0600):

```sh
PBT_DOMAIN=            # B4, наприклад піддомен власника; порожнє → відмова
PBT_AUTHORIZED_SHA=    # D1, 40 hex
PBT_ACME_EMAIL=        # необов'язково
PBT_AUTODEPLOY=        # green-main — постійний дозвіл D1: таймер pbt-site-autodeploy (5 хв) розгортає кожен SHA main
                       # із зеленими обов'язковими перевірками (ті самі ворота, що на ноутбуці); порожньо — лише вручну
```

`deploy.py check` повертає код 2 і називає кожен відсутній факт, доки файл не заповнено.

## 3. Кроки

```sh
# на хості, від root
apt-get update && apt-get install -y git python3
git clone https://github.com/neuron7x/plainbud-site.git /root/plainbud-site
cd /root/plainbud-site && git checkout --detach "$PBT_AUTHORIZED_SHA"
install -d -m 0700 /etc/pbt-site && install -m 0600 /dev/null /etc/pbt-site/deploy.env   # заповнює власник
python3 ops/deploy/deploy.py check                    # 0 — факти є
python3 ops/deploy/deploy.py bootstrap                # apt: python3 caddy logrotate sqlite3 git unattended-upgrades
python3 ops/deploy/deploy.py install --sha "$PBT_AUTHORIZED_SHA"
```

`install` робить: отримує SHA у дзеркало `/opt/pbt-site/repo.git`; розпаковує `git archive` у
`/opt/pbt-site/releases/<sha>` (root, лише читання); записує юніти, Caddyfile, logrotate, journald з **цього**
релізу (лише якщо вміст змінився); створює `/etc/pbt-site/env` з `config/env.template`, якщо файла немає
(існуючий не чіпає); робить знімок бази; атомарно перемикає `/opt/pbt-site/current`; перезапускає сервіс;
чекає `/api/health` до 30 с; запускає smoke під ідентичністю сервісу. Повторний запуск з тим самим SHA
нічого не пише й нічого не перезапускає.

Після того як DNS вказує на хост і Caddy отримав сертифікат:

```sh
python3 /opt/pbt-site/current/ops/deploy/smoke.py --public-url "https://$PBT_DOMAIN"
systemd-analyze security pbt-site.service             # мета ≤ 2.0
python3 /opt/pbt-site/current/ops/sandbox_probe.py --manager system   # R3: межі ізоляції на цьому ядрі
```

Брандмауер (CIS Ubuntu 24.04, розділ ufw) — оператор, з фактичним портом SSH:

```sh
ufw default deny incoming && ufw allow <ssh-порт>/tcp && ufw allow 80/tcp && ufw allow 443/tcp && ufw allow 443/udp && ufw enable
```

Порт 4180 слухає лише loopback (`HOST=127.0.0.1` у шаблоні); у ufw його не відкривати.

### 3а. Канали заявки на VPS (перевірено в коді 16.12)

- **CRM.** Сайт шле вебхук лише на `https://…` або loopback (`server/outbox.py`, `_safe_outbound_url`; інакше — відмова
  старту). CRM на іншій машині → HTTPS-адреса CRM у `LEAD_WEBHOOK_URL` + той самий `LEAD_WEBHOOK_SECRET`, що в CRM.
  CRM на ноутбуці власника без публічної адреси → VPS і ноутбук в одному tailnet, на ноутбуці
  `tailscale serve --bg --https=443 http://127.0.0.1:8030` → `LEAD_WEBHOOK_URL=https://<ноутбук>.<tailnet>.ts.net/api/v1/site/leads`
  (HTTPS із сертифікатом Tailscale, доступ лише з tailnet; у tailnet мають бути ввімкнені MagicDNS і HTTPS). Недоступна CRM не губить заявку: outbox повторює до 20 разів
  (30 с · 2ⁿ, стеля 6 год — ≈ 2,5 доби), заявка лежить у SQLite на VPS.
- **Telegram.** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` у `/etc/pbt-site/env`. Типово — «нова заявка №, вид» без даних
  клієнта (політика конфіденційності); повний текст (`TELEGRAM_DETAIL=full`) — лише після доповнення політики.
- **Збій.** Сторож здоров'я впав → перезапуск і сигнал власнику в Telegram (`ops/alert.py`, раз на 30 хв, без даних
  клієнтів). Заявка чекає доставки в CRM > 1 год, є остаточно невдала доставка або стан невідомий → таймер
  `pbt-site-outbox-health` (15 хв) → сигнал «заявки не доходять до CRM» (outbox повторює ≈ 62,5 год, далі — втрата). Повну відмову хоста (VPS вимкнено, мережа) зсередини не видно — потрібен зовнішній монітор доступності
  публічної адреси (рішення власника; він бачить лише URL, без даних клієнтів).
- **Перевірка каналу (B3).** Одна контрольна заявка через форму сайту за погодженням із CRM; `outbox` → `delivered`.
  Перший прохід — 16.12.2026 11:29 (ноутбук): site id=1 → CRM site_lead id=1, attempts=1, ≈100 мс.

### 3б. Перемикання DNS і рішення Go / No-Go (PRR)

1. За добу (або щойно домен куплено): у панелі реєстратора — A-запис `<домен>` → IPv4 VPS (і AAAA → IPv6, лише якщо VPS
   його має), для `www` — той самий A (тоді `PBT_WWW_REDIRECT=1` у `deploy.env`), **TTL 300 с** на час перемикання;
   CAA `0 issue "letsencrypt.org"` (сертифікат випускає лише Let's Encrypt — той, що бере Caddy).
2. `deploy.py install` (або автодеплой) → Caddy сам отримує сертифікат, щойно DNS вказує на хост (порти 80/443 відкриті).
3. З будь-якої машини: `python3 ops/deploy/cutover_check.py --domain <домен> --ip <IPv4> [--ip <IPv6>] --www`.
   **GO** (код 0) — лише коли пройдено все: DNS лише на наш хост, ланцюг TLS і ≥ 30 днів сертифіката (SAN з www),
   HTTP→HTTPS 301/308, HSTS ≥ 1 рік, `/api/health` 200, заголовки безпеки, `/api/lead` досяжний (GET → 405, заявка
   не створюється), canonical `https://<домен>/`, www → домен зі шляхом. Будь-яка вада — **NO-GO**: відкат за розділом 5.
4. Після GO: `config/business.json` `url` = `https://<домен>` → `tools/contacts_build.py --write` (canonical, og:url,
   robots.txt з Sitemap, sitemap.xml) — окремим PR; TTL повернути до 3600 с.

## 4. Перевірки

| Що | Команда | Очікування |
|---|---|---|
| Факти | `deploy.py check` | код 0 |
| Сервіс | `systemctl is-active pbt-site.service` | `active` |
| Таймери | `systemctl list-timers 'pbt-site-*'` | backup, retention, health, autodeploy |
| Автодеплой | `systemctl start pbt-site-autodeploy.service; journalctl -u pbt-site-autodeploy -n 5` | `follow: … уже активний` або `deploy OK` |
| Здоров'я | `curl -fsS http://127.0.0.1:4180/api/health` | `{"ok": true, "db": true, "disk": true}` |
| Smoke | `smoke.py` (+ `--public-url`) | `"smoke": "PASS"` |
| Стан релізу | `deploy.py status` | current, previous_ok, журнал |
| Ізоляція | `systemd-analyze security pbt-site.service` | ≤ 2.0 |

## 5. Відкат (ціль ≤ 5 хв, Google SRE: rollback першим, діагноз потім)

```sh
python3 /opt/pbt-site/current/ops/deploy/deploy.py rollback            # попередній успішний реліз
python3 /opt/pbt-site/current/ops/deploy/deploy.py rollback --to <sha> # названий, лише якщо він уже був успішним тут
```

Відкат перемикає symlink, повертає юніти й Caddyfile того релізу, перезапускає сервіс, чекає `/api/health`,
запускає smoke і друкує час. Більше 300 с → код 1 (`rollback SLOW`). Збій health/smoke під час `install`
запускає відкат автоматично.

Дані: міграції схеми адитивні (`server/store.py`, `migrate`), старий код читає нову схему [оцінка: перевірено
лише читанням коду]. Перед кожним перемиканням `install` робить знімок (`pbt-site-backup.service`). Відновлення
бази з нього — окрема процедура `ops/restore.py` (зупинений сервіс, `--log /var/lib/private/pbt-site/server.log`;
якщо поточний журнал ще без `lead stored id=N` після ротації — `--log …/server.log.1` або `--min-seq N`).

## 6. Інциденти

| Симптом | Перше | Далі |
|---|---|---|
| `/api/health` 503 `db:false` | `journalctl -u pbt-site -n 200`; `ls -l /var/lib/private/pbt-site` | місце на диску; цілісність бази: `sqlite3 … 'PRAGMA integrity_check'` на копії; відкат релізу, якщо почалось після install |
| `disk:false` | `df -h /var/lib` | `journalctl --vacuum-size=200M`; знімки в `backups/` (`BACKUP_KEEP`) |
| Сторож пише `health FAIL …` і не перезапускає | код 2: немає місця (`disk=False`) — `df -h /var/lib` | звільнити місце; перезапуск не потрібен |
| Сторож перезапускає сервіс щохвилини | `systemctl status pbt-site-health pbt-site-restart` | відкат на попередній SHA |
| Немає TLS / помилка сертифіката | `journalctl -u caddy -n 200` | DNS A/AAAA, порти 80/443, ліміти ACME CA |
| Заявки не доходять (після B3) | `python3 ops/outbox_health.py` під ідентичністю сервісу | `ops/readiness.py`; канал і секрет у `/etc/pbt-site/env` |
| Підозра на витік секрету | змінити секрет у джерелі, потім у `/etc/pbt-site/env`; `systemctl restart pbt-site` | журнали не містять секретів і сирих IP (`server/app.py`, `log_message`) |

Команди під ідентичністю сервісу (доступ до бази без зміни власника файлів):

```sh
systemd-run --wait --pipe --collect -p DynamicUser=yes -p User=pbt-site -p Group=pbt-site \
  -p StateDirectory=pbt-site -p EnvironmentFile=-/etc/pbt-site/env \
  -p Environment=PBT_DATA_DIR=/var/lib/pbt-site -p Environment=LEAD_DB=/var/lib/pbt-site/leads.db \
  -p WorkingDirectory=/opt/pbt-site/current /usr/bin/python3 ops/outbox_health.py
```

## 7. Виміряно

Умови: Ubuntu 24.04.4 LTS, systemd 255.4, `systemd-analyze security --offline=true`:
`pbt-site.service` 1.1, `pbt-site-backup` 0.2, `pbt-site-retention` 0.2, `pbt-site-health` 0.9,
`pbt-site-restart` 0.7 (тест `tests/test_deploy_procedure.py`, поріг ≤ 2.0).

Повний прогін процедури — `.github/workflows/deploy-e2e.yml` на раннері GitHub `ubuntu-24.04` (Ubuntu 24.04.5,
systemd 255.4, systemd PID 1, Caddy 2.6.2 з архіву Ubuntu), прогін 48298064142 на `73e23e0`:
fail-closed без фактів і при розбіжності D1 — код 2, `/opt/pbt-site` не створено; install 1.8 с, smoke PASS
(health, один CSP, HSTS 63072000, seo, заявка 201 → SQLite → видалена); повтор — «без змін», той самий MainPID;
онлайн `systemd-analyze security`: 1.1 / 0.2 / 0.2 / 0.9 / 0.7; `sandbox_probe --manager system` — усі 7 меж
утримано; 4180 лише на 127.0.0.1; `caddy validate` OK, HTTP → 308 https; backup OK, retention 30 дн. OK;
оновлення на наступний SHA і відкат — 1.3 с (бюджет 300 с). Не виміряно: справжній ACME-сертифікат і
`smoke.py --public-url` — потребують домену власника (B4).

## 8. Першоджерела

- NIST SP 800-218 SSDF v1.1: PO.5 (безпечне середовище), PS.2/PS.3 (цілісність і архівування релізу — SHA, D1),
  PW.9 (безпечні налаштування за замовчуванням — fail-closed), RV.1/RV.2 (реакція на вразливості — відкат).
- OWASP ASVS 5.0.0: V3.4.1 (HSTS ≥ 1 рік; includeSubDomains з L2), V3.4.3 (CSP), V12 (TLS), V13 (конфігурація,
  секрети поза кодом), V16 (журнали без чутливих даних).
- CIS Ubuntu Linux 24.04 LTS Benchmark: journald (розділ журналювання), ufw (мережа), unattended-upgrades,
  мінімум сервісів.
- Mozilla Server Side TLS, ssl-config guidelines 6.0, профіль intermediate: TLS 1.2 + 1.3, ECDHE AEAD,
  hsts_min_age 63072000.
- Google SRE Book, гл. 4 (SLO) і гл. 8 (Release Engineering: відтворювані релізи, швидкий відкат);
  SRE Workbook, гл. «Canarying Releases».
- systemd.exec(5), systemd-analyze(1) `security`; Caddy docs: `reverse_proxy` (X-Forwarded-* від недовірених
  клієнтів ігноруються), automatic HTTPS.
