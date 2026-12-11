param(
    [Parameter(Mandatory = $true)]
    [string]$BridgeSource
)

$ErrorActionPreference = "Stop"

. ([scriptblock]::Create($BridgeSource))

function Require-MatTest(
    $Condition,
    [string]$Code
) {
    if (!$Condition) {
        throw $Code
    }
}

$MatTestUtf8 = [System.Text.UTF8Encoding]::new(
    $false,
    $true
)

$MatTests = New-Object `
    'System.Collections.Generic.List[string]'

function New-MatIntent {

    $scope = [ordered]@{
        competition_id = [Guid]::NewGuid().ToString()
        application_id = [Guid]::NewGuid().ToString()
        material_id = [Guid]::NewGuid().ToString()
        version_id = [Guid]::NewGuid().ToString()
        slot = "application_form"
        source_sha256 = "a" * 64
    }

    $preview = [ordered]@{
        schema = "contest-preview-bundle-v1"
    }

    foreach ($key in $scope.Keys) {
        $preview[$key] = $scope[$key]
    }

    $preview["manifest_sha256"] = "b" * 64
    $preview["page_count"] = 2
    $preview["total_bytes"] = 4096

    return [ordered]@{
        schema = "obrportal-publication-intent-v1"
        competition_id = $scope.competition_id
        application_id = $scope.application_id
        material_id = $scope.material_id
        version_id = $scope.version_id
        operation_id = [Guid]::NewGuid().ToString()
        actor_id = [Guid]::NewGuid().ToString()
        slot = $scope.slot
        sha256 = $scope.source_sha256
        size_bytes = 1891
        filename = "synthetic.pdf"
        storage_key = "synthetic-test/original.bin"
        detected_content_type = "application/pdf"
        validation_result = @{
            preview = $preview
        }
    }
}

function New-MatStorageReply(
    [string]$Wire
) {
    $MatDecoded = $MatTestUtf8.GetString(
        [Convert]::FromBase64String($Wire)
    ) | ConvertFrom-Json

    Require-MatTest `
        ($MatDecoded.schema -ceq "obrportal-storage-request-v1") `
        "TEST_REQUEST_SCHEMA_INVALID"

    Require-MatTest `
        (@($MatDecoded.PSObject.Properties).Count -eq 3) `
        "TEST_REQUEST_FIELDS_INVALID"

    $MatRequestGuid = [Guid]::Parse(
        $MatDecoded.request_id
    )

    Require-MatTest `
        ($MatRequestGuid.ToString() -ceq $MatDecoded.request_id) `
        "TEST_REQUEST_ID_INVALID"

    Require-MatTest `
        ($MatDecoded.intent.operation_id -ceq $MatIntent.operation_id) `
        "TEST_INTENT_CHANGED"

    Require-MatTest `
        ($MatDecoded.intent.filename -ceq $MatIntent.filename) `
        "TEST_UTF8_FILENAME_CHANGED"

    $MatSaved = $MatDecoded.intent

    $MatPreview = [ordered]@{}

    foreach ($MatProperty in (
        $MatSaved.validation_result.preview.PSObject.Properties
    )) {

        if ($MatProperty.Name -cne "schema") {

            $MatPreview[$MatProperty.Name] =
                $MatProperty.Value
        }
    }

    $MatEnvelope = [ordered]@{
        schema = "obrportal-storage-response-v1"
        request_id = $MatDecoded.request_id
        evidence = [ordered]@{
            source_sha256 = $MatSaved.sha256
            detected_content_type = $MatSaved.detected_content_type
            published = [ordered]@{
                storage_key = $MatSaved.storage_key
                size_bytes = $MatSaved.size_bytes
                sha256 = $MatSaved.sha256
            }
            preview = $MatPreview
        }
    }

    switch ($MatMode) {

        "REQUEST_ID" {
            $MatEnvelope.request_id = [Guid]::NewGuid().ToString()
        }

        "SCHEMA" {
            $MatEnvelope.schema = "invalid-schema"
        }

        "WRONG_HASH" {
            $MatEnvelope.evidence.published.sha256 = "c" * 64
        }

        "WRONG_SIZE_TYPE" {
            $MatEnvelope.evidence.published.size_bytes = "1891"
        }

        "WRONG_SCOPE" {
            $MatEnvelope.evidence.preview.version_id =
                [Guid]::NewGuid().ToString()
        }

        "WRONG_MANIFEST" {
            $MatEnvelope.evidence.preview.manifest_sha256 = "d" * 64
        }

        "WRONG_STORAGE_KEY" {
            $MatEnvelope.evidence.published.storage_key =
                "foreign/original.bin"
        }

        "EXTRA_FIELD" {
            $MatEnvelope.evidence["unexpected"] = "invalid"
        }
    }

    $MatRaw = $MatEnvelope |
        ConvertTo-Json -Compress -Depth 15

    $MatChanged = $MatRaw

    switch ($MatMode) {

        "BAD_JSON" {
            $MatChanged = "{invalid-json}"
        }

        "EXTRA_LINE" {
            $MatChanged = "unexpected output`n" + $MatRaw
        }

        "DUP_ENVELOPE" {
            $MatChanged =
                '{"schema":"wrong",' + $MatRaw.Substring(1)
        }

        "DUP_NESTED" {

            $old = '"manifest_sha256":"' + ("b" * 64) + '"'

            $new =
                '"manifest_sha256":"' + ("c" * 64) + '",' +
                $old

            $MatChanged = $MatRaw.Replace($old, $new)
        }

        "COMMENT" {
            $MatChanged =
                "{/* invalid comment */" + $MatRaw.Substring(1)
        }

        "SINGLE_QUOTE" {
            $MatChanged = $MatRaw.Replace(
                '"schema"',
                "'schema'"
            )
        }

        "TRAILING_COMMA" {
            $MatChanged =
                $MatRaw.Substring(0, $MatRaw.Length - 1) + ",}"
        }

        "ARRAY" {
            $MatChanged = "[" + $MatRaw + "]"
        }

        "LEADING_ZERO" {
            $MatChanged = $MatRaw.Replace(
                '"size_bytes":1891',
                '"size_bytes":01891'
            )
        }

        "ESCAPED_KEY" {
            $MatChanged = $MatRaw.Replace(
                '"manifest_sha256"',
                '"manifest_sha\u003256"'
            )
        }

        "VALID_ESCAPED_STRING" {
            $MatChanged = $MatRaw.Replace(
                'application/pdf',
                'application\/pdf'
            )
        }

        "OVERSIZED_STDOUT" {
            $MatChanged = "x" * 65539
        }
    }

    if ($MatMode -in @(
        "BAD_JSON"
        "EXTRA_LINE"
        "DUP_ENVELOPE"
        "DUP_NESTED"
        "COMMENT"
        "SINGLE_QUOTE"
        "TRAILING_COMMA"
        "ARRAY"
        "LEADING_ZERO"
        "ESCAPED_KEY"
        "VALID_ESCAPED_STRING"
        "OVERSIZED_STDOUT"
    )) {

        Require-MatTest `
            ($MatChanged -cne $MatRaw) `
            "TEST_RESPONSE_MUTATION_NOT_APPLIED"
    }

    $MatReply = @{
        exit_code = 0
        stdout = $MatChanged + "`n"
        stderr = ""
    }

    switch ($MatMode) {

        "NONZERO" {
            $MatReply.exit_code = 2
        }

        "STDERR" {
            $MatReply.stderr = "synthetic diagnostic"
        }
    }

    return $MatReply
}

function Invoke-MatStorageTest {
    param(
        [string]$MatMode,
        [string]$ExpectedError
    )

    $MatIntent = New-MatIntent

    if ($MatMode -ceq "UTF8") {

        $MatIntent.filename =
            "synthetic-" + [char]0x0416 + ".pdf"
    }

    if ($MatMode -ceq "OVERSIZED_REQUEST") {

        $MatIntent["padding"] = "x" * 262145
    }

    $MatAdapter = {

        param($Wire)

        if ($MatMode -ceq "THROW") {
            throw "SYNTHETIC_PRIVATE_ERROR_MARKER"
        }

        if ($MatMode -ceq "OVERSIZED_REQUEST") {
            throw "UNEXPECTED_TRANSPORT_EXECUTION"
        }

        $MatOutput = New-MatStorageReply $Wire

        if ($MatMode -ceq "MULTIPLE") {

            $MatOutput
            $MatOutput

            return
        }

        return $MatOutput
    }

    $MatResult = $null
    $MatFailure = $null

    try {

        $MatResult = Invoke-ObrStorageVerification `
            -Intent $MatIntent `
            -StorageTransport $MatAdapter

    }
    catch {

        $MatFailure = $_.Exception.Message
    }

    if ($ExpectedError) {

        if ($MatFailure -cne $ExpectedError) {

            Write-Host "TEST_FAILURE=$MatMode"
            Write-Host "EXPECTED_ERROR=$ExpectedError"
            Write-Host "ACTUAL_ERROR=$MatFailure"

            throw "STORAGE_BRIDGE_REJECTION_MISMATCH"
        }

        Require-MatTest `
            ($null -eq $MatResult) `
            "FAILED_TRANSPORT_RETURNED_EVIDENCE"

    }
    else {

        if ($null -ne $MatFailure) {

            Write-Host "TEST_FAILURE=$MatMode"
            Write-Host "ACTUAL_ERROR=$MatFailure"

            throw "UNEXPECTED_STORAGE_BRIDGE_FAILURE"
        }

        Require-MatTest `
            ($MatResult.source_sha256 -ceq $MatIntent.sha256) `
            "VALID_EVIDENCE_HASH_INVALID"

        Require-MatTest `
            ($MatResult.published.size_bytes -eq $MatIntent.size_bytes) `
            "VALID_EVIDENCE_SIZE_INVALID"

        Require-MatTest `
            ($MatResult.preview.version_id -ceq $MatIntent.version_id) `
            "VALID_EVIDENCE_VERSION_INVALID"
    }

    Require-MatTest `
        (!$MatTests.Contains($MatMode)) `
        "DUPLICATE_TEST_MARKER"

    $MatTests.Add($MatMode)

    Write-Host "TEST=PASS | $MatMode"
}

$Cases = [ordered]@{
    "VALID" = ""
    "UTF8" = ""
    "VALID_ESCAPED_STRING" = ""
    "NONZERO" = "STORAGE_PROCESS_FAILED"
    "STDERR" = "STORAGE_STDERR_NOT_EMPTY"
    "BAD_JSON" = "STORAGE_RESPONSE_INVALID"
    "EXTRA_LINE" = "STORAGE_RESPONSE_INVALID"
    "REQUEST_ID" = "STORAGE_REQUEST_MISMATCH"
    "SCHEMA" = "STORAGE_RESPONSE_SCHEMA_INVALID"
    "DUP_ENVELOPE" = "STORAGE_DUPLICATE_JSON_KEY"
    "DUP_NESTED" = "STORAGE_DUPLICATE_JSON_KEY"
    "COMMENT" = "STORAGE_RESPONSE_INVALID"
    "SINGLE_QUOTE" = "STORAGE_RESPONSE_INVALID"
    "TRAILING_COMMA" = "STORAGE_RESPONSE_INVALID"
    "ARRAY" = "STORAGE_RESPONSE_INVALID"
    "LEADING_ZERO" = "STORAGE_RESPONSE_INVALID"
    "ESCAPED_KEY" = "STORAGE_RESPONSE_INVALID"
    "WRONG_HASH" = "STORAGE_EVIDENCE_MISMATCH"
    "WRONG_SIZE_TYPE" = "STORAGE_EVIDENCE_MISMATCH"
    "WRONG_SCOPE" = "STORAGE_EVIDENCE_MISMATCH"
    "WRONG_MANIFEST" = "STORAGE_EVIDENCE_MISMATCH"
    "WRONG_STORAGE_KEY" = "STORAGE_EVIDENCE_MISMATCH"
    "EXTRA_FIELD" = "STORAGE_EVIDENCE_FIELDS_INVALID"
    "THROW" = "STORAGE_TRANSPORT_FAILED"
    "MULTIPLE" = "STORAGE_TRANSPORT_RESULT_INVALID"
    "OVERSIZED_STDOUT" = "STORAGE_RESPONSE_INVALID"
    "OVERSIZED_REQUEST" = "STORAGE_REQUEST_SIZE_INVALID"
}

Require-MatTest `
    ($Cases.Count -eq 27) `
    "PLANNED_TEST_COUNT_INVALID"

foreach ($Name in $Cases.Keys) {

    Invoke-MatStorageTest `
        -MatMode $Name `
        -ExpectedError $Cases[$Name]
}

Require-MatTest `
    ($MatTests.Count -eq 27) `
    "COMPLETED_TEST_COUNT_INVALID"

Write-Host "STORAGE_BRIDGE_TESTS=27/27"
Write-Host "SYNTHETIC_TRANSPORT_ONLY=YES"

return $MatTests.Count
