# R13.7A.3 isolated qualification

Test-only branch. No PR, application changes, deployment or local runtime updates.
The subject is a separate immutable checkout of main 5e372df734c0c88088b636241d8cf5abfcdc9c35.

One standard GitHub-hosted runner builds the subject's backend Dockerfile, then a
test image adding scanner/conversion tools and a synthetic SMTP sink. Dependency
and official ClamAV downloads precede runtime network isolation. All runtime
services share an otherwise network-none namespace, with no host published ports.
Only fresh fixture resources carrying this run's nonce may be cleaned up.

The app runs actual uvicorn HTTP, real JWT, PostgreSQL, Redis and SMTP STARTTLS.
The fixture grants initial organizer authority in an owned database; it never
overrides auth dependencies. Registration, confirmation, consent, submission,
admission and expert access use the existing API. Documents and identities are
synthetic, explicitly marked as test-only and never represent legal approval.

The worker uses main's real malware_scan.scan_file, process_staged, and internal
publication_executor prepare/commit entry points. Publication uses non-root,
read-only-root containers and dedicated source/storage/journal bind mounts.
Internal activation flags match the trusted CLI contract, never HTTP input.
All seven required nonvideo files, structured profile and required video URL are
needed before submission. URLs are syntax-only synthetic references, never fetched.
Unit negative tests are separate from real antivirus evidence.

No secrets, production environment, local data, runtime overlay, image archives,
mail bodies, tokens, database dumps or private fixture files are uploaded. Evidence
is allowlisted JSON, under 50 MiB, retained three days. No automatic retry.

Existing CI #2887 is reused for 3184 backend and 495 frontend cases and its legacy
education, documents, registry/Mintrud/FRDO and M4 coverage. Course completion uses
the existing progress/quiz prerequisites; a separate whole-program autopass engine
has not been established. Remote success is not local Windows/DPAPI/restore approval.
