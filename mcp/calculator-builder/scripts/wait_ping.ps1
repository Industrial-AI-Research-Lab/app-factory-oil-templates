param(
    [Parameter(Mandatory)]
    [ValidateScript({ $_.IsAbsoluteUri -and $_.Scheme -in 'http', 'https' })]
    [uri]$Uri,
    [ValidateRange(1, 300)]
    [int]$TimeoutSeconds = 60
)

$ErrorActionPreference = 'Stop'
$client = [Net.Http.HttpClient]::new()
$client.Timeout = [TimeSpan]::FromSeconds(2)
$deadline = [Threading.CancellationTokenSource]::new([TimeSpan]::FromSeconds($TimeoutSeconds))
$lastFailure = 'No response'
try {
    while (-not $deadline.IsCancellationRequested) {
        try {
            $body = $client.GetStringAsync($Uri, $deadline.Token).GetAwaiter().GetResult()
            if ($body -ceq 'ok') {
                Write-Output 'ok'
                return
            }
            $lastFailure = "Expected response body 'ok'"
        } catch {
            $lastFailure = $_.Exception.Message
        }
        try {
            [Threading.Tasks.Task]::Delay(250, $deadline.Token).GetAwaiter().GetResult()
        } catch {
            break
        }
    }
    throw "$Uri did not return 'ok' within $TimeoutSeconds seconds. Last failure: $lastFailure"
} finally {
    $deadline.Dispose()
    $client.Dispose()
}
