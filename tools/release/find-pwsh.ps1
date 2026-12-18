#Requires -Version 5.1
# 仅查找当前机器可用的 PowerShell 7。不要将带版本号的应用安装路径写入配置。
$ErrorActionPreference = 'Stop'

function Test-PixelFlowPowerShell([string]$Path) {
    if (-not $Path -or -not [IO.File]::Exists($Path)) { return $false }
    $version = [Diagnostics.FileVersionInfo]::GetVersionInfo($Path)
    return ($version.FileMajorPart -gt 7 -or
        ($version.FileMajorPart -eq 7 -and $version.FileMinorPart -ge 4))
}

$programs = [Environment]::GetFolderPath('ProgramFiles')
$installed = Join-Path $programs 'PowerShell\7\pwsh.exe'
if (Test-PixelFlowPowerShell $installed) { return $installed }
foreach ($command in Get-Command pwsh.exe -CommandType Application -All -ErrorAction SilentlyContinue) {
    if (Test-PixelFlowPowerShell $command.Source) { return $command.Source }
}

# Windows PowerShell 5.1 可查询当前账户注册的应用，无需枚举受保护的 WindowsApps 目录。
if (Get-Command Get-AppxPackage -ErrorAction SilentlyContinue) {
    $packages = Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' -ErrorAction SilentlyContinue |
        Where-Object { $_.PublisherId -eq '3k8sg7r9htsxt' -and $_.InstallLocation } |
        Sort-Object -Property Version -Descending
    foreach ($package in $packages) {
        $exe = Join-Path $package.InstallLocation 'dependencies\native\powershell\pwsh.exe'
        if (Test-PixelFlowPowerShell $exe) { return $exe }
    }
}
throw '未找到可用的 PowerShell 7.4 或更高版本。请安装后重新打开终端。'
