"""C4.1G candidate membership schema contract. SOURCE-ONLY, NEVER deploy DDL.

This metadata is *not* app.models.base.Base.metadata and is never imported
from app.models.__init__ or Alembic. It specifies a proposed Postgres design
for a future migration review. Nothing here connects to or modifies a DB.

C4.1F remains a read-only SQL projection against a NONEXISTENT live table.
The candidate schema deliberately keeps its seven queried column names/types.
"""
from __future__ import annotations

from sqlalchemy import (
    CheckConstraint, Column, DateTime, ForeignKey, ForeignKeyConstraint,
    Integer, MetaData, String, Table, UniqueConstraint,
)

from app.services.competition_role_scope_c41e import COMPETITION_ROLE_CODES

# Independent metadata; placeholders exist ONLY to validate FK compilation.
# NEVER use this metadata.create_all(): it also contains reference placeholders.
schema_metadata = MetaData()
_reference_users = Table("users", schema_metadata, Column("id", String(), primary_key=True))
_reference_competitions = Table("competitions", schema_metadata, Column("id", String(), primary_key=True))

_ROLE_SQL = ', '.join("'" + r + "'" for r in sorted(COMPETITION_ROLE_CODES))

competition_memberships = Table(
    "competition_memberships", schema_metadata,
    Column("id", String(), primary_key=True, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("competition_id", String(), ForeignKey("competitions.id", ondelete="RESTRICT"), nullable=False),
    Column("user_id", String(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("role_code", String(64), nullable=False),
    Column("state", String(32), nullable=False),
    Column("requested_by_user_id", String(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("requested_at", DateTime(timezone=True), nullable=False),
    Column("verified_by_user_id", String(), ForeignKey("users.id", ondelete="RESTRICT")),
    Column("verified_at", DateTime(timezone=True)),
    Column("rejected_by_user_id", String(), ForeignKey("users.id", ondelete="RESTRICT")),
    Column("rejected_at", DateTime(timezone=True)),
    Column("revoked_by_user_id", String(), ForeignKey("users.id", ondelete="RESTRICT")),
    Column("revoked_at", DateTime(timezone=True)),
    Column("version", Integer(), nullable=False),
    UniqueConstraint("competition_id", "user_id", "role_code", name="uq_cm_contest_user_role"),
    UniqueConstraint("id", "competition_id", "user_id", name="uq_cm_id_scope"),
    CheckConstraint("version >= 1", name="ck_cm_version"),
    CheckConstraint(f"role_code IN ({_ROLE_SQL})", name="ck_cm_role"),
    CheckConstraint("state IN ('pending', 'approved', 'rejected', 'revoked')", name="ck_cm_state"),
    CheckConstraint("verified_by_user_id IS NULL OR verified_by_user_id <> user_id", name="ck_cm_no_self_approval"),
    CheckConstraint("rejected_by_user_id IS NULL OR rejected_by_user_id <> user_id", name="ck_cm_no_self_rejection"),
    CheckConstraint("revoked_by_user_id IS NULL OR revoked_by_user_id <> user_id", name="ck_cm_no_self_revocation"),
    CheckConstraint("""(
       state = 'pending' AND verified_by_user_id IS NULL AND verified_at IS NULL
           AND rejected_by_user_id IS NULL AND rejected_at IS NULL
           AND revoked_by_user_id IS NULL AND revoked_at IS NULL
     ) OR (
       state = 'approved' AND verified_by_user_id IS NOT NULL AND verified_at IS NOT NULL
           AND rejected_by_user_id IS NULL AND rejected_at IS NULL
           AND revoked_by_user_id IS NULL AND revoked_at IS NULL
     ) OR (
       state = 'rejected' AND rejected_by_user_id IS NOT NULL AND rejected_at IS NOT NULL
           AND verified_by_user_id IS NULL AND verified_at IS NULL
           AND revoked_by_user_id IS NULL AND revoked_at IS NULL
     ) OR (
       state = 'revoked' AND verified_by_user_id IS NOT NULL AND verified_at IS NOT NULL
           AND revoked_by_user_id IS NOT NULL AND revoked_at IS NOT NULL
           AND rejected_by_user_id IS NULL AND rejected_at IS NULL
           AND revoked_at >= verified_at
     )""", name="ck_cm_state_evidence"),
)

competition_membership_events = Table(
    "competition_membership_events", schema_metadata,
    Column("id", String(), primary_key=True, nullable=False),
    Column("membership_id", String(), nullable=False),
    Column("competition_id", String(), nullable=False),
    Column("user_id", String(), nullable=False),
    Column("actor_user_id", String(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("event_type", String(32), nullable=False),
    Column("previous_state", String(32)),
    Column("new_state", String(32), nullable=False),
    Column("membership_version", Integer(), nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("reason", String(2048)),
    Column("decision_document_ref", String(512)),
    ForeignKeyConstraint(
        ["membership_id", "competition_id", "user_id"],
        ["competition_memberships.id", "competition_memberships.competition_id", "competition_memberships.user_id"],
        ondelete="RESTRICT", name="fk_cme_membership_scope",
    ),
    UniqueConstraint("membership_id", "membership_version", name="uq_cme_membership_version"),
    CheckConstraint("membership_version >= 1", name="ck_cme_version"),
    CheckConstraint("event_type IN ('requested','approved','rejected','revoked')", name="ck_cme_type"),
    CheckConstraint("new_state IN ('pending','approved','rejected','revoked')", name="ck_cme_state"),
    CheckConstraint("previous_state IS NULL OR previous_state IN ('pending','approved','rejected','revoked')", name="ck_cme_previous_state"),
    CheckConstraint("event_type NOT IN ('rejected','revoked') OR (reason IS NOT NULL AND length(trim(reason)) > 0)", name="ck_cme_reason"),
)

# No database engine, sessions, DDL execution or migration hook is provided.
