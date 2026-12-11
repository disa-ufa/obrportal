from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import json
import sys
import types

payload = json.load(sys.stdin)

assert os.geteuid() == 10001

assert sha256(
    Path("/opt/obrportal/packages.tsv").read_bytes()
).hexdigest() == (
    "532e457650d2a1bf2dfeab87a6a203190"
    "8ed15372c42b2a23811d659ea315f27"
)

for name in ("app", "app.services"):

    module = types.ModuleType(name)
    module.__path__ = []
    sys.modules[name] = module

sys.modules["app"].services = sys.modules[
    "app.services"
]


def load(name):

    module = types.ModuleType(name)
    module.__file__ = "<MAT-PROMOTION:" + name + ">"
    sys.modules[name] = module

    if "." in name:

        parent, child = name.rsplit(".", 1)

        setattr(
            sys.modules[parent], child, module
        )

    exec(
        compile(
            payload["sources"][name],
            module.__file__,
            "exec",
        ),
        module.__dict__,
    )


for name in (
    "app.services.competition_package_policy",
    "app.services.competition_package_staging",
    "app.services.competition_package_objects",
    "preview_bundle",
    "package_promotion",
):
    load(name)


import package_promotion as promotion
import preview_bundle as preview

assert promotion.PROMOTION_ENABLED is False

job = payload["job"]
plan = payload["plan"]
receipt = payload["receipt"]

assert receipt["schema"] == "obrportal-queue-receipt-v1"
assert receipt["operation_id"] == job["operation_id"]
assert receipt["state"] == "verified_job_output"

coordinator = receipt["result"]

assert coordinator["schema"] == "obrportal-coordinator-result-v1"
assert coordinator["state"] == "verified_job_output"
assert coordinator["operation_id"] == job["operation_id"]

record = coordinator["processed"]

source = Path("/job-output")
destination = Path("/publication")

assert os.statvfs(source).f_flag & os.ST_RDONLY

def directory_diagnostics(label, directory):

    info = directory.lstat()

    print(
        "STORAGE_DIRECTORY=" +
        label +
        " | uid=" + str(info.st_uid) +
        " | gid=" + str(info.st_gid) +
        " | mode=" + oct(info.st_mode & 0o777) +
        " | readonly=" +
        str(bool(
            os.statvfs(directory).f_flag
            & os.ST_RDONLY
        )),
        flush=True,
    )


print(
    "PROMOTION_WORKER_UID=" +
    str(os.geteuid()),
    flush=True,
)

directory_diagnostics(
    "source_mount", source
)

directory_diagnostics(
    "destination_mount", destination
)

for name in (
    "stage",
    "originals",
    "previews",
    "work",
):

    directory_diagnostics(
        "source_" + name,
        source / name,
    )

print("SOURCE_MOUNT_READ_ONLY=PASS")


def verify_source():

    return promotion.checked_output(
        root=source,
        job=job,
        plan=plan,
        record=record,
    )


if payload["phase"] == "promote":

    assert list(destination.iterdir()) == []

    for name in ("stage", "originals", "previews"):

        root = destination / name
        root.mkdir(mode=0o700)

        preview.private_directory(root)

        directory_diagnostics(
            "destination_" + name,
            root,
        )

    promotion.check_storage_envelope(source)

    promotion.check_storage_envelope(destination)

    print("DEDICATED_SOURCE_MOUNT=PASS")
    print("DEDICATED_DESTINATION_MOUNT=PASS")
    print("PRIVATE_STORAGE_ROOTS=6/6")

    # A private nested directory is not an independent
    # mount envelope and must not be accepted as one.

    try:

        promotion.check_storage_envelope(
            destination / "stage"
        )

    except promotion.PromotionError as exc:

        assert (
            exc.code ==
            "promotion.dedicated_mount_required"
        )

    else:

        raise RuntimeError(
            "NON_MOUNT_ENVELOPE_ACCEPTED"
        )

    print("NON_MOUNT_ENVELOPE_DENIED=PASS")

    verify_source()

    print("SOURCE_JOB_OUTPUT_VERIFIED=PASS")

    kwargs = {
        "source_root": source,
        "destination_root": destination,
        "job": job,
        "plan": plan,
    }

    promotion.PROMOTION_ENABLED = True

    try:

        # Test 1: a modified preview manifest must
        # never cause authoritative publication.

        bad = deepcopy(record)

        previous_hash = bad["previews"]["manifest_sha256"]

        bad["previews"]["manifest_sha256"] = (
            "0" * 64
            if previous_hash != "0" * 64
            else "1" * 64
        )

        try:

            promotion.promote(
                record=bad,
                **kwargs,
            )

        except preview.PreviewError as exc:

            assert exc.code == "preview.manifest_hash_mismatch"

        else:

            raise RuntimeError(
                "TAMPERED_MANIFEST_ACCEPTED"
            )

        for name in ("stage", "originals", "previews"):

            assert list(
                (destination / name).iterdir()
            ) == []

        print("TEST=PASS | TAMPERED_MANIFEST_DENIED")

        # Test 2: job scope must match the preflight.

        bad = deepcopy(record)

        bad["scope"]["application_id"] = (
            "00000000-0000-0000-0000-000000000001"
        )

        try:

            promotion.promote(
                record=bad,
                **kwargs,
            )

        except promotion.PromotionError as exc:

            assert exc.code == "promotion.scope_mismatch"

        else:

            raise RuntimeError(
                "FOREIGN_SCOPE_ACCEPTED"
            )

        for name in ("stage", "originals", "previews"):

            assert list(
                (destination / name).iterdir()
            ) == []

        print("TEST=PASS | FOREIGN_JOB_SCOPE_DENIED")

        # Test 3: promote the actual scanned document.

        result = promotion.promote(
            record=record,
            **kwargs,
        )

        assert (
            result["evidence"]["source_sha256"]
            == job["sha256"]
        )

        assert (
            result["evidence"]["preview"]["page_count"]
            == 2
        )

        assert (
            result["record"]["published"]["reused"]
            is False
        )

        print("TEST=PASS | REAL_JOB_PROMOTION")

        scope, original, bundle = (
            promotion.checked_output(
                root=destination,
                job=job,
                plan=plan,
                record=result["record"],
            )
        )

        manifest = (
            destination / "previews" /
            scope.version_id / "manifest.json"
        )

        identity_before = (
            original.stat().st_ino,
            manifest.stat().st_ino,
            sha256(manifest.read_bytes()).hexdigest(),
        )

        # Test 4: replay must reuse existing objects.

        replay = promotion.promote(
            record=record,
            **kwargs,
        )

        assert (
            replay["record"]["published"]["reused"]
            is True
        )

        assert (
            replay["evidence"]["preview"]
            == result["evidence"]["preview"]
        )

        assert (
            replay["evidence"]["published"]["storage_key"]
            == result["evidence"]["published"]["storage_key"]
        )

        identity_after = (
            original.stat().st_ino,
            manifest.stat().st_ino,
            sha256(manifest.read_bytes()).hexdigest(),
        )

        assert identity_before == identity_after

        print("TEST=PASS | IMMUTABLE_PROMOTION_REPLAY")

    finally:

        promotion.PROMOTION_ENABLED = False

    verify_source()

    print("SOURCE_JOB_PRESERVED=PASS")
    print("PROMOTION_TESTS=4/4")


elif payload["phase"] == "verify":

    assert os.statvfs(destination).f_flag & os.ST_RDONLY

    previous = payload["promoted"]

    evidence = promotion.verify_publication(
        root=destination,
        job=job,
        plan=plan,
        record=previous["record"],
    )

    assert evidence == previous["evidence"]

    verify_source()

    print("TEST=PASS | INDEPENDENT_PUBLICATION_REOPEN")
    print("PERSISTENT_PUBLICATION_VERIFIED=PASS")

    result = previous

else:

    raise RuntimeError("INVALID_PROMOTION_PHASE")


assert promotion.PROMOTION_ENABLED is False

print("PROMOTION_ACTIVATION=DISABLED")

print(
    "RESULT_JSON=" +
    json.dumps(result, sort_keys=True)
)
