# Production competition release 2026-12-21

Historical snapshot of accepted release PROD-COMP.6B-R1 based on commit
`666abc5689af000cf95e35fcee9199b6b011f49a`. The three additions in
`backend/alembic/versions/` reproduce the production runtime migration graph.
All 70 existing migrations, the runtime Alembic environment and all frontend
and other backend files are unchanged. The resulting graph has 73 revisions
and one head: `20261221_production_merge`.

The qualification sources in `qualification/` are separate from the runtime.
The original R2 runner and qualification Alembic environment are archived
byte-for-byte. The accompanying manifest identifies the reviewed files, source
archive, qualified archive and accepted release evidence. No database dump,
production environment file, credentials, operator logs or private row data
are included.

## Important boundaries

- This branch records a deployed historical snapshot, not an ordinary local
  development or clean-install baseline.
- Do not merge it into main or dev/obrportal, deploy from it, or run a normal
  `alembic upgrade head` against any database. The bridge and merge require
  the reviewed external atomic transaction and exact private-pilot baseline.
- The ordinary CI workflow may fail at the standard Alembic upgrade step.
  Its configuration and safety guards are deliberately unchanged; a separate
  clean/local reconciliation is required before general integration.
- To reconstruct the qualification source layout for review, copy the exact
  73 runtime revision files into a separate directory under
  `qualification/alembic/versions/`, alongside the archived qualification
  environment and runner. Do not overwrite the application's Alembic
  environment. Running the qualification requires the previously qualified
  isolation launcher, a disposable restored PostgreSQL, and explicit
  authorization; the archived runner is not a standalone deployment script.
- The accepted release had contest intake closed. This snapshot does not
  authorize opening intake or modifying production.

Reported evidence: PROD-COMP.5B4-R2 PASS, 5D1 PASS, 6B-R1 PASS, GIT.2A-R1 PASS.
No new database tests were run for this Git snapshot.
