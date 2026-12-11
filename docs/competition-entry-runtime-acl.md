# Competition Entry Status - runtime database permissions

## Scope

ENTRY-R3B exposes one authenticated read-only endpoint:

GET /api/v1/competitions/distant-teacher/entry-status

Database schema installation and runtime privileges are separate
deployment concerns.

An anonymous HTTP 401 does not prove that the authenticated
database queries are permitted.

## Approved permissions

Grant SELECT on exactly 20 required columns:

- competitions: 10 columns.
- competition_memberships: 7 columns.
- competition_applications: 3 columns.

The authoritative column allowlist is defined in
scripts/competition_entry_acl.sql.

Do not grant whole-table SELECT, write privileges, ownership,
superuser privileges, schema CREATE, or grant options.

Existing roles and user_roles permissions must remain available.

Column grants do not restrict access to individual rows.
The API must continue to enforce user and competition scope.

## Execution

Run the SQL file using psql through a verified local PostgreSQL
Unix socket. Supply the actual deployment-specific role names
and database explicitly.

Example with placeholders, not literal production settings:

    psql -X -w -h /var/run/postgresql \
      -U <authorized-maintenance-role> \
      -d <target-database> \
      -v ON_ERROR_STOP=1 \
      -v entry_db=<target-database> \
      -v entry_login=<application-login> \
      -v entry_api_role=<application-group-role> \
      -v entry_owner=<competition-table-owner> \
      -v entry_mode=verify \
      -f scripts/competition_entry_acl.sql

Replace every placeholder before execution.

Modes:

- verify: read-only transaction. Existing ACL must be complete.
- rehearse: test the approved GRANT in one transaction, followed
  by ROLLBACK.
- apply: apply the exact grants and COMMIT after verification.

The default mode is verify.

Apply and rehearse require an authorized maintenance role.
Unexpected or partially configured ACL fails closed.
An already complete ACL is not granted again.

## Required deployment order

1. Verify the target database, schema and runtime role.
2. Preserve a fresh verified backup and ACL baseline.
3. Qualify the exact permission change using rehearse.
4. Save the precise rollback plan.
5. Apply only after separate deployment authorization.
6. Verify permissions using the limited runtime login.
7. Test anonymous HTTP 401 and authenticated HTTP 200.
8. Verify own-user scope and all closed write gates.

Do not use the script to repair an unrelated ACL discrepancy.
Inspect unexpected differences before retrying.

## Recovery

Revoke only the exact SELECT column grants introduced by this
operation, using the original grantor and RESTRICT.

Compare the actual ACL against the saved pre-change baseline.
Do not restore the full working database just to revert an ACL.

## Activation boundaries

This policy does not create competition rows or membership.
It does not assign application roles, approve participation,
open registration, enable drafts, accept consents, upload
materials or submit applications.

The deployment must still satisfy the competition activation
and membership transaction policies.

## Qualification

The local M4P9 incident reproduced SQLSTATE 42501 for all
three competition tables. The reviewed 20-column ACL passed
four SQL permission probes and authenticated HTTP acceptance.

This reusable script must be separately qualified in all
three modes before it is incorporated into automatic release
or production deployment workflows.

## CI and release gates

The existing CI `test` job runs `scripts/test_competition_entry_release_acl.py`
and `scripts/ci_competition_entry_acl.py` without conditions or continue-on-error.
It reuses the PostgreSQL 16 image already available from the CI Compose build.
The runner creates its own labelled network-none container with tmpfs PGDATA,
no ports, mounts or persistent volumes and `listen_addresses` empty. It connects
only through the Unix socket, validates a random instance marker and PostgreSQL
major version, then creates a synthetic database and restricted synthetic roles.
All 23 qualified cases, exact reverse REVOKE, reapply, fixture restoration and
business-data invariance run against the actual SQL file. Tests from 5B-R2 are
preserved; local M4P9 inventory checks are intentionally outside portable CI.
The finally block removes only the exact owned ID after checking label, image,
tmpfs and isolation. An always-run CI step also invokes `--cleanup-only` against
the persisted ownership record. Diagnostics are uploaded on success or failure.
No images are pulled by the runner. Failed or missing checks block its CI job.

CI success is not target ACL evidence. Existing branch protection is unchanged;
this check is part of `Test ObrPortal`, not a separate optional workflow.

Before a release with Entry Status, an authorized operator must validate the
target independently. On the target host use its verified PostgreSQL Unix socket
and an explicit connection role allowed to read `pg_control_system()` and
temporarily SET ROLE to the runtime login. The runtime login itself works when
its existing permissions allow these read-only checks; no elevation is granted. Standard SQL identifiers are required.
The wrapper sets default_transaction_read_only=on and uses verify only; it checks
the expected cluster system identifier, database, actual session/current role,
socket transport, public schema, owner, inherited runtime role, exact columns
and absence of excess privileges. Authentication failures also fail closed.
Credentials belong in a protected passfile/local socket authentication, never
CLI arguments, reports or CI secrets for this synthetic qualification.

Example: replace every placeholder using independently verified target facts:

    python scripts/check_release_candidate.py --accept-release \
      --database <database> --connection-role <maintenance-role> \
      --runtime-login <application-login> --api-role <application-role> \
      --owner <table-owner> --schema public \
      --expected-system-identifier <cluster-system-identifier> \
      --report <protected-release-evidence.json>

If psql is only installed inside PostgreSQL, additionally supply `--container-id`
with its full independently inspected ID and the local `--docker-host` endpoint.
The wrapper verifies that exact running ID before exec; it never starts, stops,
reconfigures or cleans up a target container. Direct host psql is the default.
On Linux the endpoint is unix:///var/run/docker.sock; Windows uses the local
Docker Desktop Linux named pipe. Remote Docker hosts and TCP PostgreSQL are refused.

For a standalone check, use `scripts/check_competition_entry_release_acl.py`
with the same arguments. No apply mode exists in this wrapper. Every failure
returns nonzero and prints a generic diagnostic without subprocess output.
A successful report contains a hash of the verified target identity and the
qualified SQL digest. Archive it with the release commit and timestamp. Run this
live for each acceptance: the release-candidate --accept-release path never
accepts a previous JSON report as authorization or skips verification.
Default static CI guards print RELEASE_ACCEPTANCE=NOT_EVALUATED.

Reproduce synthetic checks locally with an existing PG16 image:

    python scripts/ci_competition_entry_acl.py --image <existing-PG16-image> \
      --evidence <new-evidence-directory>

Use `--cleanup-only --evidence <same-directory>` only after an interrupted run.
Foreign IDs, labels, images, mounts or network settings cause cleanup refusal.
Apply remains a separately authorized operation after a verified backup and
target verification. Nothing here opens competition writers or creates a contest.
