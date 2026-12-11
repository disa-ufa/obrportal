# Trusted host-side transport adapter.
#
# Load the qualified host publication journal first.
# Transport is a trusted internal scriptblock.
#
# Transport accepts one Base64 request on stdin-equivalent
# input and returns exactly one object:
#
#     exit_code : integer
#     stdout    : string
#
# This bridge does not launch a writer, commit a transaction,
# select a database from HTTP input or automatically retry.

function Assert-ObrObserver($Condition, $Code) {

    if (!$Condition) {
        throw $Code
    }
}

function Assert-ObrObserverFields(
    $Value,
    [string[]]$Names
) {

    Assert-ObrObserver (
        $Value -is [PSCustomObject]
    ) "OBSERVER_RESPONSE_OBJECT_INVALID"

    $Actual = @(
        $Value.PSObject.Properties.Name
    )

    Assert-ObrObserver (
        $Actual.Count -eq $Names.Count
    ) "OBSERVER_RESPONSE_FIELDS_INVALID"

    foreach ($Name in $Names) {

        Assert-ObrObserver (
            $Actual -ccontains $Name
        ) "OBSERVER_RESPONSE_FIELDS_INVALID"
    }
}

function Assert-ObrObserverJsonGrammar(
    [string]$Raw
) {
    # The observer response contract uses only:
    #
    #   objects, strings, integers and booleans.
    #
    # Maximum object nesting:
    #   response -> observation -> response fields.
    #
    # Arrays, null, floating-point values, comments,
    # nonstandard quoting and trailing commas are denied.

    $Ws = '[ \t]*'

    $String = '"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"'

    $Key = '"[a-z_]+"'
    $Integer = '-?(?:0|[1-9][0-9]*)'

    $Scalar = (
        '(?:' + $String +
        '|' + $Integer +
        '|true|false)'
    )

    $Object = $null

    for ($Level = 1; $Level -le 3; $Level++) {

        if ($null -eq $Object) {
            $Value = $Scalar
        }
        else {
            $Value = '(?:' + $Scalar + '|' + $Object + ')'
        }

        $Pair = (
            $Key + $Ws +
            ':' + $Ws +
            $Value
        )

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
            [System.Text.RegularExpressions.RegexOptions]::CultureInvariant,
            [TimeSpan]::FromSeconds(1)
        )
    }
    catch {
        throw "OBSERVER_RESPONSE_INVALID"
    }

    Assert-ObrObserver `
        $Valid `
        "OBSERVER_RESPONSE_INVALID"
}

function Assert-ObrObserverUniqueJsonKeys(
    [string]$Raw
) {
    # Recognize JSON strings as whole tokens so punctuation
    # inside a string cannot be interpreted as object structure.
    #
    # Escaped property names and arrays are not part of the
    # accepted observer response protocol.

    $Pattern = '"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"|[{}\[\]:,]'

    $Tokens = [regex]::Matches($Raw, $Pattern)

    $Scopes = New-Object `
        'System.Collections.Generic.List[object]'

    for ($i = 0; $i -lt $Tokens.Count; $i++) {

        $Lexeme = $Tokens[$i].Value

        if ($Lexeme -ceq "{") {

            $Keys = [System.Collections.Generic.HashSet[string]]::new(
                [StringComparer]::OrdinalIgnoreCase
            )

            $Scopes.Add($Keys)
        }
        elseif ($Lexeme -ceq "}") {

            Assert-ObrObserver (
                $Scopes.Count -gt 0
            ) "OBSERVER_RESPONSE_INVALID"

            $Scopes.RemoveAt($Scopes.Count - 1)
        }
        elseif (
            $Lexeme -ceq "[" -or
            $Lexeme -ceq "]"
        ) {
            throw "OBSERVER_RESPONSE_ARRAY_DENIED"
        }
        elseif (
            $Lexeme.StartsWith('"') -and
            ($i + 1) -lt $Tokens.Count -and
            $Tokens[$i + 1].Value -ceq ":"
        ) {
            Assert-ObrObserver (
                $Scopes.Count -gt 0
            ) "OBSERVER_RESPONSE_INVALID"

            Assert-ObrObserver (
                $Lexeme -cmatch '^"[a-z_]+"$'
            ) "OBSERVER_JSON_PROPERTY_INVALID"

            $Name = $Lexeme.Substring(
                1,
                $Lexeme.Length - 2
            )

            $Current = $Scopes[$Scopes.Count - 1]

            Assert-ObrObserver (
                $Current.Add($Name)
            ) "OBSERVER_DUPLICATE_JSON_KEY"
        }
    }

    Assert-ObrObserver (
        $Scopes.Count -eq 0
    ) "OBSERVER_RESPONSE_INVALID"
}

function Invoke-ObrDatabaseObservation {

    param(
        [Parameter(Mandatory = $true)]
        $Intent,

        [Parameter(Mandatory = $true)]
        $Connection,

        [Parameter(Mandatory = $true)]
        [scriptblock]$Transport,

        [int]$LockTimeoutMs = 3000
    )

    $ErrorActionPreference = "Stop"

    Assert-ObrObserver (
        $LockTimeoutMs -ge 100 -and
        $LockTimeoutMs -le 5000
    ) "OBSERVER_LOCK_TIMEOUT_INVALID"

    $RequestId = [Guid]::NewGuid().ToString()

    $Request = [ordered]@{
        schema = "obrportal-observer-request-v1"
        request_id = $RequestId
        connection = $Connection
        intent = $Intent
        lock_timeout_ms = $LockTimeoutMs
    }

    $Utf8 = [System.Text.UTF8Encoding]::new(
        $false,
        $true
    )

    try {

        $Json = $Request |
            ConvertTo-Json -Depth 40 -Compress

        $Bytes = $Utf8.GetBytes($Json)

        Assert-ObrObserver (
            $Bytes.Length -gt 0 -and
            $Bytes.Length -le 262144
        ) "OBSERVER_REQUEST_SIZE_INVALID"

        $Wire = [Convert]::ToBase64String($Bytes)

    }
    catch {
        throw "OBSERVER_REQUEST_ENCODING_FAILED"
    }

    try {

        $TransportResults = @(
            & $Transport $Wire
        )

    }
    catch {
        throw "OBSERVER_TRANSPORT_FAILED"
    }

    Assert-ObrObserver (
        $TransportResults.Count -eq 1
    ) "OBSERVER_TRANSPORT_RESULT_INVALID"

    $Result = $TransportResults[0]

    Assert-ObrObserver (
        $null -ne $Result
    ) "OBSERVER_TRANSPORT_RESULT_INVALID"

    Assert-ObrObserver (
        $Result.exit_code -is [int] -or
        $Result.exit_code -is [long]
    ) "OBSERVER_EXIT_CODE_INVALID"

    Assert-ObrObserver (
        $Result.exit_code -eq 0
    ) "OBSERVER_PROCESS_FAILED"

    Assert-ObrObserver (
        $Result.stdout -is [string]
    ) "OBSERVER_STDOUT_INVALID"

    Assert-ObrObserver (
        $Result.stdout.Length -gt 0 -and
        $Result.stdout.Length -le 65537
    ) "OBSERVER_RESPONSE_SIZE_INVALID"

    $Raw = $Result.stdout.Trim()

    Assert-ObrObserver (
        $Raw -cmatch '\A\{[^\r\n]*\}\z'
    ) "OBSERVER_RESPONSE_INVALID"

    Assert-ObrObserverJsonGrammar $Raw
    Assert-ObrObserverUniqueJsonKeys $Raw

    try {
        $Response = $Raw | ConvertFrom-Json
    }
    catch {
        throw "OBSERVER_RESPONSE_INVALID"
    }

    Assert-ObrObserverFields `
        $Response `
        @("schema", "request_id", "observation")

    Assert-ObrPubSame `
        $Response.schema `
        "obrportal-observer-response-v1" `
        "OBSERVER_RESPONSE_SCHEMA_INVALID"

    Assert-ObrPubSame `
        $Response.request_id `
        $RequestId `
        "OBSERVER_REQUEST_MISMATCH"

    $Observed = $Response.observation

    Assert-ObrObserver (
        $Observed -is [PSCustomObject]
    ) "OBSERVER_OBSERVATION_INVALID"

    if ($Observed.state -ceq "absent") {

        Assert-ObrObserverFields `
            $Observed `
            @("state")

        return $Observed
    }

    if ($Observed.state -ceq "conflict") {

        Assert-ObrObserverFields `
            $Observed `
            @("state", "code")

        Assert-ObrObserver (
            $Observed.code -is [string]
        ) "OBSERVER_CONFLICT_CODE_INVALID"

        Assert-ObrObserver (
            $Observed.code -cmatch '^reconciliation\.[a-z_]{1,100}$'
        ) "OBSERVER_CONFLICT_CODE_INVALID"

        return $Observed
    }

    Assert-ObrObserver (
        $Observed.state -ceq "matching_record"
    ) "OBSERVER_UNKNOWN_STATE"

    Assert-ObrObserverFields `
        $Observed `
        @(
            "state"
            "operation_id"
            "version_id"
            "current"
            "response"
        )

    Assert-ObrObserverFields `
        $Observed.response `
        @(
            "slot"
            "material_id"
            "version_id"
            "version"
            "application_version"
            "replaced"
        )

    # Reuse the exact journal's accepted evidence validation.

    Assert-ObrPubObservation $Intent $Observed

    return $Observed
}
