# Stage 17 - Production deployment readiness / deployment verification

## 1. Baseline - 2026-05-29

Goal: start Stage 17 after completing Stage 16 release readiness.

Current accepted baseline:
- Stage 14 documents/certificates/verification is complete;
- Stage 15 admin UX/operator workflow is complete;
- Stage 16 release readiness/regression is complete;
- Stage 16 full local regression passed;
- Stage 16 final tag is expected: `v0.1.0-stage16-release-readiness-complete`;
- current git head at Stage 17 baseline creation: `9403881`.

Stage 17 purpose:
- verify production deployment readiness;
- document repeatable deployment procedure;
- verify Docker Compose/service health;
- verify environment variables and secret hygiene;
- define production smoke checks;
- define backup/restore and rollback checklist;
- avoid runtime changes until deployment readiness baseline is accepted.

Planned Stage 17 scope:
1. Deployment inventory:
   - Docker Compose services;
   - backend/frontend/postgres/redis/minio health;
   - exposed ports;
   - required environment variables;
   - `.env.example` completeness.

2. Production smoke:
   - backend health/API availability;
   - frontend availability;
   - auth login path;
   - public catalog path;
   - account path;
   - admin path;
   - document verification path.

3. Data safety:
   - backup checklist;
   - restore checklist;
   - migration safety;
   - no destructive deployment commands without explicit confirmation.

4. Release operations:
   - clean working tree;
   - synchronized `main` and `develop`;
   - green CI;
   - final tag after acceptance;
   - rollback notes.

Out of scope for Stage 17 baseline:
- no database migrations;
- no backend API contract changes;
- no frontend UI feature changes;
- no RBAC changes;
- no destructive bulk actions;
- no secret/token changes.

Safety notes:
- This baseline creates documentation and a diagnostic guard only.
- Runtime code is not changed.
- Secrets must not be printed.
- `.env` must stay uncommitted.
- `stage17_production_deployment_readiness_baseline=yes`.

Verification markers:
- `Stage 17 production deployment readiness baseline - 2026-05-29`
- `stage17_production_deployment_readiness_baseline=yes`
- `stage17_runtime_changed=no`
- `stage17_depends_on_stage14_complete=yes`
- `stage17_depends_on_stage15_complete=yes`
- `stage17_depends_on_stage16_complete=yes`

## 2. Deployment inventory - 2026-05-29

Goal: record the current deployment inventory before production deployment verification.

Current git head before deployment inventory: `d3b62b8`.

Docker Compose inventory:
- compose file: `docker-compose.yml`;
- detected services: `backend, frontend, postgres, redis, minio`;
- required service group:
  - `backend`;
  - `frontend`;
  - `postgres`;
  - `redis`;
  - `minio`.

Detected exposed ports from compose:
- no explicit host ports detected by inventory script

Environment inventory:
- example env file: `.env.example`;
- detected example keys count: `43`;
- required deployment-sensitive keys include:
  - `DATABASE_URL`;
  - `SECRET_KEY`;
  - MinIO-related settings when object storage is enabled;
  - CORS/frontend/backend URL settings when deployed outside local Docker network.

Current `.env.example` safety decision:
- `.env.example` may contain placeholders and variable names;
- `.env.example` must not contain real production secrets;
- `.env` must stay uncommitted;
- real tokens/passwords must be supplied only through deployment secrets or private `.env`.

Deployment readiness decisions:
- production deployment must verify service health after `docker compose up -d`;
- production deployment must verify backend API availability;
- production deployment must verify frontend availability;
- production deployment must verify database migrations before accepting release;
- production deployment must verify object storage availability before document download/verification acceptance.

Known local services:
- backend API: expected local port `8000`;
- frontend dev server: expected local port `5173`;
- PostgreSQL: expected local port `5432`;
- Redis: expected local port `6379`;
- MinIO API/console: expected local ports `9000` and `9001`.

Safety notes:
- This checkpoint documents deployment inventory only.
- No runtime code was changed.
- No database migrations were added.
- No backend API contract changes were added.
- No authentication or RBAC changes were introduced.
- No destructive bulk action was added.
- Secrets were not printed.
- `stage17_deployment_inventory_recorded=yes`.

Verification markers:
- `Stage 17.1 deployment inventory - 2026-05-29`
- `stage17_deployment_inventory_recorded=yes`
- `stage17_compose_services_inventory=yes`
- `stage17_env_example_inventory=yes`
- `stage17_ports_inventory=yes`
- `stage17_no_runtime_change=yes`

## 3. Docker services health inventory - 2026-05-30

Goal: record actual local Docker Compose service health before production deployment verification.

Current git head before health inventory recording: `f989205`.

Observed Docker services:
- `obrportal-backend` is up and exposes `0.0.0.0:8000->8000/tcp`;
- `obrportal-frontend` is up and exposes `0.0.0.0:5173->5173/tcp`;
- `obrportal-postgres` is up and healthy, exposes `0.0.0.0:5432->5432/tcp`;
- `obrportal-redis` is up and exposes `0.0.0.0:6379->6379/tcp`;
- `obrportal-minio` is up and healthy, exposes `0.0.0.0:9000-9001->9000-9001/tcp`.

Observed health checks:
- backend `/docs` check returned `200 OK`;
- frontend root check returned `200 OK`;
- PostgreSQL `pg_isready` returned `accepting connections`;
- Redis `redis-cli ping` returned `PONG`;
- MinIO `/minio/health/live` returned `200 OK`.

Local artifact:
- full local UTF-8 health log saved at `tmp_stage17_2_docker_services_health_utf8.txt`;
- this local log must not be committed.

Notes:
- Docker command text in `docker compose ps` may contain console-encoding artifacts in the `COMMAND` column;
- this is non-blocking because service names, statuses, ports and health checks are valid.

Safety notes:
- This checkpoint documents service health only.
- No runtime code was changed.
- No database migrations were added.
- No backend API contract changes were added.
- No authentication or RBAC changes were introduced.
- No destructive bulk action was added.
- Secrets were not printed.
- `stage17_docker_services_health_recorded=yes`.

Verification markers:
- `Stage 17.2 docker services health inventory - 2026-05-30`
- `stage17_docker_services_health_recorded=yes`
- `stage17_backend_health_ok=yes`
- `stage17_frontend_health_ok=yes`
- `stage17_postgres_health_ok=yes`
- `stage17_redis_health_ok=yes`
- `stage17_minio_health_ok=yes`

## 4. Production smoke checklist - 2026-05-30

Goal: define the production smoke checklist after Docker services health has been verified.

Current git head before production smoke checklist: `073d08a`.

Required production smoke paths:
1. Backend availability:
   - backend `/docs` or health/API endpoint returns `200 OK`;
   - backend container is up;
   - backend logs have no crash loop.

2. Frontend availability:
   - frontend root page returns `200 OK`;
   - frontend container is up;
   - public routes render without blank screen.

3. Authentication path:
   - admin login succeeds;
   - learner login succeeds;
   - `/api/v1/auth/me` returns current authenticated user;
   - invalid/expired token returns controlled unauthorized response.

4. Public/catalog path:
   - public home page opens;
   - catalog page opens;
   - course detail page opens;
   - public pages do not require authentication.

5. Learner/account path:
   - account summary opens;
   - account courses open;
   - account documents open;
   - available document download works;
   - unavailable/missing document download returns controlled user-friendly state.

6. Admin/operator path:
   - dashboard opens;
   - users, organizations, groups, roles/permissions pages open;
   - courses, enrollments and documents pages open;
   - active filters summary is visible on key list pages;
   - friendly error formatting is preserved.

7. Documents/verification path:
   - completed enrollment document can be located;
   - document status transition is controlled;
   - document download works for allowed user/admin paths;
   - public verification by document number returns expected result;
   - QR/verification block remains available.

8. Infrastructure path:
   - PostgreSQL readiness check passes;
   - Redis ping returns `PONG`;
   - MinIO health endpoint returns `200 OK`;
   - object storage-dependent document operations are verified.

Pass criteria:
- all smoke paths must pass before production acceptance;
- failures must block deployment unless explicitly documented as non-blocking;
- secrets must not be printed in smoke output;
- smoke artifacts/logs must not be committed unless explicitly sanitized.

Safety notes:
- This checkpoint documents the production smoke checklist only.
- No runtime code was changed.
- No database migrations were added.
- No backend API contract changes were added.
- No authentication or RBAC changes were introduced.
- No destructive bulk action was added.
- Secrets were not printed.
- `stage17_production_smoke_checklist_recorded=yes`.

Verification markers:
- `Stage 17.3 production smoke checklist - 2026-05-30`
- `stage17_production_smoke_checklist_recorded=yes`
- `stage17_backend_smoke_required=yes`
- `stage17_frontend_smoke_required=yes`
- `stage17_auth_smoke_required=yes`
- `stage17_documents_verification_smoke_required=yes`
- `stage17_infrastructure_smoke_required=yes`

## 5. Backup/restore and rollback checklist - 2026-05-30

Goal: define data safety, backup/restore and rollback rules before production deployment acceptance.

Current git head before backup/restore checklist: `5a3a646`.

Backup checklist before deployment:
1. PostgreSQL backup:
   - create a fresh database dump before deployment;
   - store the dump outside the running container;
   - verify backup file exists and is non-empty;
   - record backup timestamp and commit/tag being deployed.

2. MinIO/object storage backup:
   - verify object storage bucket availability;
   - backup document-related objects if production data is present;
   - verify backup object count or archive integrity;
   - do not delete buckets during deployment.

3. Environment backup:
   - backup production `.env` privately;
   - never commit `.env`;
   - verify `.env.example` contains placeholders only;
   - verify deployment secrets are available before restart.

4. Application state backup:
   - record current git commit/tag before deployment;
   - record current Docker image/container state;
   - record current migration state if migrations are used.

Restore checklist:
- restore PostgreSQL dump into a clean database or controlled recovery target;
- restore MinIO/object storage objects before document download verification;
- verify backend starts after restore;
- verify account/admin/document smoke paths after restore;
- verify document verification path after restore.

Rollback checklist:
- stop deployment if health checks fail;
- rollback to previous known-good git tag/commit;
- restore previous `.env` if deployment config changed;
- restore database backup if migration/data changes were applied;
- restart services using the previous known-good configuration;
- rerun production smoke checklist after rollback.

Hard safety rules:
- no destructive database command is allowed without explicit manual confirmation;
- no production volume deletion is allowed during routine deployment;
- no secret values may be printed in logs;
- no backup artifacts may be committed to git;
- rollback must be possible before accepting production deployment.

Known non-blocking items:
- frontend chunk-size warning remains non-blocking;
- third-party pytest deprecation warnings remain non-blocking;
- Docker `COMMAND` column encoding artifacts remain non-blocking.

Safety notes:
- This checkpoint documents backup/restore and rollback only.
- No runtime code was changed.
- No database migrations were added.
- No backend API contract changes were added.
- No authentication or RBAC changes were introduced.
- No destructive bulk action was added.
- Secrets were not printed.
- `stage17_backup_restore_rollback_checklist_recorded=yes`.

Verification markers:
- `Stage 17.4 backup restore rollback checklist - 2026-05-30`
- `stage17_backup_restore_rollback_checklist_recorded=yes`
- `stage17_postgres_backup_required=yes`
- `stage17_object_storage_backup_required=yes`
- `stage17_restore_checklist_defined=yes`
- `stage17_rollback_checklist_defined=yes`
- `stage17_no_destructive_deployment_without_confirmation=yes`

## 6. Production deployment readiness acceptance - 2026-05-30

Goal: accept Stage 17 production deployment readiness after deployment inventory, Docker health, production smoke checklist and backup/rollback checklist.

Current git head before acceptance checkpoint: `0ed5e64`.

Accepted Stage 17 scope:
- Stage 17 baseline created;
- deployment inventory recorded;
- Docker Compose services health recorded;
- backend, frontend, PostgreSQL, Redis and MinIO health checks passed locally;
- production smoke checklist defined;
- backup/restore and rollback checklist defined;
- hard safety rules for destructive deployment actions documented.

Accepted readiness state:
- Stage 14 documents/certificates/verification is complete;
- Stage 15 admin UX/operator workflow is complete;
- Stage 16 release readiness/regression is complete;
- Stage 17 production deployment readiness is accepted for tagging;
- `develop` and `main` must be synchronized before final Stage 17 tag;
- GitHub Actions must be green on `develop` and `main` before final Stage 17 tag;
- working tree must be clean before final Stage 17 tag.

Known non-blocking items:
- frontend chunk-size warning remains non-blocking;
- backend pytest third-party deprecation warnings remain non-blocking;
- Docker `COMMAND` column console-encoding artifacts remain non-blocking.

Safety notes:
- This checkpoint documents production deployment readiness acceptance only.
- No runtime code was changed.
- No database migrations were added.
- No backend API contract changes were added.
- No authentication or RBAC changes were introduced.
- No destructive bulk action was added.
- Secrets were not printed.
- `stage17_production_deployment_readiness_accepted=yes`.

Verification markers:
- `Stage 17.5 production deployment readiness acceptance - 2026-05-30`
- `stage17_production_deployment_readiness_accepted=yes`
- `stage17_deployment_inventory_accepted=yes`
- `stage17_docker_health_accepted=yes`
- `stage17_production_smoke_checklist_accepted=yes`
- `stage17_backup_restore_rollback_accepted=yes`
- `stage17_ready_for_final_tag=yes`
