# Consent hardening C3.6C.2 — source-only contract

MVP content_type is exactly `text/plain` (no MIME parameters). Encoding is UTF-8,
decoded strictly. Limit: 262144 original bytes (256 KiB), inclusive. GET preserves
original bytes in Base64; no newline/Unicode normalization or byte rewriting.
SHA-256 is checked against those original bytes. GET/POST share the same validation.
Future frontend must display decoded content as text, never executable HTML.

Acceptance lock order: factory shared C advisory fence -> competition -> application
-> edition -> existing acceptance -> existing acceptance audit -> user. The final
SELECT users.is_active FOR UPDATE returns a scalar, so no identity-map snapshot is
reused. It precedes INSERT/flush and remains locked through commit/rollback.

Inspected admin.py update_user and deactivate_user assign mapped User fields and
flush/commit; deactivation writes users.is_active. PostgreSQL UPDATE locks that row
and conflicts with final SELECT FOR UPDATE. These admin paths do not acquire
competition/application/revision/consent locks, so they introduce no reverse edge
in the reviewed lock graph. Both use the same shared catalog fence. No change to
admin deactivation is needed for this participant transaction contract.

If deactivation commits first, final locked scalar read rejects. If acceptance owns
the user lock first, deactivation waits until acceptance ends: acceptance is ordered
before deactivation. A pending deactivation has no retroactive effect. SQLAlchemy
factory requires READ COMMITTED. Real PostgreSQL serialization remains NOT_VERIFIED;
mock asyncio locks model this ordering, not database implementation behavior.

Repeated acceptance must retain original acceptance and exactly one matching
consent_accepted event. Validate application/actor/revision/consent/type/time/status.
Event has no competition_id: competition is bound by validated acceptance/application
and edition composite foreign keys. Missing/multiple/inconsistent audit returns
409 consent.evidence_inconsistent; no repair, deletion, backfill, or commit.

Edition approval and submission remain unconditional default deny. No legal document,
admin approval endpoint, frontend write, model change, or migration is introduced.
