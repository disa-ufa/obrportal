# R13 recovery: local activation and operational preparation

## Activation repair

The R13.2C dispatcher stop command ended with `Wait-Process -ErrorAction SilentlyContinue`. If the process had already exited, PowerShell returned exit code 1 with empty stderr. The underlying error record was `NoProcessFoundForGivenId`. This was reproduced using an owned, already-exited child process. The repaired stop mechanism polls process disappearance with a bounded deadline and explicitly returns success only after absence is confirmed. PowerShell failure diagnostics expose only safe error identifiers and stderr hashes/sizes.

The exact R13.2C qualified image was reused after verifying candidate hashes and actual embedded image source bytes. No image rebuild or replay of historical failed jobs was needed. Original test worker containers were retained for rollback. The local portal and protected services were preserved; ClamAV was not started. The recovery script is an auditable record tied to that pinned baseline, not a generic production deployment command.

## Source recovery and integration

Backend application Python sources were recovered from the running local API. Windows material worker sources were recovered after controlled activation. Frontend source was recovered from the existing expert-cabinet source tree, including registration/login/password and committee screens. Existing uncommitted Entry ACL work was preserved in the original checkout and included in a separate recovery worktree.

R12.4B's explicit local/operational runtime profile and document gates are integrated in source. Operational mode remains off by default. Local synthetic records cannot serve as operational records. The R12.4C administrative document publication candidate is retained under `scripts/competition`; it has not been executed. Approved real documents and an agreed file-security policy are still required before public operational activation. No migration or production activation is performed by this branch.

## Verification

- Activation: both local worker roles ready, dispatcher heartbeat confirmed, rollback containers retained.
- R12.4B integrated module qualification: 43 policy cases and 4 actual ORM cases passed.
- Python AST: 826 files parsed; PowerShell: 13 scripts parsed.
- Frontend production build passed using existing installed dependencies.
- Frontend Entry/workspace unit tests: 57/57 passed. The transport test now reflects the existing package transport size/MIME contract; backend slot, owner and SHA checks are unchanged.
- Secret scanner regression and full scan passed after reviewing exact non-production fixture literals and distinguishing JavaScript optional property references from quoted secrets.
- Recovered Auth suite: final 267/267 passed after updating only fake DB/settings boundaries and checking the current purpose-specific TTL exactly with fixed clocks. Earlier results (123/144, 235/32, 264/3) and one intermediate harness path failure are preserved privately. No production mail logic, TTL, assertions about commit ordering, non-enumeration, failures or secrets were weakened.
- CI first stopped at an old exact-text account-navigation marker. Explicit equivalent contest/general navigation branches preserve that contract; the local account guard passes without weakening its markers.

## Remaining release blockers

The branch is for review as a draft. It is not a release qualification. The existing-account test registration was submitted through the normal UI, approved through the test organizer UI, and bound to the separate test consent. A fresh material job completed as published. The participant UI displays the uploaded synthetic PDF; the authorized downloaded copy matches all 612 original bytes and SHA-256. No participant UUID was changed in source, and no failed historical job was replayed. Runtime frontend bundles may contain later local edits beyond the recovered source tree; successful source build alone does not establish byte identity with the deployed assets. The current test consent text still refers to local-only mail while the stand is configured for external SMTP; reconcile that document before using real participant data. Do not publish local configs, credentials, evidence containing identities, or test documents as approved official documents.
