param(
    [string]$Distro = $(if ($env:SURVEILLANCE_WSL_DISTRO) { $env:SURVEILLANCE_WSL_DISTRO } else { "Ubuntu-24.04" })
)

$ScriptWinPath = Join-Path $PSScriptRoot "install_nav_to_wsl.sh"
Write-Host "Syncing packages & sim_world map into WSL ($Distro) ~/wahab_ros_work..." -ForegroundColor Cyan
wsl -d $Distro -- bash -lc "sed -i 's/\r$//' \"$(wsl -d $Distro wslpath -u "$ScriptWinPath")\" && bash \"$(wsl -d $Distro wslpath -u "$ScriptWinPath")\""
