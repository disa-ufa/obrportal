"""Explicit mock metadata transactions. Never selected by application settings."""
import asyncio
from copy import deepcopy
from contextlib import asynccontextmanager


class MockCommitOutcomeUnknown(Exception):
    pass


class MockAuditFailure(Exception):
    pass


class MemoryMaterialRepository:
    """Not a SQL adapter. Idempotency/request fields expose the C3.8B SCHEMA_GAP."""
    def __init__(self, *, users, competition, applications):
        self.data = {"users": deepcopy(users), "competition": deepcopy(competition),
                     "applications": deepcopy(applications), "materials": {}, "versions": {},
                     "operations": {}, "idempotency": {}, "events": [], "snapshots": {}}
        self.lock = asyncio.Lock()
        self.active_transactions = 0
        self.commit_failure = None  # 'before' or 'after': both ambiguous to caller.
        self.audit_failure = False
        self.commits = 0
        self.rollbacks = 0

    @asynccontextmanager
    async def transaction(self):
        async with self.lock:
            self.active_transactions += 1
            tx = MemoryTransaction(self)
            try:
                yield tx
            finally:
                if not tx.committed:
                    self.rollbacks += 1
                self.active_transactions -= 1


class MemoryTransaction:
    def __init__(self, repository):
        self.repository = repository
        self.data = deepcopy(repository.data)
        self.committed = False

    def audit(self, event):
        if self.repository.audit_failure:
            raise MockAuditFailure()
        self.data["events"].append(event)

    async def commit(self):
        if self.repository.commit_failure == "before":
            raise MockCommitOutcomeUnknown()
        self.repository.data = deepcopy(self.data)
        self.committed = True
        self.repository.commits += 1
        if self.repository.commit_failure == "after":
            raise MockCommitOutcomeUnknown()


class MemoryRecoveryJournal:
    """Separate mock recovery ledger, not rolled back with metadata or objects.

    A real durable journal and authoritative database reconciliation are missing.
    """
    def __init__(self):
        self.entries = {}

    def unknown(self, operation_id, scope, key):
        self.entries[operation_id] = {"status": "commit_unknown", "scope": scope,
                                      "key": key, "requires_reconciliation": True}

    def pending(self, operation_id):
        return self.entries.get(operation_id, {}).get("requires_reconciliation", False)

    def pending_key(self, scope, key):
        return any(v["scope"] == scope and v["key"] == key and v["requires_reconciliation"]
                   for v in self.entries.values())

    def resolved(self, operation_id):
        self.entries[operation_id]["requires_reconciliation"] = False
