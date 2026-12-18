# Карта репозиторію — читати першою

Для агента, що бачить репозиторій уперше. Тут — де що лежить, як тече запит, де стан, що працює наживо і як перевірити
зміну. Правила й межі — `AGENTS.md`; гарантії та їхні докази — `docs/CANON.md`. Карту тримає `tests/test_agent_map.py`:
кожен названий шлях існує, кожен файл із перелічених тек названий тут, довжина — до 220 рядків. Новий файл у цих теках
без рядка в карті — червоний тест.

## 1. Що це

Публічний сайт ТОВ «ПЛЕЙНБУД» (оренда спецтехніки, матеріали, перевезення тралом). Мета — заявка від клієнта.
Один процес Python stdlib, статика без фреймворку, SQLite. Сайт самодостатній; CRM — окремий приватний репозиторій,
зв'язок із нею — лише вебхук заявки (контракт у `AGENTS.md` §1, не змінювати без власника).

## 2. Каталоги

| Тека | Що там |
|---|---|
| `server/` | HTTP-процес і його модулі (розділ 3) |
| `web/` | Статика: `web/index.html`, `web/404.html`, `web/karta/index.html`, `web/ukryttia/index.html` (укриття ПМУ-10, `docs/UKRYTTIA.md`), `web/css/`, `web/js/`, `web/fonts/`, `web/media/`, `web/vendor/` |
| `config/` | Дані бізнесу й реєстри гейтів (розділ 8); `config/env.template` — змінні оточення |
| `content/`, `data/` | Тексти інтерфейсу й каталог техніки — джерела для `web/js/data.js` |
| `ops/` | Експлуатація: юніти, деплой, бекап, геодані (розділ 4) |
| `tools/` | Генератори, гейти, докази (розділ 5) |
| `tests/` | pytest (`tests/test_*.py`), Node-тести чистих ядер (`tests/*.test.cjs`), `tests/conftest.py`; розділ укриття — `tests/ukryttia_claims.py`, еталон `tests/ukryttia_golden.json`, корпус атак `tests/ukryttia_evasions.json` (`docs/UKRYTTIA.md` §2) |
| `integrations/crm/` | Клієнт CRM для API сайту — копіюється в CRM як є: `integrations/crm/logistics_client.py` (`docs/geo/CRM_LOGISTICS_API.md`, `docs/geo/CRM_LEADS_API.md` (leads/v1, вимкнено перемикачами до сигналу CRM)) |
| `assurance/` | Зобов'язання й доказова справа: `assurance/ledger.json`, `assurance/case.json` |
| `docs/` | Документи; статус кожного — розділ 12 |
| `artifacts/` | Відстежувані знімки аудиту дизайну + тимчасові звіти гейтів. **`make clean` стирає теку цілком** |
| `.github/workflows/` | CI (розділ 9) |

## 3. Сервер і фронтенд

| Файл | Відповідальність |
|---|---|
| `server/app.py` | HTTP-кадрування й дедлайни, статика, медіа Range, `/api/lead`, `/api/assist`, `/api/geo/*`, `/api/health`, шлях бази й порядок старту (лок, потім міграція). Стан процесу — тут, у `server/ratelimit.py`, `server/outbox.py` і `server/store.py` |
| `server/ratelimit.py` | Квоти на ідентичність клієнта (IPv6 — /64): два обмежені яруси й агрегат мережі; стан у пам'яті процесу, RATE_* — з оточення після `load_env()` |
| `server/httpio.py` | Ввід-вивід HTTP без стану: читач сокета з абсолютним дедлайном заголовків і тіла, `PerClient`, тіло 206 з дедлайном (`_Slice`), версія вмісту статики; межі MEDIA_*/CONN_*/GEO_* і екземпляри лічильників — у `server/app.py` |
| `server/outbox.py` | Сталий outbox: канали, одна спроба (`send`), пакет із повторами (`deliver_due`), воркер і його пульс; DELIVERY_* — з оточення після `load_env()`; сховище й бренд передає `server/app.py`; тести підміняють імена в `app._outbox` |
| `server/media_origin.py`, `config/media.json` | Звідки сторінка бере кліпи: свій сервер (типово; немає файла — те саме) або сховище на піддомені власного домену (Cloudflare R2): бази `origin/v/<хеш набору>/video|cine/` у `data.js` і рівно цей origin у CSP `media-src`/`img-src`; хибний конфіг — збірка й сервер відмовляють |
| `server/store.py` | Сховище: з'єднання SQLite з обов'язковими PRAGMA (`db`), адитивна міграція і її фоновий повтор, лок «один процес на базу»; шлях DB передає `server/app.py`; тести підміняють міграцію в `app._store` |
| `server/domain.py` | Чиста валідація заявки: словники й межі довжин контракту з CRM |
| `server/assistant.py` | Асистент заявок: правила + необов'язковий LLM (`docs/ASSISTANT.md`) |
| `server/geo.py`, `server/geodesy.py` | Фасад карти: валідація, запити до рушія, файли геоданих; геодезія WGS84 |
| `server/logistics_api.py` | `POST /api/v1/logistics/assess` для CRM: підпис HMAC, вхід, склад відповіді; без `LOGISTICS_SECRET` — 404 |
| `server/logistics.py` | Python-порт ядер осей, плати й відсіву мостів (для CRM і серверного API) — тримається золотими векторами `tests/contracts/logistics_vectors.json`, які дає `tools/logistics_vectors.mjs` з ядер JS |
| `server/delivery_transport.py` | Одна спроба доставки в дочірньому процесі з абсолютним дедлайном; секрет — через stdin |
| `web/js/site.js`, `web/js/dom.js`, `web/js/physics.js`, `web/js/clock.js`, `web/js/blueprint.js`, `web/js/cine.js`, `web/js/assistant.js` | Головна сторінка: форма заявки, рух, креслення, відео, асистент |
| `web/js/data.js` | **Згенерований** (розділ 7) |
| `web/js/karta.js`, `web/js/karta-style.js` | Сторінка карти: DOM і стиль MapLibre |
| `web/js/karta-norms.mjs`, `web/js/karta-road.mjs`, `web/js/karta-travel.mjs`, `web/js/karta-bridge.mjs`, `web/js/karta-sheet.mjs`, `web/js/karta-axles.mjs` | Чисті ядра карти без DOM: норми габаритів, теги дороги, час і зона. Взірець: логіка в ядрі з Node-тестом, DOM-файл тонкий |
| `web/js/quote.js` | Ядро оцінки вартості; сторінки його не вантажать (`docs/QUOTE_PILOT.md`) |

**Потік заявки:** форма або асистент → `POST /api/lead` → `server/domain.py` → рядок `leads` і рядки `outbox` в одній
транзакції SQLite → відповідь 201 → воркер у тому ж процесі → `server/delivery_transport.py` → вебхук CRM (HMAC) або
Telegram. Заявка збережена до доставки; збій каналу не губить її.

**Потік карти:** `web/karta/index.html` → `/api/geo/locate|route|iso|search|meta` → `server/geo.py` → локальний рушій
`ops/geo/engine.py` (Valhalla, 127.0.0.1:4181) і файли геоданих; тайли — `/geo/ukraine.pmtiles` діапазонами.
Канон карти — `docs/geo/SPEC.md`, норми габаритів — `docs/geo/NORMS.md`, перешкоди й межі даних — `docs/geo/OBSTACLES.md`.

## 4. Експлуатація

| Файл | Що робить |
|---|---|
| `ops/README.md`, `ops/install.sh` | User-юніти живої копії: встановлення й оновлення |
| `ops/statepath.py` | Де лежить стан: каталог `PBT_DATA_DIR` і база `LEAD_DB` — одне правило для всіх інструментів `ops/` |
| `ops/outbox_repair.py` | Ремонт черги доставки: дозаповнення заявок, прийнятих до підключення каналу, і повтор остаточних відмов (без `--apply` — лише звіт) |
| `ops/outbox_requeue.py` | Ручне повернення застряглих заявок у чергу: `failed` → `pending` (скидає attempts, `next_at`=зараз); рядок не видаляється; без `--apply` — сухий хід |
| `ops/systemd/` | Юніти живої копії (`systemd --user`); `ops/systemd/system/` — кандидат для окремого сервера |
| `ops/local_autodeploy.py` | **Автодеплой**: кожні 5 хв викочує `main`, на якому весь CI зелений (розділ 6) |
| `ops/public_probe.py`, `ops/systemd/plainbud-public-probe.service`, `ops/systemd/plainbud-public-probe.timer` | **Проба публічної адреси з хоста** кожні 5 хв (критерій `ops/uptime_probe.py`); адреса — `~/.config/plainbud-site/public-url` (немає — вимкнено); збій → тривога `plainbud-alert@` |
| `ops/systemd/plainbud-tunnel.service` | **Постійний тунель Cloudflare** для власного домену → `127.0.0.1:4180` (`--protocol http2`). Токен — `~/.config/plainbud-site/tunnel.env` (`TUNNEL_TOKEN`, 0600, не в репо); без файла юніт пропускається. Вмикає власник після створення тунелю в панелі Cloudflare: `systemctl --user enable --now plainbud-tunnel.service`, після цього quick tunnel зупинити, зняти Tailscale Funnel `:10000` (другий публічний вхід на сайт) і записати домен у `~/.config/plainbud-site/public-url`. |
| `ops/offsite_backup.py`, `ops/systemd/plainbud-site-offsite.service`, `ops/systemd/plainbud-site-offsite.timer` | **Копія заявок поза ноутбуком**: найновіший знімок `ops/backup.py` → rclone-remote лише типу `crypt` (шифрування до відправки), integrity_check до, звірка розміру після, у сховищі — 14 найновіших; без `~/.config/plainbud-site/offsite.env` (`OFFSITE_REMOTE=назва:шлях`) — пропуск; збій → тривога `plainbud-alert@`. **Перед увімкненням:** пароль і сіль crypt (`~/.config/rclone/rclone.conf`) зберегти й поза ноутбуком (інакше копію не розшифрувати) і раз пройти відновлення одного знімка |
| `ops/local_alert.py`, `ops/systemd/plainbud-alert@.service` | **Тривога про збій нагляду на хості** (OnFailure= сторожа, outbox-health, бекапу, retention, автодеплою): журнал `~/.local/state/plainbud-site/alerts.jsonl`, критичне сповіщення робочого столу (раз на годину на юніт), Telegram — якщо налаштовано; лише ім'я юніта. Перевірка каналу: `systemctl --user start plainbud-alert@plainbud-alert-selftest.service`. Пропущені без сесії (після перезавантаження до входу) — одним сповіщенням при вході: `plainbud-alert-replay.service` (`--replay`) |
| `ops/health.py`, `ops/alert.py`, `ops/outbox_alert.py`, `ops/readiness.py`, `ops/outbox_health.py`, `ops/incident_correlate.py`, `ops/access_stats.py` | Зведення журналу запитів по маршрутах (p50/p99, частка 5xx); сторож здоров'я і сигнал власнику в Telegram про перезапуск і про заявки, недоставлені в CRM > 15 хв (лише агрегати); таблиця готовності; стан черги доставки; класифікація тривоги |
| `ops/uptime_probe.py` | Зовнішня проба публічної адреси з `uptime.yml` кожні 15 хв: збій → issue з міткою `uptime`, відновлення → закриття; адреса лише в секреті `UPTIME_URL` |
| `ops/backup.py`, `ops/restore.py`, `ops/restore_drill.py`, `ops/retention.py` | Бекап SQLite, відновлення, репетиція відновлення, строк зберігання заявок |
| `ops/sandbox_probe.py` | Чи діють директиви пісочниці юніта на цьому хості |
| `ops/quote_pilot.py`, `ops/quote_pilot_review.py` | Тіньовий пілот оцінки вартості |
| `ops/deploy/deploy.py`, `ops/deploy/smoke.py`, `ops/deploy/Caddyfile.template`, `ops/deploy/journald-pbt-site.conf`, `ops/deploy/logrotate.pbt-site` | Розгортання на чистий Ubuntu: релізи за SHA, атомарне перемикання, відкат, Caddy (`docs/DEPLOY_RUNBOOK.md`) |
| `ops/geo/graph.sh`, `ops/geo/places.py`, `ops/geo/overlays.py`, `ops/geo/roads.py`, `ops/geo/coverage.py`, `ops/geo/manifest.py`, `ops/geo/verify_routes.py` | Збірка геоданих у `geo-build.yml`: граф, поселення, шари, теги доріг, маніфест, числова звірка |
| `ops/geo/overture_probe.py`, `ops/geo/requirements-overture.txt` | Проба Overture Maps (`overture-probe.yml`): обсяг, джерела й ліцензії даних по Україні — до рішення PI; на хості не запускається |
| `ops/geo/buildings.py`, `ops/geo/buildings_selftest.py`, `ops/geo/buildings_policy.json` | Будівлі Overture (`overture-buildings.yml`): типово вимкнено (порожній білий список), лише OSM-джерело при вмиканні, прифронтові ніколи; лічильники для PI; самоперевірка на фікстурі |
| `ops/geo/install.py`, `ops/geo/engine.py`, `ops/geo/notify.py`, `ops/geo/requirements.txt`, `ops/geo/__init__.py` | Встановлення релізу `geo-*` на хост; рушій маршрутів; sd_notify |
| `ops/geo/reference_routes.json`, `ops/geo/reference_preflight.json` | Еталонні маршрути для звірки графа |

## 5. Інструменти

| Група | Файли |
|---|---|
| Генератори з `--check` (розділ 7) | `tools/data_build.py`, `tools/contacts_build.py`, `tools/fallback_build.py`, `tools/asset_version.py`, `tools/regions_build.py`, `tools/sky.py`, `tools/crane.py`, `tools/inline.py` |
| Графіка й палітра | `tools/logo.py`, `tools/lut.py`, `tools/reach.py`, `tools/sprocket.py`, `tools/track_tile.py`, `tools/reference_palette.py`, `tools/copyedit.py` |
| Медіа сайту | `tools/media.py`, `tools/media_grid.py`, `tools/media_grid_report.py`, `tools/media_preview.py` (сітка кодування й перегляд варіантів для власника на раннері, workflow `media`), `tools/stock.py`, `tools/sr.py`, `tools/media_budget.py`, `tools/artifact_budget.py`, `tools/artifact_video_fit.py` |
| Гейти зміни (розділ 9) | `tools/preflight.py` (локальний передпольот), `tools/red_on_base.py`, `tools/junit_ratchet.py`, `tools/mutation_run.py`, `tools/mutant_new.py`, `tools/logistics_vectors.mjs`, `tools/dom_sinks.py`, `tools/text_contrast.py`, `tools/bundle_contract.py`, `tools/security_static.py`, `tools/sast_gate.py`, `tools/ci/provision.sh` |
| Докази й постачання | `tools/assurance_check.py`, `tools/meta_evidence_gate.py`, `tools/evidence_gate.py`, `tools/evidence_collect.py`, `tools/evidence_reconcile.py`, `tools/external_receipts.py`, `tools/supply_chain.py`, `tools/security_receipt.py` |
| Виміри | `tools/funnel_report.py` (воронка «відвідування → заявки» з наявного журналу й leads, лише агрегати), `tools/shots.py`, `tools/compare_shots.py`, `tools/visual_contract.py`, `tools/perf_probe.py`, `tools/runtime_soak.py`, `tools/soak_scope.py`, `tools/verify_soak_evidence.py` |
| Офлайн-відновлення відео (CUDA; у гейті не біжать, потрібні для `docs/PROVENANCE.md`) | `tools/cinema_checkpoint.py`, `tools/cinema_controls.py`, `tools/cinema_grade.py`, `tools/cinema_models.py`, `tools/cinema_pq.py`, `tools/cinema_splice.py`, `tools/cinema_verify.py`, `tools/field_cinema.py`, `tools/field_restore.py` |
| JS-лінт і типи | `tools/js/package.json`, `tools/js/package-lock.json` (`make js`) |

## 6. Що працює наживо — і чого не запускати

- Живий сайт — user-юніт `pbt-site.service` на машині власника з теки `~/plainbud-site`, порт **4180**; рушій карти —
  `plainbud-geo.service`, порт **4181**. Назви `pbt-*` юнітів і заголовок `X-PBT-Signature` заморожені контрактом.
- **Злиття в `main` — це розгортання.** `ops/local_autodeploy.py` за таймером викочує зелений `main` у живу теку,
  перезапускає сервіс, проганяє `ops/deploy/smoke.py`, при збої відкочує. Це не виробництво: домену й каналу CRM ще
  немає — `docs/PRODUCTION_HOLD.md`.
- Стан: каталог `PBT_DATA_DIR` (типово `data/` у дереві; у живої копії — поза деревом): `leads.db`, `server.log`,
  `.ip_salt`, `backups/`, `geo/`. Секрети — лише в оточенні юніта або `.env` (у git не потрапляє).
- Не запускати в живій теці й на порту 4180: `make run`, `make shots`, `make ops-install` (останнє — лише за наказом
  власника). Для локального сервера — інший `PORT` і тимчасовий `PBT_DATA_DIR`.
- Тести самі ізолюють оточення (`tests/conftest.py`): чужі ключі, `.env`, git-конфіг користувача до них не доходять.

## 7. Згенероване — руками не правити

| Файл або блок | Генератор | Оновити |
|---|---|---|
| `web/js/data.js` | `tools/data_build.py` з `config/business.json`, `data/catalog.json`, `content/site.json` | `--write` |
| Реквізити, JSON-LD у `web/index.html` | `tools/contacts_build.py` | `--write` |
| Перелік техніки без JS у `web/index.html` | `tools/fallback_build.py` | `--write` |
| Сторінки областей `web/oblast/` (перелік + по області) | `tools/regions_build.py` з `data/regions.json`, `config/business.json`, `data/catalog.json` | `--write` |
| Домен: `config/business.json` url і все похідне (data.js, canonical, sitemap, ?v=, сторінки областей) | `tools/set_domain.py` `https://домен` (`--clear` — назад); збій будь-якого генератора — config повертається | одна команда |
| `config/media.json` origin (відео з R2) | `tools/media_publish.py` `r2:бакет` `https://media.домен` — вивантажує v/<хеш>/…, перевіряє кожен файл за публічною адресою (sha256, Range) і лише тоді вписує origin | одна команда |
| `?v=` у посиланнях на медіа і шрифти | `tools/asset_version.py` | `--write` |
| Блоки палітри й крана у `web/css/site.css` | `tools/sky.py`, `tools/crane.py` | `--write` |
| `config/dom-sinks.json` | `tools/dom_sinks.py` | `--write` |
| `config/mutation-catalog.json` | `tools/mutant_new.py` (`add`, `fmt`) — сортування за id, руками не дописувати | `fmt` |

Гейт перевіряє кожен із них через `--check`: ручна правка — червоне.

## 8. Реєстри, зчеплені з кодом

`config/business.json` (реквізити; `null` = не вигадувати) · `config/mutation-catalog.json` (мутанти: кожен `find`
трапляється у файлі рівно раз, тож правка коду поруч може вимагати правки каталогу) · `config/required-tests.json` і
`config/test-removals.json` (які тести обов'язкові; видалення тесту — лише із записом і причиною) ·
`config/sast-waivers.json` (винятки сканера; застарілий виняток — червоне) · `config/evidence-policy.json`,
`config/external-evidence-policy.json` (що вважається доказом) · `config/stock.json` (ліцензії кліпів).

## 9. Перевірка зміни

1. Гілка від свіжого `main` (будь-яка назва, крім `main`); прямий пуш у `main` закритий правилами GitHub.
2. Локально: `make gate` = `js → sky → crane → data → contacts → assets → regions → fallback → test → bundle → media-audit`,
   далі дерево мусить бути чистим. Повний прогін — близько 30 хв; на машині власника його не запускати без його слова —
   CI на GitHub робить те саме.
3. **Новий або змінений тест мусить бути червоним на базі** (`tools/red_on_base.py`): на базу кладеться вся тека
   `tests/` з гілки. Python — зараховується лише збій твердження (`AssertionError`), не тайм-аут і не помилка запуску;
   тому в браузерних тестах стан чекають циклом і перевіряють `assert`. Node — враховуються лише **нові назви**
   `test('…')`, і збій має бути через `assert`. Тест, що чесно зелений на базі, потребує в коміті рядка
   `Green-on-base: <id тесту> — <причина>`.
4. Тести не зникають мовчки: `tools/junit_ratchet.py` порівнює JUnit гілки з базою.
5. Зміна поведінки несе мутант у каталозі (`tools/mutant_new.py add …`); мутант, що вижив, — червоне.
6. PR: одна тема; у тілі — що змінено, тест, червоний на базі, рядок відкату, методи з джерелами.
7. Злиття — squash, коли всі обов'язкові перевірки зелені, гілка свіжа відносно `main` (після кожного чужого злиття —
   оновити й дочекатись CI) і треди рецензії закриті. Гаки git не обходити; перевірки не послаблювати й не
   перезапускати до зеленого — червоне діагностувати з журналу.

Workflows: `pr-quality.yml` (гейт, база, мутанти, red-on-base, храповик), `runtime-hardening.yml`,
`runtime-soak.yml` (30 хв на main і на PR, що чіпає вимірюване — `tools/soak_scope.py`; інакше 8 с), `security-assurance.yml`, `visual-evidence.yml`, `evidence-closure.yml` — на кожен PR і
`main`; `deploy-e2e.yml`, `artifact-fit-trial.yml`, `geo-build.yml` — за шляхами; `geo-build.yml` ще й щомісяця; `overture-probe.yml` — вручну й за шляхами проби; `overture-buildings.yml` — вручну й за шляхами потягу; `uptime.yml` — кожні 15 хв за розкладом; `media.yml` — лише вручну (сітка кодування відео з зашифрованих майстрів, звіт — PR без автозлиття)
збирає реліз `geo-*`.

## 10. Де шукати за темою

| Тема | Код | Тести | Документ |
|---|---|---|---|
| Заявка, доставка | `server/app.py`, `server/store.py`, `server/outbox.py`, `server/domain.py`, `server/delivery_transport.py` | `tests/test_leads.py`, `tests/test_api.py`, `tests/test_outbox_state_machine.py`, `tests/test_server_outbox_module.py`, `tests/test_server_store_module.py` | `docs/ASSURANCE.md` |
| HTTP-межі, квоти | `server/app.py`, `server/httpio.py`, `server/ratelimit.py` | `tests/test_http_protocol.py`, `tests/test_hardening.py`, `tests/test_media_slowloris.py`, `tests/test_rate_resource_bound.py`, `tests/test_server_ratelimit_module.py`, `tests/test_server_httpio_module.py` | `docs/HTTP_SOURCE_INTEGRITY.md` |
| Асистент | `server/assistant.py`, `web/js/assistant.js` | `tests/test_assistant.py` | `docs/ASSISTANT.md` |
| Карта | `server/geo.py`, `web/js/karta.js`, ядра `karta-*.mjs`, `ops/geo/` | `tests/test_geo_api.py`, `tests/test_karta_page.py`, `tests/karta_norms.test.cjs`, `tests/karta_road.test.cjs`, `tests/karta_travel.test.cjs` | `docs/geo/SPEC.md` |
| Вигляд, рух, теми | `web/css/site.css`, `web/js/site.js`, `web/js/physics.js` | `tests/test_site.py`, `tests/test_themes.py`, `tests/motion_physics.test.cjs` | `docs/DESIGN.md`, `docs/design/CSS_RATIONALE.md`, `docs/design/JS_NOTES.md`, `docs/design/KINEMATICS.md` |
| Деплой, бекап | `ops/deploy/deploy.py`, `ops/deploy/cutover_check.py`, `ops/deploy/launch.sh`, `ops/deploy/harden.sh`, `ops/backup.py`, `ops/restore.py` | `tests/test_deploy_procedure.py`, `tests/test_cutover_check.py`, `tests/test_launch_morning.py`, `tests/test_backup_safety.py`, `tests/test_local_autodeploy.py` | `docs/DEPLOY_RUNBOOK.md`, `docs/LAUNCH_MORNING.md` |
| Гейти | `tools/red_on_base.py`, `tools/junit_ratchet.py`, `tools/mutation_run.py` | `tests/test_red_on_base.py`, `tests/test_junit_ratchet.py`, `tests/test_mutation_runner.py`, `tests/test_mutant_tool.py` | цей файл, розділ 9 |

## 11. Словник

**Заявка** — запис клієнта в `leads`; номер `PBT-NNNNNN`. **Outbox** — черга доставки заявки в канали, у тій самій
SQLite. **Канал** — вебхук CRM або Telegram. **Гейт** — `make gate` і його двійник у CI. **Храповик** — заборона мовчки
втратити тест. **Мутант** — навмисна вада з каталогу, яку мусить убити названий тест. **Червоний на базі** — тест
падає без зміни, яку він захищає. **Трал, автопоїзд** — тягач із низькорамним напівпричепом для техніки; типовий
4,0 × 2,55 × 16,5 м, 40 т. **Геодані** — реліз `geo-*`: тайли PMTiles, граф Valhalla, поселення, теги доріг.
**PRODUCTION HOLD** — перелік зовнішніх фактів, без яких сайт не є виробництвом.

## 12. Статус документів

Чинне — описує систему зараз. Запис — знімок на дату, для історії; при розбіжності з кодом правий код.

| Статус | Документи |
|---|---|
| Чинне | `docs/MAP.md`, `docs/UKRYTTIA.md`, `docs/UKRYTTIA_PASSPORT.txt` (текст паспорта ПМУ-10 — джерело фактів), `docs/PRODUCTION_READINESS.md`, `docs/CANON.md`, `docs/ASSURANCE.md`, `docs/PRODUCTION_HOLD.md`, `docs/DESIGN.md`, `docs/PROVENANCE.md`, `docs/BIBLIOGRAPHY.md`, `docs/ASSISTANT.md`, `docs/DEPLOY_RUNBOOK.md`, `docs/LAUNCH_MORNING.md`, `docs/geo/SPEC.md`, `docs/geo/NORMS.md`, `docs/geo/OBSTACLES.md`, `docs/geo/LOGISTICS_PLAN.md`, `docs/design/CSS_RATIONALE.md`, `docs/design/JS_NOTES.md`, `docs/design/KINEMATICS.md`, `docs/QUOTE_PILOT.md`, `docs/WEB_ENGINEERING.md`, `docs/VISUAL_EVIDENCE.md`, `docs/RUNTIME_SOAK.md`, `docs/SECURITY_ASSURANCE_MATRIX.md`, `docs/EXACT_HEAD_EVIDENCE_PROTOCOL.md`, `docs/geo/CRM_LOGISTICS_API.md`, `docs/geo/CRM_LEADS_API.md` (leads/v1 — вимкнено перемикачами до сигналу CRM) |
| Запис на дату | `docs/RELEASE_STATUS.md` (09.10), `docs/OWNER_DECISIONS.md`, `docs/OWNER_PACKET_20261209.md`, `docs/PLAINBUD_REBRAND.md`, `docs/INDUSTRIAL_PRECISION.md`, `docs/INTEGRITY_HARDENING.md`, `docs/HTTP_SOURCE_INTEGRITY.md`, `docs/OUTBOUND_DELIVERY_DEADLINE.md`, `docs/OUTBOX_OBSERVABILITY.md`, `docs/RUNTIME_EVIDENCE_HARDENING.md`, `docs/SECURITY_EVIDENCE.md`, `docs/SECURITY_INTEGRATION.md`, `docs/LIGHTHOUSE_20261209.md`, `docs/MULTIFILE_BUDGET_PROOF_20261122.md` |
| Чернетка, не опубліковано | `docs/drafts/privacy-draft.md` |
