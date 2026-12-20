param([switch]$Test)
$ErrorActionPreference='Stop'
$d=$PSScriptRoot
# KoShelf archive tray: browser-independent
if(!$Test){
    $archiveTray=Join-Path $d 'Reading-Library-ArchiveTray.ps1'
    if(Test-Path -LiteralPath $archiveTray -PathType Leaf){
        try {
            $winPS=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
            Start-Process -FilePath $winPS -ArgumentList @('-NoProfile','-NonInteractive','-WindowStyle','Hidden','-STA','-File',('"'+$archiveTray+'"')) -WindowStyle Hidden -ErrorAction Stop
        }catch { Write-Warning 'Reading archive tray could not start; opening the library anyway.' }
    }
}
$m=New-Object Threading.Mutex($false,'Local\KoShelfDesktopAnnotationEntry18786')
$held=$false
$url='http://127.0.0.1:18786/'
function Ready {
    try{
        $req=[Net.HttpWebRequest]::Create($url)
        $req.Proxy=$null;$req.Timeout=1200
        $r=$req.GetResponse()
        try{ $reader=New-Object IO.StreamReader($r.GetResponseStream())
             return ([int]$r.StatusCode -eq 200 -and $reader.ReadToEnd().Contains('ks-local-detail.mjs'))
        }finally{$r.Close()}
    }catch{return $false}
}
try{
    try{$held=$m.WaitOne(35000)}catch [Threading.AbandonedMutexException] {$held=$true}
    if(!$held){throw 'Another launcher is already starting the reading library.'}
    Push-Location -LiteralPath $d
    try{
        & cmd.exe /d /c 'Reading-Library.cmd test'
        if($LASTEXITCODE -ne 0){throw 'The underlying read-only book library did not start.'}
        if(!(Ready)){
            $python=(Get-Command python.exe).Source
            $local=Join-Path $env:LOCALAPPDATA 'KoShelf-Private\BrowserNotes'
            New-Item -ItemType Directory -Path $local -Force | Out-Null
            $p=Start-Process -FilePath $python -ArgumentList 'KoShelf-BrowserNotes-Local.py' -WorkingDirectory $d -WindowStyle Hidden -RedirectStandardOutput (Join-Path $local 'gateway.out') -RedirectStandardError (Join-Path $local 'gateway.err') -PassThru
            $success=$false
            for($i=0;$i -lt 23;$i++){if(Ready){$success=$true;break};if($p.HasExited){break};Start-Sleep -Milliseconds 250}
            if(!$success){throw 'The local annotations entry did not start.'}
        }
        if($Test){Write-Output 'KoShelf annotated entry HTTP 200 (browser not opened)'}else{Start-Process -FilePath $url}
    }finally{Pop-Location}
}finally{if($held){$m.ReleaseMutex()};$m.Dispose()}

