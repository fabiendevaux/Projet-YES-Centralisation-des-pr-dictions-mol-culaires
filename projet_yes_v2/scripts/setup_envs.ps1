<#
.SYNOPSIS
    Cree les environnements Python du projet (Windows / PowerShell).
.EXAMPLE
    .\scripts\setup_envs.ps1
    .\scripts\setup_envs.ps1 -Targets agextend
    .\scripts\setup_envs.ps1 -UseConda
.NOTES
    Si l'execution est bloquee :
    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
#>
[CmdletBinding()]
param(
    [ValidateSet('agextend', 'admet', 'core')]
    [string[]]$Targets = @('agextend', 'admet'),
    [switch]$UseConda
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

function Say  { param($m) Write-Host "`n=== $m" -ForegroundColor Cyan }
function Warn { param($m) Write-Host "  ATTENTION : $m" -ForegroundColor Yellow }

function Find-Python {
    param([string]$Version)
    # py.exe est le lanceur officiel Windows : le plus fiable pour choisir 3.8
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $out = & py "-$Version" -c "import sys;print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { return @('py', "-$Version") }
    }
    foreach ($name in @("python$Version", 'python')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) {
            $check = & $cmd.Source -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($check -eq $Version) { return @($cmd.Source) }
        }
    }
    return $null
}

function Setup-Venv {
    param([string]$Name, [string]$Version)
    Say "Environnement '$Name' (Python $Version)"
    $envRoot = Join-Path 'envs' $Name
    $python = Join-Path $envRoot 'Scripts\python.exe'
    if (Test-Path $python) {
        Write-Host "  deja present : $envRoot"
    }
    else {
        $launcher = Find-Python -Version $Version
        if (-not $launcher) {
            Warn "Python $Version introuvable."
            Warn "Installez-le depuis python.org (cochez 'py launcher'), ou utilisez -UseConda."
            return $false
        }
        Write-Host "  interpreteur : $($launcher -join ' ')"
        & $launcher[0] @($launcher[1..($launcher.Length - 1)]) -m venv $envRoot
        if (-not (Test-Path $python)) { Warn 'Creation du venv impossible.'; return $false }
    }
    & $python -m pip install --upgrade pip setuptools wheel | Out-Null
    & $python -m pip install -r (Join-Path 'envs' "requirements-$Name.txt")
    if ($LASTEXITCODE -ne 0) { Warn "Dependances de '$Name' incompletes."; return $false }
    if ($Name -eq 'agextend') {
        Write-Host '  installation du paquet AgeXtend (TestPyPI)'
        & $python -m pip install -i https://test.pypi.org/simple/ AgeXtend
        if ($LASTEXITCODE -ne 0) {
            Warn 'AgeXtend non installe. La licence exige le paquet pip ; sinon utilisez --mock.'
        }
    }
    Write-Host "  OK : $envRoot"
    return $true
}

function Setup-Conda {
    param([string]$Name)
    Say "Environnement conda pour '$Name'"
    $tool = @('mamba', 'conda') | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
    if (-not $tool) { Warn 'ni conda ni mamba dans le PATH.'; return $false }
    & $tool env create -f (Join-Path 'envs' "environment-$Name.yml")
    Write-Host "  Pensez a passer [environments.$Name].kind = `"conda`" dans config\config.toml"
    return $true
}

$failures = 0
foreach ($target in $Targets) {
    if ($UseConda) {
        if (-not (Setup-Conda -Name $target)) { $failures++ }
    }
    else {
        switch ($target) {
            'agextend' { if (-not (Setup-Venv -Name 'agextend' -Version '3.8'))  { $failures++ } }
            'admet'    { if (-not (Setup-Venv -Name 'admet'    -Version '3.11')) { $failures++ } }
            'core'     { Write-Host "L'environnement core est l'interpreteur courant (Python 3.11+ requis)." }
        }
    }
}

Say 'Open Babel'
if (Get-Command obabel -ErrorAction SilentlyContinue) {
    Write-Host "  OK : $((Get-Command obabel).Source)"
}
else {
    Warn 'obabel absent du PATH.'
    Warn 'Installez-le : conda install -c conda-forge openbabel'
    Warn "ou l'installeur Windows (openbabel.org), puis renseignez"
    Warn '[openbabel].executable dans config\config.toml.'
}

Say 'Verification finale'
python run.py doctor

if ($failures -gt 0) {
    Write-Host "`n$failures environnement(s) incomplet(s). La pipeline reste testable :" -ForegroundColor Yellow
    Write-Host '  python run.py all --mock'
    exit 1
}
Write-Host "`nTout est installe. Essayez : python run.py all" -ForegroundColor Green
