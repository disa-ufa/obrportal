# C4.1H — проект транзакционного контракта (не активирован)

## Проверенный baseline

Ветка integration/m4p9-20261122, HEAD c77e96d00e333d42afd757e748637be89b0a6431.
Все 6 anchors.csv C4.1G совпали по SHA256. Существующие modified/untracked не изменялись.
Статический аудит всех 56 файлов миграций: один корень 0001_initial_stage6,
одна вершина 20261122_material_c38b; пропущенных родителей, повторных revision
и циклов нет. Полный порядок, зависимости и SHA256 каждого файла сохранены
в competition-alembic-graph-c41h.json. Проверка не доказывает состояние живой БД.
Миграции и env.py не импортировались. Кандидат membership-миграции отсутствует.

## Сопоставление ORM и FK

users.id и competitions.id — строковые UUID из UUIDPrimaryKeyMixin (VARCHAR,
не PostgreSQL UUID). C4.1G String FK совместимы. Времена — timestamptz.
Ссылки membership на competition, subject, requester, verifier, rejector,
revoker и event.actor используют RESTRICT: удаление пользователя не должно
уничтожать историю допуска. Существующие user_roles используют CASCADE;
история membership не должна зависеть от сохранения user_roles.
role_code — отдельный конкурсный код, не role.id и не роль организации.
Unique (competition_id,user_id,role_code) сохраняет одну запись на роль.
Composite event FK (membership_id,competition_id,user_id) соответствует
uq_cm_id_scope и защищает от подмены конкурса/владельца. Роль события
восстанавливается через неизменяемую membership; изменение scope/role запрещено.
CompetitionApplication имеет отдельную уникальность (competition_id,user_id):
членство не создаёт заявку, не является её FK и не обходит правила заявки.
FK consent/material не затрагиваются. C4.1G metadata остаётся отдельной от Base.

## Команды и доверенная проверка

Будущий сервер получает actor только из аутентифицированной сессии. Payload:
action, competition_id, subject_id, role_code, expected_version, request_id,
reason, decision_document_ref. actor, timestamps и результат не принимаются
из клиента. Неизвестные поля/действия отклоняются. Идентификаторы непустые;
version — целое без bool; reason <=2048, document_ref <=512, request_id ограничен.

Внутри той же транзакции сервер перечитывает и блокирует competition, actor,
subject, релевантные полномочия и membership. Все пути изменения полномочий
должны соблюдать тот же протокол блокировок; иначе сохраняется TOCTOU.
Порядок: competition; users по id; authority records по id; membership;
idempotency receipt. Конкурс существует; actor и subject активны и email
подтверждён; роль известна. Неизвестное состояние/отсутствие доказательства — отказ.
Фаза конкурса проверяется по отдельной утверждённой политике; до её утверждения
доступ запрещён. Закрытый/архивный конкурс не принимает request/approve.

Request разрешён только actor==subject. Решения требуют actor!=subject,
явного серверного права именно на этот конкурс и целевую роль. Глобальные
admin/teacher/learner, UI, JWT role и одно лишь committee membership права
решения не дают. Bootstrap committee требует отдельного утверждённого
источника полномочий; пока его нет, решения запрещены. Нельзя самоподтвердиться
или выдать себе committee через управление чужой записью.

## Автомат состояний

| Команда | Предусловие | Результат | Аудит |
|---|---|---|---|
| request | запись отсутствует, expected_version=0 | pending, version=1 | requested, NULL→pending |
| approve | pending, точная version | approved, version+1 | approved |
| reject | pending, точная version, непустая reason | rejected, version+1 | rejected |
| revoke | approved, точная version, непустая reason | revoked, version+1 | revoked |

Reopen/повторная заявка после rejected/revoked в C4.1H запрещены: отдельная
политика требуется до использования предусмотренного C4.1G event reopened.
approve устанавливает verified_by/at; reject — rejected_by/at; revoke сохраняет
verified evidence и устанавливает revoked_by/at. Остальные поля соответствуют
ck_cm_state_evidence. Время сервера UTC, aware; revoke >= verified_at.

## Атомарность, повторы, гонки

Нужна будущая отдельная таблица receipts: unique(actor_id,request_id),
canonical payload hash, scope, action, result membership_id/version/event_id.
C4.1G этих полей не содержит: event-version uniqueness НЕ заменяет idempotency.
Новый DDL здесь не добавлен. До реализации receipts запись запрещена.
Хэш включает action, competition, subject, role, expected_version, reason и
document_ref после единой документированной нормализации. Повтор с тем же
ключом и иным payload — conflict. Точный повтор после повторной проверки
текущих полномочий возвращает сохранённый результат без нового события.

Одна транзакция записывает membership, ровно одно событие и receipt.
UPDATE дополнительно использует CAS WHERE id/scope/version/state; rowcount!=1
означает conflict. Для первого request отсутствующую строку нельзя заблокировать:
unique scope решает гонку INSERT, проигравший делает rollback, затем новую
транзакцию и проверяет receipt. Никогда не продолжать aborted transaction.
Одновременные approve/reject или revoke допускают только одного победителя.
При любой ошибке event/receipt/constraint — полный rollback; без промежуточного
commit, внешнего уведомления или побочного эффекта. Deadlock/serialization:
ограниченный retry всей транзакции с тем же request_id и повторной авторизацией.
Audit append-only: запрет UPDATE/DELETE для будущей роли приложения; связать
event_type/previous/new state CHECK, проверять последовательность версий.
Причины не включают секреты, document_ref — ссылка на проверенный сервером
документ с доступом в том же scope, не произвольный URL для загрузки.

## Границы этапа и критерии следующего шага

Это спецификация, не работающий writer. Нет endpoint, session/engine, миграции,
регистрации моделей, подключения router или изменений feature flags.
competition.py с write handlers существует, но не включён в router.py;
подключать его нельзя. Текущее состояние запущенных процессов не проверялось.
Реальная регистрация и конкурсные записи этим этапом не включаются.

До реализации writer обязательны receipts, политика полномочий/bootstrap,
политика фаз, DB append-only audit, тесты отката и двух независимых PostgreSQL
транзакций. Эти проверки здесь не выполняются из-за запрета DB writes.
Следующий продуктовый этап C4.2 — source-only черновик конкурсной заявки с
сохранением fail-closed; активация требует отдельного проверенного этапа.
