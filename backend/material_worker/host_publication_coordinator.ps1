# Trusted local entry point. Runtime and publication envelope are operator inputs,
# never request parameters taken directly from a browser.
. (Join-Path $PSScriptRoot "host_job_coordinator.ps1")
. (Join-Path $PSScriptRoot "host_job_queue.ps1")
. (Join-Path $PSScriptRoot "host_publication_journal.ps1")
. (Join-Path $PSScriptRoot "host_publication_database_observer.ps1")
. (Join-Path $PSScriptRoot "host_publication_storage_verifier.ps1")
. (Join-Path $PSScriptRoot "host_publication_process.ps1")

function Invoke-ObrPublicationTransportR14B {
    param($Runtime, [string]$Root, [string]$Operation, [string]$Phase, [string]$Wire)
    Assert-ObrPub ($env:COMPUTERNAME -ceq "DESKTOP-FN8AGO5") "R16_HOST_DENIED"
    Assert-ObrPub ($Runtime.Image -ceq 'sha256:e980fa32a5a0332ae68d96ab8bc74a4d73fce8aefbba476c9e44a670504a0ceb' -and $Runtime.StorageVolume -ceq 'obr-material-publications' -and $Runtime.DatabaseNetwork -ceq 'obr-m4p9-20261111-net' -and $Runtime.Environment -ceq 'local') "R16_RUNTIME_CHANGED"
    Assert-ObrPub ($Root -ceq 'C:\Users\1\AppData\Local\ObrPortal\M4P9-20261111\material-jobs-api') "R16_ROOT_CHANGED"
    Assert-ObrQueueUuid $Operation
    $Directory = Get-ObrQueueJobDir $Root $Operation
    $Docker = Get-ObrDocker
    $DockerContext = @("--context", "desktop-linux")
    $QualifiedImage = if ($Phase -cin @('preflight','prepare','commit')) { 'sha256:75ce0a95646f2499a142e0d7b3a593057dd30727c15834cd7fc31117acde061c' } else { 'sha256:06b084b971f9f67a5d49a4b1e16a325de654a6ab5627b64632ef19c9c7f27748' }
    $Roles = @{ preflight = 'b009bb3175595a003a06beb38df469ad550eea9b415dc6aac0d129f6dd34f53e'; commit = 'b009bb3175595a003a06beb38df469ad550eea9b415dc6aac0d129f6dd34f53e'; prepare = '682740263cdaaae77deac899b44c885212b9ecb7e9dadf10eda987a4d31a1ca5'; observe = 'd39303c652bd7613931a2e4e08c03589c59266c7c9bf944410637aa65345d905'; verify = 'a81d482ccc0284730a22dfe3ebe594ebb67a34bf9f389e4f46b93335b4e069d9' }
    Assert-ObrPub ($Phase -cin @("preflight","prepare","commit","observe","verify")) "R16_PHASE_INVALID"
    $RoleId = $Roles[$Phase]
    $Check = Invoke-ObrBoundedProcess $Docker ($DockerContext + @("inspect", "--format", '{{.Id}}|{{.Image}}|{{.State.Running}}', $RoleId)) -TimeoutSeconds 10
    Assert-ObrPub ($Check.exit_code -eq 0 -and $Check.stdout.Trim() -ceq "$RoleId|$QualifiedImage|true") "R16_ROLE_UNAVAILABLE"
    if ($Phase -ceq "prepare") { Assert-ObrPath (Join-Path $Directory "output") }
    $JournalCopy = $null
    $Clean = $false
    try {
        if ($Phase -ceq "commit") {
            $Inbox = 'C:\Users\1\AppData\Local\ObrPortal\M4P9-20261111\r17d-rollback-8cf967e1\journal-inbox'
            Assert-ObrPath $Inbox
            $Journal = Join-Path $Directory "publication-intent.json"
            Assert-ObrPath $Journal
            $Request = ConvertFrom-Json -InputObject $Wire -Depth 40
            Assert-ObrPub ((Get-ObrHash $Journal) -ceq $Request.journal_sha256) "R16_JOURNAL_CHANGED"
            Assert-ObrPub (@(Get-ChildItem -LiteralPath $Inbox -Force).Count -eq 0) "R16_JOURNAL_INBOX_NOT_EMPTY"
            $JournalCopy = Join-Path $Inbox "intent.json"
            [IO.File]::Copy($Journal,$JournalCopy,$false)
            Assert-ObrPub ((Get-ObrHash $JournalCopy) -ceq $Request.journal_sha256) "R16_JOURNAL_COPY_MISMATCH"
        }
        $Exec = $DockerContext + @("exec", "-i", $RoleId, "python", "-B", "/opt/obr-warm.py", "client", $Phase)
        $Timeout = if ($Phase -ceq "prepare") { 180 } else { 45 }
        try {
            $Reply = Invoke-ObrBoundedProcess $Docker $Exec $Wire -TimeoutSeconds $Timeout
            if ($Reply.exit_code -ne 0 -and $Reply.stderr -match "WARM_TRANSPORT_FAILED") { throw "R16_CLIENT_TRANSPORT_FAILED" }
            $Clean = $true
            return $Reply
        } catch {
            # Never repeat a writer. Stop only the pinned role on uncertain transport.
            $Stop = Invoke-ObrBoundedProcess $Docker ($DockerContext + @("stop", "--time", "0", $RoleId)) -TimeoutSeconds 20
            Assert-ObrPub ($Stop.exit_code -eq 0) "R16_ROLE_STOP_FAILED"
            $Clean = $true
            throw "R16_TRANSPORT_INCOMPLETE"
        }
    } finally {
        if ($Clean -and $JournalCopy -and (Test-Path -LiteralPath $JournalCopy)) {
            Remove-Item -LiteralPath $JournalCopy -Force
        }
    }
}

function Invoke-ObrPublicationContainer {
    param($Runtime, [string]$Root, [string]$Operation, [string]$Phase, [string]$Wire)
    $Clock = [Diagnostics.Stopwatch]::StartNew()
    $Outcome = "exception"
    try {
        $Reply = Invoke-ObrPublicationTransportR14B $Runtime $Root $Operation $Phase $Wire
        $Outcome = [string]$Reply.exit_code
        return $Reply
    }
    finally {
        $Clock.Stop()
        try {
            if ($Phase -cin @("preflight","prepare","commit","observe","verify")) {
                $Directory = Get-ObrQueueJobDir $Root $Operation
                $Name = "r14b-timing-" + $Phase + "-" + [Guid]::NewGuid().ToString("N") + ".json"
                Write-ObrQueueJson (Join-Path $Directory $Name) @{
                    phase = $Phase; seconds = [Math]::Round($Clock.Elapsed.TotalSeconds, 3); outcome = $Outcome
                }
            }
        } catch { }
    }
}

function Invoke-ObrPublicationJson {
    param($Runtime, [string]$Root, [string]$Operation, [string]$Phase, $Request)

    $Wire = ConvertTo-Json -InputObject $Request -Depth 40 -Compress
    $Reply = Invoke-ObrPublicationContainer $Runtime $Root $Operation $Phase $Wire
    # A narrowly typed preflight denial is the only automatically deferred failure.
    if ($Phase -ceq "preflight" -and $Reply.exit_code -eq 2 -and $Reply.stdout -ceq "" -and
        $Reply.stderr -cmatch '\APUBLICATION_EXECUTOR_ERROR=package[.]intake_paused\r?\n?\z') {
        throw "PUBLICATION_INTAKE_PAUSED"
    }
    Assert-ObrPub ($Reply.exit_code -eq 0 -and $Reply.stderr.Length -eq 0) "PUBLICATION_EXECUTOR_FAILED"
    $Raw = $Reply.stdout.Trim()
    Assert-ObrPub ($Raw -cmatch '\A\{[^\r\n]*\}\z') "PUBLICATION_EXECUTOR_RESPONSE_INVALID"
    return ConvertFrom-Json -InputObject $Raw -Depth 40
}

function Invoke-ObrPublicationRecovery {
    param($Runtime, [string]$Root, [string]$Operation)

    $Observe = {
        param($Intent)
        Invoke-ObrDatabaseObservation -Intent $Intent -Connection $Runtime.ObserverConnection -Transport {
            param($Wire)
            Invoke-ObrPublicationContainer $Runtime $Root $Operation "observe" $Wire
        }
    }
    $Verify = {
        param($Intent)
        Invoke-ObrStorageVerification -Intent $Intent -StorageTransport {
            param($Wire)
            Invoke-ObrPublicationContainer $Runtime $Root $Operation "verify" $Wire
        }
    }

    # Failures bubble up. Only an explicit observer response may yield absent.
    Confirm-ObrPublication $Root $Operation $Observe $Verify
}

function Invoke-ObrQueuedPublication {
    param(
        $Runtime,
        [string]$Root,
        [string]$Operation,
        [string]$ActorId,
        [string]$Slug,
        [string]$Key,
        [int]$ExpectedVersion,
        [string]$WorkspaceMarker
    )

    $ErrorActionPreference = "Stop"
    $Root = Get-ObrQueueRoot $Root
    $Directory = Get-ObrQueueJobDir $Root $Operation
    $LockPath = Join-Path $Root "publication-coordinator.lock"
    if (Test-Path -LiteralPath $LockPath) { Assert-ObrPath $LockPath }
    $Lock = [IO.File]::Open($LockPath, "OpenOrCreate", "ReadWrite", "None")
    try {
        Assert-ObrQueueNoContainers $Root
        $QueueState = Get-ObrQueueState $Directory
        if ($QueueState -ceq "verified") {
            $State = Get-ObrPublicationState $Root $Operation
            if ($State -ceq "confirmed") {
                return @{ state = "already_confirmed"; operation_id = $Operation }
            }
            if ($State -ceq "conflict") {
                return @{ state = "conflict"; operation_id = $Operation; automatic_retry = $false }
            }
            if ($State -ceq "intent_saved") {
                return Invoke-ObrPublicationRecovery $Runtime $Root $Operation
            }
        }
        Assert-ObrPub ($QueueState -cin @("pending", "verified")) "PUBLICATION_QUEUE_NOT_READY"
        Assert-ObrQueueUuid $ActorId
        Assert-ObrPub ($Slug -cmatch '^[a-z0-9-]{1,120}$') "PUBLICATION_SLUG_INVALID"
        Assert-ObrPub ($ExpectedVersion -gt 0 -and $Key.Length -ge 8 -and $Key.Length -le 128) "PUBLICATION_REQUEST_INVALID"
        Assert-ObrPub (
            $Runtime.WriterConnection.database -ceq $Runtime.ObserverConnection.database -and
            $Runtime.WriterConnection.host -ceq $Runtime.ObserverConnection.host -and
            $Runtime.WriterConnection.port -eq $Runtime.ObserverConnection.port -and
            $Runtime.WriterConnection.user -cne $Runtime.ObserverConnection.user
        ) "PUBLICATION_INDEPENDENT_OBSERVER_REQUIRED"

        $RequestPath = Join-Path $Directory ($QueueState + ".json")
        $QueueRequest = Read-ObrQueueJson $RequestPath
        Assert-ObrPub ($QueueRequest.schema -ceq "obrportal-queue-request-v1") "PUBLICATION_REQUEST_SCHEMA_INVALID"
        $Job = Convert-ObrQueueJob $QueueRequest.job
        $Request = @{
            job = $Job; actor_id = $ActorId; slug = $Slug; key = $Key
            expected_version = $ExpectedVersion; connection = $Runtime.WriterConnection
            workspace_marker = $WorkspaceMarker
        }

        $Plan = Invoke-ObrPublicationJson $Runtime $Root $Operation "preflight" $Request
        foreach ($Field in @("competition_id","application_id","material_id","version_id","operation_id","slot")) {
            Assert-ObrPub ($Plan.$Field -ceq $Job[$Field]) "PUBLICATION_PREFLIGHT_JOB_MISMATCH"
        }
        Assert-ObrPub ($Plan.actor_id -is [string] -and $Plan.actor_id -ceq $ActorId) "PUBLICATION_PREFLIGHT_ACTOR_MISMATCH"
        Assert-ObrPub (($Plan.application_version -is [int] -or $Plan.application_version -is [long]) -and $Plan.application_version -eq $ExpectedVersion) "PUBLICATION_PREFLIGHT_VERSION_MISMATCH"
        Assert-ObrLocalAuthorizedPlan $Job $Plan
        if ($QueueState -ceq "pending") {
            $Processed = Invoke-ObrQueueNext $Runtime.BackendRoot $Root -Operation $Operation -AuthorizedPlan $Plan
            Assert-ObrPub (
                $Processed.state -ceq "verified" -and $Processed.operation_id -ceq $Operation
            ) "PUBLICATION_QUEUE_OUTPUT_NOT_VERIFIED"
            # Processing can outlast the intake window. Reauthorize before promotion.
            $FreshPlan = Invoke-ObrPublicationJson $Runtime $Root $Operation "preflight" $Request
            Assert-ObrPub (
                (ConvertTo-Json -InputObject $FreshPlan -Depth 40 -Compress) -ceq
                (ConvertTo-Json -InputObject $Plan -Depth 40 -Compress)
            ) "PUBLICATION_PREFLIGHT_PLAN_CHANGED"
            Assert-ObrLocalAuthorizedPlan $Job $FreshPlan
            $Plan = $FreshPlan
        }

        $Context = Get-ObrPubContext $Root $Operation
        $Promotion = Invoke-ObrPublicationJson $Runtime $Root $Operation "prepare" @{
            job = $Context.job; plan = $Plan; processed = $Context.processed
            key = $Key; expected_version = $ExpectedVersion
        }
        Assert-ObrPub ($Promotion.intent.actor_id -ceq $ActorId -and $Promotion.intent.operation_id -ceq $Operation) "PUBLICATION_PREPARE_ACTOR_SCOPE_MISMATCH"
        $Saved = Start-ObrPublicationIntent $Root $Operation $Promotion.intent $Promotion.evidence
        Assert-ObrPub (
            $Saved.state -ceq "intent_saved" -and
            (Get-ObrHash $Context.intent_path) -ceq $Saved.intent_sha256
        ) "PUBLICATION_INTENT_NOT_DURABLE"

        $Request.job = $Context.job
        $Request.plan = $Plan
        $Request.processed = $Context.processed
        $null = Read-ObrPublicationIntent $Context
        $Request.journal_sha256 = $Saved.intent_sha256
        try {
            $Committed = Invoke-ObrPublicationJson $Runtime $Root $Operation "commit" $Request
            Assert-ObrPub (
                $Committed.state -ceq "committed" -and $Committed.operation_id -ceq $Operation
            ) "PUBLICATION_WRITER_RESPONSE_INVALID"
        }
        catch {
            # No retry even if the transport reports an error before a reply.
            return @{ state = "intent_saved"; operation_id = $Operation; automatic_retry = $false }
        }
        return Invoke-ObrPublicationRecovery $Runtime $Root $Operation
    }
    finally { $Lock.Dispose() }
}

