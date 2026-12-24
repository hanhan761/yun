# Repair only this process when a stripped parent environment lost native extensions.
if ('.EXE' -notin ($env:PATHEXT -split ';')) {
    $extensions = @($env:PATHEXT -split ';' | Where-Object { $_ })
    $defaults = [Environment]::GetEnvironmentVariable('PATHEXT', 'Machine') -split ';'
    foreach ($extension in ($defaults + @('.EXE'))) {
        if ($extension -and $extension -notin $extensions) { $extensions += $extension }
    }
    $env:PATHEXT = $extensions -join ';'
}
if (!$env:ComSpec -and (Test-Path -LiteralPath "$env:SystemRoot\System32\cmd.exe")) {
    $env:ComSpec = "$env:SystemRoot\System32\cmd.exe"
}
if (!$env:SystemDrive -and $env:SystemRoot) {
    $env:SystemDrive = [IO.Path]::GetPathRoot($env:SystemRoot).TrimEnd('\')
}
if (!$env:ProgramData) {
    $env:ProgramData = [Environment]::GetFolderPath('CommonApplicationData')
}
if (!$env:USERNAME) {
    $env:USERNAME = [Environment]::UserName
    if (!$env:USERDOMAIN) { $env:USERDOMAIN = [Environment]::UserDomainName }
}
