param([switch]$SelfTest, [switch]$Smoke)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$dir=$PSScriptRoot
$iconPath=Join-Path $dir 'Reading-Library-Book.ico'
$worker=Join-Path $dir 'KoShelf_Archive_Import.py'
$cfgPath=if($env:KOSHELF_KIT_CONFIG){$env:KOSHELF_KIT_CONFIG}else{Join-Path $dir 'local-config.json'}
$kit=Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
$statusPath=Join-Path (Join-Path $kit.archive_root '.archive-state') 'status.json' 
function ResolvePython {
    $preferred=Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if(Test-Path -LiteralPath $preferred -PathType Leaf){return $preferred}
    return (Get-Command python.exe -ErrorAction Stop).Source
}
$ico=if(Test-Path -LiteralPath $iconPath){New-Object System.Drawing.Icon($iconPath)}else{[System.Drawing.SystemIcons]::Information.Clone()}
if($SelfTest){
    $psi=New-Object Diagnostics.ProcessStartInfo
    $psi.FileName=(ResolvePython)
    $psi.Arguments='-c "import sys;print(sys.version_info.major)"'
    $psi.CreateNoWindow=$true;$psi.UseShellExecute=$false;$psi.RedirectStandardOutput=$true
    $test=[Diagnostics.Process]::Start($psi)
    $value=$test.StandardOutput.ReadToEnd().Trim()
    if(!$test.WaitForExit(10000) -or $test.ExitCode -ne 0 -or $value -ne '3'){throw 'Python test failed'}
    $test.Dispose()
    Write-Output ('ARCHIVE_TRAY_SELFTEST_OK icon={0}x{1}' -f $ico.Width,$ico.Height)
    $ico.Dispose()
    return
}
$suffix=if($Smoke){'.Smoke'}else{''}
$mutex=New-Object Threading.Mutex($false,('Local\KoShelfReadingArchiveTray.v1'+$suffix))
$held=$false
$ctx=$tray=$tick=$menu=$null
try{
    try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$held=$true}
    if(!$held){if($Smoke){[Console]::WriteLine('ARCHIVE_TRAY_SMOKE_DUPLICATE')};return}
    $ctx=New-Object Windows.Forms.ApplicationContext
    $tray=New-Object Windows.Forms.NotifyIcon
    $menu=New-Object Windows.Forms.ContextMenuStrip
    $tray.Icon=$ico
    $tray.ContextMenuStrip=$menu
    $heading=$menu.Items.Add('阅读书库归档')
    $heading.Enabled=$false
    $status=$menu.Items.Add('上次归档：尚未运行')
    $status.Enabled=$false
    $null=$menu.Items.Add((New-Object Windows.Forms.ToolStripSeparator))
    $run=$menu.Items.Add('立即归档')
    $pause=$menu.Items.Add('暂停归档')
    $exit=$menu.Items.Add('退出后台归档')
    $state=@{ Process=$null; Paused=$false; Exiting=$false; Last='尚未运行'; Next=[DateTime]::Now }
    if(Test-Path -LiteralPath $statusPath -PathType Leaf){
        try{
            $previous=Get-Content -LiteralPath $statusPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if($previous.last_run){$state.Last='上次归档 '+([DateTimeOffset]::Parse([string]$previous.last_run)).ToLocalTime().ToString('MM-dd HH:mm')}
            if($previous.status -eq 'warning'){$state.Last+=' · 有待检查'}
            if($previous.status -eq 'error'){$state.Last='上次归档未完成'}
        }catch{}
    }
    function RefreshTray {
        $name='阅读书库归档'
        if($state.Exiting){$detail='本轮结束后退出';$run.Enabled=$false;$pause.Enabled=$false;$exit.Enabled=$false}
        elseif($state.Process){$detail='正在归档';$run.Enabled=$false}
        elseif($state.Paused){$detail='已暂停';$run.Enabled=$false}
        else{$detail=$state.Last;$run.Enabled=$true}
        $status.Text=$detail
        $tray.Text="$name · $detail"
        $pause.Text=if($state.Paused){'继续归档'}else{'暂停归档'}
    }
    function StartScan {
        if($Smoke -or $state.Process -or $state.Paused -or $state.Exiting){return}
        $state.Next=[DateTime]::Now.AddMinutes(2)
        try {
            $psi=New-Object Diagnostics.ProcessStartInfo
            $psi.FileName=(ResolvePython)
            $psi.Arguments='"'+$worker+'"'
            $psi.WorkingDirectory=$dir
            $psi.UseShellExecute=$false
            $psi.CreateNoWindow=$true
            $psi.RedirectStandardOutput=$true;$psi.RedirectStandardError=$true
            $p=[Diagnostics.Process]::Start($psi)
            $state.Process=$p
            $state.Out=$p.StandardOutput.ReadToEndAsync();$state.Err=$p.StandardError.ReadToEndAsync()
        }catch{
            $state.Last='未能启动 · '+[DateTime]::Now.ToString('HH:mm')
        }
        RefreshTray
    }
    $run.Add_Click({StartScan})
    $pause.Add_Click({
        $state.Paused=!$state.Paused
        if(!$state.Paused){$state.Next=[DateTime]::Now}
        RefreshTray
    })
    $exit.Add_Click({
        $state.Exiting=$true
        if(!$state.Process){$ctx.ExitThread()}else{RefreshTray}
    })
    $tray.Add_DoubleClick({
        if(!$Smoke){[Windows.Forms.MessageBox]::Show($status.Text,'阅读书库归档') | Out-Null}
    })
    $tick=New-Object Windows.Forms.Timer
    $tick.Interval=1000
    $started=[DateTime]::UtcNow
    $tick.Add_Tick({
        if($Smoke){
            if(([DateTime]::UtcNow-$started).TotalSeconds -ge 6){[Console]::WriteLine('ARCHIVE_TRAY_SMOKE_LOOP_OK');$ctx.ExitThread()}
            return
        }
        if($state.Process -and $state.Process.HasExited -and $state.Out.IsCompleted -and $state.Err.IsCompleted){
            $now=[DateTime]::Now.ToString('MM-dd HH:mm')
            $summary=$null
            try{$summary=$state.Out.GetAwaiter().GetResult().Trim().Split([char]10)[-1] | ConvertFrom-Json}catch{}
            if(!$summary -or $summary.status -eq 'error'){
                $state.Last="归档未完成 · $now"
            }elseif($summary.status -ne 'busy'){
                $state.Last="上次归档 $now"
                if($summary.status -eq 'warning'){$state.Last+=' · 有待检查'}
                $col=$summary.PSObject.Properties['added']
                if($col -and [string]$col.Value -match '^\d+$'){$state.Last+=" · 新增 $($col.Value)"}
            }
            $state.Process.Dispose();$state.Process=$null
            $state.Next=[DateTime]::Now.AddMinutes(2)
            if($state.Exiting){$ctx.ExitThread();return}
            RefreshTray
        }
        if([DateTime]::Now -ge $state.Next){StartScan}
    })
    RefreshTray
    $tray.Visible=$true
    if($Smoke){Write-Output 'ARCHIVE_TRAY_SMOKE_VISIBLE'}else{StartScan}
    $tick.Start()
    [Windows.Forms.Application]::Run($ctx)
}finally{
    if($tick){$tick.Stop();$tick.Dispose()}
    if($tray){$tray.Visible=$false;$tray.Dispose()}
    if($menu){$menu.Dispose()}
    if($ctx){$ctx.Dispose()}
    if($held){$mutex.ReleaseMutex()}
    $mutex.Dispose()
    $ico.Dispose()
}