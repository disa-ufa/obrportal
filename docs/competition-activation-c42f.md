# C4.2F — готовность исходников и порядок безопасного запуска

## Фактическая граница

Ветка integration/m4p9-20261122, HEAD c77e96d00e333d42afd757e748637be89b0a6431.
Baseline C42DE совпал. PostgreSQL, MinIO, Docker и production не использовались;
миграции не применялись. Системный Python не изменялся. Постоянный pre-edit снимок
трёх изменённых файлов, общий SHA256 исходников до работы, итоговые хэши и отдельный
http-venv: C:\Users\1\OBRPORTAL-Backups\C42F-20261123-01.

Настоящий authenticated frontend adapter подключён в исходниках ParticipantPage
за COMPETITION_CABINET_ENABLED=false. Сам транспорт дополнительно запрещает
GET/PUT при закрытом флаге; ни URL, ни JWT, ни localStorage флаг не меняют.
Смена пользователя пересоздаёт форму через key=user.id. PILOT-0 сохранён отдельно.
Сервер WRITES_ENABLED=false. Основной api/v1/router.py не изменён.
Новый competition_cabinet.router содержит только GET своей заявки и PUT черновика;
не включает submit, согласия, материалы или административные операции.

## Миграции — только кандидаты

Полный граф Alembic: 58 ревизий, корень 0001_initial_stage6, вершина
20261123_receipts_c42f. Замороженный SQL доступен в competition-c42f-candidate.sql.
Порядок новых ревизий:

1. 20261122_material_c38b → **20261123_membership_c42f**:
   competition_memberships и competition_membership_events; строковые FK к
   users/competitions совместимы с ORM, RESTRICT, unique contest/user/role,
   составной FK события к точному scope, unique membership/version, ограничения
   состояний, доказательств решения, самоподтверждения, переходов и причин.
   Триггеры запрещают изменение scope и изменение/удаление истории; deferred
   проверка требует аудит для текущей версии membership перед commit.
   Reopen пока запрещён. Это не реализация выдачи полномочий и не bootstrap.
2. **20261123_receipts_c42f**:
   competition_draft_request_receipts; unique contest/user/key hash, composite
   FK к владельцу заявки и событию аудита, digest/state/evidence/time/snapshot
   CHECK. Deferred trigger запрещает commit reserved receipt; завершённый receipt
   и его identity неизменяемы. FK используют уже существующие uniques C36B/C38B.

Изменения не добавляют пользователей, роли или допуски. Учебные таблицы не
изменяются новыми ревизиями. Downgrade новых ревизий намеренно блокируется:
историю решений и receipts нельзя безопасно удалить штатным откатом.
Candidate Core tables остаются вне Base.metadata: до любого следующего
autogenerate необходимо добавить явное сохранение этих таблиц в target metadata
или include_object; сгенерированные DROP для них запрещены.

## Выполненные проверки и блокеры

Итог: 8 backend-тестов PASS (5 HTTP + 3 migration), 21 frontend-тест PASS,
адресный ESLint PASS, Vite build PASS. SQL DDL подготовлен offline; миграции
и PL/pgSQL на PostgreSQL не выполнялись. diff --check и CRCRLF проверены.

FastAPI 0.115.6 + HTTPX ASGITransport + настоящий JWT get_current_user и writer,
подменена только SQL-сессия. Нет main.py/startup; AsyncEngine.connect запрещён.
Подтверждены: 401 без/с неверным токеном; 403 без роли, email и membership;
422 при подмене owner; создание, GET, обновление версии; точный replay исходного
snapshot, даже после последующего обновления; 409 при устаревшей версии или
изменённом payload с прежним ключом; отсутствие доступа к чужой заявке, включая
другого подтверждённого участника; rollback при ошибке аудита; 503 закрытого gate;
submit отсутствует. Это HTTP smoke с сессией в памяти, не квалификация PostgreSQL.

Offline Alembic tests проверяют полный граф, вывод DDL без env.py/соединения,
FK/uniques/checks/triggers и блокированный downgrade. Они не доказывают исполнение
PL/pgSQL и поведение транзакций PostgreSQL. Frontend тестирует настоящий закрытый
транспорт: сетевых вызовов нет. Устаревший C33C исправлен с сохранением смысла
«production доступ закрыт» в фактической структуре компонентов.

**PG qualification BLOCKED.** Подтверждённого существующего тестового DSN/стенда
не найдено, переменная REGISTRY_APPLICABILITY_TEST_DATABASE_URL не задана.
Существующий pg_applicability_db fixture выполняет CREATE/DROP DATABASE и
alembic upgrade head, поэтому он не запускался. Проверок соединением с рабочей
БД не было. Для следующего шага нужен уже подготовленный и явно подтверждённый
изолированный стенд с разрешением на тестовые данные. Создание нового — отдельно.

## Порядок запуска — исполнять только после отдельного разрешения

1. **Зафиксировать целевой контур.** Подтвердить hostname/DB/MinIO buckets/storage
   каталог, владельца эксплуатации, окно обслуживания, версии приложения и текущую
   alembic_version. Проверить, что выбран нужный экземпляр и нет сторонних writers.
   При несовпадении остановиться. Текущая версия живой БД здесь неизвестна.
2. **Согласованный backup до миграций.** В окно запрета изменений снять полный
   pg_dump custom format целевой БД и globals/roles; отдельно сохранить все MinIO
   buckets с object versions/delete markers при versioning и конфигурацией доступа,
   локальные документы/private storage, шаблоны, согласия и конфигурацию приложения
   с секретами в защищённом хранилище. Сохранить release artifact, миграции,
   alembic_version, размеры, SHA256 и inventory объектов. Один исходниковый backup
   C42F не заменяет backup БД или объектов. Зафиксировать общую точку времени.
3. **Проверить восстановление.** На заранее разрешённой изолированной площадке
   восстановить PG, MinIO и документы из этого backup, проверить FK и сверить
   количества/контрольные суммы users, courses, enrollments, lesson_progress,
   quiz_attempts, submissions, document_records и registry history; открыть выборку
   PDF и объектов. Зафиксировать RPO/RTO и успешный restore. Без этого запуск запрещён.
4. **Квалифицировать миграции на этом стенде.** Сопоставить фактическую ревизию
   БД с графом и просмотреть весь pending путь. Если отсутствуют прежние
   source-only C32B3/C36B/C38B или enrollment_employment, получить отдельное
   одобрение всего пути; не запускать слепое upgrade head. Проверить DDL, права
   CREATE FUNCTION/TRIGGER, длины имён, блокировки, lock_timeout/statement_timeout.
   Новые ревизии применять последовательно membership → receipts в транзакции
   при выключенных writers. Сверить учебные данные до/после.
5. **Квалифицировать writer двумя независимыми PG-сессиями.** Один scope create
   гонка; разные ключи с одной expected_version; одинаковый ключ с тем же/иным
   payload; ошибка event INSERT, ошибка receipt finalize, ошибка COMMIT; обрыв
   ответа после commit и повтор; отзыв membership/роли одновременно с save;
   проверка единых блокировок Competition→User→role→membership→application→receipt.
   Проверить отсутствие частичных заявок/событий/receipts, reserved commit,
   прямые нарушения FK/checks и неизменяемость аудита. Никаких дублей или лишних
   версий при replay. Сначала только согласованные синтетические учётные записи.
6. **Настроить допуск.** Утвердить источник полномочий оргкомитета и bootstrap,
   процедуру выдачи глобальной competition_participant роли и отдельного approved
   membership с аудитом; серверную процедуру request/approve/reject/revoke с общими
   блокировками. Глобальный admin или вход в портал допуска не дают. Не включать
   кабинет, если этого процесса нет. Утвердить даты регистрации и timezone.
7. **Разрешить только черновики.** После успешных 1–6 и отдельного разрешения
   включить в api/v1/router.py только competition_cabinet.router, затем серверный
   competition_draft_writer_c42d.WRITES_ENABLED=true. Сначала проверить серверный
   GET/PUT синтетического участника при закрытом frontend gate. Не включать весь
   competition.router, submit/consent/materials остаются вне маршрутов запуска.
   Затем в отдельной сборке COMPETITION_CABINET_ENABLED=true. Проверить CORS
   Authorization/Content-Type/Idempotency-Key для фактического origin, TLS и
   прохождение заголовка через proxy. Gate не является авторизацией.
8. **Проверить после включения.** Авторизованный участник создаёт, сохраняет,
   открывает заново и редактирует черновик; чужой/неподтверждённый получает отказ.
   Сверить аудит и receipts, учебные счётчики/прогресс/документы с baseline;
   наблюдать 4xx/5xx, deadlocks, latency и объём receipts без логирования анкет
   и ключей. Отправка заявки на конкурс остаётся отдельным этапом.
9. **Остановка и откат.** При ошибке закрыть frontend gate, затем server writer
   и убрать cabinet router; сохранить диагностику и уже принятые заявки. Если
   схема цела, откатить только приложение, оставив добавочные таблицы. Не делать
   downgrade/drop. При необходимости восстановления сначала остановить ВСЕ
   writers и сделать аварийный полный backup; восстановить согласованную точку
   PG+MinIO+документов после отдельного одобрения. Восстановление старой общей
   БД откатывает и учебный прогресс после backup: без процедуры переноса новых
   данных такой откат запрещён. Предпочитать исправление вперёд.

Критерии допуска: проверенный restore; утверждён весь pending migration path;
PG concurrency/rollback qualification PASS; рабочая выдача/отзыв допуска;
учебные данные неизменны; разрешение на маршруты и оба gate. Сейчас эти условия
полностью не выполнены: кабинет подготовлен в исходниках, реальная запись закрыта.
