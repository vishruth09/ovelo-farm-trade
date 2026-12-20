# Ovelo GitHub auto-sync
# Commits every change in this repo and pushes it to origin/main.
# Run by the Claude Code "Stop" hook and by the "Ovelo GitHub auto-sync" scheduled task.
# Never force-pushes. Refuses to commit .env files or anything that looks like a secret.

$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repo

$log = Join-Path $repo '.git\autosync.log'
function Write-Log([string]$msg) {
    Add-Content -LiteralPath $log -Value ("{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg) -Encoding utf8
}

$lock = Join-Path $env:TEMP 'ovelo-autosync.lock'
if (Test-Path -LiteralPath $lock) {
    $age = (Get-Date) - (Get-Item -LiteralPath $lock).LastWriteTime
    if ($age.TotalMinutes -lt 10) { exit 0 }
}

function Invoke-Sync {

    git add -A 2>&1 | Out-Null
    $staged = @(git diff --cached --name-only | Where-Object { $_ })

    if ($staged.Count -gt 0) {
        # Secret guard
        $badFiles = @($staged | Where-Object { $_ -match '(^|/)\.env($|\.)' -and $_ -notmatch '\.example$' })
        # Pattern pieces are split with + so this script never matches itself.
        $pattern = 'sk-' + 'ant-[A-Za-z0-9_-]{10}|gh' + 'p_[A-Za-z0-9]{20}|github' + '_pat_|AK' + 'IA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE' + ' KEY|np' + 'g_[A-Za-z0-9]{8}|wh' + 'sec_[A-Za-z0-9]|rzp' + '_live_|sk' + '_live_'
        $secretFiles = @($staged | Where-Object {
            $d = (git diff --cached -U0 -- $_) -join "`n"
            $added = ($d -split "`n" | Where-Object { $_ -match '^\+' -and $_ -notmatch '^\+\+\+' }) -join "`n"
            $added -match $pattern
        })
        if ($badFiles.Count -gt 0 -or $secretFiles.Count -gt 0) {
            git reset -q
            $why = if ($badFiles.Count -gt 0) { "env files: " + ($badFiles -join ', ') } else { "secret-like text in: " + ($secretFiles -join ', ') }
            Write-Log "BLOCKED - nothing committed ($why)"
            return 1
        }

        $first = ($staged | Select-Object -First 5) -join ', '
        if ($staged.Count -gt 5) { $first += ', ...' }
        $msg = "Auto-sync: {0} - {1} file(s): {2}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm'), $staged.Count, $first
        $out = git commit -q -m $msg 2>&1
        if ($LASTEXITCODE -ne 0) { Write-Log "COMMIT FAILED: $($out -join ' ')"; return 1 }
    }

    # Push whenever local main is ahead of GitHub (also retries earlier failed pushes)
    git fetch -q origin main 2>&1 | Out-Null
    $ahead = [int](git rev-list --count origin/main..HEAD 2>$null)
    if ($ahead -eq 0) { return 0 }

    $out = git pull --rebase --autostash -q origin main 2>&1
    if ($LASTEXITCODE -ne 0) {
        git rebase --abort 2>&1 | Out-Null
        Write-Log "PULL FAILED (will retry next run): $($out -join ' ')"
        return 1
    }
    $out = git push -q origin main 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Log "PUSH FAILED (will retry next run): $($out -join ' ')"
        return 1
    }
    Write-Log ("PUSHED {0} commit(s), HEAD {1}" -f $ahead, (git rev-parse --short HEAD))
    return 0
}

$exitCode = 1
try {
    Set-Content -LiteralPath $lock -Value $PID -Encoding ascii
    $exitCode = [int](Invoke-Sync | Select-Object -Last 1)
}
finally {
    Remove-Item -LiteralPath $lock -Force -ErrorAction SilentlyContinue
}
exit $exitCode
