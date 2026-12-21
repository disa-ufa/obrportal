$ErrorActionPreference='Stop'
$inputRecord=[Console]::In.ReadToEnd() | ConvertFrom-Json -AsHashtable -Depth 50
$runtime=$inputRecord.runtime
. (Join-Path $runtime.BackendRoot 'material_worker\host_publication_coordinator.ps1')
$root=$inputRecord.jobs_root
$job=$inputRecord.job
$operation=$job.operation_id
$directory=Join-Path $root "job-$operation"
try {
    if (!(Test-Path -LiteralPath $directory)) {
        [void][IO.Directory]::CreateDirectory((Join-Path $directory 'input'))
        [IO.File]::Copy($inputRecord.payload_path,(Join-Path $directory 'input\payload'),$false)
        $queueJob=@{}
        foreach($field in @('competition_id','application_id','material_id','version_id','operation_id')) {
            $queueJob[$field]=$job.plan[$field]
        }
        foreach($field in @('slot','filename','declared_content_type','sha256','size_bytes')) {
            $queueJob[$field]=$job[$field]
        }
        $null=Add-ObrQueueJob $root $queueJob
    }
    $queueState=Get-ObrQueueState $directory
    if ($queueState -cin @('running','uncertain','unregistered')) {
        $result=@{state='review_required'}
    } else {
        $result=Invoke-ObrQueuedPublication $runtime $root $operation $job.actor_id $job.slug $job.key $job.expected_version $inputRecord.workspace_marker
    }
    $output=@{state='review_required'}
    if ($result.state -cin @('confirmed','already_confirmed')) {
        $confirmation=Read-ObrQueueJson (Join-Path $directory 'publication-confirmed.json')
        $output=@{state='published';result=$confirmation.observation.response}
    } elseif ($result.state -ceq 'intent_saved' -or $result.state -ceq 'absent') {
        $output=@{state='awaiting_confirmation'}
    }
} catch {
    $intent=Join-Path $directory 'publication-intent.json'
    if (Test-Path -LiteralPath $intent) {
        $output=@{state='awaiting_confirmation'}
    } elseif ($_.Exception.Message -ceq 'PUBLICATION_INTAKE_PAUSED') {
        # Never resubmit an intent, or retry an uncertain queue state.
        try {
            $state=Get-ObrQueueState $directory
            if ($state -cin @('pending','verified')) {
                $output=@{state='accepted';code='material.intake_paused'}
            } else {
                $output=@{state='review_required';code='material.operation_incomplete'}
            }
        } catch {
            $output=@{state='review_required';code='material.operation_incomplete'}
        }
    } else {
        $output=@{state='error';code='material.processing_failed'}
    }
}
Write-Output ('DISPATCH_RESULT='+($output|ConvertTo-Json -Compress -Depth 30))
