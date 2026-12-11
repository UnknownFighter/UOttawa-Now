# Scrape from THIS computer (Instagram accepts a home connection but not GitHub's servers), then push the data to GitHub.
# Run by hand:      powershell -NoProfile -ExecutionPolicy Bypass -File tools\run_local.ps1
# Or on a schedule: see tools\LOCAL_RUNNER.md (Windows Task Scheduler)
# Never put API keys in this file: the OpenRouter key is read from your Windows environment (setx), see LOCAL_RUNNER.md.
$project = Split-Path -Parent $PSScriptRoot
Set-Location $project
$log = Join-Path $project "local_run.log"
Start-Transcript -Path $log -Append | Out-Null
Write-Host "=== local run started $(Get-Date -Format s) ==="
$exitCode = 0
try {
    $activate = Join-Path $project ".venv\Scripts\Activate.ps1"
    if (-not (Test-Path $activate)) { throw "Virtual environment not found: $activate" }
    . $activate

    git pull --rebase --autostash origin main
    if ($LASTEXITCODE -ne 0) { throw "git pull failed - fix it by hand, then run this script again" }

    python -m pipeline.run
    if ($LASTEXITCODE -ne 0) { throw "the pipeline stopped with an error (see above)" }

    git add data site/data
    git diff --cached --quiet
    if ($LASTEXITCODE -ne 0) {
        git commit -m "Update events data (local run)"
        git pull --rebase --autostash origin main
        if ($LASTEXITCODE -ne 0) { throw "git pull (before the push) failed" }
        git push origin main
        if ($LASTEXITCODE -ne 0) { throw "git push failed" }
        Write-Host "Data pushed: GitHub redeploys the site in a minute or two."
    } else {
        Write-Host "Nothing new to save."
    }
} catch {
    Write-Host "ERROR: $_"
    $exitCode = 1
} finally {
    Write-Host "=== local run finished $(Get-Date -Format s) ==="
    Stop-Transcript | Out-Null
}
exit $exitCode
