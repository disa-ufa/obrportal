

        param(
            [string]$BackendRoot,
            [scriptblock]$Candidate
        )

        $ErrorActionPreference = "Stop"

        $WorkerDir = Join-Path $BackendRoot "material_worker"

        $CoordinatorFile = Join-Path $WorkerDir "host_job_coordinator.ps1"
        $QueueFile = Join-Path $WorkerDir "host_job_queue.ps1"

        if ((Get-FileHash -LiteralPath $CoordinatorFile -Algorithm SHA256).Hash -cne "1E2EF33593941E1A1CC799E4498C325623F3FF92411FA1088A3EA706C6FC96AD") {
            throw "COORDINATOR_BASELINE_CHANGED"
        }

        if ((Get-FileHash -LiteralPath $QueueFile -Algorithm SHA256).Hash -cne "2AA2D6C8E4B5032CCEF3866288E4B9200A790F2B3856B8451FF22A03CCB15619") {
            throw "QUEUE_BASELINE_CHANGED"
        }

        . $CoordinatorFile
        . $QueueFile

        if ($null -eq $Candidate) {

            $Candidate = [scriptblock]::Create(
                [IO.File]::ReadAllText(
                    (Join-Path $WorkerDir "host_publication_journal.ps1")
                )
            )
        }

        . $Candidate

        $Parent = Join-Path $env:LOCALAPPDATA "ObrPortal\M4P9-20261111"

        Assert-ObrPath $Parent

        $Label = "material-jobs-journal-test-" + [Guid]::NewGuid().ToString("N").Substring(0,12)

        $Root = Join-Path $Parent $Label

        $Created = $false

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

            Assert-ObrPub $Rejected "EXPECTED_REJECTION_MISSING"
        }

        function New-SyntheticPublication {

            # Deliberately synthetic journal fixture.
            # Not a real PDF, scan receipt or DB result.
            # Only the host journal protocol is being tested.

            $Operation = [Guid]::NewGuid().ToString()

            $Directory = Join-Path $Root ("job-" + $Operation)

            $Input = Join-Path $Directory "input"

            New-Item -ItemType Directory -Path $Directory | Out-Null
            New-Item -ItemType Directory -Path $Input | Out-Null

            $InputFile = Join-Path $Input "payload"

            [IO.File]::WriteAllBytes(
                $InputFile,
                [byte[]](1,2,3,4,5,6,7,8)
            )

            $Digest = Get-ObrHash $InputFile

            $Job = @{
                competition_id = [Guid]::NewGuid().ToString()
                application_id = [Guid]::NewGuid().ToString()
                material_id = [Guid]::NewGuid().ToString()
                version_id = [Guid]::NewGuid().ToString()
                operation_id = $Operation
                slot = "application_form"
                filename = "synthetic.pdf"
                declared_content_type = "application/pdf"
                sha256 = $Digest
                size_bytes = 8
            }

            $null = Add-ObrQueueJob $Root $Job

            $Scope = @{
                competition_id = $Job.competition_id
                application_id = $Job.application_id
                material_id = $Job.material_id
                version_id = $Job.version_id
                slot = $Job.slot
                source_sha256 = $Digest
            }

            $Preview = $Scope.Clone()

            $Preview["manifest_sha256"] = "a" * 64
            $Preview["page_count"] = 2
            $Preview["total_bytes"] = 4096

            $Original = @{
                storage_key = "synthetic-journal/" + $Operation
                sha256 = $Digest
                size_bytes = 8
                reused = $false
            }

            $Processed = @{
                scope = $Scope
                operation_id = $Operation
                filename = $Job.filename
                detected_content_type = "application/pdf"
                validator_id = "synthetic-test-only"
                scan = @{
                    engine = "ClamAV"
                    engine_version = "synthetic"
                    source_sha256 = $Digest
                    source_size_bytes = 8
                    scan_clean = $true
                }
                published = $Original
                previews = @{
                    version_id = $Job.version_id
                    manifest_sha256 = $Preview.manifest_sha256
                    page_count = 2
                    total_bytes = 4096
                }
            }

            $Receipt = @{
                schema = "obrportal-queue-receipt-v1"
                operation_id = $Operation
                state = "verified_job_output"
                result = @{
                    schema = "obrportal-coordinator-result-v1"
                    operation_id = $Operation
                    state = "verified_job_output"
                    processed = $Processed
                }
            }

            Write-ObrQueueJson `
                (Join-Path $Directory "receipt.json") `
                $Receipt

            [IO.File]::Move(
                (Join-Path $Directory "pending.json"),
                (Join-Path $Directory "verified.json")
            )

            $IntentPreview = $Preview.Clone()
            $IntentPreview["schema"] = "contest-preview-bundle-v1"

            $Intent = @{
                schema = "obrportal-publication-intent-v1"
                competition_id = $Job.competition_id
                application_id = $Job.application_id
                material_id = $Job.material_id
                version_id = $Job.version_id
                actor_id = [Guid]::NewGuid().ToString()
                operation_id = $Operation
                slot = $Job.slot
                slot_key = "package_v1_application_form"
                material_type = "contest-package-v1"
                key = "synthetic-test-" + $Operation
                kind = "synthetic-test-only"
                expected_application_version = 2
                request_sha256 = "b" * 64
                storage_key = $Original.storage_key
                size_bytes = 8
                sha256 = $Digest
                filename = $Job.filename
                declared_content_type = "application/pdf"
                detected_content_type = "application/pdf"
                validation_result = @{
                    decision = "passed"
                    preview = $IntentPreview
                }
            }

            $Evidence = @{
                source_sha256 = $Digest
                detected_content_type = "application/pdf"
                published = $Original
                preview = $Preview
            }

            return @{
                operation = $Operation
                directory = $Directory
                intent = $Intent
                evidence = $Evidence
                request_hash = Get-ObrHash (Join-Path $Directory "verified.json")
                receipt_hash = Get-ObrHash (Join-Path $Directory "receipt.json")
            }
        }

        function New-Observation($Intent, [bool]$Current) {

            return @{
                state = "matching_record"
                operation_id = $Intent.operation_id
                version_id = $Intent.version_id
                current = $Current
                response = @{
                    slot = $Intent.slot
                    material_id = $Intent.material_id
                    version_id = $Intent.version_id
                    version = 1
                    application_version = $Intent.expected_application_version
                    replaced = $false
                }
            }
        }

        function Copy-Record($Record) {
            return ($Record | ConvertTo-Json -Compress -Depth 40 | ConvertFrom-Json)
        }

        $Tests = New-Object 'System.Collections.Generic.List[string]'

        function Passed([string]$Name) {

            Assert-ObrPub (
                !$Tests.Contains($Name)
            ) "DUPLICATE_TEST_MARKER"

            $Tests.Add($Name)

            Write-Host "TEST=PASS | $Name"
        }

        try {

            Assert-ObrPub (
                !(Test-Path -LiteralPath $Root)
            ) "TEST_ROOT_ALREADY_EXISTS"

            New-Item -ItemType Directory -Path $Root | Out-Null

            $Created = $true

            $Main = New-SyntheticPublication

            $Operation = $Main.operation

            $IntentPath = Join-Path $Main.directory "publication-intent.json"
            $ConfirmationPath = Join-Path $Main.directory "publication-confirmed.json"

            Write-Host "SYNTHETIC_JOURNAL_FIXTURES_ONLY=YES"

            # Test 1: confirmation before intent is forbidden.

            Expect-Denied `
                {
                    Confirm-ObrPublication `
                        $Root $Operation `
                        { throw "UNEXPECTED_DATABASE_CALL" } `
                        { throw "UNEXPECTED_STORAGE_CALL" }
                } `
                "PUBLICATION_INTENT_REQUIRED"

            Passed "CONFIRMATION_WITHOUT_INTENT_DENIED"

            # Test 2: wrong manifest binding.

            $BadIntent = Copy-Record $Main.intent

            $BadIntent.validation_result.preview.manifest_sha256 = "0" * 64

            Expect-Denied `
                {
                    Start-ObrPublicationIntent `
                        $Root $Operation `
                        $BadIntent $Main.evidence
                } `
                "PUBLICATION_INTENT_PREVIEW_MISMATCH"

            Assert-ObrPub (
                !(Test-Path -LiteralPath $IntentPath)
            ) "INVALID_INTENT_PERSISTED"

            Passed "INVALID_PREVIEW_INTENT_DENIED"

            # Test 3: durable intent without confirmation.

            $Started = Start-ObrPublicationIntent `
                $Root $Operation `
                $Main.intent $Main.evidence

            Assert-ObrPubSame `
                $Started.state "intent_saved" `
                "INTENT_START_FAILED"

            Assert-ObrPubSame `
                (Get-ObrPublicationState $Root $Operation) `
                "intent_saved" `
                "INTENT_NOT_PERSISTED"

            Assert-ObrPub (
                !(Test-Path -LiteralPath $ConfirmationPath)
            ) "PREMATURE_CONFIRMATION"

            $IntentHash = Get-ObrHash $IntentPath

            Passed "DURABLE_INTENT_WITHOUT_CONFIRMATION"

            # Test 4: duplicate intent cannot overwrite.

            Expect-Denied `
                {
                    Start-ObrPublicationIntent `
                        $Root $Operation `
                        $Main.intent $Main.evidence
                } `
                "PUBLICATION_JOURNAL_ALREADY_EXISTS"

            Assert-ObrPubSame `
                (Get-ObrHash $IntentPath) $IntentHash `
                "EXISTING_INTENT_CHANGED"

            Passed "INTENT_OVERWRITE_DENIED"

            # Test 5: dispatcher lock is shared.

            $Held = Enter-ObrQueueLock $Root

            try {

                Expect-Denied `
                    {
                        Confirm-ObrPublication `
                            $Root $Operation `
                            { throw "UNEXPECTED_DATABASE_CALL" } `
                            { throw "UNEXPECTED_STORAGE_CALL" }
                    } `
                    "QUEUE_DISPATCHER_BUSY"

            }
            finally {
                $Held.Dispose()
            }

            Passed "EXCLUSIVE_PUBLICATION_DISPATCHER"

            # Test 6: DB says absent.
            # Storage adapter must not be invoked.

            $Absent = Confirm-ObrPublication `
                $Root $Operation `
                { return @{ state = "absent" } } `
                { throw "UNEXPECTED_STORAGE_CALL" }

            Assert-ObrPubSame `
                $Absent.state "absent" `
                "ABSENT_OPERATION_NOT_RECOGNIZED"

            Assert-ObrPubSame `
                $Absent.automatic_retry $false `
                "UNSAFE_RETRY_ENABLED"

            Assert-ObrPubSame `
                (Get-ObrPublicationState $Root $Operation) `
                "intent_saved" `
                "ABSENT_OPERATION_PUBLISHED"

            Passed "ABSENT_DATABASE_RECORD_NOT_CONFIRMED"

            # Test 7: observer failure.

            Expect-Denied `
                {
                    Confirm-ObrPublication `
                        $Root $Operation `
                        { throw "SYNTHETIC_OBSERVER_FAILURE" } `
                        { throw "UNEXPECTED_STORAGE_CALL" }
                } `
                "SYNTHETIC_OBSERVER_FAILURE"

            Assert-ObrPubSame `
                (Get-ObrPublicationState $Root $Operation) `
                "intent_saved" `
                "FAILED_OBSERVER_CHANGED_STATE"

            Passed "OBSERVER_FAILURE_NOT_CONFIRMED"

            # Test 8: matching DB record but invalid storage.

            $BadEvidence = Copy-Record $Main.evidence

            $BadEvidence.preview.manifest_sha256 = "0" * 64

            $GoodObserver = {
                param($SavedIntent)
                New-Observation $SavedIntent $true
            }

            Expect-Denied `
                {
                    Confirm-ObrPublication `
                        $Root $Operation `
                        $GoodObserver `
                        { return $BadEvidence }
                } `
                "PUBLICATION_PREVIEW_EVIDENCE_MISMATCH"

            Assert-ObrPubSame `
                (Get-ObrPublicationState $Root $Operation) `
                "intent_saved" `
                "INVALID_STORAGE_CONFIRMED"

            Passed "MATCHING_DATABASE_INVALID_STORAGE_DENIED"

            # Test 9: conflict persisted, automatic confirmation blocked.

            $ConflictJob = New-SyntheticPublication

            $null = Start-ObrPublicationIntent `
                $Root $ConflictJob.operation `
                $ConflictJob.intent $ConflictJob.evidence

            $Conflict = Confirm-ObrPublication `
                $Root $ConflictJob.operation `
                {
                    return @{
                        state = "conflict"
                        code = "reconciliation.version_evidence_mismatch"
                    }
                } `
                { throw "UNEXPECTED_STORAGE_CALL" }

            Assert-ObrPubSame `
                $Conflict.state "conflict" `
                "CONFLICT_NOT_RECOGNIZED"

            Assert-ObrPubSame `
                (Get-ObrPublicationState $Root $ConflictJob.operation) `
                "conflict" `
                "CONFLICT_NOT_PERSISTED"

            Expect-Denied `
                {
                    Confirm-ObrPublication `
                        $Root $ConflictJob.operation `
                        { throw "UNEXPECTED_DATABASE_CALL" } `
                        { throw "UNEXPECTED_STORAGE_CALL" }
                } `
                "PUBLICATION_CONFLICT_REQUIRES_REVIEW"

            Passed "CONFLICT_PERSISTED_AND_BLOCKED"

            # Test 10: matching DB plus matching storage.

            $Confirmation = Confirm-ObrPublication `
                $Root $Operation `
                $GoodObserver `
                { return $Main.evidence }

            Assert-ObrPubSame `
                $Confirmation.state "confirmed" `
                "PUBLICATION_CONFIRMATION_FAILED"

            Assert-ObrPubSame `
                (Get-ObrPublicationState $Root $Operation) `
                "confirmed" `
                "CONFIRMATION_NOT_PERSISTED"

            Assert-ObrPubSame `
                (Get-ObrHash $IntentPath) $IntentHash `
                "CONFIRMATION_CHANGED_INTENT"

            Assert-ObrPubSame `
                (Get-ObrHash (Join-Path $Main.directory "verified.json")) `
                $Main.request_hash `
                "CONFIRMATION_CHANGED_REQUEST"

            Assert-ObrPubSame `
                (Get-ObrHash (Join-Path $Main.directory "receipt.json")) `
                $Main.receipt_hash `
                "CONFIRMATION_CHANGED_RECEIPT"

            Passed "MATCHING_DATABASE_AND_STORAGE_CONFIRMED"

            # Test 11: immutable confirmation replay.

            $ConfirmationHash = Get-ObrHash $ConfirmationPath

            $Again = Confirm-ObrPublication `
                $Root $Operation `
                { throw "UNEXPECTED_DATABASE_CALL" } `
                { throw "UNEXPECTED_STORAGE_CALL" }

            Assert-ObrPubSame `
                $Again.state "already_confirmed" `
                "CONFIRMATION_REPLAY_FAILED"

            Assert-ObrPubSame `
                (Get-ObrHash $ConfirmationPath) `
                $ConfirmationHash `
                "CONFIRMATION_OVERWRITTEN"

            Passed "CONFIRMATION_REPLAY_IMMUTABLE"

            # Test 12: historical version can be confirmed.

            $Historical = New-SyntheticPublication

            $null = Start-ObrPublicationIntent `
                $Root $Historical.operation `
                $Historical.intent $Historical.evidence

            $HistoryResult = Confirm-ObrPublication `
                $Root $Historical.operation `
                {
                    param($SavedIntent)
                    New-Observation $SavedIntent $false
                } `
                { return $Historical.evidence }

            Assert-ObrPubSame `
                $HistoryResult.state "confirmed" `
                "HISTORICAL_CONFIRMATION_FAILED"

            $HistoryConfirmation = Read-ObrQueueJson (
                Join-Path $Historical.directory "publication-confirmed.json"
            )

            Assert-ObrPubSame `
                $HistoryConfirmation.observation.current `
                $false `
                "HISTORICAL_VERSION_MARKED_CURRENT"

            Passed "HISTORICAL_PUBLICATION_RECOGNIZED"

            # Test 13: modification of queue evidence detected.

            $Tampered = New-SyntheticPublication

            $null = Start-ObrPublicationIntent `
                $Root $Tampered.operation `
                $Tampered.intent $Tampered.evidence

            $ReceiptFile = Join-Path $Tampered.directory "receipt.json"

            # Modify only this newly generated test fixture.

            [IO.File]::AppendAllText($ReceiptFile, " ")

            Expect-Denied `
                {
                    Get-ObrPublicationState `
                        $Root $Tampered.operation
                } `
                "PUBLICATION_RECEIPT_IDENTITY_CHANGED"

            Passed "CHANGED_QUEUE_RECEIPT_DENIED"

            Assert-ObrPub (
                $Tests.Count -eq 13
            ) "PUBLICATION_TEST_COUNT_MISMATCH"

            Assert-ObrPubSame `
                (Get-ObrHash $ConfirmationPath) `
                $ConfirmationHash `
                "PREVIOUS_CONFIRMATION_CHANGED"

            Write-Host "PUBLICATION_JOURNAL_TESTS=13/13"
            Write-Host "ORIGINAL_QUEUE_EVIDENCE_PRESERVED=PASS"
            Write-Host "PREVIOUS_CONFIRMATION_PRESERVED=PASS"
            Write-Host "AUTOMATIC_DATABASE_RETRY=NO"
            Write-Host "ACTUAL_DATABASE_OBSERVER_USED=NO"
            Write-Host "ACTUAL_STORAGE_VERIFIER_USED=NO"

        }
        finally {

            Assert-ObrQueueNoContainers $Root

            if ($Created -and (Test-Path -LiteralPath $Root)) {

                Assert-ObrPath $Root

                Assert-ObrPub (
                    (Split-Path -Parent $Root) -ceq $Parent
                ) "TEST_CLEANUP_SCOPE_INVALID"

                Assert-ObrPub (
                    (Split-Path -Leaf $Root) -ceq $Label
                ) "TEST_CLEANUP_NAME_INVALID"

                $Reparse = @(
                    Get-ChildItem -LiteralPath $Root -Recurse -Force |
                        Where-Object {
                            $_.Attributes -band [IO.FileAttributes]::ReparsePoint
                        }
                )

                Assert-ObrPub (
                    $Reparse.Count -eq 0
                ) "TEST_CLEANUP_REPARSE_POINT"

                Remove-Item -LiteralPath $Root -Recurse -Force

                Assert-ObrPub (
                    !(Test-Path -LiteralPath $Root)
                ) "TEST_CLEANUP_FAILED"

                Write-Host "SYNTHETIC_PUBLICATION_JOURNAL_REMOVED=PASS"
            }
        }
    
