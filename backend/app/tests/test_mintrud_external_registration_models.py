import unittest

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

import app.db.base

from app.models.base import Base
from app.models.mintrud_external_registration import (
    MintrudExternalRegistrationOperation,
    MintrudExternalRegistrationRecord,
)


OP = MintrudExternalRegistrationOperation.__table__
REC = MintrudExternalRegistrationRecord.__table__


class ExternalRegistrationModelTests(unittest.TestCase):

    def test_operation_columns(self):
        self.assertEqual(
            set(OP.columns.keys()),
            {
                "operation_id",
                "protocol_id",
                "actor_user_id",
                "external_set_id",
                "registered_on",
                "recorded_at",
                "expected_snapshot_sha256",
                "evidence_sha256",
                "request_sha256",
                "request_json",
                "evidence_manifest",
                "record_count",
                "audit_event_id",
            },
        )

    def test_record_columns(self):
        self.assertEqual(
            set(REC.columns.keys()),
            {
                "obligation_id",
                "operation_id",
                "member_id",
                "enrollment_id",
                "external_id",
                "previous_status",
                "approval_preserved",
                "before_sha256",
                "after_sha256",
                "audit_event_id",
            },
        )

    def test_primary_keys(self):
        self.assertEqual(
            list(OP.primary_key.columns.keys()),
            ["operation_id"],
        )
        self.assertEqual(
            list(REC.primary_key.columns.keys()),
            ["obligation_id"],
        )

    def test_all_fields_required_without_defaults(self):
        for table in (OP, REC):
            for column in table.columns:
                self.assertFalse(column.nullable)
                self.assertIsNone(column.default)
                self.assertIsNone(column.server_default)

    def test_unique_constraints(self):
        for table, expected in (
            (
                OP,
                {
                    ("protocol_id",),
                    ("external_set_id",),
                    ("audit_event_id",),
                },
            ),
            (
                REC,
                {
                    ("member_id",),
                    ("enrollment_id",),
                    ("external_id",),
                    ("audit_event_id",),
                },
            ),
        ):
            actual = {
                tuple(c.columns.keys())
                for c in table.constraints
                if isinstance(c, UniqueConstraint)
            }
            self.assertEqual(actual, expected)

    def test_foreign_keys_resolve_with_restrict(self):
        expected = {
            OP.name: {
                "protocol_id": "mintrud_knowledge_protocols.id",
                "actor_user_id": "users.id",
                "audit_event_id": "audit_events.id",
            },
            REC.name: {
                "obligation_id": "registry_obligations.id",
                "operation_id":
                    "mintrud_external_registration_operations.operation_id",
                "member_id": "mintrud_knowledge_protocol_members.id",
                "enrollment_id": "enrollments.id",
                "audit_event_id": "audit_events.id",
            },
        }

        for table in (OP, REC):
            actual = {}

            for fk in table.foreign_keys:
                self.assertEqual(fk.ondelete, "RESTRICT")
                self.assertIsNotNone(fk.column)
                actual[fk.parent.name] = fk.target_fullname

            self.assertEqual(actual, expected[table.name])

    def test_check_constraints_and_index(self):
        expected = {
            OP.name: {
                "ck_mintrud_ext_op_set",
                "ck_mintrud_ext_op_hashes",
                "ck_mintrud_ext_op_count",
                "ck_mintrud_ext_op_json",
            },
            REC.name: {
                "ck_mintrud_ext_record_number",
                "ck_mintrud_ext_record_status",
                "ck_mintrud_ext_record_hashes",
            },
        }

        for table in (OP, REC):
            self.assertEqual(
                {
                    c.name
                    for c in table.constraints
                    if isinstance(c, CheckConstraint)
                },
                expected[table.name],
            )

        self.assertEqual(
            {
                (index.name, tuple(index.columns.keys()))
                for index in REC.indexes
            },
            {
                (
                    "ix_mintrud_ext_records_operation",
                    ("operation_id",),
                ),
            },
        )

    def test_postgresql_types_and_compilation(self):
        dialect = postgresql.dialect()

        self.assertIs(OP.metadata, Base.metadata)
        self.assertIs(REC.metadata, Base.metadata)

        self.assertEqual(
            OP.c.request_json.type.compile(dialect=dialect),
            "JSONB",
        )
        self.assertEqual(
            OP.c.evidence_manifest.type.compile(dialect=dialect),
            "JSONB",
        )

        self.assertTrue(OP.c.recorded_at.type.timezone)

        self.assertEqual(
            OP.c.registered_on.type.compile(dialect=dialect),
            "DATE",
        )

        for table in (OP, REC):
            ddl = str(CreateTable(table).compile(dialect=dialect))
            self.assertIn("CREATE TABLE", ddl)
            self.assertIn("ON DELETE RESTRICT", ddl)

            for column in table.columns:
                if column.name.endswith("_sha256"):
                    self.assertEqual(column.type.length, 64)
