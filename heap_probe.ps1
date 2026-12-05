# Heap probe on DUNNHUMBY: does a heap committed from the start remove the spread of identical mines?
#
# One session of the probe registered in results-probe/heap-probe/PREREGISTRATION.md. Since the addendum
# of 2026-12-05 the probe is one session, on the measurement machine, with nothing else running:
#   .\heap_probe.ps1 -Session 1
# (-Session 2 records a second session, which the analysis then also reports.)
# Then, on any machine:  python analysis/heap_probe.py
#
# Per session and per heap configuration (A: -Xmx48g; B: -Xms<g> -Xmx48g) it runs
#   static  JVMs of HUSP-SP, each 5 consecutive mines of D_init at the lowest threshold;
#   stream  JVMs of the proposed method, each one SC8 stream (uniform) for seed 42,
# alternating A and B, every JVM with -Xlog:gc*. Builds into build-heap-probe, never into build.
param(
    [Parameter(Mandatory = $true)][ValidateSet('1', '2')][string] $Session,
    [int]    $Jvms       = 5,
    [int]    $StreamJvms = 5,
    [int]    $Mines      = 5,
    [int]    $HeapGb     = 48,
    # The committed heap of configuration B. 48 is the registered value; the script falls back to 8
    # when a JVM cannot start with it, and records which one it used.
    [int]    $XmsGb      = 48,
    [switch] $NoGit
)
$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot
$host_ = $env:COMPUTERNAME
if (-not $host_) { $host_ = 'unknown' }

# ---- the same JDK as the campaigns -------------------------------------------
$java = if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME 'bin\java.exe' } else { $null }
if (-not ($java -and (Test-Path $java))) { $java = (Get-Command java).Source }
$lock = Get-Content -Raw (Join-Path $PSScriptRoot 'environment.lock.json') | ConvertFrom-Json
$props = & $java -XshowSettings:properties -version 2>&1 | ForEach-Object { "$_" }
$runtime = (($props | Where-Object { $_ -match '^\s*java\.runtime\.version = ' } | Select-Object -First 1) -replace '^\s*java\.runtime\.version = ', '').Trim()
$vendor  = (($props | Where-Object { $_ -match '^\s*java\.vendor = ' } | Select-Object -First 1) -replace '^\s*java\.vendor = ', '').Trim()
if ($runtime -ne $lock.jdk.runtime_version) { throw "pinned JDK runtime $($lock.jdk.runtime_version); $java reports '$runtime'" }
if ($vendor -ne $lock.jdk.vendor) { throw "pinned JDK vendor '$($lock.jdk.vendor)'; $java reports '$vendor'" }

# ---- an idle machine, a committed source tree --------------------------------
$others = @(Get-Process -Name java, javaw -ErrorAction SilentlyContinue)
if ($others.Count) { throw "$($others.Count) java process(es) already running (ids $(($others | ForEach-Object { $_.Id }) -join ', ')); the probe needs an idle machine." }
if (-not $NoGit -and (git status --porcelain -- src 2>$null | Out-String).Trim()) { throw "src/ has uncommitted changes; probe from a commit." }
if (-not (Test-Path 'datasets\DUNNHUMBY_seq.txt')) { throw "datasets\DUNNHUMBY_seq.txt is missing. Run .\fetch-datasets.ps1" }

$out = "results-probe/heap-probe/$host_-session$Session"
if (Test-Path $out) { throw "$out exists. Delete it to run this session again." }

Write-Host "compiling into build-heap-probe..."
if (Test-Path build-heap-probe) { Remove-Item -Recurse -Force build-heap-probe }
New-Item -ItemType Directory build-heap-probe | Out-Null
$javac = Join-Path (Split-Path $java) 'javac.exe'
if (-not (Test-Path $javac)) { $javac = Join-Path (Split-Path $java) 'javac' }
& $javac -encoding UTF-8 -d build-heap-probe (Get-ChildItem -Recurse -Filter *.java src | ForEach-Object { $_.FullName })
if ($LASTEXITCODE -ne 0) { throw "compile failed" }

# ---- configuration B: can the JVM commit the heap from the start? ------------
$xmsUsed = $null
foreach ($g in (@($XmsGb, 8) | Select-Object -Unique)) {
    & $java "-Xms${g}g" "-Xmx${HeapGb}g" -version 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { $xmsUsed = $g; break }
    Write-Host "a JVM does not start with -Xms${g}g -Xmx${HeapGb}g"
}
if (-not $xmsUsed) { throw "no JVM starts with -Xms$XmsGb g or -Xms8g; configuration B cannot run" }
$configs = [ordered]@{ A = @(); B = @("-Xms${xmsUsed}g") }

New-Item -ItemType Directory -Force $out | Out-Null
$power = (powercfg /getactivescheme 2>&1 | Out-String).Trim()
$start = Get-Date -Format 's'
Write-Host "host=$host_ java=$runtime ($vendor) xms_B=${xmsUsed}g power=$power"

$cells = @()
function Run-Jvm([string]$cell, [string]$cfg, [int]$k, [string[]]$tail) {
    $dir = "$out/$cell/$cfg/jvm$k"
    New-Item -ItemType Directory -Force $dir | Out-Null
    # a relative path: -Xlog splits its argument at ':', so a drive letter would break it
    $vargs = @("-Xmx${HeapGb}g", '-Xss64m') + $configs[$cfg] +
             @("-Xlog:gc*:file=$dir/gc.log:uptime,level,tags", '-cp', 'build-heap-probe', "-Dresults.dir=$dir/") + $tail
    ("java " + ($vargs -join ' ')) | Set-Content "$dir/command.txt"
    $t0 = Get-Date
    Write-Host "#### $cell $cfg jvm$k start $(Get-Date -f HH:mm:ss)"
    $p = Start-Process -FilePath $java -PassThru -NoNewWindow `
         -RedirectStandardOutput "$dir/run.log" -RedirectStandardError "$dir/run.err" -ArgumentList $vargs
    # Windows PowerShell reports ExitCode as empty unless the handle is read before the process ends.
    $null = $p.Handle
    $p.WaitForExit()
    if ((Get-Item "$dir/run.err").Length -eq 0) { Remove-Item "$dir/run.err" }
    $secs = [int]((Get-Date) - $t0).TotalSeconds
    Write-Host "#### $cell $cfg jvm$k done ${secs}s rc=$($p.ExitCode)"
    return [ordered]@{ cell = $cell; config = $cfg; jvm = $k; exit_code = $p.ExitCode; seconds = $secs;
                       finished = (Get-Date -Format 's') }
}

# A and B alternate, the first of the pair swapped from one JVM to the next, so that a drift during
# the session falls on both configurations alike.
$static = @('-Dstatic.warmup=false', '-Dalgo.only=HUSP-SP', 'experiments.HeapProbe', 'static', 'DUNNHUMBY', 'HUSP-SP', "$Mines")
$stream = @('-Dalgo.only=Pre-HUSPM-Joint', 'experiments.HeapProbe', 'stream', 'DUNNHUMBY', 'Pre-HUSPM-Joint', 'SC8', '42')
foreach ($k in @(1..$Jvms | Where-Object { $_ -ge 1 })) {
    $order = if ($k % 2 -eq 1) { 'A', 'B' } else { 'B', 'A' }
    foreach ($c in $order) { $cells += Run-Jvm 'static' $c $k $static }
}
foreach ($k in @(1..$StreamJvms | Where-Object { $_ -ge 1 })) {
    $order = if ($k % 2 -eq 1) { 'A', 'B' } else { 'B', 'A' }
    foreach ($c in $order) { $cells += Run-Jvm 'stream' $c $k $stream }
}

$meta = [ordered]@{
    role        = 'probe: heap configurations A and B on DUNNHUMBY, see results-probe/heap-probe/PREREGISTRATION.md'
    session     = $Session
    configs     = [ordered]@{ A = "-Xmx${HeapGb}g -Xss64m"; B = "-Xms${xmsUsed}g -Xmx${HeapGb}g -Xss64m" }
    xms_b_gb    = $xmsUsed
    xms_b_registered_gb = $XmsGb
    git_commit  = if ($NoGit) { 'unknown' } else { (git rev-parse HEAD 2>$null | Out-String).Trim() }
    src_commit  = if ($NoGit) { 'unknown' } else { (git log -1 --format=%h -- src 2>$null | Out-String).Trim() }
    java        = "$runtime ($vendor)"
    os          = [Environment]::OSVersion.VersionString
    machine     = $host_
    power_plan  = $power
    start       = $start
    end         = Get-Date -Format 's'
    cells       = $cells
}
[IO.File]::WriteAllText((Join-Path $PWD "$out/run_meta.json"), ($meta | ConvertTo-Json -Depth 4) + "`n")
$bad = @($cells | Where-Object { $_.exit_code -ne 0 })
if (-not $NoGit) {
    git add $out 2>&1 | Out-Null
    git commit -q -m "Heap probe session $Session on $host_ ($($cells.Count) JVMs, $($bad.Count) failed)" 2>&1 | Out-Null
    git pull -q --rebase --autostash 2>&1 | Out-Null
    git push -q 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Host "committed but not pushed; run git push" }
}
if ($bad.Count) { throw "$($bad.Count) of $($cells.Count) JVMs did not exit 0; see $out" }
