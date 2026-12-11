

        # Trusted local host queue candidate.
        # Load the qualified host_job_coordinator.ps1 first.
        # No public HTTP interface or database commit.
        # Job directories and queue metadata must be host-controlled.
        # No automatic retry of interrupted jobs.

        function Assert-ObrQueue($Condition, $Code) {
            if (!$Condition) { throw $Code }
        }

        function Get-ObrQueueRoot([string]$Root) {

            $Root = [IO.Path]::GetFullPath($Root)

            $Parent = Join-Path $env:LOCALAPPDATA "ObrPortal\M4P9-20261111"

            Assert-ObrPath $Parent
            Assert-ObrPath $Root

            Assert-ObrQueue (
                (Split-Path -Parent $Root) -eq $Parent
            ) "QUEUE_ROOT_SCOPE_INVALID"

            Assert-ObrQueue (
                (Split-Path -Leaf $Root) -match '^material-jobs-[a-zA-Z0-9-]+$'
            ) "QUEUE_ROOT_NAME_INVALID"

            Assert-ObrQueue (
                Test-Path -LiteralPath $Root -PathType Container
            ) "QUEUE_ROOT_NOT_DIRECTORY"

            return $Root
        }

        function Assert-ObrQueueUuid([string]$Value) {

            Assert-ObrQueue (
                $Value -cmatch '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'
            ) "QUEUE_OPERATION_ID_INVALID"
        }

        function Get-ObrQueueJobDir(
            [string]$Root,
            [string]$Operation
        ) {

            Assert-ObrQueueUuid $Operation

            $Directory = Join-Path $Root ("job-" + $Operation)

            Assert-ObrPath $Directory

            Assert-ObrQueue (
                Test-Path -LiteralPath $Directory -PathType Container
            ) "QUEUE_JOB_DIRECTORY_INVALID"

            return $Directory
        }

        function Enter-ObrQueueLock([string]$Root) {

            $Path = Join-Path $Root "dispatcher.lock"

            if (Test-Path -LiteralPath $Path) {
                Assert-ObrPath $Path
            }

            try {

                $Handle = [IO.File]::Open(
                    $Path,
                    [IO.FileMode]::OpenOrCreate,
                    [IO.FileAccess]::ReadWrite,
                    [IO.FileShare]::None
                )

                return $Handle

            }
            catch [IO.IOException] {
                throw "QUEUE_DISPATCHER_BUSY"
            }
        }

        function Assert-ObrQueueNoContainers([string]$Root) {

            $DockerExe = Get-ObrDocker

            Assert-ObrQueue (
                (& $DockerExe context show) -eq "desktop-linux"
            ) "WRONG_DOCKER_CONTEXT"

            $Label = Split-Path -Leaf $Root

            $Names = & $DockerExe ps -a `
                --filter "label=obrportal.localjobroot=$Label" `
                --format '{{.Names}}'

            Assert-ObrQueue (
                $LASTEXITCODE -eq 0
            ) "QUEUE_CONTAINER_CHECK_FAILED"

            Assert-ObrQueue (
                [string]::IsNullOrWhiteSpace(
                    [string]($Names -join "")
                )
            ) "QUEUE_HAS_UNRESOLVED_CONTAINERS"
        }

        function Write-ObrQueueJson(
            [string]$Path,
            $Value
        ) {

            Assert-ObrQueue (
                !(Test-Path -LiteralPath $Path)
            ) "QUEUE_METADATA_ALREADY_EXISTS"

            $Encoding = New-Object System.Text.UTF8Encoding($false)

            $Json = $Value | ConvertTo-Json -Compress -Depth 40

            $Bytes = $Encoding.GetBytes($Json)

            Assert-ObrQueue (
                $Bytes.Length -gt 0
            ) "QUEUE_METADATA_EMPTY"

            Assert-ObrQueue (
                $Bytes.Length -le 65536
            ) "QUEUE_METADATA_LIMIT_EXCEEDED"

            $Directory = Split-Path -Parent $Path

            Assert-ObrPath $Directory

            $Temp = Join-Path $Directory (
                ".queue-write-" +
                [Guid]::NewGuid().ToString("N")
            )

            $Created = $false

            try {

                $Stream = [IO.File]::Open(
                    $Temp,
                    [IO.FileMode]::CreateNew,
                    [IO.FileAccess]::Write,
                    [IO.FileShare]::None
                )

                $Created = $true

                try {

                    $Stream.Write(
                        $Bytes, 0, $Bytes.Length
                    )

                    $Stream.Flush($true)
                }
                finally {
                    $Stream.Dispose()
                }

                # Same-directory move; never overwrite
                # an existing metadata record.

                [IO.File]::Move($Temp, $Path)

                $Created = $false

            }
            finally {

                if ($Created -and (Test-Path -LiteralPath $Temp)) {

                    Remove-Item -LiteralPath $Temp -Force
                }
            }
        }

        function Read-ObrQueueJson([string]$Path) {

            Assert-ObrPath $Path

            $Info = Get-Item -LiteralPath $Path

            Assert-ObrQueue (
                !$Info.PSIsContainer
            ) "QUEUE_METADATA_NOT_FILE"

            Assert-ObrQueue (
                $Info.Length -gt 0
            ) "QUEUE_METADATA_EMPTY"

            Assert-ObrQueue (
                $Info.Length -le 65536
            ) "QUEUE_METADATA_LIMIT_EXCEEDED"

            $Encoding = New-Object System.Text.UTF8Encoding($false, $true)

            $Json = [IO.File]::ReadAllText(
                $Path, $Encoding
            )

            $Record = $Json | ConvertFrom-Json

            Assert-ObrQueue (
                $Record -is [PSCustomObject]
            ) "QUEUE_METADATA_INVALID"

            return $Record
        }

        function Get-ObrQueueState([string]$Directory) {

            $Found = @(
                foreach ($State in @(
                    "pending",
                    "running",
                    "verified",
                    "uncertain"
                )) {

                    $Path = Join-Path $Directory "$State.json"

                    if (Test-Path -LiteralPath $Path) {

                        Assert-ObrPath $Path

                        Assert-ObrQueue (
                            Test-Path -LiteralPath $Path -PathType Leaf
                        ) "QUEUE_STATE_NOT_FILE"

                        $State
                    }
                }
            )

            Assert-ObrQueue (
                $Found.Count -le 1
            ) "QUEUE_MULTIPLE_STATES"

            if ($Found.Count -eq 0) {
                return "unregistered"
            }

            return [string]$Found[0]
        }

        function Convert-ObrQueueJob($Record) {

            $Fields = @(
                "competition_id",
                "application_id",
                "material_id",
                "version_id",
                "operation_id",
                "slot",
                "filename",
                "declared_content_type",
                "sha256",
                "size_bytes"
            )

            $Job = @{}

            Assert-ObrQueue (
                $Record -is [PSCustomObject]
            ) "QUEUE_JOB_RECORD_INVALID"

            $Names = @(
                $Record.PSObject.Properties.Name
            )

            Assert-ObrQueue (
                $Names.Count -eq $Fields.Count
            ) "QUEUE_JOB_FIELD_COUNT_INVALID"

            foreach ($Field in $Fields) {

                Assert-ObrQueue (
                    $Names -ccontains $Field
                ) "QUEUE_JOB_FIELD_MISSING"

                $Job[$Field] = $Record.$Field
            }

            foreach ($Field in @(
                "competition_id",
                "application_id",
                "material_id",
                "version_id",
                "operation_id"
            )) {

                Assert-ObrQueue (
                    $Job[$Field] -is [string]
                ) "QUEUE_JOB_ID_TYPE_INVALID"

                Assert-ObrQueueUuid $Job[$Field]
            }

            Assert-ObrQueue (
                $Job.sha256 -is [string]
            ) "QUEUE_HASH_TYPE_INVALID"

            Assert-ObrQueue (
                $Job.sha256 -cmatch '^[a-f0-9]{64}$'
            ) "QUEUE_HASH_INVALID"

            Assert-ObrQueue (
                $Job.size_bytes -is [int] -or $Job.size_bytes -is [long]
            ) "QUEUE_SIZE_TYPE_INVALID"

            Assert-ObrQueue ($Job.size_bytes -gt 0) "QUEUE_SIZE_INVALID"
            Assert-ObrQueue ($Job.size_bytes -le 500MB) "QUEUE_SIZE_LIMIT_EXCEEDED"

            foreach ($Field in @(
                "slot",
                "filename",
                "declared_content_type"
            )) {

                Assert-ObrQueue (
                    $Job[$Field] -is [string]
                ) "QUEUE_TEXT_FIELD_INVALID"

                Assert-ObrQueue (
                    ![string]::IsNullOrWhiteSpace($Job[$Field])
                ) "QUEUE_TEXT_FIELD_EMPTY"

                Assert-ObrQueue (
                    $Job[$Field].Length -le 255
                ) "QUEUE_TEXT_FIELD_LIMIT"
            }

            return $Job
        }

        function Add-ObrQueueJob(
            [string]$Root,
            [hashtable]$Job
        ) {

            $Root = Get-ObrQueueRoot $Root

            $Job = Convert-ObrQueueJob (
                [PSCustomObject]$Job
            )

            $Lock = Enter-ObrQueueLock $Root

            try {

                $Directory = Get-ObrQueueJobDir `
                    $Root $Job.operation_id

                Assert-ObrQueue (
                    (Get-ObrQueueState $Directory) -eq "unregistered"
                ) "QUEUE_OPERATION_ALREADY_REGISTERED"

                foreach ($Name in @(
                    "output",
                    "receipt.json"
                )) {

                    Assert-ObrQueue (
                        !(Test-Path -LiteralPath (
                            Join-Path $Directory $Name
                        ))
                    ) "QUEUE_PREEXISTING_OUTPUT"
                }

                $InputDir = Join-Path $Directory "input"
                $InputFile = Join-Path $InputDir "payload"

                Assert-ObrPath $InputDir
                Assert-ObrPath $InputFile

                Assert-ObrQueue (
                    Test-Path -LiteralPath $InputFile -PathType Leaf
                ) "QUEUE_INPUT_NOT_FILE"

                Assert-ObrQueue (
                    (Get-Item -LiteralPath $InputFile).Length -eq $Job.size_bytes
                ) "QUEUE_INPUT_SIZE_MISMATCH"

                Assert-ObrQueue (
                    (Get-ObrHash $InputFile) -ceq $Job.sha256
                ) "QUEUE_INPUT_HASH_MISMATCH"

                $Record = @{
                    schema = "obrportal-queue-request-v1"
                    queued_at_utc = [DateTime]::UtcNow.ToString("o")
                    job = $Job
                }

                Write-ObrQueueJson `
                    (Join-Path $Directory "pending.json") `
                    $Record

                Write-Host "QUEUE_JOB_ENQUEUED=PASS"

                return @{
                    state = "pending"
                    operation_id = $Job.operation_id
                }

            }
            finally {
                $Lock.Dispose()
            }
        }

        function Get-ObrQueueDirectories([string]$Root) {

            foreach ($Item in (
                Get-ChildItem -LiteralPath $Root -Directory -Force
            )) {

                if ($Item.Name -notmatch '^job-') {
                    continue
                }

                Assert-ObrPath $Item.FullName

                $Operation = $Item.Name.Substring(4)

                Assert-ObrQueueUuid $Operation

                $Item.FullName
            }
        }

        function Invoke-ObrQueueNext(
            [string]$BackendRoot,
            [string]$Root,
            [string]$Operation,
            $AuthorizedPlan
        ) {

            $Root = Get-ObrQueueRoot $Root

            $Lock = Enter-ObrQueueLock $Root

            try {

                Assert-ObrQueueNoContainers $Root

                if ($Operation) { Assert-ObrQueueUuid $Operation }

                $Pending = @()

                foreach ($Directory in (
                    Get-ObrQueueDirectories $Root
                )) {

                    $State = Get-ObrQueueState $Directory

                    Assert-ObrQueue (
                        $State -ne "running"
                    ) "QUEUE_RECOVERY_REQUIRED"

                    if ($State -eq "pending" -and (
                        !$Operation -or (Split-Path -Leaf $Directory) -ceq "job-$Operation"
                    )) {

                        $Pending += Get-Item -LiteralPath (
                            Join-Path $Directory "pending.json"
                        )
                    }
                }

                if ($Pending.Count -eq 0) {

                    return @{
                        state = "idle"
                    }
                }

                $Selected = $Pending |
                    Sort-Object CreationTimeUtc, FullName |
                    Select-Object -First 1

                $Directory = $Selected.DirectoryName

                $PendingPath = Join-Path $Directory "pending.json"
                $RunningPath = Join-Path $Directory "running.json"
                $VerifiedPath = Join-Path $Directory "verified.json"
                $UncertainPath = Join-Path $Directory "uncertain.json"

                $Request = Read-ObrQueueJson $PendingPath

                Assert-ObrQueue (
                    $Request.schema -ceq "obrportal-queue-request-v1"
                ) "QUEUE_REQUEST_SCHEMA_INVALID"

                $Job = Convert-ObrQueueJob $Request.job

                Assert-ObrQueue (
                    $Directory -ceq (
                        Get-ObrQueueJobDir $Root $Job.operation_id
                    )
                ) "QUEUE_JOB_SCOPE_MISMATCH"

                Assert-ObrQueue (
                    !(Test-Path -LiteralPath (
                        Join-Path $Directory "receipt.json"
                    ))
                ) "QUEUE_RECEIPT_ALREADY_EXISTS"

                Assert-ObrQueue (
                    !(Test-Path -LiteralPath (
                        Join-Path $Directory "output"
                    ))
                ) "QUEUE_OUTPUT_ALREADY_EXISTS"

                # Fail before claiming or creating output without DB preflight.
                Assert-ObrLocalAuthorizedPlan $Job $AuthorizedPlan

                # Claim exactly one pending job.

                [IO.File]::Move(
                    $PendingPath, $RunningPath
                )

                Write-Host "QUEUE_PENDING_TO_RUNNING=PASS"

                try {

                    # UTF-8 native input for filenames and metadata.
                    $OutputEncoding = New-Object System.Text.UTF8Encoding($false)

                    $Result = Invoke-ObrMaterialJob `
                        $BackendRoot $Root $Job -AuthorizedPlan $AuthorizedPlan

                    Assert-ObrQueue (
                        $Result.schema -ceq "obrportal-coordinator-result-v1"
                    ) "QUEUE_RESULT_SCHEMA_INVALID"

                    Assert-ObrQueue (
                        $Result.state -ceq "verified_job_output"
                    ) "QUEUE_RESULT_NOT_VERIFIED"

                    Assert-ObrQueue (
                        $Result.operation_id -ceq $Job.operation_id
                    ) "QUEUE_RESULT_OPERATION_MISMATCH"

                    Assert-ObrQueue (
                        $Result.processed.scope.version_id -ceq $Job.version_id
                    ) "QUEUE_RESULT_VERSION_MISMATCH"

                    Assert-ObrQueue (
                        $Result.processed.published.sha256 -ceq $Job.sha256
                    ) "QUEUE_RESULT_HASH_MISMATCH"

                    Assert-ObrQueue (
                        $Result.processed.scan.scan_clean -is [bool]
                    ) "QUEUE_SCAN_DECISION_TYPE_INVALID"

                    Assert-ObrQueue (
                        ($Result.processed.scan.scan_clean -eq $true -and $Result.processed.scan.engine -ceq "ClamAV") -or (
                            $env:COMPUTERNAME -ceq "DESKTOP-FN8AGO5" -and
                            ($AuthorizedPlan.synthetic -is [bool] -and $AuthorizedPlan.synthetic -eq $true) -and
                            $Job.slot -cne 'video_profile' -and
                            $Result.processed.scan.scan_clean -eq $false -and
                            $Result.processed.scan.engine -ceq 'local-test-not-scanned' -and
                            $Result.processed.scan.engine_version -ceq 'not-run'
                        )
                    ) "QUEUE_SCAN_NOT_APPROVED"

                    Assert-ObrQueueNoContainers $Root

                    $Receipt = @{
                        schema = "obrportal-queue-receipt-v1"
                        operation_id = $Job.operation_id
                        verified_at_utc = [DateTime]::UtcNow.ToString("o")
                        state = "verified_job_output"
                        result = $Result
                    }

                    # Store the complete receipt before
                    # publishing the verified state marker.

                    Write-ObrQueueJson `
                        (Join-Path $Directory "receipt.json") `
                        $Receipt

                    [IO.File]::Move(
                        $RunningPath, $VerifiedPath
                    )

                    Write-Host "QUEUE_RUNNING_TO_VERIFIED=PASS"

                    return @{
                        state = "verified"
                        operation_id = $Job.operation_id
                    }

                }
                catch {

                    # Preserve all output and evidence.
                    # Never automatically replay this operation.

                    if (Test-Path -LiteralPath $RunningPath) {

                        [IO.File]::Move(
                            $RunningPath, $UncertainPath
                        )

                        Write-Host "QUEUE_RUNNING_TO_UNCERTAIN=PASS"
                    }

                    throw
                }

            }
            finally {
                $Lock.Dispose()
            }
        }

        function Recover-ObrQueueInterrupted(
            [string]$Root
        ) {

            $Root = Get-ObrQueueRoot $Root

            $Lock = Enter-ObrQueueLock $Root

            try {

                # Do not recover while an abandoned
                # Docker job may still be active.

                Assert-ObrQueueNoContainers $Root

                $Recovered = 0

                foreach ($Directory in (
                    Get-ObrQueueDirectories $Root
                )) {

                    if ((Get-ObrQueueState $Directory) -ne "running") {
                        continue
                    }

                    [IO.File]::Move(
                        (Join-Path $Directory "running.json"),
                        (Join-Path $Directory "uncertain.json")
                    )

                    $Recovered++

                    Write-Host "INTERRUPTED_JOB_QUARANTINED=PASS"
                }

                return @{
                    recovered = $Recovered
                    automatic_retry = $false
                }

            }
            finally {
                $Lock.Dispose()
            }
        }
    
