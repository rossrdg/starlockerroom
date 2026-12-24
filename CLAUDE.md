# CLAUDE.md — правилата на StarLockerRoom

Този файл е единственият пълен източник на правила за работа по репото.
Подробностите са в `docs/`. Ако нещо тук противоречи на `docs/decisions.md`,
прав е `docs/decisions.md` и този файл се поправя в същото парче.

## Какво е това

Геймифицирано web приложение (PWA; засега само BG, EN - отложено) за деца
10–14 г.: дневен ритуал — сутрин история, вечер един въпрос и навици.
Седмичните клипове отпаднаха (19 декември 2026); следобедът е „Днес
тренирах“ (парче 8б) и правило на седмицата по IFAB (8в; `docs/decisions.md`).
XP, нива, стрийк, карта на играча с шест показателя, съблекалня с герой,
аватар и стикери, четири футболни игри без точки (парче 9). MVP = 30 дни
съдържание, пилот в една академия.

## Твърди правила (поуки от прототипа, всяка с автоматична преграда)

1. **XP и прогрес се определят само от сървъра.** Клиентът праща само какво е
   направено, никога точки. Правилата са чисти функции в
   `apps/progress/rules.py`. Преграда: `tests/test_progress_cycle.py`,
   `tests/test_progress_simulation.py` и 100 % покритие на клоновете на
   `rules.py` в CI. Същото за съблекалнята: отключеното се изчислява от
   историята в `apps/locker/rules.py` (100 % клонове), никога не се пази и
   никога не идва от клиента.
2. **Един модел на показателите навсякъде** — шестте имена са в `data/game.toml`
   и никъде другаде. Преграда: `tests/test_game_toml.py`.
3. **Конфигурация само през environment.** Липсваща задължителна променлива
   значи приложението не тръгва. Преграда: `tests/test_env_config.py`,
   `tests/test_env_example.py`.
4. **Една система за миграции** — Django. Преграда: `makemigrations --check` в CI.
5. **Един часовник** — `config.clock.now()`. Никъде `datetime.now()`.
   Преграда: ruff DTZ + `tests/test_clock.py`.
6. **Минимум данни за детето**: без рождена дата, без възраст, без качване на
   файлове, без MEDIA_ROOT, без трети страни за анализ.
7. **Без node_modules и dist в git.** Преграда: `.gitignore`.
8. **Лимит на опитите** при вход и възстановяване, в базата — за родителя, за
   повторната парола и за кода на детето. Преграда: `tests/test_accounts_login.py`,
   `tests/test_child_login.py` и 100 % покритие на клоновете на
   `apps/accounts/limits.py`, `login.py`, `reauth.py`, `child_login.py` и
   `child_session.py` в CI.
9. **Тайни не напускат машината.** Преграда: `pre-push` hook пуска gitleaks
   върху излизащите commit-и; CI сканира цялата история.
10. **Push към `main` няма.** Преграда: `pre-push` hook; `main` се променя само
    със squash merge на PR.
11. **Репото е публично.** Нищо в него не бива да е тайна или лични данни.
    Преграда: gitleaks (`pre-push` и CI).
12. **Файлове с изрично `encoding="utf-8"`** (Windows е cp1251 по подразбиране).
    Преграда: `tests/test_encoding.py`.
13. **Изтриване само след предупреждение.** Акаунт се трие за неактивност едва
    когато последното предупреждение по имейл е изпратено поне 7 дни по-рано.
    Преграда: `tests/test_account_rights.py` и 100 % покритие на клоновете на
    `apps/accounts/retention.py` в CI.
14. **Всяко поле с лични данни е в описа и има решение за изтеглянето** — или е
    във файла „Данни“, или в списъка „не се изнася“ с причина. Преграда:
    `tests/test_data_inventory.py`.

## Карта на кода и посока на зависимостите

```
config/      settings, clock, зареждане и валидация на game.toml
apps/accounts   родител (User), деца, вход, съгласие, права и изтриване — независимо
apps/content    дни, навици, дейности, правила, каталогът на наградите — не зависи от нищо
apps/progress   /play/, XP, нива, стрийк, показатели, истории — зависи от content и accounts
apps/locker     /play/locker/: герой, аватар, стикери; /play/games/: футболните игри — зависи от progress
data/        game.toml, rewards.toml, content/days, habits, training, rules, games, legal, nicknames.toml
scripts/     dev.py, githooks.py + hooks/, check_images.py, audit.py
```

Показателите растат само от действия: верен отговор → Игрови разум, отчетени
навици → Дисциплина, отметнатите дейности в „Днес тренирах“ → четирите умения
(`[training]` в `game.toml`, дейностите в `data/content/training.toml`, части
от точка в `progress.Action.parts`). Таван на ниво няма — само 100.

Бизнес логиката е в `services.py` на съответното приложение. Правилата за
XP, нива и стрийк са чисти функции в `apps/progress/rules.py` — без база,
без заявки, часовникът се подава като параметър. Същото за неактивността —
`apps/accounts/retention.py`. `accounts` не импортира `progress`: детето се
пренасочва към `settings.CHILD_HOME_URL`, а таблото, „Данни“ и изтеглянето
получават прогреса през регистъра `apps/accounts/child_data.py`, в който
`progress` се записва от `AppConfig.ready()` (`apps/progress/parent.py`).
По същия начин `progress` не импортира `locker`: новините след действие,
големият герой на картата и прозорецът с наградите на `/play/` идват през `apps/progress/extensions.py`, а
`locker` се записва и там, и в `child_data` (`apps/locker/apps.py`).

Футболните игри (парче 9): описание в `data/content/games.toml`, всяка игра
е един самостоятелен HTML файл в `data/content/games/<id>.html` (никога в
`static/`). Отключват се с условието `days`, не дават нищо и нищо не пазят.
Сервират се само от `apps/locker/views.py` в `<iframe sandbox="allow-scripts">`
без `allow-same-origin`, под CSP от `apps/locker/games.py`. Какво не може да
има в игра (адреси, мрежа, памет, бисквитки, емотикони, над 400 KB) проверява
`load_content` - `apps/content/loading.py`, `game_file_problems`.

## Команди

```
python scripts/dev.py setup      # .env (и липсващите в него), git hooks, база, миграции
python scripts/dev.py start      # база + сървър
python scripts/dev.py test       # пълните тестове
python scripts/dev.py reset-db   # трие и вдига базата наново
uv run ruff check . && uv run ruff format .
uv run python scripts/check_images.py   # бюджети и формати в static/
uv run python scripts/audit.py          # уязвимости в uv.lock
uv run --env-file .env python manage.py cleanup   # непотвърдени акаунти, стари опити, неактивност
uv run --env-file .env python manage.py cleanup --dry-run   # само брои, нищо не праща и не трие
uv run --env-file .env python manage.py load_content --check   # дни, навици, правила, игри и rewards.toml
uv run --env-file .env python scripts/art.py kit <id> --name "..." --level N hero-1=a.png hero-2=b.png
uv run --env-file .env python scripts/art.py boots <id> obuvki.png --socks socks-blue.png   # разлика със сините чорапи
uv run --env-file .env python scripts/art.py accessory <id> hero-1=a.png hero-2=b.png   # по слой за всеки герой
uv run --env-file .env python scripts/art.py rule rule-N mokap.png   # картинката на правило, 800 px
```

`pre-commit` проверява ruff, `.env`, файлове над 1 MB, а при промени в `data/`
и `static/` — съдържанието и картинките. `pre-push` спира push към `main` и
пуска gitleaks. Правилата за картинки са в `docs/art-checklist.md`.

## Конвенции

- Код, коментари, имена и commit съобщения: **английски**.
- README, `docs/`, текстове към потребителя, съдържание: **български**.
- Commit префикси: `feat:`, `fix:`, `test:`, `docs:`, `chore:`, `content:`.
- Едно парче = един клон (`feat/...`) = един PR = squash в `main`.
- Работиш само по клон на парче. Никога директно по `main`.
- Нов пакет само с записана причина в `docs/dependencies.md`.
- Промяна, която противоречи на записано решение, обновява `docs/decisions.md`
  в същото парче.
- Ново поле с лични данни (родител, дете, логове) = ред в
  `docs/data-inventory.md` в същото парче, с причина и срок. За `Child` това
  проверява `tests/test_data_inventory.py` (`Child`, `Action`, `Locker`, родителят
  и съгласието).

## Забранено

- Да маркираш съдържание като проверено. `reviewed_by`, `reviewed_on` и
  `reviewed_hash` се попълват само от `manage.py verify_content` (`--day` или
  `--rule`), пуснат от собственика. Ти не ги пишеш на ръка никъде.
- Да маркираш картинка като проверена. `art_checked_by`, `art_checked_on` и
  `art_hash` в `data/rewards.toml` се попълват само от `manage.py check_art`,
  пуснат от собственика след `docs/art-checklist.md`. И двете команди са
  забранени за теб в `.claude/settings.json`; тест пази, че кодът не ги вика.
- Да маркираш игра като проверена. `checked_by`, `checked_on` и
  `checked_hash` в `data/content/games.toml` се попълват само от
  `manage.py check_game`, пуснат от собственика, след като е изиграл играта.
  Забранена за теб като другите две.
- Игра с адрес, мрежа, памет, бисквитки или файл извън себе си; `allow-same-origin`
  на рамката; игра в `static/`; XP или точки от игра.
- Да слагаш заместители (временни картинки) в `static/`. Без картинка
  интерфейсът показва плочка с името.
- Да измисляш факти в историите и въпросите. Съмнителен факт се
  отбелязва за собственика, не се „поправя“ по памет.
- Да четеш `.env` или друга тайна.
- `git push`, `git remote`, промени по историята.
- `--no-verify`, промяна на `core.hooksPath` или на файловете в `scripts/hooks/`
  без изрична поръчка.
- Да добавяш изключения в `scripts/audit-exceptions.toml` или
  `.gitleaksignore`. Това решава собственикът; ти само предлагаш.
- Емотикони в съдържанието и в интерфейса.
- Да търсиш дете от страна на родителя с `Child.objects` — само през
  `request.user.children` (чуждо дете е 404).
- Данни от продукция на локална машина.
- Продукционни тайни в CI.

## Извън обхвата на MVP

Плащания, социални функции, класации, качване от деца, офлайн service worker,
AI анализ на видео, отборен и треньорски изглед, точки от футболните игри.
Героите са два, отворени от първия ден; детето ги избира по
картинката, без видими имена, и нищо не ги описва (парче 7).

## Определение за готово

Парчето е готово, когато: поведението от одобрения списък е покрито с тест,
`ruff check` и `ruff format --check` минават, `manage.py check --deploy` мълчи,
`makemigrations --check` е чист, `check_images.py` и `audit.py` минават,
тестовете минават срещу истински PostgreSQL и `docs/decisions.md` отразява
всяко взето решение.

## Процес

Първо план, после код. При неяснота — питай, не гадай. Най-малката промяна,
която върши работа. Без рефакторинг „по пътя“ в парче, което е за друго.
