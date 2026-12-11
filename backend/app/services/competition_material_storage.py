"""Storage protocol and opt-in, memory-only fault-injection mock. No default instance."""
from hashlib import sha256
from typing import AsyncIterable, Protocol


class StorageFailure(Exception):
    pass


class StreamTooLarge(StorageFailure):
    pass


class MaterialStorage(Protocol):
    async def reserve(self, operation_id: str, storage_key: str): ...
    async def receive(self, operation_id: str, chunks: AsyncIterable[bytes], limit: int): ...
    async def inspect(self, operation_id: str): ...
    async def promote(self, operation_id: str): ...
    async def metadata(self, operation_id: str): ...
    async def read(self, operation_id: str, *, published: bool = False): ...
    async def reconcile(self, operation_id: str, expected_sha256: str): ...


class MemoryMaterialStorage:
    """Mock: byte dictionaries are separate from metadata transactions, not durable."""
    def __init__(self):
        self.records = {}
        self.objects = {}
        self.fail = set()
        self.calls = []

    def fault(self, stage):
        self.calls.append(stage)
        if stage in self.fail:
            raise StorageFailure("mock_storage_stage_failed")

    async def reserve(self, operation_id, storage_key):
        self.fault("reserve")
        existing = self.records.get(operation_id)
        if existing and existing["key"] != storage_key:
            raise StorageFailure("operation_key_collision")
        self.records.setdefault(operation_id, {"key": storage_key, "quarantine": None})

    async def receive(self, operation_id, chunks, limit):
        self.fault("receive")
        record = self.records[operation_id]
        if record["quarantine"] is not None or record["key"] in self.objects:
            raise StorageFailure("object_overwrite_forbidden")
        data = bytearray()
        try:
            async for chunk in chunks:
                if len(data) + len(chunk) > limit:
                    raise StreamTooLarge()
                data.extend(chunk)
        finally:
            # Retain only bounded partial bytes, owned by this operation.
            record["quarantine"] = bytes(data)

    async def inspect(self, operation_id):
        self.fault("inspect")
        data = self.records[operation_id]["quarantine"]
        if data is None:
            raise StorageFailure("content_missing")
        return {"size_bytes": len(data), "sha256": sha256(data).hexdigest()}

    async def promote(self, operation_id):
        self.fault("promote")
        record = self.records[operation_id]
        if record["quarantine"] is None:
            raise StorageFailure("content_missing")
        old = self.objects.get(record["key"])
        value = (operation_id, record["quarantine"])
        if old is not None and old != value:
            raise StorageFailure("object_collision")
        self.objects.setdefault(record["key"], value)
        self.fault("promote_after")

    async def metadata(self, operation_id):
        self.fault("metadata")
        data = await self.read(operation_id, published=True)
        return {"size_bytes": len(data), "sha256": sha256(data).hexdigest()}

    async def read(self, operation_id, *, published=False):
        self.fault("read")
        record = self.records[operation_id]
        if not published:
            if record["quarantine"] is None:
                raise StorageFailure("content_missing")
            return record["quarantine"]
        owner, data = self.objects.get(record["key"], (None, None))
        if owner != operation_id or data is None:
            raise StorageFailure("published_object_missing_or_foreign")
        return data

    async def reconcile(self, operation_id, expected_sha256):
        self.fault("reconcile")
        metadata = await self.metadata(operation_id)
        return metadata["sha256"] == expected_sha256
