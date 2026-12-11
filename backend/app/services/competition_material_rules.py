"""Technical rules only: no approved contest policy or storage adapter exists."""
MATERIAL_UPLOAD_ENABLED = False
TECHNICAL_TRANSITIONS = {
    "reserved": frozenset({"receiving", "failed"}),
    "receiving": frozenset({"quarantined", "failed", "commit_unknown"}),
    "quarantined": frozenset({"ready", "failed", "rejected_security", "commit_unknown"}),
    "commit_unknown": frozenset({"quarantined", "failed"}),
    "ready": frozenset(), "failed": frozenset(), "rejected_security": frozenset(),
}


class MaterialRulesError(ValueError):
    pass


def get_approved_material_policy():
    return None


def require_material_upload_allowed():
    # Deliberate unconditional deny, not an environment or request-controlled flag.
    raise MaterialRulesError("material.policy_not_approved")


def assert_material_transition(current, target, *, policy_approved=False,
                               validation_passed=False, reconciled=False):
    if target not in TECHNICAL_TRANSITIONS.get(current, ()):
        raise MaterialRulesError("material.invalid_transition")
    if current == "commit_unknown" and not reconciled:
        raise MaterialRulesError("material.reconciliation_required")
    if target == "ready" and not (policy_approved and validation_passed):
        raise MaterialRulesError("material.ready_not_verified")


def next_material_version(number):
    if type(number) is not int or number < 1:
        raise MaterialRulesError("material.invalid_version")
    return number + 1


def assert_material_version_mutable(status):
    if status == "ready":
        raise MaterialRulesError("material.ready_immutable")


def validate_snapshot_links(submission_event, versions):
    """Technical linkage only; does not assert approved file counts or submit rights."""
    if (submission_event.event_type != "application_submitted"
            or submission_event.material_snapshot_state != "building"):
        raise MaterialRulesError("material.snapshot_not_building")
    version_ids, material_ids = set(), set()
    for version in versions:
        if (version.application_id != submission_event.application_id
                or version.technical_status != "ready"):
            raise MaterialRulesError("material.snapshot_invalid_version")
        if version.id in version_ids or version.material_id in material_ids:
            raise MaterialRulesError("material.snapshot_duplicate")
        version_ids.add(version.id)
        material_ids.add(version.material_id)
    return tuple(version.id for version in versions)
