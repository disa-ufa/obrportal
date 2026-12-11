

        param(
            [scriptblock]$QueueCode,
            [string]$BackendRoot
        )

        $ErrorActionPreference = "Stop"

        $CoordinatorFile = Join-Path $BackendRoot `
            "material_worker\host_job_coordinator.ps1"

        $CoordinatorHash = (
            Get-FileHash -LiteralPath $CoordinatorFile -Algorithm SHA256
        ).Hash

        if ($CoordinatorHash -cne "1E2EF33593941E1A1CC799E4498C325623F3FF92411FA1088A3EA706C6FC96AD") {
            throw "COORDINATOR_BASELINE_CHANGED"
        }

        . $CoordinatorFile

        if ($null -eq $QueueCode) {

            $QueueFile = Join-Path $BackendRoot `
                "material_worker\host_job_queue.ps1"

            $QueueCode = [scriptblock]::Create(
                [IO.File]::ReadAllText($QueueFile)
            )
        }

        . $QueueCode

        $Parent = Join-Path $env:LOCALAPPDATA "ObrPortal\M4P9-20261111"

        Assert-ObrPath $Parent

        $Label = "material-jobs-queue-test-" + `
            [Guid]::NewGuid().ToString("N").Substring(0,12)

        $Root = Join-Path $Parent $Label

        $Created = $false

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
        "OBRPORTAL queue test page %d" % number,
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

print(
    "RESULT_JSON=" +
    json.dumps({
        "sha256": sha256(data).hexdigest(),
        "size_bytes": len(data),
        "version_id": version_id,
    })
)
'@

        function New-TestJob {

            $Operation = [Guid]::NewGuid().ToString()

            $Directory = Join-Path $Root ("job-" + $Operation)

            $InputDir = Join-Path $Directory "input"

            New-Item -ItemType Directory -Path $Directory | Out-Null
            New-Item -ItemType Directory -Path $InputDir | Out-Null

            $Fixture = Invoke-ObrPhase `
                ((Get-ObrContainerArgs "worker" $Label) + @(
                    "--mount", "type=bind,source=$InputDir,target=/fixture",
                    (Get-ObrWorker), "python3"
                )) `
                $FixtureRunner `
                @{
                    operation_id = $Operation
                }

            return @{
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
        }

        function Expect-Denied(
            [scriptblock]$Action,
            [string]$ExpectedCode
        ) {

            $Rejected = $false

            try {
                $null = & $Action
            }
            catch {

                if ($_.Exception.Message -ceq $ExpectedCode) {
                    $Rejected = $true
                }
                else {
                    throw
                }
            }

            Assert-ObrQueue $Rejected "EXPECTED_REJECTION_MISSING"
        }

        try {

            Assert-ObrQueue (
                !(Test-Path -LiteralPath $Root)
            ) "TEST_ROOT_ALREADY_EXISTS"

            New-Item -ItemType Directory -Path $Root | Out-Null

            $Created = $true

            $Job = New-TestJob

            $JobDir = Get-ObrQueueJobDir $Root $Job.operation_id

            Write-Host "`n--- TEST 1 / DURABLE REQUEST ---"

            $Enqueued = Add-ObrQueueJob $Root $Job

            Assert-ObrQueue (
                $Enqueued.state -ceq "pending"
            ) "ENQUEUE_STATE_INVALID"

            Assert-ObrQueue (
                (Get-ObrQueueState $JobDir) -ceq "pending"
            ) "PENDING_REQUEST_NOT_PERSISTED"

            $PendingRecord = Read-ObrQueueJson (
                Join-Path $JobDir "pending.json"
            )

            Assert-ObrQueue (
                $PendingRecord.job.sha256 -ceq $Job.sha256
            ) "PERSISTENT_REQUEST_HASH_MISMATCH"

            Write-Host "TEST=PASS | DURABLE_PENDING_REQUEST"

            Write-Host "`n--- TEST 2 / DUPLICATE OPERATION ---"

            Expect-Denied `
                { Add-ObrQueueJob $Root $Job } `
                "QUEUE_OPERATION_ALREADY_REGISTERED"

            Write-Host "TEST=PASS | DUPLICATE_OPERATION_DENIED"

            Write-Host "`n--- TEST 3 / DISPATCHER LOCK ---"

            $Held = Enter-ObrQueueLock $Root

            try {

                Expect-Denied `
                    { Invoke-ObrQueueNext $BackendRoot $Root } `
                    "QUEUE_DISPATCHER_BUSY"

            }
            finally {
                $Held.Dispose()
            }

            Assert-ObrQueue (
                (Get-ObrQueueState $JobDir) -ceq "pending"
            ) "BUSY_DISPATCH_CHANGED_STATE"

            Write-Host "TEST=PASS | EXCLUSIVE_DISPATCHER"

            Write-Host "`n--- TEST 4 / REAL QUEUED PDF ---"

            $Result = Invoke-ObrQueueNext $BackendRoot $Root

            Assert-ObrQueue (
                $Result.state -ceq "verified"
            ) "QUEUE_REAL_JOB_NOT_VERIFIED"

            Assert-ObrQueue (
                $Result.operation_id -ceq $Job.operation_id
            ) "QUEUE_REAL_JOB_ID_MISMATCH"

            Assert-ObrQueue (
                (Get-ObrQueueState $JobDir) -ceq "verified"
            ) "VERIFIED_STATE_NOT_PERSISTED"

            $ReceiptPath = Join-Path $JobDir "receipt.json"

            $Receipt = Read-ObrQueueJson $ReceiptPath

            Assert-ObrQueue (
                $Receipt.result.processed.previews.page_count -eq 2
            ) "QUEUE_PREVIEW_COUNT_INVALID"

            Assert-ObrQueue (
                $Receipt.result.processed.published.sha256 -ceq $Job.sha256
            ) "QUEUE_RECEIPT_HASH_MISMATCH"

            $ReceiptHash = Get-ObrHash $ReceiptPath

            $Manifest = Join-Path $JobDir (
                "output\previews\" +
                $Job.version_id +
                "\manifest.json"
            )

            $ManifestHash = Get-ObrHash $Manifest

            Assert-ObrQueue (
                $ManifestHash -ceq $Receipt.result.processed.previews.manifest_sha256
            ) "QUEUE_MANIFEST_HASH_MISMATCH"

            Write-Host "TEST=PASS | REAL_PDF_QUEUE_PROCESSING"

            Write-Host "`n--- TEST 5 / NO DUPLICATE DISPATCH ---"

            $Idle = Invoke-ObrQueueNext $BackendRoot $Root

            Assert-ObrQueue (
                $Idle.state -ceq "idle"
            ) "VERIFIED_JOB_DISPATCHED_AGAIN"

            Expect-Denied `
                { Add-ObrQueueJob $Root $Job } `
                "QUEUE_OPERATION_ALREADY_REGISTERED"

            Assert-ObrQueue (
                (Get-ObrHash $ReceiptPath) -ceq $ReceiptHash
            ) "VERIFIED_RECEIPT_CHANGED"

            Write-Host "TEST=PASS | VERIFIED_JOB_NOT_REPLAYED"

            Write-Host "`n--- TEST 6 / FAILED JOB PRESERVATION ---"

            $BadJob = New-TestJob

            $BadDir = Get-ObrQueueJobDir `
                $Root $BadJob.operation_id

            $null = Add-ObrQueueJob $Root $BadJob

            # Change only a newly generated synthetic input.
            # The queued SHA-256 must no longer match.

            $BadInput = Join-Path $BadDir "input\payload"

            $File = Get-Item -LiteralPath $BadInput

            $File.IsReadOnly = $false

            $Bytes = [IO.File]::ReadAllBytes($BadInput)

            $Bytes[0] = $Bytes[0] -bxor 1

            [IO.File]::WriteAllBytes(
                $BadInput, $Bytes
            )

            Expect-Denied `
                { Invoke-ObrQueueNext $BackendRoot $Root } `
                "JOB_INPUT_HASH_MISMATCH"

            Assert-ObrQueue (
                (Get-ObrQueueState $BadDir) -ceq "uncertain"
            ) "FAILED_JOB_NOT_QUARANTINED"

            Assert-ObrQueue (
                !(Test-Path -LiteralPath (
                    Join-Path $BadDir "receipt.json"
                ))
            ) "FAILED_JOB_RECEIPT_CREATED"

            Assert-ObrQueue (
                !(Test-Path -LiteralPath (
                    Join-Path $BadDir "output"
                ))
            ) "FAILED_JOB_OUTPUT_CREATED"

            Write-Host "TEST=PASS | FAILED_JOB_NO_SUCCESS_RECEIPT"

            Write-Host "`n--- TEST 7 / INTERRUPTED JOB RECOVERY ---"

            $Interrupted = New-TestJob

            $InterruptedDir = Get-ObrQueueJobDir `
                $Root $Interrupted.operation_id

            $null = Add-ObrQueueJob $Root $Interrupted

            # Simulate interruption after claiming a job.
            # No real worker is killed.

            [IO.File]::Move(
                (Join-Path $InterruptedDir "pending.json"),
                (Join-Path $InterruptedDir "running.json")
            )

            Expect-Denied `
                { Invoke-ObrQueueNext $BackendRoot $Root } `
                "QUEUE_RECOVERY_REQUIRED"

            $Recovery = Recover-ObrQueueInterrupted $Root

            Assert-ObrQueue (
                $Recovery.recovered -eq 1
            ) "RECOVERY_COUNT_INVALID"

            Assert-ObrQueue (
                $Recovery.automatic_retry -eq $false
            ) "UNSAFE_AUTOMATIC_RETRY"

            Assert-ObrQueue (
                (Get-ObrQueueState $InterruptedDir) -ceq "uncertain"
            ) "INTERRUPTED_JOB_NOT_QUARANTINED"

            $Idle = Invoke-ObrQueueNext $BackendRoot $Root

            Assert-ObrQueue (
                $Idle.state -ceq "idle"
            ) "UNCERTAIN_JOB_REPLAYED"

            Assert-ObrQueue (
                (Get-ObrQueueState $JobDir) -ceq "verified"
            ) "RECOVERY_CHANGED_VERIFIED_STATE"

            Assert-ObrQueue (
                (Get-ObrHash $ReceiptPath) -ceq $ReceiptHash
            ) "RECOVERY_CHANGED_VERIFIED_RECEIPT"

            Assert-ObrQueue (
                (Get-ObrHash $Manifest) -ceq $ManifestHash
            ) "RECOVERY_CHANGED_VERIFIED_MANIFEST"

            $Again = Recover-ObrQueueInterrupted $Root

            Assert-ObrQueue (
                $Again.recovered -eq 0
            ) "RECOVERY_NOT_IDEMPOTENT"

            Write-Host "TEST=PASS | INTERRUPTED_JOB_RECOVERY"

            Write-Host "QUEUE_TESTS=7/7"
            Write-Host "VERIFIED_JOB_PRESERVED=PASS"
            Write-Host "UNCERTAIN_JOBS_NOT_REPLAYED=PASS"
            Write-Host "RECOVERY_IDEMPOTENT=PASS"

        }
        finally {

            Assert-ObrQueueNoContainers $Root

            Write-Host "TEST_JOB_CONTAINERS_REMOVED=PASS"

            if ($Created -and (Test-Path -LiteralPath $Root)) {

                Assert-ObrPath $Root

                Assert-ObrQueue (
                    (Split-Path -Parent $Root) -eq $Parent
                ) "TEST_CLEANUP_SCOPE_INVALID"

                Assert-ObrQueue (
                    (Split-Path -Leaf $Root) -ceq $Label
                ) "TEST_CLEANUP_NAME_INVALID"

                # Refuse recursive cleanup if a reparse point
                # has appeared in the synthetic test tree.

                $Reparse = @(
                    Get-ChildItem -LiteralPath $Root -Recurse -Force |
                        Where-Object {
                            $_.Attributes -band [IO.FileAttributes]::ReparsePoint
                        }
                )

                Assert-ObrQueue (
                    $Reparse.Count -eq 0
                ) "TEST_CLEANUP_REPARSE_POINT"

                Remove-Item -LiteralPath $Root -Recurse -Force

                Assert-ObrQueue (
                    !(Test-Path -LiteralPath $Root)
                ) "TEST_CLEANUP_FAILED"

                Write-Host "SYNTHETIC_QUEUE_REMOVED=PASS"
            }
        }
    
