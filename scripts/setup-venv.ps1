[CmdletBinding()]
param(
    [string]$Python,
    [switch]$Recreate,
    [switch]$RuntimeOnly
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$projectRoot = [System.IO.Path]::GetFullPath(
    (Join-Path -Path $PSScriptRoot -ChildPath "..")
)
$venvPath = Join-Path -Path $projectRoot -ChildPath ".venv"
$venvPython = Join-Path -Path $venvPath -ChildPath "Scripts\python.exe"

function Test-PythonVersion {
    param(
        [Parameter(Mandatory)]
        [string]$Command,
        [string[]]$PrefixArguments = @()
    )

    try {
        $versionText = & $Command @PrefixArguments -c (
            "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
        ) 2>$null
        if ($LASTEXITCODE -ne 0) {
            return $false
        }
        $parts = $versionText.Trim().Split(".")
        return (
            $parts.Count -eq 2 -and
            [int]$parts[0] -eq 3 -and
            [int]$parts[1] -ge 12
        )
    }
    catch {
        return $false
    }
}

function Resolve-PythonCommand {
    if ($Python) {
        $resolved = (Resolve-Path -LiteralPath $Python).Path
        if (-not (Test-PythonVersion -Command $resolved)) {
            throw "Python 3.12 or newer is required: $resolved"
        }
        return [pscustomobject]@{
            Command = $resolved
            PrefixArguments = @()
        }
    }

    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        foreach ($version in @("3.14", "3.13", "3.12")) {
            $prefix = @("-$version")
            if (
                Test-PythonVersion `
                    -Command $launcher.Source `
                    -PrefixArguments $prefix
            ) {
                return [pscustomobject]@{
                    Command = $launcher.Source
                    PrefixArguments = $prefix
                }
            }
        }
    }

    $commands = Get-Command python.exe -All -ErrorAction SilentlyContinue
    foreach ($candidate in $commands) {
        if ($candidate.Source -like "*\WindowsApps\python.exe") {
            continue
        }
        if (Test-PythonVersion -Command $candidate.Source) {
            return [pscustomobject]@{
                Command = $candidate.Source
                PrefixArguments = @()
            }
        }
    }

    throw (
        "Python 3.12 or newer was not found. " +
        "Pass its full path with -Python."
    )
}

function Test-Venv {
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        return $false
    }
    try {
        & $venvPython -c "import sys; assert sys.version_info >= (3, 12)" 2>$null
        return $LASTEXITCODE -eq 0
    }
    catch {
        return $false
    }
}

$pythonCommand = Resolve-PythonCommand
$pythonPrefixArguments = $pythonCommand.PrefixArguments

Push-Location -LiteralPath $projectRoot
try {
    if (Test-Path -LiteralPath $venvPath) {
        if ($Recreate) {
            Write-Host "Removing existing environment: $venvPath"
            Remove-Item -LiteralPath $venvPath -Recurse -Force
        }
        elseif (-not (Test-Venv)) {
            $timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
            $backupName = ".venv-stale-$timestamp"
            $backupPath = Join-Path -Path $projectRoot -ChildPath $backupName
            Write-Host "Moving non-portable environment to: $backupPath"
            Move-Item -LiteralPath $venvPath -Destination $backupPath
        }
    }

    if (-not (Test-Path -LiteralPath $venvPath)) {
        Write-Host "Creating environment: $venvPath"
        & $pythonCommand.Command @pythonPrefixArguments -m venv $venvPath
        if ($LASTEXITCODE -ne 0) {
            throw "Python failed to create the virtual environment."
        }
    }

    if (-not (Test-Venv)) {
        throw "The virtual environment is not usable: $venvPath"
    }

    & $venvPython -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) {
        throw "pip upgrade failed."
    }

    $editableRequirement = if ($RuntimeOnly) { "." } else { ".[test]" }
    & $venvPython -m pip install --editable $editableRequirement
    if ($LASTEXITCODE -ne 0) {
        throw "Project installation failed."
    }

    & $venvPython -c (
        "import sys, huawei_esm48100; " +
        "print(f'Python: {sys.executable}'); " +
        "print(f'huawei-esm48100: {huawei_esm48100.__version__}')"
    )
    if ($LASTEXITCODE -ne 0) {
        throw "Package import verification failed."
    }
}
finally {
    Pop-Location
}
