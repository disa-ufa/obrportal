# Competition materials C3.8C — source-only, mock-only API contract

No actual upload policy, SQL materials repository, scanner, MinIO adapter or filesystem
storage is configured. MATERIAL_UPLOAD_ENABLED remains False in C3.8B rules.
get_material_policy() returns None; get_material_operations() returns None.
Only explicit Python dependency overrides can supply a synthetic policy/runtime.
JSON, query parameters, cookies, headers and settings cannot enable them. The new
competition_materials router is detached from the global router and the existing
competition router. Existing submit and consent handlers are unchanged.

## Actual HTTP contract

Paths below are relative to /competitions/distant-teacher/my-application. A future
application inclusion would supply /api/v1, as isolated tests do. No real inclusion
is performed here. Every route requires existing get_current_user and the explicit
material dependencies. All routes, including reads, currently fail closed without
the policy/runtime. Authentication's database dependency is replaced in mock tests;
the materials repository itself never constructs a SQL session.

| Method/path | Request | Response |
| --- | --- | --- |
| GET /materials | none | own logical material list |
| POST /material-upload-preflight | MaterialUploadRequest | allowed and explicit injected limits, no reservation |
| POST /materials/uploads | MaterialUploadRequest; exactly one Idempotency-Key | stable operation/version identifiers and state |
| PUT /materials/uploads/{operation_id}/content | raw bounded byte stream; Content-Type; Expected-Application-Version | quarantined metadata only, never ready |
| POST /materials/uploads/{operation_id}/finalize | empty/absent JSON object; Expected-Application-Version | confirmed ready only after metadata/audit commit, or safe refusal |
| GET /materials/{material_id} | UUID path | own material metadata |
| GET /materials/{material_id}/versions | UUID path | own version history, no storage keys |

MaterialUploadRequest forbids extra fields. It contains slot_key, material_type,
original_filename, declared_content_type, declared_size, expected_application_version,
and optional paired material_id/expected_material_version for replacement. Client
application/owner/actor IDs, storage identity, verified MIME/hash/status/times are
forbidden. IDs in paths are resource selectors, never authorization evidence.

Operation response: operation_id, material_id, material_version_id, version_number,
technical_status, application_version, requires_reconciliation. Version metadata
exposes original name, actual size/hash/detected MIME and dates; no storage key or
backend, credentials, direct URL or file bytes are returned.

Download contract is described by MaterialDownloadContract: future authenticated
GET /materials/{material_id}/versions/{version_id}/download, own exact version,
attachment, private/no-store, nosniff, metadata/object integrity verification.
There is no registered download route or real file-serving implementation.

Errors are bounded codes: 401 authentication, 403 inactive account, privacy-preserving
404 resource/own application not found, 409 policy/status/version/idempotency/integrity,
413 size/quota, 415 format, 422 input/security rejection, 429 pending limit,
503 unavailable stage/uncertain commit. Exception strings and internal paths are not
returned. Missing/invalid headers and forbidden JSON fields fail safely.

## Authorization, policy and freshness

The injected mock repository rereads its users/competition/application state inside
each metadata transaction, rather than trusting the initial authorization object's
is_active. Only the current user's application in the distant-teacher competition
is selected. This mock contract permits operations only in draft during registration.
No policy for correction/submitted applications is invented. Future SQL implementation
must independently qualify row locks, fresh reads and account-deactivation ordering.

Expected application version is mandatory on mutating phases. Material replacement
also checks its captured optimistic version. Rights/status/deadlines are rechecked
after streaming/scanning/publication before final metadata mutation. Repeated completed
finalization may return the original result despite its original stale version header:
it performs no mutation, rechecks ownership/policy and verifies the published object
and exactly one matching material_ready event. New mutations still require current
versions. Current allowed type/format/size policy is checked again on subsequent phases.

Synthetic policy must explicitly provide material types, allowed formats, positive
max_file_bytes, max_files, max_total_bytes and max_pending_operations. No such values
are seeded for ordinary requests. Detector capabilities are not an approved format
allowlist. The actual contest policy and its trustworthy revision source are absent.

## Initial HTTP idempotency and SCHEMA_GAP

Idempotency-Key is required, one header only, 1..128 characters from [A-Za-z0-9._:-].
Scope is (authenticated user, server-selected application, key). The server generates
operation_id and physical version ID. Fingerprint is SHA-256 of UTF-8 JSON with sorted
keys, ensure_ascii=False, compact separators, no NaN and no Unicode/name normalization.
It includes the complete validated request, explicit optional None values and expected
versions. Ownership is included by scope, not accepted from payload.

Exact retry returns the same operation. Changed payload is 409. An in-memory transaction
lock serializes simultaneous reservations; tests force real coroutine contention with
events. A pending unknown commit also reserves the key in a separate recovery ledger,
so a lost acknowledgement cannot cause a second operation. A lost ordinary HTTP reply
is handled by retrying the same key. Content retry after completion does not overwrite:
the client uses metadata/finalize to establish the existing result.

Retention implemented in the mock: no TTL and no automatic key removal, for the entire
life of the repository/operation. Restart loses all mock state; this is not durable
idempotency. No 24-hour or contest retention policy is invented.

SCHEMA_GAP: C3.8B only persists a unique server operation_id. It has no durable
initial HTTP key/fingerprint mapping, expected-size quota reservation, base material
version reservation or independent recovery journal. These mock-only records must
not be mistaken for columns already supported by C3.8B.

Before SQL integration, separately approve a new migration/contract for durable upload
operation records: operation UUID, application/actor scope, key, canonical fingerprint,
declared-size reservation, base versions, phase and timestamps; UNIQUE(application,
actor,key), owner/application FKs and a verified link to the physical version.
Retention must cover operation history and the agreed retry window, without reusing
keys for another payload. Persist policy/validation provenance when that authority
exists. Existing migrations and four Alembic heads are unchanged; no merge is performed.

## Storage contract and file checks

MaterialStorage defines reserve, receive, inspect, promote, metadata, read, reconcile.
MemoryMaterialStorage implements only bounded in-memory byte dictionaries. No bucket,
directory, local upload file or S3 object is created. Failures can be injected at every
stage, including after publication. There is no default instance or mock scanner in
the application dependency configuration. Scanner fixtures exist only in tests.

Filename cannot contain path components, backslashes, colon, dot-dot, leading/trailing
whitespace or Unicode control/format characters including CR/LF. It is display-only.
Server-generated storage keys contain a UUID, never the filename. Actual bytes are
counted while streaming, bounded before extension of the mock buffer, checked against
reserved size, detected format, suffix and declared MIME, and hashed by the server.
Client MIME and metadata are not evidence. Current detectors are strict UTF-8 text
without NUL and existing conservative PDF/JPEG/PNG signature helpers; those helpers
are not complete parsers or antivirus. Unapproved/unsupported formats fail closed.

File count includes logical slots; pending count includes reserved/receiving/quarantined
and unknown operations. Total-byte reservation conservatively includes all operation
reservations, even failed ones, until a future separately qualified cleanup/reconciliation
can prove no retained bytes/references. Quotas are therefore not silently released on
failure. Real deployment still needs bounded initial request parsing, distributed rate
limits, durable quota reservations and resource-limit qualification.

No ready without an available scanner returning explicit True for the verified bytes.
Absent scanner, scanner failure, rejection, hash/size mismatch or publication failure
never yields ready. Neither a signature check nor the synthetic scanner proves malware
safety. Original versions and published keys are never overwritten.

## Metadata versus object transactions

1. Metadata transaction: fresh authorization, versions/quotas/idempotency, reserve logical
   material/physical version/operation and material_reserved audit, commit.
2. Outside that transaction: reserve the mock storage identity. Failure leaves a failed
   operation, not a false successful ready state.
3. Short metadata transaction claims reserved -> receiving. Stream is then processed
   outside all metadata locks; parallel receive for one operation is rejected.
4. Fresh metadata transaction records actual hash/size/detected MIME and quarantined.
5. Outside metadata lock: inspect/read/re-hash, scanner, conditional publish and verify
   published metadata. The old current-version pointer remains unchanged.
6. Fresh metadata transaction: repeat authorization/deadline/optimistic/policy checks,
   ready transition, update current pointer, increment material/application versions,
   append material_ready/material_replaced audit and commit. Only then return ready.

The mock metadata repository stages a copy and commits metadata/audit together. Its
storage objects and recovery ledger are separate stores; metadata rollback does not
remove published objects. This deliberately demonstrates the cross-resource boundary,
not a real PostgreSQL/MinIO atomic transaction. asyncio locks cover one mock instance,
not multiple workers or PostgreSQL locks. The future SQL repository requires scoped
queries/row locks; the mock's whole-dictionary copy is not its implementation.

Every raised/cancelled commit is conservatively unknown, whether the mock persisted
before raising or not. A recovery entry marks commit_unknown/requires_reconciliation;
responses do not claim ready. Published objects are retained. If the database actually
committed ready, do not mutate an immutable ready version backward: commit_unknown is
an operation/recovery overlay. History responses expose that overlay until resolution.
Internal reconciliation (no HTTP route) requires authoritative ready metadata, matching
audit and owner-checked published SHA-256. Uncommitted or inconsistent cases remain
blocked; no automatic repair, cleanup, retries with new identity or object deletion.

All objects are retained in these mocks; no delete operation is implemented. A real
compensation policy must prove ownership, confirmed rollback and absence of valid or
historical references. A real durable recovery manifest/journal must exist before
SQL commit; this source-only memory ledger does not survive a crash.

Interrupted/cancelled transfers can leave bounded partial quarantine data and a pending
operation. Resuming/deleting partial transfers is not implemented. Finalize rejects such
states. Recovery must be qualified before real activation.

## Versioning, snapshot and remaining boundaries

Every reservation allocates the next physical version under the mock repository lock;
previous_version_id tracks the immediately preceding physical version, including failed
attempts. Two pending replacements may exist, but only one can finalize against a given
base material version. The other conflicts and its history remains. Existing ready
versions never change, and no upload path alters submission snapshots.

New code does not call submit, consent acceptance, snapshot building or sealing.
No model, Alembic migration, previous API handler, frontend or global router changes.
No administrative publication, expert assignment or real download is introduced.

Real FK/UNIQUE/trigger/locking enforcement, concurrent SQL workers, durable idempotency,
scanner security, storage durability, PostgreSQL/MinIO failures and restore remain
NOT_VERIFIED/BLOCKED. MATERIAL_POLICY_APPROVED=NO; real upload, submission and real
consent acceptance stay disabled. SCHEMA_GAP must be resolved by a separately approved
future design/migration, not by changing C3.8B retrospectively.
