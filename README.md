# ПЛЕЙНБУД — публічний сайт

Техніка, що працює там, де інші не доїдуть. Оренда спецтехніки з оператором у Полтавській, Черкаській, Дніпропетровській, Харківській, Київській і Кіровоградській областях.

Назву, контакти та реквізити ТОВ «ПЛЕЙНБУД» оновлено за карткою компанії, наданою власником 21.11.2026.
Межі перейменування й сумісність з наявною CRM: [`docs/PLAINBUD_REBRAND.md`](docs/PLAINBUD_REBRAND.md).

## Запуск
```bash
./run.sh            # або: make run → http://127.0.0.1:4180/
```
Python 3.10+, без залежностей (stdlib). Фронтенд — статика (`web/`), API заявок — `server/app.py`
(успадковано з проєкту ЛЮБЕ АВТО того ж автора: JSON-only, перевірка Origin, honeypot, rate limit, `Idempotency-Key`,
SQLite-outbox із повторами доставки в Telegram/вебхук, безпекові заголовки, CSP без `unsafe-inline` для скриптів і стилів).

## Тести
```bash
python3 -m pip install --require-hashes -r requirements.txt && python3 -m playwright install chromium
make test-api       # API, ідемпотентність, безпека
make test-site      # 3 в'юпорти, відео-герой і сцена, поява секцій, лічильники, маршрути на карті, парк, калькулятор, форма → БД, спільні вектори, WCAG 2.2 AA (axe)
make test           # усе
make gate           # тести + одно-файлова збірка; дерево після гейта чисте
```

## Збірка й огляд
```bash
make media          # відео з references/*.mp4 (кліпи клієнта; детерміновано; джерела — docs/PROVENANCE.md)
make stock          # секція «Масштаб»: ілюстративні кліпи з Wikimedia Commons (ліцензії й sha256 — config/stock.json)
make shots          # знімки екранів → artifacts/shots/
make bundle         # dist/plainbud-site.html (один файл, без сервера) + dist/plainbud-site.artifact.html (для Artifact)
```

## Дані, які підтверджує власник
`docs/PRODUCTION_HOLD.md` — відкриті рішення перед публікацією: ціни, ПДВ, канал заявок, домен, права на кадри та політика конфіденційності.
`config/business.json` — єдине джерело контактів і JSON-LD; `null` = не вигадувати.

## Структура

Карта репозиторію — `docs/MAP.md`: теки й файли, потік заявки й карти, що працює наживо, згенеровані файли, порядок
перевірки зміни. Її повноту тримає тест `tests/test_agent_map.py`.

## Assurance

What the system guarantees and what it does not: `docs/ASSURANCE.md`. Production state and missing external facts: `docs/PRODUCTION_HOLD.md`.
