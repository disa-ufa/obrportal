# Internal publication storage verification bridge.
# The trusted transport supplies process execution.
# No storage root, Docker options or credentials come from intent.
# No automatic retries or successful fallback evidence.

function Assert-ObrStorage(
    $Condition,
    [string]$Code
) {
    if (!$Condition) {
        throw $Code
    }
}

function Assert-ObrStorageFields(
    $Value,
    [string[]]$Expected,
    [string]$Code
) {
    if ($Value -is [System.Collections.IDictionary]) {

        $names = @($Value.Keys)

    }
    elseif ($Value -is [PSCustomObject]) {

        $names = @(
            $Value.PSObject.Properties.Name
        )

    }
    else {
        throw $Code
    }

    Assert-ObrStorage `
        ($names.Count -eq $Expected.Count) `
        $Code

    foreach ($name in $Expected) {

        Assert-ObrStorage `
            ($names -ccontains $name) `
            $Code
    }
}

function Assert-ObrStorageText(
    $Actual,
    $Expected
) {
    Assert-ObrStorage `
        (
            $Actual -is [string] -and
            $Expected -is [string] -and
            ![string]::IsNullOrWhiteSpace($Expected) -and
            $Actual -ceq $Expected
        ) `
        "STORAGE_EVIDENCE_MISMATCH"
}

function Assert-ObrStorageNumber(
    $Actual,
    $Expected
) {
    Assert-ObrStorage `
        (
            ($Actual -is [int] -or $Actual -is [long]) -and
            ($Expected -is [int] -or $Expected -is [long]) -and
            $Expected -gt 0 -and
            $Actual -eq $Expected
        ) `
        "STORAGE_EVIDENCE_MISMATCH"
}

function Assert-ObrStorageHash(
    $Actual,
    $Expected
) {
    Assert-ObrStorage `
        (
            $Expected -is [string] -and
            $Expected -cmatch '^[a-f0-9]{64}$'
        ) `
        "STORAGE_EVIDENCE_MISMATCH"

    Assert-ObrStorageText $Actual $Expected
}

function Assert-ObrStorageJson(
    [string]$Raw
) {
    # Only objects, strings and integers are required.
    # Three object levels are sufficient:
    # response -> evidence -> published / preview.

    $Ws = '[ \t]*'

    $String =
        '"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"'

    # Digits are required by sha256 property names.

    $Key = '"[a-z_][a-z0-9_]*"'
    $Integer = '-?(?:0|[1-9][0-9]*)'

    $Scalar = (
        '(?:' + $String +
        '|' + $Integer + ')'
    )

    $Object = $null

    for ($Level = 1; $Level -le 3; $Level++) {

        if ($null -eq $Object) {
            $Value = $Scalar
        }
        else {
            $Value = '(?:' + $Scalar + '|' + $Object + ')'
        }

        $Pair = $Key + $Ws + ':' + $Ws + $Value

        $Object = (
            '\{' + $Ws +
            '(?:' + $Pair +
            '(?:' + $Ws + ',' + $Ws + $Pair + ')*)?' +
            $Ws + '\}'
        )
    }

    $Pattern = '\A' + $Object + '\z'

    try {

        $Valid = [regex]::IsMatch(
            $Raw,
            $Pattern,
            [Text.RegularExpressions.RegexOptions]::CultureInvariant,
            [TimeSpan]::FromSeconds(1)
        )

        Assert-ObrStorage `
            $Valid `
            "STORAGE_RESPONSE_INVALID"

        # Grammar is already validated.
        # Tokenize property names, strings and object boundaries.

        $TokenPattern = (
            '(?<key>' + $Key + ')(?=[ \t]*:)' +
            '|(?<string>' + $String + ')' +
            '|(?<open>\{)|(?<close>\})'
        )

        $Tokens = [regex]::Matches(
            $Raw,
            $TokenPattern,
            [Text.RegularExpressions.RegexOptions]::CultureInvariant,
            [TimeSpan]::FromSeconds(1)
        )

    }
    catch {
        throw "STORAGE_RESPONSE_INVALID"
    }

    $Stack = New-Object `
        'System.Collections.Generic.Stack[object]'

    foreach ($Token in $Tokens) {

        if ($Token.Groups["open"].Success) {

            $Seen = [System.Collections.Generic.HashSet[string]]::new(
                [StringComparer]::OrdinalIgnoreCase
            )

            $Stack.Push($Seen)

        }
        elseif ($Token.Groups["close"].Success) {

            Assert-ObrStorage `
                ($Stack.Count -gt 0) `
                "STORAGE_RESPONSE_INVALID"

            $null = $Stack.Pop()

        }
        elseif ($Token.Groups["key"].Success) {

            Assert-ObrStorage `
                ($Stack.Count -gt 0) `
                "STORAGE_RESPONSE_INVALID"

            $Name = $Token.Groups["key"].Value

            Assert-ObrStorage `
                ($Stack.Peek().Add($Name)) `
                "STORAGE_DUPLICATE_JSON_KEY"
        }
    }

    Assert-ObrStorage `
        ($Stack.Count -eq 0) `
        "STORAGE_RESPONSE_INVALID"
}

function Assert-ObrStorageEvidence(
    $Intent,
    $Evidence
) {
    Assert-ObrStorageFields `
        $Evidence `
        @(
            "source_sha256"
            "detected_content_type"
            "published"
            "preview"
        ) `
        "STORAGE_EVIDENCE_FIELDS_INVALID"

    Assert-ObrStorageFields `
        $Evidence.published `
        @(
            "storage_key"
            "size_bytes"
            "sha256"
        ) `
        "STORAGE_EVIDENCE_FIELDS_INVALID"

    $Binding = $Intent.validation_result.preview
    $OriginalOnly = $Binding.schema -ceq "contest-original-only-v1"
    $BindingFields = @("competition_id","application_id","material_id","version_id","slot","source_sha256")
    if ($OriginalOnly) {
        $BindingFields += "schema"
        Assert-ObrStorageText $Evidence.preview.schema "contest-original-only-v1"
        Assert-ObrStorage ($Intent.slot -cne "video_profile") "STORAGE_ORIGINAL_ONLY_SLOT_INVALID"
    } else {
        $BindingFields += @("manifest_sha256","page_count","total_bytes")
    }

    Assert-ObrStorageFields $Evidence.preview $BindingFields "STORAGE_EVIDENCE_FIELDS_INVALID"

    Assert-ObrStorageHash `
        $Evidence.source_sha256 `
        $Intent.sha256

    Assert-ObrStorageHash `
        $Evidence.published.sha256 `
        $Intent.sha256

    Assert-ObrStorageText `
        $Evidence.detected_content_type `
        $Intent.detected_content_type

    Assert-ObrStorageText `
        $Evidence.published.storage_key `
        $Intent.storage_key

    Assert-ObrStorageNumber `
        $Evidence.published.size_bytes `
        $Intent.size_bytes

    if (!$OriginalOnly) {
        Assert-ObrStorageText $Binding.schema "contest-preview-bundle-v1"
    }

    foreach ($Field in @(
        "competition_id"
        "application_id"
        "material_id"
        "version_id"
        "slot"
    )) {

        Assert-ObrStorageText `
            $Evidence.preview.$Field `
            $Intent.$Field

        Assert-ObrStorageText `
            $Evidence.preview.$Field `
            $Binding.$Field
    }

    Assert-ObrStorageHash `
        $Evidence.preview.source_sha256 `
        $Intent.sha256

    Assert-ObrStorageHash `
        $Evidence.preview.source_sha256 `
        $Binding.source_sha256

    if ($OriginalOnly) { return }

    Assert-ObrStorageHash `
        $Evidence.preview.manifest_sha256 `
        $Binding.manifest_sha256

    Assert-ObrStorageNumber `
        $Evidence.preview.page_count `
        $Binding.page_count

    Assert-ObrStorageNumber `
        $Evidence.preview.total_bytes `
        $Binding.total_bytes

    Assert-ObrStorage `
        (
            $Evidence.preview.total_bytes -ge
            $Evidence.preview.page_count
        ) `
        "STORAGE_EVIDENCE_MISMATCH"
}

function Invoke-ObrStorageVerification {
    param(
        [Parameter(Mandatory = $true)]
        $Intent,

        [Parameter(Mandatory = $true)]
        [scriptblock]$StorageTransport
    )

    $ErrorActionPreference = "Stop"

    Assert-ObrStorage `
        (
            $Intent -is [System.Collections.IDictionary] -or
            $Intent -is [PSCustomObject]
        ) `
        "STORAGE_INTENT_INVALID"

    Assert-ObrStorage `
        (
            $Intent.schema -is [string] -and
            $Intent.schema -ceq "obrportal-publication-intent-v1"
        ) `
        "STORAGE_INTENT_INVALID"

    $StorageRequestId = [Guid]::NewGuid().ToString()

    $StorageRequest = [ordered]@{
        schema = "obrportal-storage-request-v1"
        request_id = $StorageRequestId
        intent = $Intent
    }

    $StorageUtf8 = [System.Text.UTF8Encoding]::new(
        $false,
        $true
    )

    try {

        $StorageJson = $StorageRequest |
            ConvertTo-Json -Compress -Depth 40

        $StorageBytes = $StorageUtf8.GetBytes(
            $StorageJson
        )

    }
    catch {
        throw "STORAGE_REQUEST_ENCODING_FAILED"
    }

    Assert-ObrStorage `
        (
            $StorageBytes.Length -gt 0 -and
            $StorageBytes.Length -le 262144
        ) `
        "STORAGE_REQUEST_SIZE_INVALID"

    $StorageWire = [Convert]::ToBase64String(
        $StorageBytes
    )

    Assert-ObrStorage `
        ($StorageWire.Length -le 350000) `
        "STORAGE_REQUEST_SIZE_INVALID"

    try {

        $StorageReplies = @(
            & $StorageTransport $StorageWire
        )

    }
    catch {
        throw "STORAGE_TRANSPORT_FAILED"
    }

    Assert-ObrStorage `
        ($StorageReplies.Count -eq 1) `
        "STORAGE_TRANSPORT_RESULT_INVALID"

    $StorageReply = $StorageReplies[0]

    Assert-ObrStorageFields `
        $StorageReply `
        @("exit_code", "stdout", "stderr") `
        "STORAGE_TRANSPORT_RESULT_INVALID"

    Assert-ObrStorage `
        (
            $StorageReply.exit_code -is [int] -or
            $StorageReply.exit_code -is [long]
        ) `
        "STORAGE_TRANSPORT_RESULT_INVALID"

    Assert-ObrStorage `
        ($StorageReply.exit_code -eq 0) `
        "STORAGE_PROCESS_FAILED"

    Assert-ObrStorage `
        (
            $StorageReply.stderr -is [string] -and
            $StorageReply.stderr.Length -eq 0
        ) `
        "STORAGE_STDERR_NOT_EMPTY"

    Assert-ObrStorage `
        (
            $StorageReply.stdout -is [string] -and
            $StorageReply.stdout.Length -gt 1 -and
            $StorageReply.stdout.Length -le 65538 -and
            $StorageReply.stdout -cnotmatch '[^\x00-\x7F]'
        ) `
        "STORAGE_RESPONSE_INVALID"

    $Raw = $StorageReply.stdout

    # Accept exactly one LF or CRLF record terminator.

    Assert-ObrStorage `
        ($Raw.EndsWith("`n")) `
        "STORAGE_RESPONSE_INVALID"

    $Raw = $Raw.Substring(0, $Raw.Length - 1)

    if ($Raw.EndsWith("`r")) {
        $Raw = $Raw.Substring(0, $Raw.Length - 1)
    }

    Assert-ObrStorage `
        (
            $Raw.Length -le 65536 -and
            $Raw -cmatch '\A\{[^\r\n]*\}\z'
        ) `
        "STORAGE_RESPONSE_INVALID"

    Assert-ObrStorageJson $Raw

    try {

        $Response = $Raw |
            ConvertFrom-Json -ErrorAction Stop

    }
    catch {
        throw "STORAGE_RESPONSE_INVALID"
    }

    Assert-ObrStorageFields `
        $Response `
        @("schema", "request_id", "evidence") `
        "STORAGE_RESPONSE_FIELDS_INVALID"

    Assert-ObrStorage `
        (
            $Response.schema -is [string] -and
            $Response.schema -ceq "obrportal-storage-response-v1"
        ) `
        "STORAGE_RESPONSE_SCHEMA_INVALID"

    Assert-ObrStorage `
        (
            $Response.request_id -is [string] -and
            $Response.request_id -ceq $StorageRequestId
        ) `
        "STORAGE_REQUEST_MISMATCH"

    Assert-ObrStorageEvidence `
        $Intent `
        $Response.evidence

    return $Response.evidence
}
