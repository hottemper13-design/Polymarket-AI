# Starts the packaged exe from an old "Polymarket 15M AI" folder and checks that one Ironwood app comes out of it.
$ErrorActionPreference = "Stop"
$T = Join-Path $env:RUNNER_TEMP "Trading"
$old = "$T\Polymarket 15M AI"; $five = "$T\5M Poly AI"; $home2 = "$T\Ironwood"
New-Item -ItemType Directory -Force "$old\research", $five, $home2 | Out-Null
Copy-Item dist\BTC15mCaller.exe "$old\BTC15mCaller.exe"
Copy-Item build\five_m\btc5_call_bot.py $five
'{"SETTINGS_REV":6,"PHONE_TOKEN":"testtoken","CHECK_UPDATES":false,"AUTO_INSTALL_UPDATES":false,"PAPER_BANKROLL":500.0,"PAPER_STAKE":10.0,"MUTED":true}' | Set-Content "$old\settings.json" -Encoding ascii
"x,y`n1,2" | Set-Content "$old\research\rounds_2026-01-01.csv" -Encoding ascii
"event,ts_utc,mode,win,pnl`nSETTLE,2026-01-01T00:00:00Z,CALL_ONLY,1,3.5" | Set-Content "$five\calls_5m.csv" -Encoding ascii
'{"test":"v4 v7","id":"old-1","rule":"old","start":1,"end":301,"t":1,"tau":100,"ptb":1,"side":"UP","entry":0.7,"p":0.9,"win":true,"fill":0.7}' | Set-Content "$five\compare_5m.jsonl" -Encoding ascii
'{"MODE":"CALL_ONLY"}' | Set-Content "$five\settings_5m.json" -Encoding ascii
$env:IRONWOOD_MOVE_NOW = "1"; $env:PYINSTALLER_RESET_ENVIRONMENT = "1"

function Procs { Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$T\*" } }
function Dump {
  Write-Host "--- processes"; Procs | ForEach-Object { Write-Host $_.ProcessId $_.CommandLine }
  Write-Host "--- files"; Get-ChildItem $T -Recurse -File | ForEach-Object { Write-Host $_.FullName $_.Length }
  foreach ($f in "$old\app_errors.log", "$home2\app_errors.log", "$home2\5 minute\bot_output_5m.log", "$five\bot_output_5m.log") {
    if (Test-Path $f) { Write-Host "--- $f"; Get-Content $f -Tail 40 } }
}
function Wait-For($what, $sec, [scriptblock]$ok) {
  $t0 = Get-Date
  while (((Get-Date) - $t0).TotalSeconds -lt $sec) {
    if (& $ok) { Write-Host ("{0}: ok after {1:n0}s" -f $what, ((Get-Date) - $t0).TotalSeconds); return }
    Start-Sleep 2
  }
  Dump; throw "$what did not happen within $sec s"
}
function State5 { try { Invoke-RestMethod "http://127.0.0.1:8791/api/state" -TimeoutSec 3 } catch { $null } }

Start-Process "$old\BTC15mCaller.exe"
Wait-For "Ironwood takes over" 240 { (Test-Path "$old\Moved to Ironwood.txt") -and -not (Procs | Where-Object { $_.ExecutablePath -like "$old\*" -and $_.CommandLine -notlike "*--engine*" }) }
Wait-For "5-minute records arrive" 240 { Test-Path "$home2\5 minute\btc5_call_bot.py" }
Wait-For "5-minute bot runs inside Ironwood" 120 { (State5) -and (Procs | Where-Object { $_.ExecutablePath -eq "$home2\Ironwood.exe" -and $_.CommandLine -like "*--engine*" }) -and -not (Procs | Where-Object { $_.ExecutablePath -like "$old\*" }) }
Start-Sleep 20
$s = State5
if (-not $s) { Dump; throw "5-minute bot stopped answering" }
$n = ($s.compare.rules | Where-Object key -eq "old").n
if ($n -ne 1) { Dump; throw "the old-against-new test lost its calls ($n)" }
if ($s.mode -ne "CALL_ONLY") { throw "mode changed to $($s.mode)" }
$p = Invoke-RestMethod "http://127.0.0.1:8792/api/state?k=testtoken" -TimeoutSec 10
Write-Host "app v$($p.version), balance $($p.paper.balance), 5-minute ok: $($p.m5.ok)"
if (-not $p.m5.ok -or $p.paper.balance -ne 500) { Dump; throw "the app doesn't see its settings or the 5-minute bot" }
foreach ($f in "$home2\research\rounds_2026-01-01.csv", "$home2\5 minute\calls_5m.csv", "$old\settings.json", "$five\calls_5m.csv") { if (-not (Test-Path $f)) { Dump; throw "missing $f" } }
if (-not ((Get-Content "$home2\5 minute\calls_5m.csv" -Raw) -like "*2026-01-01T00:00:00Z*")) { throw "5-minute history not copied" }

# closing everything, then opening the OLD icon must open Ironwood, and only Ironwood
Procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep 5
Start-Process "$old\BTC15mCaller.exe"
Wait-For "the old icon opens Ironwood" 120 { (Procs | Where-Object { $_.ExecutablePath -eq "$home2\Ironwood.exe" }) -and -not (Procs | Where-Object { $_.ExecutablePath -like "$old\*" }) }
Wait-For "5-minute bot starts again" 120 { State5 }
Dump
Procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Host "ONE APP OK"
exit 0
