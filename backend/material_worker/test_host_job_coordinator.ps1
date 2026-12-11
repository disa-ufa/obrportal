

        param(
            [scriptblock]$Code,
            [string]$BackendRoot
        )

        $ErrorActionPreference = "Stop"

        if ($null -eq $Code) {

            $Code = [scriptblock]::Create(
                [IO.File]::ReadAllText(
                    (Join-Path $PSScriptRoot "host_job_coordinator.ps1")
                )
            )
        }

        . $Code

        $DockerExe = Get-ObrDocker
        $WorkerImage = Get-ObrWorker

        $Parent = Join-Path $env:LOCALAPPDATA "ObrPortal\M4P9-20261111"

        Assert-ObrPath $Parent

        $RunLabel = "material-jobs-qualification-" + [Guid]::NewGuid().ToString("N").Substring(0,12)

        $Root = Join-Path $Parent $RunLabel

        $Created = $false

        try {

            Assert-ObrJob (
                !(Test-Path -LiteralPath $Root)
            ) "TEST_ROOT_ALREADY_EXISTS"

            New-Item -ItemType Directory -Path $Root | Out-Null

            $Created = $true

            $Operation = [Guid]::NewGuid().ToString()

            $JobDir = Join-Path $Root ("job-" + $Operation)

            $InputDir = Join-Path $JobDir "input"
            $InputFile = Join-Path $InputDir "payload"
            $Output = Join-Path $JobDir "output"

            New-Item -ItemType Directory -Path $JobDir | Out-Null
            New-Item -ItemType Directory -Path $InputDir | Out-Null

            $FixtureRunner = @'
from hashlib import sha256
import json
import sys
from uuid import UUID, uuid5, NAMESPACE_URL
from reportlab.pdfgen import canvas

payload = json.load(sys.stdin)

source = Path("/fixture/payload")

assert not source.exists()

document = canvas.Canvas(
    str(source), pagesize=(595, 842)
)

for number in (1, 2):

    document.drawString(
        40, 780,
        "OBRPORTAL coordinator qualification %d"
        % number,
    )

    document.showPage()

document.save()

source.chmod(0o444)

data = source.read_bytes()

assert 0 < len(data) < 65536

operation = str(UUID(payload["operation_id"]))

version_id = str(uuid5(
    NAMESPACE_URL,
    "distant-teacher-package-v1:version:" + operation,
))

print("SYNTHETIC_PDF_CREATED=PASS")

print(
    "RESULT_JSON=" +
    json.dumps({
        "sha256": sha256(data).hexdigest(),
        "size_bytes": len(data),
        "version_id": version_id,
    })
)
'@

            $Fixture = Invoke-ObrPhase `
                ((Get-ObrContainerArgs "worker" $RunLabel) + @(
                    "--mount", "type=bind,source=$InputDir,target=/fixture",
                    $WorkerImage, "python3"
                )) `
                $FixtureRunner `
                @{
                    operation_id = $Operation
                }

            $Job = @{
                competition_id = [Guid]::NewGuid().ToString()
                application_id = [Guid]::NewGuid().ToString()
                material_id = [Guid]::NewGuid().ToString()
                version_id = $Fixture.version_id
                operation_id = $Operation
                slot = "application_form"
                filename = "synthetic.pdf"
                declared_content_type = "application/pdf"
                sha256 = $Fixture.sha256
                size_bytes = [long]$Fixture.size_bytes
            }

            Assert-ObrJob (
                (Get-ObrHash $InputFile) -ceq $Job.sha256
            ) "FIXTURE_HASH_MISMATCH"

            Write-Host "`n--- TEST 1 / WRONG INPUT HASH ---"

            $Invalid = $Job.Clone()
            $Invalid["sha256"] = "0" * 64

            $Rejected = $false

            try {

                $null = Invoke-ObrMaterialJob `
                    $BackendRoot $Root $Invalid
            }
            catch {

                if ($_.Exception.Message -eq "JOB_INPUT_HASH_MISMATCH") {
                    $Rejected = $true
                }
                else {
                    throw
                }
            }

            Assert-ObrJob $Rejected "WRONG_HASH_ACCEPTED"

            Assert-ObrJob (
                !(Test-Path -LiteralPath $Output)
            ) "INVALID_JOB_OUTPUT_CREATED"

            Write-Host "TEST=PASS | WRONG_INPUT_HASH_DENIED"

            Write-Host "`n--- TEST 2 / EXCLUSIVE COORDINATOR LOCK ---"

            $Held = [IO.File]::Open(
                (Join-Path $Root "coordinator.lock"),
                [IO.FileMode]::OpenOrCreate,
                [IO.FileAccess]::ReadWrite,
                [IO.FileShare]::None
            )

            $Rejected = $false

            try {

                try {

                    $null = Invoke-ObrMaterialJob `
                        $BackendRoot $Root $Job
                }
                catch {

                    if ($_.Exception.Message -eq "COORDINATOR_BUSY") {
                        $Rejected = $true
                    }
                    else {
                        throw
                    }
                }
            }
            finally {

                $Held.Dispose()
            }

            Assert-ObrJob $Rejected "CONCURRENT_JOB_ACCEPTED"

            Assert-ObrJob (
                !(Test-Path -LiteralPath $Output)
            ) "BUSY_JOB_OUTPUT_CREATED"

            Write-Host "TEST=PASS | EXCLUSIVE_JOB_LOCK"

            Write-Host "`n--- TEST 3 / REAL END-TO-END JOB ---"

            $Result = Invoke-ObrMaterialJob `
                $BackendRoot $Root $Job

            Assert-ObrJob (
                $Result.state -ceq "verified_job_output"
            ) "JOB_NOT_VERIFIED"

            Assert-ObrJob (
                $Result.processed.previews.page_count -eq 2
            ) "JOB_PREVIEW_COUNT_INVALID"

            Assert-ObrJob (
                $Result.processed.published.sha256 -ceq $Job.sha256
            ) "JOB_ORIGINAL_HASH_INVALID"

            Assert-ObrJob (
                $Result.processed.scan.scan_clean -eq $true
            ) "JOB_SCAN_APPROVAL_MISSING"

            $Manifest = Join-Path $Output (
                "previews\" + $Job.version_id + "\manifest.json"
            )

            Assert-ObrPath $Manifest

            $ManifestHash = Get-ObrHash $Manifest

            Assert-ObrJob (
                $ManifestHash -ceq $Result.processed.previews.manifest_sha256
            ) "HOST_MANIFEST_HASH_MISMATCH"

            Write-Host "TEST=PASS | REAL_PDF_JOB"

            Write-Host "`n--- TEST 4 / EXISTING OUTPUT PROTECTION ---"

            $Rejected = $false

            try {

                $null = Invoke-ObrMaterialJob `
                    $BackendRoot $Root $Job
            }
            catch {

                if ($_.Exception.Message -eq "JOB_OUTPUT_ALREADY_EXISTS") {
                    $Rejected = $true
                }
                else {
                    throw
                }
            }

            Assert-ObrJob $Rejected "EXISTING_OUTPUT_REPROCESSING_ACCEPTED"

            Assert-ObrJob (
                (Get-ObrHash $Manifest) -ceq $ManifestHash
            ) "EXISTING_MANIFEST_CHANGED"

            Assert-ObrJob (
                (Get-ObrHash $InputFile) -ceq $Job.sha256
            ) "ORIGINAL_FIXTURE_CHANGED"

            Write-Host "TEST=PASS | EXISTING_OUTPUT_NOT_OVERWRITTEN"

            Write-Host "COORDINATOR_TESTS=4/4"

        }
        finally {

            $Remaining = & $DockerExe ps -a `
                --filter "label=obrportal.localjobroot=$RunLabel" `
                --format '{{.Names}}'

            Assert-ObrJob (
                $LASTEXITCODE -eq 0
            ) "TEST_CONTAINER_STATUS_FAILED"

            Assert-ObrJob (
                [string]::IsNullOrWhiteSpace(
                    [string]($Remaining -join "")
                )
            ) "TEST_CONTAINER_REMAINS"

            Write-Host "JOB_TEST_CONTAINERS_REMOVED=PASS"

            if ($Created -and (Test-Path -LiteralPath $Root)) {

                Assert-ObrPath $Root

                Assert-ObrJob (
                    (Split-Path -Parent $Root) -eq $Parent
                ) "TEST_CLEANUP_SCOPE_INVALID"

                Assert-ObrJob (
                    (Split-Path -Leaf $Root) -ceq $RunLabel
                ) "TEST_CLEANUP_NAME_INVALID"

                Remove-Item -LiteralPath $Root -Recurse -Force

                Assert-ObrJob (
                    !(Test-Path -LiteralPath $Root)
                ) "TEST_CLEANUP_FAILED"

                Write-Host "SYNTHETIC_JOB_ROOT_REMOVED=PASS"
            }
        }
    
