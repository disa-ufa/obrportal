OBRPORTAL / PROD-COMP.5B.3C.2
OFFLINE CANDIDATE - NO PRODUCTION ACTIVATION

The 71 historical migration files are preserved byte-for-byte, including the
recovered production private-pilot revision. Two new revisions form a single
head. The candidate is specifically qualified for the accepted production
baseline 20261202_private_pilot; a separate clean/local reconciliation is still
required. Do not copy over the working source or invoke alembic upgrade head.

The controlled qualification runner uses an external SQLAlchemy transaction:
1. Apply the private bridge target including the registration/intake lineage.
2. Apply the final merge, which includes the original operational migration.
Both must run in the same PostgreSQL transaction, under the explicit runner
gate. The qualification env never opens its own connection. Pilot data is
strictly guarded: one closed draft, five approved memberships (2/2/1), ten
matching audit records, no applications, consent, materials or results.

Only the runtime profile, workspace synthetic flag and the three exact demo
criterion labels are intentionally changed. Criterion codes, order and maximum
points remain unchanged. The guard refuses any unknown criteria or existing
applications, materials, assessments, consent or results. The existing operational revision installs the
constraints and triggers; intake remains closed. A snapshot of every original
business table projection excludes only those three fields, whose exact values are checked separately; after migration it
must match before transaction commit and on an independent connection afterward.
The two newly created registration/rules tables must be empty. Negative
boundary probes use savepoints and must reject attempts to open intake or
change mode/profile. Do not deploy merely because the package is built.

This qualification package does not create, stop or alter any production
container. The database runner must be executed only in a separately restored
isolated container, under the later verified Docker qualification launcher.
No database credentials or private row data are included.

R2: all 71 historical revisions and the final merge are unchanged. Only the
unapplied bridge, qualification runner and description were revised. The runner
uses the proven buffered fingerprints and permits only the known literal SQL
statement to bypass false bind parsing if the installed SQLAlchemy confirms it.
