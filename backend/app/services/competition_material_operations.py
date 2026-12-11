"""Source-only operation coordinator. Real metadata/storage adapters are absent."""
import asyncio
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from app.services.competition_material_rules import assert_material_transition
from app.services.competition_material_storage import StorageFailure, StreamTooLarge


class MaterialOperationError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


@dataclass(frozen=True)
class MaterialUploadPolicy:
    material_types: frozenset[str]
    allowed_formats: frozenset[str]
    max_file_bytes: int
    max_files: int
    max_total_bytes: int
    max_pending_operations: int


def require_policy(policy):
    if (not isinstance(policy, MaterialUploadPolicy)
            or not isinstance(policy.material_types, frozenset)
            or not isinstance(policy.allowed_formats, frozenset) or not policy.material_types
            or not policy.allowed_formats or any(type(getattr(policy, name)) is not int
                or getattr(policy, name) < 1 for name in
                ('max_file_bytes', 'max_files', 'max_total_bytes', 'max_pending_operations'))):
        raise MaterialOperationError(409, 'material.policy_not_approved')


def canonical_fingerprint(payload):
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return sha256(encoded.encode('utf-8')).hexdigest()


def validate_idempotency_key(key):
    if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', key):
        raise MaterialOperationError(422, 'material.invalid_idempotency_key')


def validate_upload_request(payload, policy):
    name = payload['original_filename']
    if (not name or name != name.strip() or name in ('.', '..') or '..' in name
            or any(c in name for c in '/\\:')
            or any(unicodedata.category(c).startswith('C') for c in name)):
        raise MaterialOperationError(422, 'material.invalid_filename')
    if payload['material_type'] not in policy.material_types:
        raise MaterialOperationError(422, 'material.type_not_allowed')
    if payload['declared_content_type'] not in policy.allowed_formats:
        raise MaterialOperationError(415, 'material.format_not_allowed')
    if payload['declared_size'] > policy.max_file_bytes:
        raise MaterialOperationError(413, 'material.file_too_large')


def detect_content(data):
    # Detector capabilities are not an approved upload allowlist or malware scanner.
    from app.services.mintrud_protocol_scans import sniff_signed_scan_media_type
    detected = sniff_signed_scan_media_type(data)
    if detected:
        return detected
    try:
        data.decode('utf-8', errors='strict')
    except UnicodeDecodeError:
        return None
    return 'text/plain' if data and b'\x00' not in data else None


class MaterialOperations:
    def __init__(self, repository, storage, recovery, *, scanner=None, clock=None):
        self.repository, self.storage, self.recovery = repository, storage, recovery
        self.scanner = scanner  # None means unavailable; no default mock scanner.
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.operation_locks = {}

    def context(self, tx, user_id, *, expected=None):
        data = tx.data
        if data['users'].get(user_id) is not True:
            raise MaterialOperationError(403, 'material.account_inactive')
        competition = data['competition']
        now = self.clock()
        if (competition['slug'] != 'distant-teacher' or competition['status'] != 'registration'
                or competition['open_at'].tzinfo is None or competition['close_at'].tzinfo is None
                or not competition['open_at'] <= now < competition['close_at']):
            raise MaterialOperationError(409, 'material.registration_closed')
        apps = [a for a in data['applications'].values()
                if a['user_id'] == user_id and a['competition_id'] == competition['id']]
        if len(apps) != 1:
            raise MaterialOperationError(404, 'material.application_not_found')
        application = apps[0]
        if application['status'] != 'draft':
            raise MaterialOperationError(409, 'material.application_not_editable')
        if expected is not None and expected != application['version']:
            raise MaterialOperationError(409, 'material.application_version_conflict')
        return application

    def owned_operation(self, tx, application, user_id, operation_id):
        operation = tx.data['operations'].get(operation_id)
        if (operation is None or operation['application_id'] != application['id']
                or operation['user_id'] != user_id):
            raise MaterialOperationError(404, 'material.operation_not_found')
        version = tx.data['versions'].get(operation['version_id'])
        if (version is None or version['operation_id'] != operation_id
                or version['application_id'] != application['id']
                or version['competition_id'] != application['competition_id']
                or version['uploaded_by_user_id'] != user_id):
            raise MaterialOperationError(409, 'material.operation_inconsistent')
        return operation, version

    def owned_material(self, tx, application, material_id):
        material = tx.data['materials'].get(material_id)
        if (material is None or material['application_id'] != application['id']
                or material['competition_id'] != application['competition_id']):
            raise MaterialOperationError(404, 'material.not_found')
        return material

    def event(self, tx, application, user_id, version, kind):
        tx.audit({'id': str(uuid4()), 'application_id': application['id'], 'actor_user_id': user_id,
                  'material_version_id': version['id'], 'event_type': kind, 'created_at': self.clock().isoformat(),
                  'previous_status': 'draft', 'new_status': 'draft'})

    async def commit(self, tx, operation):
        try:
            await tx.commit()
        except BaseException as exc:
            self.recovery.unknown(operation['id'], (operation['user_id'], operation['application_id']), operation['key'])
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise MaterialOperationError(503, 'material.commit_unknown') from None

    def operation_view(self, operation, version, application):
        unknown = self.recovery.pending(operation['id'])
        return {'operation_id': operation['id'], 'material_id': version['material_id'],
                'material_version_id': version['id'], 'version_number': version['version_number'],
                'technical_status': 'commit_unknown' if unknown else version['technical_status'],
                'application_version': application['version'], 'requires_reconciliation': unknown}

    def check_operation_policy(self, tx, app, policy, operation, version):
        material = self.owned_material(tx, app, version['material_id'])
        validate_upload_request({'material_type': material['material_type'],
            'original_filename': version['original_filename'],
            'declared_content_type': version['declared_content_type'],
            'declared_size': operation['declared_size']}, policy)

    def ready_audit_valid(self, tx, operation, version):
        events = [e for e in tx.data['events'] if e['event_type'] == 'material_ready'
                  and e['material_version_id'] == version['id']]
        return (len(events) == 1 and events[0]['application_id'] == operation['application_id']
                and events[0]['actor_user_id'] == operation['user_id']
                and version['ready_at'] is not None
                and version['validation_result'] == {'decision': 'passed'})

    async def preflight(self, user_id, policy, payload):
        require_policy(policy)
        validate_upload_request(payload, policy)
        async with self.repository.transaction() as tx:
            app = self.context(tx, user_id, expected=payload['expected_application_version'])
            materials = [m for m in tx.data['materials'].values() if m['application_id'] == app['id']]
            if payload['material_id']:
                material = self.owned_material(tx, app, payload['material_id'])
                if (material['version'] != payload['expected_material_version']
                        or material['slot_key'] != payload['slot_key']
                        or material['material_type'] != payload['material_type']):
                    raise MaterialOperationError(409, 'material.version_conflict')
            elif any(m['slot_key'] == payload['slot_key'] for m in materials):
                raise MaterialOperationError(409, 'material.slot_exists')
            elif len(materials) >= policy.max_files:
                raise MaterialOperationError(413, 'material.file_count_exceeded')
            operations = [o for o in tx.data['operations'].values() if o['application_id'] == app['id']]
            if sum(o['declared_size'] for o in operations) + payload['declared_size'] > policy.max_total_bytes:
                raise MaterialOperationError(413, 'material.total_quota_exceeded')
            if sum(tx.data['versions'][o['version_id']]['technical_status'] in
                    ('reserved','receiving','quarantined','commit_unknown') for o in operations) >= policy.max_pending_operations:
                raise MaterialOperationError(429, 'material.pending_limit')
        return {'allowed': True, 'max_file_bytes': policy.max_file_bytes, 'max_files': policy.max_files,
                'max_total_bytes': policy.max_total_bytes, 'max_pending_operations': policy.max_pending_operations}

    async def reserve(self, user_id, policy, payload, key):
        require_policy(policy)
        validate_idempotency_key(key)
        validate_upload_request(payload, policy)
        fingerprint = canonical_fingerprint(payload)
        async with self.repository.transaction() as tx:
            app = self.context(tx, user_id)
            scope = (user_id, app['id'])
            if self.recovery.pending_key(scope, key):
                raise MaterialOperationError(503, 'material.commit_unknown')
            old_id = tx.data['idempotency'].get((*scope, key))
            if old_id:
                old = tx.data['operations'][old_id]
                if old['fingerprint'] != fingerprint:
                    raise MaterialOperationError(409, 'material.idempotency_conflict')
                return self.operation_view(old, tx.data['versions'][old['version_id']], app)
            self.context(tx, user_id, expected=payload['expected_application_version'])
            materials = [m for m in tx.data['materials'].values() if m['application_id'] == app['id']]
            operations = [o for o in tx.data['operations'].values() if o['application_id'] == app['id']]
            if sum(o['declared_size'] for o in operations) + payload['declared_size'] > policy.max_total_bytes:
                raise MaterialOperationError(413, 'material.total_quota_exceeded')
            pending = sum(tx.data['versions'][o['version_id']]['technical_status']
                          in ('reserved', 'receiving', 'quarantined', 'commit_unknown') for o in operations)
            if pending >= policy.max_pending_operations:
                raise MaterialOperationError(429, 'material.pending_limit')
            material_id = payload['material_id']
            if material_id:
                material = self.owned_material(tx, app, material_id)
                if (material['version'] != payload['expected_material_version']
                        or material['slot_key'] != payload['slot_key'] or material['material_type'] != payload['material_type']):
                    raise MaterialOperationError(409, 'material.version_conflict')
            else:
                if any(m['slot_key'] == payload['slot_key'] for m in materials):
                    raise MaterialOperationError(409, 'material.slot_exists')
                if len(materials) >= policy.max_files:
                    raise MaterialOperationError(413, 'material.file_count_exceeded')
                material_id = str(uuid4())
                material = {'id': material_id, 'application_id': app['id'], 'competition_id': app['competition_id'],
                            'slot_key': payload['slot_key'], 'material_type': payload['material_type'],
                            'version': 1, 'current_version_id': None}
                tx.data['materials'][material_id] = material
            previous = sorted((v for v in tx.data['versions'].values() if v['material_id'] == material_id),
                              key=lambda v: v['version_number'])
            operation_id, version_id = str(uuid4()), str(uuid4())
            version = {'id': version_id, 'material_id': material_id, 'application_id': app['id'],
                       'competition_id': app['competition_id'], 'version_number': len(previous) + 1,
                       'previous_version_id': previous[-1]['id'] if previous else None,
                       'previous_version_number': previous[-1]['version_number'] if previous else None,
                       'operation_id': operation_id, 'technical_status': 'reserved',
                       'original_filename': payload['original_filename'], 'storage_backend': 'in_memory_mock',
                       'storage_key': 'competition-materials/' + str(uuid4()), 'size_bytes': None, 'sha256': None,
                       'declared_content_type': payload['declared_content_type'], 'detected_content_type': None,
                       'uploaded_by_user_id': user_id, 'created_at': self.clock().isoformat(),
                       'ready_at': None, 'validation_result': None}
            operation = {'id': operation_id, 'version_id': version_id, 'application_id': app['id'],
                         'user_id': user_id, 'key': key, 'fingerprint': fingerprint,
                         'declared_size': payload['declared_size'], 'base_material_version': material['version']}
            tx.data['versions'][version_id] = version
            tx.data['operations'][operation_id] = operation
            tx.data['idempotency'][(*scope, key)] = operation_id
            self.event(tx, app, user_id, version, 'material_reserved')
            await self.commit(tx, operation)
            view = self.operation_view(operation, version, app)
        try:
            await self.storage.reserve(operation_id, version['storage_key'])
        except StorageFailure:
            await self.mark_failed(operation_id)
            raise MaterialOperationError(503, 'material.storage_unavailable') from None
        return view

    async def mark_failed(self, operation_id, *, rejected=False):
        async with self.repository.transaction() as tx:
            operation = tx.data['operations'][operation_id]
            version = tx.data['versions'][operation['version_id']]
            target = 'rejected_security' if rejected else 'failed'
            assert_material_transition(version['technical_status'], target)
            version['technical_status'] = target
            app = tx.data['applications'][operation['application_id']]
            self.event(tx, app, operation['user_id'], version, 'material_rejected')
            await self.commit(tx, operation)

    async def receive(self, user_id, policy, operation_id, expected, content_type, chunks):
        require_policy(policy)
        lock = self.operation_locks.setdefault(operation_id, asyncio.Lock())
        if lock.locked():
            raise MaterialOperationError(409, 'material.operation_in_progress')
        async with lock:
            async with self.repository.transaction() as tx:
                app = self.context(tx, user_id, expected=expected)
                operation, version = self.owned_operation(tx, app, user_id, operation_id)
                self.check_operation_policy(tx, app, policy, operation, version)
                if self.recovery.pending(operation_id):
                    raise MaterialOperationError(503, 'material.commit_unknown')
                if version['technical_status'] != 'reserved':
                    raise MaterialOperationError(409, 'material.invalid_transition')
                if content_type.split(';', 1)[0].strip().lower() != version['declared_content_type']:
                    raise MaterialOperationError(415, 'material.content_type_mismatch')
                assert_material_transition('reserved', 'receiving')
                version['technical_status'] = 'receiving'
                await self.commit(tx, operation)
            # Deliberately outside all metadata transaction locks while streaming.
            try:
                await self.storage.receive(operation_id, chunks, policy.max_file_bytes)
                metadata = await self.storage.inspect(operation_id)
                content = await self.storage.read(operation_id)
                detected = detect_content(content)
                if metadata['size_bytes'] != operation['declared_size']:
                    raise MaterialOperationError(422, 'material.size_mismatch')
                suffixes = {'text/plain': ('.txt',), 'application/pdf': ('.pdf',),
                            'image/png': ('.png',), 'image/jpeg': ('.jpg', '.jpeg')}
                if (detected not in policy.allowed_formats or detected != version['declared_content_type']
                        or not version['original_filename'].lower().endswith(suffixes.get(detected, ()))):
                    raise MaterialOperationError(415, 'material.content_format_mismatch')
                if metadata['sha256'] != sha256(content).hexdigest():
                    raise MaterialOperationError(409, 'material.content_integrity')
            except (StorageFailure, MaterialOperationError, RuntimeError) as exc:
                await self.mark_failed(operation_id)
                if isinstance(exc, MaterialOperationError): raise
                if isinstance(exc, StreamTooLarge):
                    raise MaterialOperationError(413, 'material.file_too_large') from None
                raise MaterialOperationError(503, 'material.receive_failed') from None
            async with self.repository.transaction() as tx:
                app = self.context(tx, user_id, expected=expected)
                operation, version = self.owned_operation(tx, app, user_id, operation_id)
                self.check_operation_policy(tx, app, policy, operation, version)
                assert_material_transition(version['technical_status'], 'quarantined')
                version.update(technical_status='quarantined', detected_content_type=detected, **metadata)
                await self.commit(tx, operation)
                return self.operation_view(operation, version, app)

    async def finalize(self, user_id, policy, operation_id, expected):
        require_policy(policy)
        lock = self.operation_locks.setdefault(operation_id, asyncio.Lock())
        if lock.locked(): raise MaterialOperationError(409, 'material.operation_in_progress')
        async with lock:
            async with self.repository.transaction() as tx:
                app = self.context(tx, user_id)
                operation, version = self.owned_operation(tx, app, user_id, operation_id)
                self.check_operation_policy(tx, app, policy, operation, version)
                if self.recovery.pending(operation_id): raise MaterialOperationError(503, 'material.commit_unknown')
                material = self.owned_material(tx, app, version['material_id'])
                if version['technical_status'] == 'ready':
                    if not self.ready_audit_valid(tx, operation, version):
                        raise MaterialOperationError(409, 'material.audit_inconsistent')
                    result = self.operation_view(operation, version, app)
                    already_ready = True
                else:
                    self.context(tx, user_id, expected=expected)
                    if (version['technical_status'] != 'quarantined'
                            or material['version'] != operation['base_material_version']):
                        raise MaterialOperationError(409, 'material.version_conflict')
                    already_ready = False
            try:
                if already_ready:
                    metadata = await self.storage.metadata(operation_id)
                    if metadata['sha256'] != version['sha256'] or metadata['size_bytes'] != version['size_bytes']:
                        raise MaterialOperationError(409, 'material.content_integrity')
                    return result
                metadata = await self.storage.inspect(operation_id)
                content = await self.storage.read(operation_id)
                if (metadata['sha256'] != version['sha256'] or metadata['size_bytes'] != version['size_bytes']
                        or sha256(content).hexdigest() != version['sha256']):
                    raise MaterialOperationError(409, 'material.content_integrity')
                if self.scanner is None:
                    raise MaterialOperationError(503, 'material.security_scan_unavailable')
                if await self.scanner.scan(content, version['detected_content_type']) is not True:
                    await self.mark_failed(operation_id, rejected=True)
                    raise MaterialOperationError(422, 'material.security_rejected')
                await self.storage.promote(operation_id)
                published = await self.storage.metadata(operation_id)
                if published != metadata:
                    raise MaterialOperationError(409, 'material.content_integrity')
            except StorageFailure:
                raise MaterialOperationError(503, 'material.storage_unavailable') from None
            async with self.repository.transaction() as tx:
                app = self.context(tx, user_id, expected=expected)
                operation, version = self.owned_operation(tx, app, user_id, operation_id)
                self.check_operation_policy(tx, app, policy, operation, version)
                material = self.owned_material(tx, app, version['material_id'])
                if material['version'] != operation['base_material_version']:
                    raise MaterialOperationError(409, 'material.version_conflict')
                assert_material_transition(version['technical_status'], 'ready', policy_approved=True, validation_passed=True)
                previous = material['current_version_id']
                version.update(technical_status='ready', ready_at=self.clock().isoformat(), validation_result={'decision': 'passed'})
                material.update(current_version_id=version['id'], version=material['version'] + 1)
                app['version'] += 1
                self.event(tx, app, user_id, version, 'material_ready')
                if previous:
                    self.event(tx, app, user_id, version, 'material_replaced')
                await self.commit(tx, operation)
                return self.operation_view(operation, version, app)

    async def reconcile(self, user_id, policy, operation_id):
        """Internal mock-only authoritative check; deliberately no HTTP route."""
        require_policy(policy)
        async with self.repository.transaction() as tx:
            app = self.context(tx, user_id)
            operation, version = self.owned_operation(tx, app, user_id, operation_id)
            self.check_operation_policy(tx, app, policy, operation, version)
            has_audit = self.ready_audit_valid(tx, operation, version)
            if version['technical_status'] != 'ready' or not has_audit:
                raise MaterialOperationError(503, 'material.reconciliation_required')
        if not await self.storage.reconcile(operation_id, version['sha256']):
            raise MaterialOperationError(409, 'material.content_integrity')
        self.recovery.resolved(operation_id)

    async def list_materials(self, user_id, policy):
        require_policy(policy)
        async with self.repository.transaction() as tx:
            app = self.context(tx, user_id)
            return [self.material_view(m) for m in tx.data['materials'].values() if m['application_id'] == app['id']]

    def material_view(self, material):
        return {k: material[k] for k in ('id', 'slot_key', 'material_type', 'version', 'current_version_id')}

    async def detail(self, user_id, policy, material_id, *, versions=False):
        require_policy(policy)
        async with self.repository.transaction() as tx:
            app = self.context(tx, user_id)
            material = self.owned_material(tx, app, material_id)
            if not versions: return self.material_view(material)
            fields = ('id', 'material_id', 'operation_id', 'version_number', 'previous_version_id', 'technical_status',
                      'original_filename', 'size_bytes', 'sha256', 'detected_content_type', 'created_at', 'ready_at')
            result = []
            for version in sorted(tx.data['versions'].values(), key=lambda v: v['version_number']):
                if version['material_id'] == material_id:
                    view = {k: version[k] for k in fields}
                    if self.recovery.pending(version['operation_id']): view['technical_status'] = 'commit_unknown'
                    result.append(view)
            return result
