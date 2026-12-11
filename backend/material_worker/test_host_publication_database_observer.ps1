param(
    [Parameter(Mandatory = $true)]
    [string]$BackendRoot,

    [Parameter(Mandatory = $true)]
    [string]$BridgeSource,

    [switch]$Strict
)

$ErrorActionPreference = "Stop"

function Assert-MatRegression($Condition, [string]$Code) {
    if (!$Condition) {
        throw $Code
    }
}

$journal = Join-Path $BackendRoot `
    "material_worker\host_publication_journal.ps1"

Assert-MatRegression `
    ((Get-FileHash -LiteralPath $journal -Algorithm SHA256).Hash -ceq
        "A2682D6C235CFB054B7910338C0A3F54393C1C9C537034843769A623F283641F") `
    "JOURNAL_BASELINE_MISMATCH"

. ([scriptblock]::Create(
    [IO.File]::ReadAllText($journal)
))

. ([scriptblock]::Create($BridgeSource))

$MatIntent = @{
    schema = "obrportal-publication-intent-v1"
    operation_id = [Guid]::NewGuid().ToString()
    version_id = [Guid]::NewGuid().ToString()
    material_id = [Guid]::NewGuid().ToString()
    slot = "application_form"
    expected_application_version = 2
}

$MatConnection = @{
    host = "127.0.0.1"
    port = 1
    database = "synthetic_transport_only"
    user = "synthetic_observer"
    password = "synthetic-password-not-a-real-secret"
}

$MatUtf8 = [System.Text.UTF8Encoding]::new(
    $false,
    $true
)

$MatTests = New-Object `
    'System.Collections.Generic.List[string]'

function Decode-MatRequest([string]$Wire) {
    return (
        $MatUtf8.GetString(
            [Convert]::FromBase64String($Wire)
        ) | ConvertFrom-Json
    )
}

function New-MatMatching {
    return [ordered]@{
        state = "matching_record"
        operation_id = $MatIntent.operation_id
        version_id = $MatIntent.version_id
        current = $true
        response = [ordered]@{
            slot = $MatIntent.slot
            material_id = $MatIntent.material_id
            version_id = $MatIntent.version_id
            version = 1
            application_version = 2
            replaced = $false
        }
    }
}

function New-MatReply {
    param(
        [string]$Wire,
        $Observation,
        [int]$ExitCode = 0
    )

    $Request = Decode-MatRequest $Wire

    $Response = [ordered]@{
        schema = "obrportal-observer-response-v1"
        request_id = $Request.request_id
        observation = $Observation
    }

    return @{
        exit_code = $ExitCode
        stdout = (
            $Response |
                ConvertTo-Json -Compress -Depth 15
        )
    }
}

function Passed-Mat([string]$Name) {
    Assert-MatRegression `
        (!$MatTests.Contains($Name)) `
        "DUPLICATE_TEST_MARKER"

    $MatTests.Add($Name)

    Write-Host "TEST=PASS | $Name"
}

function Test-MatBridge {
    param(
        [string]$Name,
        [scriptblock]$Adapter,
        [string]$ExpectedState,
        [string]$ExpectedError,
        [scriptblock]$Check
    )

    $Result = $null
    $Failure = $null

    try {
        $Result = Invoke-ObrDatabaseObservation `
            -Intent $MatIntent `
            -Connection $MatConnection `
            -Transport $Adapter
    }
    catch {
        $Failure = $_.Exception.Message
    }

    if ($ExpectedError) {

        if ($Failure -cne $ExpectedError) {
            Write-Host "TEST_FAILURE=$Name"
            Write-Host "EXPECTED_ERROR=$ExpectedError"
            Write-Host "ACTUAL_ERROR=$Failure"

            throw "REGRESSION_REJECTION_MISMATCH"
        }
    }
    else {

        Assert-MatRegression `
            ($null -eq $Failure) `
            "UNEXPECTED_BRIDGE_FAILURE: $Name"

        Assert-MatRegression `
            ($Result.state -ceq $ExpectedState) `
            "UNEXPECTED_OBSERVATION_STATE: $Name"

        if ($null -ne $Check) {
            Assert-MatRegression `
                (& $Check $Result) `
                "OBSERVATION_CHECK_FAILED: $Name"
        }
    }

    Passed-Mat $Name
}

# Original 16 transport regression scenarios.

Test-MatBridge `
    -Name "ABSENT_RESPONSE" `
    -ExpectedState "absent" `
    -Adapter {
        param($Wire)
        New-MatReply $Wire @{ state = "absent" }
    }

Test-MatBridge `
    -Name "MATCHING_CURRENT_RESPONSE" `
    -ExpectedState "matching_record" `
    -Check {
        param($Result)
        return ($Result.current -eq $true)
    } `
    -Adapter {
        param($Wire)
        New-MatReply $Wire (New-MatMatching)
    }

Test-MatBridge `
    -Name "MATCHING_HISTORICAL_RESPONSE" `
    -ExpectedState "matching_record" `
    -Check {
        param($Result)
        return ($Result.current -eq $false)
    } `
    -Adapter {
        param($Wire)
        $Value = New-MatMatching
        $Value.current = $false
        New-MatReply $Wire $Value
    }

Test-MatBridge `
    -Name "CONFLICT_RESPONSE" `
    -ExpectedState "conflict" `
    -Adapter {
        param($Wire)
        New-MatReply $Wire @{
            state = "conflict"
            code = "reconciliation.version_evidence_mismatch"
        }
    }

Test-MatBridge `
    -Name "NONZERO_EXIT_DENIED" `
    -ExpectedError "OBSERVER_PROCESS_FAILED" `
    -Adapter {
        param($Wire)
        New-MatReply $Wire @{ state = "absent" } 2
    }

Test-MatBridge `
    -Name "MALFORMED_JSON_DENIED" `
    -ExpectedError "OBSERVER_RESPONSE_INVALID" `
    -Adapter {
        param($Wire)
        @{
            exit_code = 0
            stdout = "{invalid-json}"
        }
    }

Test-MatBridge `
    -Name "STDOUT_CONTAMINATION_DENIED" `
    -ExpectedError "OBSERVER_RESPONSE_INVALID" `
    -Adapter {
        param($Wire)

        $Reply = New-MatReply $Wire @{
            state = "absent"
        }

        $Reply.stdout =
            "unexpected diagnostic`n" + $Reply.stdout

        $Reply
    }

Test-MatBridge `
    -Name "REQUEST_ID_MISMATCH_DENIED" `
    -ExpectedError "OBSERVER_REQUEST_MISMATCH" `
    -Adapter {
        param($Wire)

        $Reply = New-MatReply $Wire @{
            state = "absent"
        }

        $Value = $Reply.stdout | ConvertFrom-Json
        $Value.request_id = [Guid]::NewGuid().ToString()

        $Reply.stdout = (
            $Value | ConvertTo-Json -Compress -Depth 15
        )

        $Reply
    }

Test-MatBridge `
    -Name "OBSERVATION_IDENTITY_MISMATCH_DENIED" `
    -ExpectedError "PUBLICATION_OBSERVED_OPERATION_MISMATCH" `
    -Adapter {
        param($Wire)

        $Value = New-MatMatching
        $Value.operation_id = [Guid]::NewGuid().ToString()

        New-MatReply $Wire $Value
    }

Test-MatBridge `
    -Name "UNKNOWN_STATE_DENIED" `
    -ExpectedError "OBSERVER_UNKNOWN_STATE" `
    -Adapter {
        param($Wire)
        New-MatReply $Wire @{ state = "published" }
    }

Test-MatBridge `
    -Name "INVALID_CONFLICT_CODE_DENIED" `
    -ExpectedError "OBSERVER_CONFLICT_CODE_INVALID" `
    -Adapter {
        param($Wire)

        New-MatReply $Wire @{
            state = "conflict"
            code = "unexpected-code"
        }
    }

Test-MatBridge `
    -Name "TRANSPORT_EXCEPTION_DENIED" `
    -ExpectedError "OBSERVER_TRANSPORT_FAILED" `
    -Adapter {
        param($Wire)
        throw "SYNTHETIC_TRANSPORT_FAILURE"
    }

Test-MatBridge `
    -Name "INVALID_BOOLEAN_DENIED" `
    -ExpectedError "PUBLICATION_CURRENT_FLAG_INVALID" `
    -Adapter {
        param($Wire)

        $Value = New-MatMatching
        $Value.current = "true"

        New-MatReply $Wire $Value
    }

Test-MatBridge `
    -Name "UNEXPECTED_RESPONSE_FIELD_DENIED" `
    -ExpectedError "OBSERVER_RESPONSE_FIELDS_INVALID" `
    -Adapter {
        param($Wire)

        New-MatReply $Wire @{
            state = "absent"
            retry = $true
        }
    }

Test-MatBridge `
    -Name "MULTIPLE_TRANSPORT_RESULTS_DENIED" `
    -ExpectedError "OBSERVER_TRANSPORT_RESULT_INVALID" `
    -Adapter {
        param($Wire)

        New-MatReply $Wire @{ state = "absent" }
        New-MatReply $Wire @{ state = "absent" }
    }

Test-MatBridge `
    -Name "REQUEST_ENCODING_ROUNDTRIP" `
    -ExpectedState "absent" `
    -Adapter {
        param($Wire)

        $Request = Decode-MatRequest $Wire

        Assert-MatRegression `
            ($Request.schema -ceq "obrportal-observer-request-v1") `
            "REQUEST_SCHEMA_INVALID"

        Assert-MatRegression `
            ($Request.intent.operation_id -ceq $MatIntent.operation_id) `
            "REQUEST_INTENT_CHANGED"

        Assert-MatRegression `
            ($Request.connection.database -ceq $MatConnection.database) `
            "REQUEST_CONFIGURATION_CHANGED"

        Assert-MatRegression `
            ($Request.lock_timeout_ms -eq 3000) `
            "REQUEST_TIMEOUT_INVALID"

        New-MatReply $Wire @{ state = "absent" }
    }

Assert-MatRegression `
    ($MatTests.Count -eq 16) `
    "BASE_REGRESSION_COUNT_INVALID"

Write-Host "BASE_BRIDGE_REGRESSION=16/16"

if ($Strict) {

    # Additional strict protocol tests.

    Test-MatBridge `
        -Name "DUPLICATE_STATE_DENIED" `
        -ExpectedError "OBSERVER_DUPLICATE_JSON_KEY" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire @{
                state = "absent"
            }

            $Reply.stdout = $Reply.stdout.Replace(
                '"state":"absent"',
                '"state":"matching_record","state":"absent"'
            )

            $Reply
        }

    Test-MatBridge `
        -Name "NESTED_DUPLICATE_KEY_DENIED" `
        -ExpectedError "OBSERVER_DUPLICATE_JSON_KEY" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire (
                New-MatMatching
            )

            $Reply.stdout = $Reply.stdout.Replace(
                '"version":1',
                '"version":2,"version":1'
            )

            $Reply
        }

    Test-MatBridge `
        -Name "JSON_COMMENT_DENIED" `
        -ExpectedError "OBSERVER_RESPONSE_INVALID" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire @{
                state = "absent"
            }

            $Reply.stdout = $Reply.stdout.Replace(
                '"state":"absent"',
                '/* comment */"state":"absent"'
            )

            $Reply
        }

    Test-MatBridge `
        -Name "SINGLE_QUOTED_PROPERTY_DENIED" `
        -ExpectedError "OBSERVER_RESPONSE_INVALID" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire @{
                state = "absent"
            }

            $Reply.stdout = $Reply.stdout.Replace(
                '"state"',
                "'state'"
            )

            $Reply
        }

    Test-MatBridge `
        -Name "UNQUOTED_PROPERTY_DENIED" `
        -ExpectedError "OBSERVER_RESPONSE_INVALID" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire @{
                state = "absent"
            }

            $Reply.stdout = $Reply.stdout.Replace(
                '"state":',
                'state:'
            )

            $Reply
        }

    Test-MatBridge `
        -Name "TRAILING_COMMA_DENIED" `
        -ExpectedError "OBSERVER_RESPONSE_INVALID" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire @{
                state = "absent"
            }

            $Reply.stdout = $Reply.stdout.Replace(
                '"state":"absent"}',
                '"state":"absent",}'
            )

            $Reply
        }

    Test-MatBridge `
        -Name "ARRAY_OBSERVATION_DENIED" `
        -ExpectedError "OBSERVER_RESPONSE_INVALID" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire @{
                state = "absent"
            }

            $Reply.stdout = $Reply.stdout.Replace(
                '{"state":"absent"}',
                '[{"state":"absent"}]'
            )

            $Reply
        }

    Test-MatBridge `
        -Name "ESCAPED_PROPERTY_NAME_DENIED" `
        -ExpectedError "OBSERVER_RESPONSE_INVALID" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire @{
                state = "absent"
            }

            $Reply.stdout = $Reply.stdout.Replace(
                '"state"',
                '"st\u0061te"'
            )

            $Reply
        }

    Test-MatBridge `
        -Name "NONSTANDARD_INTEGER_DENIED" `
        -ExpectedError "OBSERVER_RESPONSE_INVALID" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire (
                New-MatMatching
            )

            $Reply.stdout = $Reply.stdout.Replace(
                '"version":1',
                '"version":01'
            )

            $Reply
        }

    Test-MatBridge `
        -Name "VALID_ESCAPED_STRING_ACCEPTED" `
        -ExpectedState "absent" `
        -Adapter {
            param($Wire)

            $Reply = New-MatReply $Wire @{
                state = "absent"
            }

            $Reply.stdout = $Reply.stdout.Replace(
                '"absent"',
                '"ab\u0073ent"'
            )

            $Reply
        }

    Assert-MatRegression `
        ($MatTests.Count -eq 26) `
        "STRICT_REGRESSION_COUNT_INVALID"

    Write-Host "STRICT_JSON_TESTS=10/10"
}

Write-Host "SYNTHETIC_TRANSPORT_ONLY=YES"

return $MatTests.Count
