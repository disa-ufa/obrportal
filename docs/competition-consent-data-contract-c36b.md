# Consent data contract — source only

No legal edition is seeded or approved. Submission stays unconditionally disabled.

MVP supports one required document per competition. A stable document_id must be
maintained by the future authorized registration service, not supplied by a participant.

Immutable edition fields: id, competition_id, document_id, version, content_type,
content, content_sha256, effective_at, approval_document_id, approval_details,
registered_by_user_id and registered_at. PostgreSQL trigger rejects changes and deletion.
Only first revocation (time, authorized actor, nonempty reason) may change an edition.
The hash is calculated by ORM before insert and checked by PostgreSQL against bytes.
Hash equality proves byte integrity, not approval. Approval references must be verified
by an authorized administrator; neither an ORM object nor a nonempty reference proves it.

Future service must authenticate/recheck account and permissions, validate approved
content/type and approval evidence, lock competition first, then application, revision,
acceptance; select a non-revoked effective edition in the same competition; compare
server bytes/hash, record explicit acceptance with server UTC time and fixed method,
and write audit in the same commit. Switching active revision and revocation must use
the same competition lock. No independent is_current flag. An active pointer alone
does not prove approval, effective time, or absence of revocation.

Database constraints bind trusted acceptance to application owner/competition and
edition/version/hash. All four added evidence fields NULL marks legacy rows; there is
no backfill inventing actor or approval. Partial evidence is rejected. Legacy consent
must never be accepted by a future submit verifier. Existing submit is still disabled;
it must be upgraded to require trusted evidence before any activation.

Event composite FK binds consent, application, revision and actor. New submission and
acceptance events require evidence via NOT VALID CHECK: existing legacy events remain
unchanged. Partial unique indexes disallow repeated submission and acceptance events.
Preexisting duplicate events cause migration failure, never automatic deletion.

Service and database role permissions must restrict publication/revocation to explicitly
authorized administrators, deny direct evidence updates/deletes, preserve acceptance
and audit history, and prohibit arbitrary DDL. Those role grants, acceptance endpoints,
revision switching, and legal approval workflow are NOT implemented in C3.6B.
Triggers do not protect against a privileged database owner disabling them.

Upgrade adds no edition, no active pointer value and no trusted acceptance.
Downgrade has DATA_LOSS_RISK: drops edition contents, active pointers and new evidence
links. It is not a safe rollback after new history exists. Requires a separately
approved preservation plan and verified backup/restore. No migration was applied.

PostgreSQL constraint enforcement, trigger runtime, concurrency, commit rollback and
data preservation against a live database remain NOT_VERIFIED. Offline DDL is only
SQL generation and is not PostgreSQL execution.
