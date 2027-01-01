[CmdletBinding()]
param(
    [string]$DatabasePath = "data\minebrain_memory.sqlite3",
    [string]$AgentId = "minebrain-001",
    [string]$RunId,
    [switch]$AllRuns,
    [switch]$IncludeCheckpoints
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    $venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
    if (Test-Path $venvPython) { $python = $venvPython } else { $python = "python" }
    $arguments = @("-m", "memory.diagnostics", "--db", $DatabasePath, "--agent-id", $AgentId, "--output-dir", "diagnostics")
    if (-not [string]::IsNullOrWhiteSpace($RunId)) { $arguments += @("--run-id", $RunId) }
    if ($AllRuns) { $arguments += "--all-runs" }
    if ($IncludeCheckpoints) { $arguments += "--include-checkpoints" }
    & $python @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "MINEBRAIN diagnostic export failed with exit code $LASTEXITCODE."
    }
}
finally {
    Pop-Location
}
