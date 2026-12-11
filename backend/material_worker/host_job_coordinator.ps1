

        # Trusted local host component.
        # Not an HTTP handler or public command interface.
        # Output is job-local, not an authoritative publication.
        # Never pass browser-supplied paths or scan receipts.

        function Assert-ObrJob($Condition, $Code) {
            if (!$Condition) { throw $Code }
        }

        function Get-ObrDocker {
            "C:\Program Files\Docker\Docker\resources\bin\docker.exe"
        }

        function Get-ObrWorker {
            "sha256:ce627690a2137dc3d896a93d2a4f9cd0abc8d739e6b4a0f9870e9998b61625fe"
        }

        function Get-ObrScanner {
            "sha256:13aeed94ad8a1623c024e06bb3b3eed368dad613558434d6f70ad91d128db40d"
        }

        function Get-ObrSignatures {
            "obr-mat4b1-signatures-1a45851fde"
        }

        function Get-ObrHash([string]$Path) {
            (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
        }

        function Assert-ObrPath([string]$Path) {

            Assert-ObrJob (
                Test-Path -LiteralPath $Path
            ) "JOB_PATH_MISSING"

            Assert-ObrJob (
                $Path -notmatch '[,"]'
            ) "JOB_PATH_UNSUPPORTED"

            $Item = Get-Item -LiteralPath $Path -Force

            Assert-ObrJob (
                !($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)
            ) "JOB_REPARSE_POINT_DENIED"
        }

        function Get-ObrSources([string]$BackendRoot) {

            $Mapping = @{
                "app.services.competition_package_policy" = @(
                    "app\services\competition_package_policy.py",
                    "EB016041AF30735E85554E0CA589A59BBFDBF23A1CC3BFB3D0EABB31B622B3E7"
                )
                "app.services.competition_package_staging" = @(
                    "app\services\competition_package_staging.py",
                    "1D7854192E67DF8D7398E6AEF1F25FC1A673130B7F62B2DD8A989FACBB6970E8"
                )
                "app.services.competition_package_objects" = @(
                    "app\services\competition_package_objects.py",
                    "62057A84372EB4A7818A1EFE388B4205D0D0831E9995F4EC3853DBE5365B8891"
                )
                "app.services.competition_package_image_validation" = @(
                    "app\services\competition_package_image_validation.py",
                    "8382C6B01A309FB0743111566739E094370B96DB9052F4F15455D69525F0AAFD"
                )
                "pdf_validation" = @(
                    "material_worker\pdf_validation.py",
                    "19E668F778C1530068A353BB9CA1ED3E7FF24782ADABF1866A2C53AD6D50F519"
                )
                "word_validation" = @(
                    "material_worker\word_validation.py",
                    "3CDECD0BA2406A0A12FB1144C21F7BF539EE158953BA4EB80E92A095626CE604"
                )
                "video_validation" = @(
                    "material_worker\video_validation.py",
                    "55B8ABC02743ADE665665E606153E6409C7E3FE78152F42A006DF227C537A2CC"
                )
                "preview_bundle" = @(
                    "material_worker\preview_bundle.py",
                    "E53A09F272FCAA33B3C46E58D15065818F6BCD042A245E407A8E27CCF49D0346"
                )
                "package_processing" = @(
                    "material_worker\package_processing.py",
                    "F25AB71CCBAD4E830BB0FCB28D67B9D0A8BA8322CBB47E2F3B407C2CE13957BB"
                )
            }

            $Encoding = New-Object System.Text.UTF8Encoding($false)

            $Sources = @{}

            foreach ($Name in $Mapping.Keys) {

                $Path = Join-Path $BackendRoot $Mapping[$Name][0]

                Assert-ObrPath $Path

                $Bytes = [IO.File]::ReadAllBytes($Path)

                $Hasher = [Security.Cryptography.SHA256]::Create()

                try {
                    $Digest = [BitConverter]::ToString(
                        $Hasher.ComputeHash($Bytes)
                    ).Replace("-", "")
                }
                finally {
                    $Hasher.Dispose()
                }

                $ExpectedDigest = [string]$Mapping[$Name][1]

                if (
                    $ExpectedDigest -cnotmatch '^[A-F0-9]{64}$'
                ) {

                    Write-Host "INVALID_HASH_MODULE=$Name"
                    Write-Host "EXPECTED_HASH_LENGTH=$($ExpectedDigest.Length)"

                    throw "COORDINATOR_EXPECTED_HASH_INVALID"
                }

                if ($Digest -cne $ExpectedDigest) {

                    Write-Host "HASH_MISMATCH_MODULE=$Name"
                    Write-Host "EXPECTED_SHA256=$ExpectedDigest"
                    Write-Host "ACTUAL_SHA256=$Digest"

                    throw "COORDINATOR_SOURCE_HASH_MISMATCH"
                }

                Write-Host "COORDINATOR_SOURCE=PASS | $Name"

                $Sources[$Name] = $Encoding.GetString($Bytes)
            }

            return $Sources
        }

        function Get-ObrContainerArgs(
            [string]$Kind,
            [string]$RunLabel
        ) {

            $Common = @(
                "run",
                "--rm",
                "--interactive",
                "--pull", "never",
                "--name", (
                    "obr-mat-job-" +
                    [Guid]::NewGuid().ToString("N").Substring(0,16)
                ),
                "--label", "obrportal.localjobroot=$RunLabel",
                "--network", "none",
                "--read-only",
                "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges:true",
                "--pids-limit", "96",
                "--cpus", "1"
            )

            if ($Kind -ceq "worker") {
                return $Common + @(
                    "--memory", "768m",
                    "--memory-swap", "768m",
                    "--user", "10001:10001",
                    "--env", "ENVIRONMENT=local",
                    "--env", "OBR_LOCAL_UNSCANNED_TEST=1",
                    "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=128m,mode=1777"
                )
            }

            if ($Kind -ceq "scanner") {

                $Volume = Get-ObrSignatures

                return $Common + @(
                    "--memory", "1536m",
                    "--memory-swap", "1536m",
                    "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=256m,mode=1777",
                    "--mount", "type=volume,source=$Volume,target=/var/lib/clamav,readonly"
                )
            }

            throw "UNKNOWN_CONTAINER_KIND"
        }

        function Invoke-ObrPhase(
            [string[]]$DockerArgs,
            [string]$Runner,
            $Payload
        ) {

            $DockerExe = Get-ObrDocker

            $Encoding = New-Object System.Text.UTF8Encoding($false)

            $Isolation = @'
import os
from pathlib import Path

assert os.geteuid() != 0
assert os.statvfs("/").f_flag & os.ST_RDONLY

assert {
    path.name
    for path in Path("/sys/class/net").iterdir()
} == {"lo"}

assert not Path("/var/run/docker.sock").exists()
assert not Path("/storage-m4p9").exists()

for key in (
    "DATABASE_URL", "SECRET_KEY",
    "REDIS_URL", "MINIO_ROOT_PASSWORD",
):
    assert key not in os.environ

print("JOB_CONTAINER_ISOLATION=PASS")
'@

            $FullRunner = $Isolation + "`n" + $Runner

            $Transport = @{
                runner = [Convert]::ToBase64String(
                    $Encoding.GetBytes(
                        $FullRunner.Replace("`r`n", "`n")
                    )
                )
                payload = (
                    $Payload |
                        ConvertTo-Json -Compress -Depth 40
                )
            } | ConvertTo-Json -Compress

            $Bootstrap = "import base64,io,json,sys; p=json.load(sys.stdin); sys.stdin=io.StringIO(p['payload']); exec(compile(base64.b64decode(p['runner']),'<OBR-JOB>','exec'))"

            $ProcessHelper = Join-Path $PSScriptRoot "host_publication_process.ps1"
            if (!(Get-Command Invoke-ObrBoundedProcess -ErrorAction SilentlyContinue)) {
                . $ProcessHelper
            }
            $Arguments = @("--context", "desktop-linux") + $DockerArgs + @("-B", "-c", $Bootstrap)
            try {
                $Reply = Invoke-ObrBoundedProcess $DockerExe $Arguments $Transport `
                    -TimeoutSeconds 420 -InputLimit 8388608 -OutputLimit 262145
            }
            catch {
                $NameIndex = [Array]::IndexOf($DockerArgs, "--name")
                $LabelIndex = [Array]::IndexOf($DockerArgs, "--label")
                if ($NameIndex -ge 0 -and $LabelIndex -ge 0) {
                    $Name = $DockerArgs[$NameIndex + 1]
                    $OwnerLabel = $DockerArgs[$LabelIndex + 1]
                    if ($Name -cmatch '^obr-mat-job-[a-f0-9]{16}$' -and
                        $OwnerLabel -cmatch '^obrportal\.localjobroot=material-jobs-[a-zA-Z0-9-]+$') {
                        $Owned = Invoke-ObrBoundedProcess $DockerExe @(
                            "--context", "desktop-linux", "ps", "-aq", "--no-trunc",
                            "--filter", "name=^/$Name$", "--filter", "label=$OwnerLabel"
                        ) -TimeoutSeconds 10
                        Assert-ObrJob ($Owned.exit_code -eq 0) "JOB_PROCESS_INSPECTION_FAILED"
                        $Id = $Owned.stdout.Trim()
                        if ($Id) {
                            Assert-ObrJob ($Id -cmatch '^[a-f0-9]{64}$') "JOB_PROCESS_ID_INVALID"
                            $Removed = Invoke-ObrBoundedProcess $DockerExe @(
                                "--context", "desktop-linux", "rm", "-f", $Id
                            ) -TimeoutSeconds 15
                            Assert-ObrJob ($Removed.exit_code -eq 0) "JOB_PROCESS_CLEANUP_FAILED"
                        }
                    }
                }
                throw "JOB_PROCESS_INCOMPLETE"
            }
            $Lines = $Reply.stdout -split '\r?\n' | Where-Object { $_ }
            $ExitCode = $Reply.exit_code

            $Records = @()

            foreach ($Line in $Lines) {
                if ($Line -like "RESULT_JSON=*") {
                    $Records += $Line
                }
                else {
                    Write-Host $Line
                }
            }

            Assert-ObrJob (
                $ExitCode -eq 0
            ) "JOB_CONTAINER_FAILED"

            Assert-ObrJob (
                $Records.Count -eq 1
            ) "JOB_RESULT_MISSING_OR_AMBIGUOUS"

            $Record = $Records[0].Substring(
                "RESULT_JSON=".Length
            ) | ConvertFrom-Json

            Assert-ObrJob (
                $Record -is [PSCustomObject]
            ) "JOB_RESULT_NOT_OBJECT"

            return $Record
        }

        # Trusted host preflight result, obtained from the pinned writer via
        # Invoke-ObrPublicationJson. Never construct from a browser payload.
        function Assert-ObrLocalAuthorizedPlan($Job, $AuthorizedPlan) {
            Assert-ObrJob ($env:COMPUTERNAME -ceq "DESKTOP-FN8AGO5") "LOCAL_TEST_HOST_DENIED"
            Assert-ObrJob ($null -ne $AuthorizedPlan) "LOCAL_TEST_PREFLIGHT_REQUIRED"
            Assert-ObrJob ($AuthorizedPlan.synthetic -is [bool] -and $AuthorizedPlan.synthetic -eq $true) "LOCAL_TEST_SYNTHETIC_REQUIRED"
            Assert-ObrJob ($AuthorizedPlan.actor_id -is [string] -and $AuthorizedPlan.actor_id -cmatch '^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$') "LOCAL_TEST_ACTOR_INVALID"
            Assert-ObrJob (($AuthorizedPlan.application_version -is [int] -or $AuthorizedPlan.application_version -is [long]) -and $AuthorizedPlan.application_version -gt 0) "LOCAL_TEST_VERSION_INVALID"
            foreach ($Field in @("competition_id","application_id","material_id","version_id","operation_id","slot","filename","declared_content_type")) {
                Assert-ObrJob ($AuthorizedPlan.$Field -is [string] -and $Job[$Field] -is [string] -and $AuthorizedPlan.$Field -ceq $Job[$Field]) "LOCAL_TEST_PREFLIGHT_SCOPE_MISMATCH"
            }
            Assert-ObrJob (($AuthorizedPlan.size_bytes -is [int] -or $AuthorizedPlan.size_bytes -is [long]) -and $AuthorizedPlan.size_bytes -eq $Job.size_bytes) "LOCAL_TEST_PREFLIGHT_SIZE_MISMATCH"
            Assert-ObrJob (($AuthorizedPlan.max_bytes -is [int] -or $AuthorizedPlan.max_bytes -is [long]) -and $Job.size_bytes -gt 0 -and $Job.size_bytes -le $AuthorizedPlan.max_bytes) "LOCAL_TEST_PREFLIGHT_LIMIT_MISMATCH"
            Assert-ObrJob ($Job.slot -cne "video_profile") "LOCAL_TEST_VIDEO_DENIED"
        }

        function Invoke-ObrMaterialJob(
            [string]$BackendRoot,
            [string]$JobsRoot,
            $Job,
            $AuthorizedPlan
        ) {

            $DockerExe = Get-ObrDocker
            $WorkerImage = Get-ObrWorker
            $ScannerImage = Get-ObrScanner

            Assert-ObrJob (
                $env:COMPUTERNAME -eq "DESKTOP-FN8AGO5"
            ) "WRONG_COMPUTER"

            Assert-ObrJob (
                (& $DockerExe context show) -eq "desktop-linux"
            ) "WRONG_DOCKER_CONTEXT"

            $Parent = Join-Path $env:LOCALAPPDATA "ObrPortal\M4P9-20261111"

            $JobsRoot = [IO.Path]::GetFullPath($JobsRoot)

            Assert-ObrPath $Parent
            Assert-ObrPath $JobsRoot

            Assert-ObrJob (
                (Split-Path -Parent $JobsRoot) -eq $Parent
            ) "JOB_ROOT_OUTSIDE_APPROVED_PARENT"

            $RunLabel = Split-Path -Leaf $JobsRoot

            Assert-ObrJob (
                $RunLabel -match '^material-jobs-[a-zA-Z0-9-]+$'
            ) "JOB_ROOT_NAME_INVALID"

            $UuidPattern = '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'

            foreach ($Field in @(
                "competition_id",
                "application_id",
                "material_id",
                "version_id",
                "operation_id"
            )) {

                Assert-ObrJob (
                    ([string]$Job[$Field]) -cmatch $UuidPattern
                ) "JOB_IDENTITY_INVALID"
            }

            Assert-ObrJob (
                ([string]$Job.sha256) -cmatch '^[a-f0-9]{64}$'
            ) "JOB_HASH_INVALID"

            Assert-ObrJob (
                $Job.size_bytes -is [int] -or $Job.size_bytes -is [long]
            ) "JOB_SIZE_TYPE_INVALID"

            Assert-ObrJob ($Job.size_bytes -gt 0) "JOB_SIZE_INVALID"
            Assert-ObrJob ($Job.size_bytes -le 500MB) "JOB_SIZE_EXCEEDED"

            $Slots = @(
                "application_form",
                "personal_data_consent",
                "nomination_protocol",
                "lesson_plan",
                "presentation",
                "interactive_instruction",
                "poster",
                "profile_photo_1",
                "profile_photo_2",
                "profile_photo_3",
                "video_profile"
            )

            Assert-ObrJob (
                $Slots -ccontains $Job.slot
            ) "JOB_SLOT_INVALID"

            # Every job uses a fixed directory derived from
            # an internal operation ID, not a supplied path.

            $JobDir = Join-Path $JobsRoot ("job-" + $Job.operation_id)

            $InputDir = Join-Path $JobDir "input"
            $InputFile = Join-Path $InputDir "payload"
            $Output = Join-Path $JobDir "output"
            $LockPath = Join-Path $JobsRoot "coordinator.lock"

            Assert-ObrPath $JobDir
            Assert-ObrPath $InputDir
            Assert-ObrPath $InputFile

            Assert-ObrJob (
                Test-Path -LiteralPath $InputFile -PathType Leaf
            ) "JOB_INPUT_NOT_FILE"

            if (Test-Path -LiteralPath $LockPath) {
                Assert-ObrPath $LockPath
            }

            # Exclusive host lock: one active job in this root.
            # The lock file is not deleted between operations.

            $Lock = $null

            try {
                $Lock = [IO.File]::Open(
                    $LockPath,
                    [IO.FileMode]::OpenOrCreate,
                    [IO.FileAccess]::ReadWrite,
                    [IO.FileShare]::None
                )
            }
            catch [IO.IOException] {
                throw "COORDINATOR_BUSY"
            }

            try {

                Assert-ObrJob (
                    !(Test-Path -LiteralPath $Output)
                ) "JOB_OUTPUT_ALREADY_EXISTS"

                Assert-ObrJob (
                    (Get-Item -LiteralPath $InputFile).Length -eq $Job.size_bytes
                ) "JOB_INPUT_SIZE_MISMATCH"

                Assert-ObrJob (
                    (Get-ObrHash $InputFile) -ceq $Job.sha256
                ) "JOB_INPUT_HASH_MISMATCH"

                $Sources = Get-ObrSources $BackendRoot

                Assert-ObrLocalAuthorizedPlan $Job $AuthorizedPlan
                $Actual = & $DockerExe image inspect --format '{{.Id}}' $WorkerImage
                Assert-ObrJob ($LASTEXITCODE -eq 0 -and $Actual -ceq $WorkerImage) "JOB_IMAGE_MISMATCH"
                $Scan = [PSCustomObject]@{
                    engine = 'local-test-not-scanned'
                    engine_version = 'not-run'
                    source_sha256 = $Job.sha256
                    source_size_bytes = $Job.size_bytes
                    scan_clean = $false
                }
                Write-Host "ANTIVIRUS_NOT_RUN_LOCAL_TEST=YES"

                Assert-ObrJob (
                    $Scan.source_sha256 -ceq $Job.sha256
                ) "SCAN_HASH_MISMATCH"

                Assert-ObrJob (
                    $Scan.source_size_bytes -eq $Job.size_bytes
                ) "SCAN_SIZE_MISMATCH"

                Assert-ObrJob (
                    (Get-ObrHash $InputFile) -ceq $Job.sha256
                ) "JOB_INPUT_CHANGED_AFTER_SCAN"

                Write-Host "LOCAL_TEST_INPUT_IDENTITY=PASS"

                # Output is created only after the local scope and input checks.
                # All writable data is isolated to this job.

                New-Item -ItemType Directory -Path $Output | Out-Null

                $WorkerRunner = @'
from dataclasses import asdict
from hashlib import sha256
import json
import sys
import types

payload = json.load(sys.stdin)
job = payload["job"]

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
    module.__file__ = "<OBR-JOB:" + name + ">"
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
    "app.services.competition_package_image_validation",
    "pdf_validation",
    "word_validation",
    "video_validation",
    "preview_bundle",
    "package_processing",
):
    load(name)


import package_processing as p
import preview_bundle as preview
import pdf_validation as pdf

assert p.PROCESSING_ENABLED is False
assert p.policy.UPLOAD_ENABLED is False

source = Path("/input-file")
output = Path("/output")

assert os.statvfs(source).f_flag & os.ST_RDONLY
assert source.is_file()
assert not source.is_symlink()

assert source.stat().st_size == job["size_bytes"]
assert pdf.digest(source) == job["sha256"]

scan = p.ScanEvidence(**payload["scan"])

assert p.local_unscanned_allowed(job["application_id"])
assert job["slot"] != "video_profile"
assert scan.scan_clean is False
assert scan.engine == "local-test-not-scanned"
assert scan.engine_version == "not-run"
assert scan.source_sha256 == job["sha256"]
assert scan.source_size_bytes == job["size_bytes"]

scope = preview.Scope(
    competition_id=job["competition_id"],
    application_id=job["application_id"],
    material_id=job["material_id"],
    version_id=job["version_id"],
    slot=job["slot"],
    source_sha256=job["sha256"],
)

preview.check_scope(scope)

assert scope.version_id == p.canonical_version_id(
    job["operation_id"]
)

expected_type = p.policy.expected_content_type(
    job["slot"], job["filename"]
)

p.policy.validate_upload_metadata(
    slot=job["slot"],
    filename=job["filename"],
    size_bytes=job["size_bytes"],
    declared_content_type=job["declared_content_type"],
)

roots = {
    "stage_root": output / "stage",
    "object_root": output / "originals",
    "preview_root": output / "previews",
    "work_root": output / "work",
}

if payload["phase"] == "process":

    assert list(output.iterdir()) == []

    for root in roots.values():

        root.mkdir(mode=0o700)
        p.staging.private_root(root)

    p.PROCESSING_ENABLED = True

    try:

        with source.open("rb") as reader:

            with p.staging.stage_upload(
                root=roots["stage_root"],
                slot=job["slot"],
                filename=job["filename"],
                declared_size=job["size_bytes"],
                declared_content_type=job["declared_content_type"],
                expected_sha256=job["sha256"],
                chunks=iter(
                    lambda: reader.read(65536),
                    b"",
                ),
            ) as staged:

                processed = p.process_staged(
                    staged=staged,
                    scan=scan,
                    scope=scope,
                    operation_id=job["operation_id"],
                    render_previews=(job["slot"] == "video_profile"),
                    **roots,
                )

        result = asdict(processed)

    finally:

        p.PROCESSING_ENABLED = False

    assert processed.scope == scope
    assert processed.scan == scan
    assert processed.detected_content_type == expected_type

    print("JOB_PROCESSING_COMPLETE=PASS")

elif payload["phase"] == "verify":

    assert os.statvfs(output).f_flag & os.ST_RDONLY

    result = payload["processed"]

    assert result["scope"] == asdict(scope)
    assert result["scan"] == asdict(scan)
    assert result["operation_id"] == job["operation_id"]
    assert result["filename"] == job["filename"]
    assert result["detected_content_type"] == expected_type

    original = result["published"]
    bundle = result["previews"]

    assert original["sha256"] == job["sha256"]
    assert original["size_bytes"] == job["size_bytes"]

    path = p.objects.resolve_verified_object(
        object_root=roots["object_root"],
        competition_id=scope.competition_id,
        application_id=scope.application_id,
        operation_id=job["operation_id"],
        key=original["storage_key"],
        size_bytes=original["size_bytes"],
        checksum=original["sha256"],
    )

    assert pdf.digest(path) == job["sha256"]

    if bundle.get("schema") == p.ORIGINAL_ONLY_SCHEMA:
        assert bundle == {"schema": p.ORIGINAL_ONLY_SCHEMA, "version_id": scope.version_id}
        assert scope.slot != "video_profile"
        assert not list(roots["preview_root"].iterdir())
    else:
        verified = preview.verify_bundle(
            root=roots["preview_root"],
            scope=scope,
            expected_manifest_sha256=bundle["manifest_sha256"],
        )
        assert asdict(verified) == bundle
        assert {item.name for item in roots["preview_root"].iterdir()} == {scope.version_id}

    print("INDEPENDENT_JOB_ORIGINAL_VERIFICATION=PASS")
    print("INDEPENDENT_JOB_ORIGINAL_ONLY_VERIFICATION=PASS" if bundle.get("schema") == p.ORIGINAL_ONLY_SCHEMA else "INDEPENDENT_JOB_PREVIEW_VERIFICATION=PASS")

else:

    raise RuntimeError("INVALID_JOB_PHASE")


assert list(roots["stage_root"].iterdir()) == []
assert list(roots["work_root"].iterdir()) == []

assert pdf.digest(source) == job["sha256"]
assert p.PROCESSING_ENABLED is False
assert p.policy.UPLOAD_ENABLED is False

print(
    "RESULT_JSON=" +
    json.dumps({
        "schema": "obrportal-job-result-v1",
        "phase": payload["phase"],
        "processed": result,
    }, sort_keys=True)
)
'@

                $WorkerPayload = @{
                    phase = "process"
                    sources = $Sources
                    job = $Job
                    scan = $Scan
                }

                $Processed = Invoke-ObrPhase `
                    ((Get-ObrContainerArgs "worker" $RunLabel) + @(
                        "--mount", "type=bind,source=$InputFile,target=/input-file,readonly",
                        "--mount", "type=bind,source=$Output,target=/output",
                        $WorkerImage, "python3"
                    )) `
                    $WorkerRunner `
                    $WorkerPayload

                Assert-ObrJob (
                    $Processed.schema -ceq "obrportal-job-result-v1"
                ) "JOB_PROCESS_RESULT_SCHEMA_INVALID"

                Assert-ObrJob (
                    $Processed.phase -ceq "process"
                ) "JOB_PROCESS_RESULT_PHASE_INVALID"

                $WorkerPayload["phase"] = "verify"
                $WorkerPayload["processed"] = $Processed.processed

                $Verified = Invoke-ObrPhase `
                    ((Get-ObrContainerArgs "worker" $RunLabel) + @(
                        "--mount", "type=bind,source=$InputFile,target=/input-file,readonly",
                        "--mount", "type=bind,source=$Output,target=/output,readonly",
                        $WorkerImage, "python3"
                    )) `
                    $WorkerRunner `
                    $WorkerPayload

                Assert-ObrJob (
                    $Verified.schema -ceq "obrportal-job-result-v1"
                ) "JOB_VERIFY_SCHEMA_INVALID"

                Assert-ObrJob (
                    $Verified.phase -ceq "verify"
                ) "JOB_VERIFY_PHASE_INVALID"

                $Record = $Verified.processed

                Assert-ObrJob (
                    $Record.operation_id -ceq $Job.operation_id
                ) "JOB_RESULT_OPERATION_MISMATCH"

                Assert-ObrJob (
                    $Record.scope.version_id -ceq $Job.version_id
                ) "JOB_RESULT_VERSION_MISMATCH"

                Assert-ObrJob (
                    $Record.published.sha256 -ceq $Job.sha256
                ) "JOB_RESULT_HASH_MISMATCH"

                Assert-ObrJob (
                    $Record.scan.source_sha256 -ceq $Job.sha256
                ) "JOB_RESULT_SCAN_HASH_MISMATCH"

                Assert-ObrJob (
                    $Record.previews.version_id -ceq $Job.version_id
                ) "JOB_RESULT_PREVIEW_VERSION_MISMATCH"

                if ($Record.previews.schema -ceq "contest-original-only-v1") {
                    Assert-ObrJob ($Job.slot -cne "video_profile") "JOB_ORIGINAL_ONLY_SLOT_INVALID"
                } else {
                    Assert-ObrJob (
                        $Record.previews.manifest_sha256 -cmatch '^[a-f0-9]{64}$'
                    ) "JOB_RESULT_MANIFEST_INVALID"
                }

                Assert-ObrJob (
                    (Get-ObrHash $InputFile) -ceq $Job.sha256
                ) "JOB_INPUT_CHANGED"

                Write-Host "JOB_EVIDENCE_CHAIN=PASS"
                Write-Host "JOB_LOCAL_OUTPUT_VERIFIED=PASS"

                return @{
                    schema = "obrportal-coordinator-result-v1"
                    state = "verified_job_output"
                    operation_id = $Job.operation_id
                    processed = $Record
                }

            }
            finally {

                $Lock.Dispose()

                # Preserve job-local output after failures.
                # Do not delete uncertain publications here.

                Write-Host "COORDINATOR_LOCK_RELEASED=PASS"
            }
        }
    
