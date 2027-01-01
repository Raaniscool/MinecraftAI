[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$DiagnosticsZip,
    [string]$OutputDir,
    [string]$AnnotationsPath
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    $resolvedZip = (Resolve-Path $DiagnosticsZip).Path
    $venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
    if (Test-Path $venvPython) { $python = $venvPython } else { $python = "python" }

    if ([string]::IsNullOrWhiteSpace($OutputDir)) {
        $label = [System.IO.Path]::GetFileNameWithoutExtension($resolvedZip)
        $OutputDir = Join-Path "diagnostics\problem-solving" $label
    }

    $arguments = @(
        "-m", "memory.problem_solving_benchmark",
        "--diagnostics", $resolvedZip,
        "--output-dir", $OutputDir
    )
    if (-not [string]::IsNullOrWhiteSpace($AnnotationsPath)) {
        $resolvedAnnotations = (Resolve-Path $AnnotationsPath).Path
        $arguments += @("--annotations", $resolvedAnnotations)
    }

    & $python @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "MINEBRAIN problem-solving analysis failed with exit code $LASTEXITCODE."
    }
}
finally {
    Pop-Location
}
