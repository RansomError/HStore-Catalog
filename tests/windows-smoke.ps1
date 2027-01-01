# Run in a disposable Windows x64 VM or fresh Windows CI account only.
param([string]$Installer = "$PSScriptRoot\..\out\HStore-Setup.exe")
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'Programs\HandyLab\HStore'
$state = Join-Path $env:LOCALAPPDATA 'HandyLab\HStoreData'
if ((Test-Path $root) -or (Test-Path $state)) { throw 'Use an empty test account' }
$desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) 'HStore.lnk'
$start = Join-Path ([Environment]::GetFolderPath('Programs')) 'HandyLab\HStore.lnk'
$reg = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\HandyLab.HStore'
function Invoke-StoreInstaller {
    $job = Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru
    if ($job.ExitCode -ne 0) { throw "Setup failed $($job.ExitCode)" }
    foreach ($item in @($desktop, $start, "$root\HStore.exe", "$root\Uninstall.exe", $reg)) {
        if (-not (Test-Path $item)) { throw "Missing $item" }
    }
}
Invoke-StoreInstaller
$app = Start-Process -FilePath "$root\HStore.exe" -PassThru
try {
    for ($i=0; $i -lt 50; $i++) {
        if ($app.HasExited) { throw 'Window closed unexpectedly' }
        if (Test-Path "$state\catalog.json") { break }
        Start-Sleep -Seconds 2
    }
    $index = Get-Content -Raw -Encoding UTF8 "$state\catalog.json" | ConvertFrom-Json
    if ($index.schema -ne 1 -or $index.releases.Count -lt 1) { throw 'No catalog' }
} finally {
    if (!$app.HasExited) { [void]$app.CloseMainWindow(); [void]$app.WaitForExit(15000) }
}
$hash = (Get-FileHash "$state\catalog.json").Hash
Invoke-StoreInstaller
if ((Get-FileHash "$state\catalog.json").Hash -ne $hash) { throw 'Profile changed' }
Start-Process -FilePath "$root\Uninstall.exe" -ArgumentList '/S' -Wait
Start-Sleep -Seconds 4
foreach ($item in @($desktop,$start,"$root\HStore.exe",$reg)) {
    if (Test-Path $item) { throw "Still installed $item" }
}
if (-not (Test-Path "$state\catalog.json")) { throw 'Lost user data' }
Write-Output 'Installation, launch, sync, update and uninstall passed'
