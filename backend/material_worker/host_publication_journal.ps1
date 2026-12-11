

        # Trusted host-side publication journal.
        # Load the qualified coordinator and queue first.
        #
        # Intent must be persisted before a database writer
        # attempts finalization.
        #
        # Observer and storage-verifier scriptblocks are
        # trusted internal adapters, never HTTP input.
        #
        # This module does not commit, delete published files,
        # launch a writer, or retry a database operation.

        function Assert-ObrPub($Condition, $Code) {
            if (!$Condition) { throw $Code }
        }

        function Test-ObrPubInteger($Value) {
            return ($Value -is [int] -or $Value -is [long])
        }

        function Assert-ObrPubSame($Actual, $Expected, $Code) {

            if ($Expected -is [string]) {

                Assert-ObrPub ($Actual -is [string]) $Code
                Assert-ObrPub ($Actual -ceq $Expected) $Code

            }
            elseif ($Expected -is [bool]) {

                Assert-ObrPub ($Actual -is [bool]) $Code
                Assert-ObrPub ($Actual -eq $Expected) $Code

            }
            elseif (Test-ObrPubInteger $Expected) {

                Assert-ObrPub (Test-ObrPubInteger $Actual) $Code
                Assert-ObrPub ($Actual -eq $Expected) $Code

            }
            else {

                throw $Code
            }
        }

        function Assert-ObrPubHash($Value) {

            Assert-ObrPub (
                $Value -is [string]
            ) "PUBLICATION_HASH_TYPE_INVALID"

            Assert-ObrPub (
                $Value -cmatch '^[a-f0-9]{64}$'
            ) "PUBLICATION_HASH_INVALID"
        }

        function Get-ObrPubContext(
            [string]$Root,
            [string]$Operation
        ) {

            $Directory = Get-ObrQueueJobDir $Root $Operation

            Assert-ObrPub (
                (Get-ObrQueueState $Directory) -ceq "verified"
            ) "PUBLICATION_QUEUE_NOT_VERIFIED"

            $RequestPath = Join-Path $Directory "verified.json"
            $ReceiptPath = Join-Path $Directory "receipt.json"

            Assert-ObrPath $RequestPath
            Assert-ObrPath $ReceiptPath

            $RequestHash = Get-ObrHash $RequestPath
            $ReceiptHash = Get-ObrHash $ReceiptPath

            $Request = Read-ObrQueueJson $RequestPath
            $Receipt = Read-ObrQueueJson $ReceiptPath

            Assert-ObrPubSame `
                $Request.schema `
                "obrportal-queue-request-v1" `
                "PUBLICATION_REQUEST_SCHEMA_INVALID"

            $Job = Convert-ObrQueueJob $Request.job

            Assert-ObrPubSame `
                $Job.operation_id $Operation `
                "PUBLICATION_JOB_OPERATION_MISMATCH"

            Assert-ObrPubSame `
                $Receipt.schema `
                "obrportal-queue-receipt-v1" `
                "PUBLICATION_RECEIPT_SCHEMA_INVALID"

            Assert-ObrPubSame `
                $Receipt.state `
                "verified_job_output" `
                "PUBLICATION_RECEIPT_STATE_INVALID"

            Assert-ObrPubSame `
                $Receipt.operation_id $Operation `
                "PUBLICATION_RECEIPT_OPERATION_MISMATCH"

            $Result = $Receipt.result

            Assert-ObrPubSame `
                $Result.schema `
                "obrportal-coordinator-result-v1" `
                "PUBLICATION_COORDINATOR_SCHEMA_INVALID"

            Assert-ObrPubSame `
                $Result.state `
                "verified_job_output" `
                "PUBLICATION_COORDINATOR_STATE_INVALID"

            Assert-ObrPubSame `
                $Result.operation_id $Operation `
                "PUBLICATION_COORDINATOR_OPERATION_MISMATCH"

            Assert-ObrPubSame `
                (Get-ObrHash $RequestPath) $RequestHash `
                "PUBLICATION_REQUEST_CHANGED"

            Assert-ObrPubSame `
                (Get-ObrHash $ReceiptPath) $ReceiptHash `
                "PUBLICATION_RECEIPT_CHANGED"

            return @{
                directory = $Directory
                job = $Job
                processed = $Result.processed
                request_sha256 = $RequestHash
                receipt_sha256 = $ReceiptHash
                intent_path = Join-Path $Directory "publication-intent.json"
                confirmed_path = Join-Path $Directory "publication-confirmed.json"
                conflict_path = Join-Path $Directory "publication-conflict.json"
            }
        }

        function Assert-ObrPubBinding(
            $Context,
            $Intent,
            $Evidence
        ) {

            $Job = $Context.job
            $Processed = $Context.processed

            Assert-ObrPubSame `
                $Intent.schema `
                "obrportal-publication-intent-v1" `
                "PUBLICATION_INTENT_SCHEMA_INVALID"

            foreach ($Field in @(
                "competition_id",
                "application_id",
                "material_id",
                "version_id",
                "slot"
            )) {

                Assert-ObrPubSame `
                    $Intent.$Field $Job[$Field] `
                    "PUBLICATION_INTENT_SCOPE_MISMATCH"

                Assert-ObrPubSame `
                    $Processed.scope.$Field $Job[$Field] `
                    "PUBLICATION_PROCESSED_SCOPE_MISMATCH"

                Assert-ObrPubSame `
                    $Evidence.preview.$Field $Job[$Field] `
                    "PUBLICATION_EVIDENCE_SCOPE_MISMATCH"

                Assert-ObrPubSame `
                    $Intent.validation_result.preview.$Field `
                    $Job[$Field] `
                    "PUBLICATION_INTENT_PREVIEW_SCOPE_MISMATCH"
            }

            Assert-ObrQueueUuid $Intent.actor_id

            Assert-ObrPubSame `
                $Intent.operation_id $Job.operation_id `
                "PUBLICATION_INTENT_OPERATION_MISMATCH"

            Assert-ObrPubSame `
                $Processed.operation_id $Job.operation_id `
                "PUBLICATION_PROCESSED_OPERATION_MISMATCH"

            Assert-ObrPubSame `
                $Intent.filename $Job.filename `
                "PUBLICATION_FILENAME_MISMATCH"

            Assert-ObrPubSame `
                $Processed.filename $Job.filename `
                "PUBLICATION_PROCESSED_FILENAME_MISMATCH"

            Assert-ObrPubSame `
                $Intent.declared_content_type `
                $Job.declared_content_type `
                "PUBLICATION_DECLARED_TYPE_MISMATCH"

            Assert-ObrPubSame `
                $Evidence.detected_content_type `
                $Processed.detected_content_type `
                "PUBLICATION_EVIDENCE_TYPE_MISMATCH"

            Assert-ObrPubSame `
                $Intent.detected_content_type `
                $Processed.detected_content_type `
                "PUBLICATION_INTENT_TYPE_MISMATCH"

            Assert-ObrPubSame `
                $Intent.slot_key ("package_v1_" + $Job.slot) `
                "PUBLICATION_SLOT_KEY_MISMATCH"

            Assert-ObrPubSame `
                $Intent.material_type "contest-package-v1" `
                "PUBLICATION_MATERIAL_TYPE_MISMATCH"

            Assert-ObrPubHash $Intent.request_sha256
            Assert-ObrPubHash $Job.sha256

            foreach ($Field in @("key", "kind", "storage_key")) {

                Assert-ObrPub (
                    $Intent.$Field -is [string]
                ) "PUBLICATION_INTENT_TEXT_INVALID"

                Assert-ObrPub (
                    ![string]::IsNullOrWhiteSpace($Intent.$Field)
                ) "PUBLICATION_INTENT_TEXT_EMPTY"

                Assert-ObrPub (
                    $Intent.$Field.Length -le 1024
                ) "PUBLICATION_INTENT_TEXT_LIMIT"
            }

            Assert-ObrPub (
                Test-ObrPubInteger $Intent.expected_application_version
            ) "PUBLICATION_APPLICATION_VERSION_TYPE_INVALID"

            Assert-ObrPub (
                $Intent.expected_application_version -ge 2
            ) "PUBLICATION_APPLICATION_VERSION_INVALID"

            foreach ($Digest in @(
                $Intent.sha256,
                $Processed.scope.source_sha256,
                $Processed.scan.source_sha256,
                $Processed.published.sha256,
                $Evidence.source_sha256,
                $Evidence.published.sha256,
                $Evidence.preview.source_sha256,
                $Intent.validation_result.preview.source_sha256
            )) {

                Assert-ObrPubSame `
                    $Digest $Job.sha256 `
                    "PUBLICATION_SOURCE_HASH_MISMATCH"
            }

            foreach ($Size in @(
                $Intent.size_bytes,
                $Processed.scan.source_size_bytes,
                $Processed.published.size_bytes,
                $Evidence.published.size_bytes
            )) {

                Assert-ObrPubSame `
                    $Size $Job.size_bytes `
                    "PUBLICATION_SOURCE_SIZE_MISMATCH"
            }

            if ($Processed.scan.engine -ceq 'local-test-not-scanned') {
                Assert-ObrPub ($env:COMPUTERNAME -ceq 'DESKTOP-FN8AGO5' -and $Intent.validation_result.test_only -is [bool] -and $Intent.validation_result.test_only -eq $true -and $Job.slot -cne 'video_profile') "LOCAL_TEST_SCOPE_DENIED"
                Assert-ObrPubSame $Processed.scan.scan_clean $false "LOCAL_TEST_SCAN_STATE_INVALID"
                Assert-ObrPubSame $Processed.scan.engine_version 'not-run' "LOCAL_TEST_SCAN_VERSION_INVALID"
                Assert-ObrPubSame $Intent.validation_result.scan_clean $false "LOCAL_TEST_INTENT_STATE_INVALID"
                Assert-ObrPubSame $Intent.validation_result.scanner_engine 'local-test-not-scanned' "LOCAL_TEST_INTENT_ENGINE_INVALID"
                Assert-ObrPubSame $Intent.validation_result.scan_status 'not_run' "LOCAL_TEST_INTENT_SCAN_STATUS_INVALID"
                Assert-ObrPub ($null -eq $Intent.validation_result.scanned_sha256) "LOCAL_TEST_SCANNED_HASH_UNEXPECTED"
            } else {
                Assert-ObrPubSame $Processed.scan.scan_clean $true "PUBLICATION_SCAN_NOT_APPROVED"
                Assert-ObrPubSame $Processed.scan.engine 'ClamAV' "PUBLICATION_SCANNER_MISMATCH"
            }

            Assert-ObrPubSame `
                $Processed.published.storage_key `
                $Intent.storage_key `
                "PUBLICATION_ORIGINAL_KEY_MISMATCH"

            Assert-ObrPubSame `
                $Evidence.published.storage_key `
                $Intent.storage_key `
                "PUBLICATION_EVIDENCE_KEY_MISMATCH"

            Assert-ObrPubSame `
                $Processed.previews.version_id `
                $Job.version_id `
                "PUBLICATION_PREVIEW_VERSION_MISMATCH"

            if ($Intent.validation_result.preview.schema -ceq "contest-original-only-v1") {
                Assert-ObrPubSame $Processed.previews.schema "contest-original-only-v1" "PUBLICATION_ORIGINAL_ONLY_RECEIPT_INVALID"
                Assert-ObrPubSame $Evidence.preview.schema "contest-original-only-v1" "PUBLICATION_ORIGINAL_ONLY_EVIDENCE_INVALID"
                Assert-ObrPub ($Job.slot -cne "video_profile") "PUBLICATION_ORIGINAL_ONLY_SLOT_INVALID"
                foreach ($Field in @("manifest_sha256","page_count","total_bytes")) {
                    Assert-ObrPub ($null -eq $Processed.previews.$Field -and $null -eq $Evidence.preview.$Field -and $null -eq $Intent.validation_result.preview.$Field) "PUBLICATION_UNEXPECTED_PREVIEW_EVIDENCE"
                }
                return
            }

            Assert-ObrPubSame `
                $Intent.validation_result.preview.schema `
                "contest-preview-bundle-v1" `
                "PUBLICATION_PREVIEW_SCHEMA_INVALID"

            Assert-ObrPubHash $Processed.previews.manifest_sha256

            foreach ($Field in @(
                "manifest_sha256",
                "page_count",
                "total_bytes"
            )) {

                Assert-ObrPubSame `
                    $Evidence.preview.$Field `
                    $Processed.previews.$Field `
                    "PUBLICATION_PREVIEW_EVIDENCE_MISMATCH"

                Assert-ObrPubSame `
                    $Intent.validation_result.preview.$Field `
                    $Processed.previews.$Field `
                    "PUBLICATION_INTENT_PREVIEW_MISMATCH"
            }

            Assert-ObrPub (
                Test-ObrPubInteger $Processed.previews.page_count
            ) "PUBLICATION_PAGE_COUNT_INVALID"

            Assert-ObrPub (
                Test-ObrPubInteger $Processed.previews.total_bytes
            ) "PUBLICATION_PREVIEW_BYTES_INVALID"

            Assert-ObrPub (
                $Processed.previews.page_count -gt 0
            ) "PUBLICATION_PREVIEW_EMPTY"

            Assert-ObrPub (
                $Processed.previews.total_bytes -ge $Processed.previews.page_count
            ) "PUBLICATION_PREVIEW_SIZE_INVALID"
        }

        function Assert-ObrPubObservation(
            $Intent,
            $Observation
        ) {

            Assert-ObrPubSame `
                $Observation.state "matching_record" `
                "PUBLICATION_DATABASE_NOT_MATCHING"

            Assert-ObrPubSame `
                $Observation.operation_id $Intent.operation_id `
                "PUBLICATION_OBSERVED_OPERATION_MISMATCH"

            Assert-ObrPubSame `
                $Observation.version_id $Intent.version_id `
                "PUBLICATION_OBSERVED_VERSION_MISMATCH"

            Assert-ObrPub (
                $Observation.current -is [bool]
            ) "PUBLICATION_CURRENT_FLAG_INVALID"

            foreach ($Field in @(
                "slot",
                "material_id",
                "version_id"
            )) {

                Assert-ObrPubSame `
                    $Observation.response.$Field `
                    $Intent.$Field `
                    "PUBLICATION_DATABASE_RESPONSE_MISMATCH"
            }

            Assert-ObrPubSame `
                $Observation.response.application_version `
                $Intent.expected_application_version `
                "PUBLICATION_DATABASE_COUNTER_MISMATCH"

            Assert-ObrPub (
                Test-ObrPubInteger $Observation.response.version
            ) "PUBLICATION_DATABASE_VERSION_INVALID"

            Assert-ObrPub (
                $Observation.response.version -gt 0
            ) "PUBLICATION_DATABASE_VERSION_INVALID"

            Assert-ObrPub (
                $Observation.response.replaced -is [bool]
            ) "PUBLICATION_REPLACEMENT_FLAG_INVALID"
        }

        function Read-ObrPublicationIntent($Context) {

            $Record = Read-ObrQueueJson $Context.intent_path

            Assert-ObrPubSame `
                $Record.schema `
                "obrportal-host-publication-journal-v1" `
                "PUBLICATION_JOURNAL_SCHEMA_INVALID"

            Assert-ObrPubSame `
                $Record.request_sha256 $Context.request_sha256 `
                "PUBLICATION_REQUEST_IDENTITY_CHANGED"

            Assert-ObrPubSame `
                $Record.receipt_sha256 $Context.receipt_sha256 `
                "PUBLICATION_RECEIPT_IDENTITY_CHANGED"

            Assert-ObrPubBinding `
                $Context $Record.intent $Record.evidence

            return $Record
        }

        function Start-ObrPublicationIntent(
            [string]$Root,
            [string]$Operation,
            $Intent,
            $VerifiedEvidence
        ) {

            $Root = Get-ObrQueueRoot $Root

            $Lock = Enter-ObrQueueLock $Root

            try {

                Assert-ObrQueueNoContainers $Root

                $Context = Get-ObrPubContext $Root $Operation

                foreach ($Path in @(
                    $Context.intent_path,
                    $Context.confirmed_path,
                    $Context.conflict_path
                )) {

                    Assert-ObrPub (
                        !(Test-Path -LiteralPath $Path)
                    ) "PUBLICATION_JOURNAL_ALREADY_EXISTS"
                }

                Assert-ObrPubBinding `
                    $Context $Intent $VerifiedEvidence

                $Record = @{
                    schema = "obrportal-host-publication-journal-v1"
                    created_at_utc = [DateTime]::UtcNow.ToString("o")
                    request_sha256 = $Context.request_sha256
                    receipt_sha256 = $Context.receipt_sha256
                    intent = $Intent
                    evidence = $VerifiedEvidence
                }

                Write-ObrQueueJson `
                    $Context.intent_path `
                    $Record

                $null = Read-ObrPublicationIntent $Context

                Write-Host "PUBLICATION_INTENT_PERSISTED=PASS"

                return @{
                    state = "intent_saved"
                    operation_id = $Operation
                    intent_sha256 = Get-ObrHash $Context.intent_path
                }

            }
            finally {
                $Lock.Dispose()
            }
        }

        function Get-ObrPublicationJournalState($Context) {

            $HasIntent = Test-Path -LiteralPath $Context.intent_path
            $HasConfirmed = Test-Path -LiteralPath $Context.confirmed_path
            $HasConflict = Test-Path -LiteralPath $Context.conflict_path

            Assert-ObrPub (
                !($HasConfirmed -and $HasConflict)
            ) "PUBLICATION_MULTIPLE_TERMINAL_STATES"

            if (!$HasIntent) {

                Assert-ObrPub (
                    !($HasConfirmed -or $HasConflict)
                ) "PUBLICATION_TERMINAL_WITHOUT_INTENT"

                return "verified"
            }

            $Journal = Read-ObrPublicationIntent $Context
            $IntentHash = Get-ObrHash $Context.intent_path

            if ($HasConfirmed) {

                $Confirmation = Read-ObrQueueJson $Context.confirmed_path

                Assert-ObrPubSame `
                    $Confirmation.schema `
                    "obrportal-publication-confirmation-v1" `
                    "PUBLICATION_CONFIRMATION_SCHEMA_INVALID"

                Assert-ObrPubSame `
                    $Confirmation.intent_sha256 $IntentHash `
                    "PUBLICATION_CONFIRMATION_INTENT_CHANGED"

                Assert-ObrPubSame `
                    $Confirmation.operation_id `
                    $Journal.intent.operation_id `
                    "PUBLICATION_CONFIRMATION_OPERATION_MISMATCH"

                Assert-ObrPubObservation `
                    $Journal.intent $Confirmation.observation

                Assert-ObrPubBinding `
                    $Context $Journal.intent $Confirmation.evidence

                return "confirmed"
            }

            if ($HasConflict) {

                $Conflict = Read-ObrQueueJson $Context.conflict_path

                Assert-ObrPubSame `
                    $Conflict.schema `
                    "obrportal-publication-conflict-v1" `
                    "PUBLICATION_CONFLICT_SCHEMA_INVALID"

                Assert-ObrPubSame `
                    $Conflict.intent_sha256 $IntentHash `
                    "PUBLICATION_CONFLICT_INTENT_CHANGED"

                Assert-ObrPubSame `
                    $Conflict.operation_id `
                    $Journal.intent.operation_id `
                    "PUBLICATION_CONFLICT_OPERATION_MISMATCH"

                return "conflict"
            }

            return "intent_saved"
        }

        function Get-ObrPublicationState(
            [string]$Root,
            [string]$Operation
        ) {

            $Root = Get-ObrQueueRoot $Root

            $Lock = Enter-ObrQueueLock $Root

            try {

                $Context = Get-ObrPubContext $Root $Operation

                return Get-ObrPublicationJournalState $Context

            }
            finally {
                $Lock.Dispose()
            }
        }

        function Confirm-ObrPublication(
            [string]$Root,
            [string]$Operation,
            [scriptblock]$ObserveDatabase,
            [scriptblock]$VerifyStorage
        ) {

            # The observer adapter MUST use a fresh database
            # transaction, after the previous writer ended.
            #
            # The storage adapter MUST independently reopen
            # the promoted original and manifest.
            #
            # This function itself cannot establish those
            # properties for an arbitrary caller.

            $Root = Get-ObrQueueRoot $Root

            $Lock = Enter-ObrQueueLock $Root

            try {

                Assert-ObrQueueNoContainers $Root

                $Context = Get-ObrPubContext $Root $Operation

                $State = Get-ObrPublicationJournalState $Context

                if ($State -ceq "confirmed") {

                    # Historical journal confirmation only.
                    # Not a fresh statement of accessibility.

                    return @{
                        state = "already_confirmed"
                        operation_id = $Operation
                    }
                }

                Assert-ObrPub (
                    $State -cne "conflict"
                ) "PUBLICATION_CONFLICT_REQUIRES_REVIEW"

                Assert-ObrPub (
                    $State -ceq "intent_saved"
                ) "PUBLICATION_INTENT_REQUIRED"

                Assert-ObrPub (
                    $null -ne $ObserveDatabase
                ) "PUBLICATION_OBSERVER_REQUIRED"

                Assert-ObrPub (
                    $null -ne $VerifyStorage
                ) "PUBLICATION_STORAGE_VERIFIER_REQUIRED"

                $Journal = Read-ObrPublicationIntent $Context

                $IntentHash = Get-ObrHash $Context.intent_path

                $Observed = & $ObserveDatabase $Journal.intent

                # Re-read trusted metadata after adapter execution.

                $Context = Get-ObrPubContext $Root $Operation
                $Journal = Read-ObrPublicationIntent $Context

                Assert-ObrPubSame `
                    (Get-ObrHash $Context.intent_path) `
                    $IntentHash `
                    "PUBLICATION_INTENT_CHANGED"

                if ($Observed.state -ceq "absent") {

                    Write-Host "PUBLICATION_DATABASE_ABSENT=PASS"

                    return @{
                        state = "absent"
                        automatic_retry = $false
                        operation_id = $Operation
                    }
                }

                if ($Observed.state -ceq "conflict") {

                    $ConflictCode = [string]$Observed.code

                    Assert-ObrPub (
                        $ConflictCode -cmatch '^reconciliation\.[a-z_]{1,100}$'
                    ) "PUBLICATION_CONFLICT_CODE_INVALID"

                    Write-ObrQueueJson `
                        $Context.conflict_path `
                        @{
                            schema = "obrportal-publication-conflict-v1"
                            intent_sha256 = $IntentHash
                            operation_id = $Operation
                            observed_at_utc = [DateTime]::UtcNow.ToString("o")
                            code = $ConflictCode
                        }

                    Write-Host "PUBLICATION_CONFLICT_PERSISTED=PASS"

                    return @{
                        state = "conflict"
                        automatic_retry = $false
                        operation_id = $Operation
                    }
                }

                Assert-ObrPubObservation `
                    $Journal.intent $Observed

                # A database match alone is insufficient.

                $Evidence = & $VerifyStorage $Journal.intent

                $Context = Get-ObrPubContext $Root $Operation
                $Journal = Read-ObrPublicationIntent $Context

                Assert-ObrPubSame `
                    (Get-ObrHash $Context.intent_path) `
                    $IntentHash `
                    "PUBLICATION_INTENT_CHANGED"

                Assert-ObrPubObservation `
                    $Journal.intent $Observed

                Assert-ObrPubBinding `
                    $Context $Journal.intent $Evidence

                Assert-ObrQueueNoContainers $Root

                Write-ObrQueueJson `
                    $Context.confirmed_path `
                    @{
                        schema = "obrportal-publication-confirmation-v1"
                        operation_id = $Operation
                        intent_sha256 = $IntentHash
                        confirmed_at_utc = [DateTime]::UtcNow.ToString("o")
                        observation = $Observed
                        evidence = $Evidence
                    }

                Assert-ObrPub (
                    (Get-ObrPublicationJournalState $Context) -ceq "confirmed"
                ) "PUBLICATION_CONFIRMATION_NOT_PERSISTED"

                Write-Host "PUBLICATION_CONFIRMATION_PERSISTED=PASS"

                return @{
                    state = "confirmed"
                    operation_id = $Operation
                }

            }
            finally {
                $Lock.Dispose()
            }
        }
    
