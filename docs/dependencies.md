# Зависимости

Правило: нов пакет влиза само с ред в тази таблица. Под 5 основни зависимости.

## Основни

| Пакет | Версия | Защо |
| --- | --- | --- |
| django | 6.1.x | Рамката. Шаблони, ORM, миграции, admin, сесии, i18n — без допълнителни пакети. |
| psycopg[binary] | 3.2+ | Драйвер за PostgreSQL. `binary` спестява компилация при `uv sync`. |

## За разработка

| Пакет | Версия | Защо |
| --- | --- | --- |
| pytest | 8.3+ | Тестовата рамка. |
| pytest-django | 4.9+ | Връзка между pytest и Django (settings, база, `override_settings`). |
| ruff | 0.14+ | Lint и формат в един инструмент. Правила: E, F, I, UP, B, C4, DTZ, S, DJ, T20, RUF. |
| pillow | 12+ | `scripts/check_images.py` чете формата, размера в пиксели и прозрачността на картинките; `scripts/art.py` маха магента фона, смалява и записва WebP. Само за разработка, не стига до сървъра. |
| pip-audit | 2.10+ | Проверка на `uv.lock` за известни уязвимости (`scripts/audit.py`), в CI и по график. В `uv.lock`, за да го обновява Dependabot. |
| coverage | 7.10+ | Покритие на клоновете. CI изисква 100 % за лимита на опитите и входа (`apps/accounts/limits.py`, `login.py`) — решение от Стъпка 5. Без `pytest-cov`: `coverage run -m pytest` върши същото с един пакет по-малко. |

## Съзнателно липсващи

| Какво | Защо не |
| --- | --- |
| python-decouple / django-environ | `config/env.py` е 70 реда и дава по-ясно съобщение при липсваща променлива. |
| type checker (mypy, ty) | Отложен. Решение от Стъпка 5; преоценка след MVP. |
| celery / redis | Няма фонови задачи в MVP. Изпращането на имейл е синхронно. |
| django-allauth | Входът е нестандартен (дете с линк и код), готовата библиотека повече пречи. |
| whitenoise | Решава се заедно с хостинга. |
| HTMX | Идва с първото парче, което има интерфейс, не със скелета. |
| pre-commit (рамката) | Тегли hook хранилища от GitHub, държи втора версия на ruff извън `uv.lock`, а hook-ът на gitleaks иска Go или Docker под Windows. Нашите hooks са в `scripts/hooks/` — виж `docs/decisions.md`, парче 3. |

## Версии извън Python

| Какво | Версия | Защо |
| --- | --- | --- |
| Python | 3.13 | Фиксирана в `.python-version`. |
| PostgreSQL | 18 | Поддръжка до ноември 2030. 19 е от ноември 2026 и още го няма по хостинги. |
| Django | 6.1 | Виж `docs/decisions.md` — заменя „Django LTS“ от Стъпка 5. |

## Инструменти извън uv

| Какво | Версия | Откъде | Защо |
| --- | --- | --- | --- |
| gitleaks | 8.30.1 | Локално: `winget install --id Gitleaks.Gitleaks -e` или `gitleaks.exe` от github.com/gitleaks/gitleaks/releases в PATH. В CI: `go install` от Go module proxy (проверка срещу sum.golang.org). | Търси тайни в commit-ите преди push (`pre-push`) и в цялата история (CI). Версията е в `scripts/githooks.py` и в `.github/workflows/ci.yml`; тест следи да съвпадат. |

## Изключения

Изключенията от **pip-audit** са в `scripts/audit-exceptions.toml` — всяко с
причина и срок (най-много 90 дни). Тук не се дублират.

Изключенията от **gitleaks** са в `.gitleaksignore` по отпечатък. Всеки
отпечатък има ред тук:

| Отпечатък | Причина | Записано |
| --- | --- | --- |
| — | Няма. | — |
