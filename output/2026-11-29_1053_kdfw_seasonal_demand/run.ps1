# Sequential KDFW download for the 12 seasonal days, then the batch summary.
# Run from anywhere:  powershell -File output\2026-11-29_1053_kdfw_seasonal_demand\run.ps1
# One OpenSky query at a time (one hour per query). Re-running is incremental: hours already
# on disk are skipped, so a second pass only retries hours that failed in the first.

$ErrorActionPreference = "Continue"
$batch = $PSScriptRoot
$repo = (Resolve-Path (Join-Path $batch "..\..")).Path
Set-Location $repo
. .\scripts\env.ps1 | Out-Null

# Wednesday nearest the 15th of each month, Nov 2025 - Oct 2026, except November: 2025-11-19
# replaces 2025-11-12, which fell in the FAA's shutdown-era flight reductions (see README.md).
$days = @(
    "2025-11-19", "2025-12-17", "2026-01-14", "2026-02-18", "2026-03-18", "2026-04-15",
    "2026-05-13", "2026-06-17", "2026-07-15", "2026-08-12", "2026-09-16", "2026-10-14"
)
$logDir = Join-Path $batch "logs"
New-Item -ItemType Directory -Force $logDir | Out-Null

foreach ($pass in 1, 2) {
    foreach ($d in $days) {
        $day = [datetime]::ParseExact($d, "yyyy-MM-dd", $null)
        # 2 h lead-in before local midnight so arrivals just after midnight have their entry.
        $start = $day.AddDays(-1).ToString("yyyy-MM-dd") + "T22:00"
        $end = $day.AddDays(1).ToString("yyyy-MM-dd")
        $log = Join-Path $logDir "$d.log"
        "=== pass $pass  $d  ($start -> $end local)  $(Get-Date -Format s)" | Tee-Object -FilePath $log -Append
        uv run mountaincarve-adsb download --start $start --end $end *>&1 |
            ForEach-Object { "$_" } | Tee-Object -FilePath $log -Append
    }
}

uv run python (Join-Path $batch "summarize.py") *>&1 | ForEach-Object { "$_" }
"=== done $(Get-Date -Format s)"
