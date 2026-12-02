param(
    [string]$Distro = "Ubuntu-24.04"
)

$ScriptWinPath = Join-Path $PSScriptRoot "install_nav_to_wsl.sh"
Write-Host "Syncing packages & sim_world map into WSL ($Distro) ~/wahab_ros_work..." -ForegroundColor Cyan
wsl -d $Distro -- bash -lc "sed -i 's/\r$//' \"$(wsl -d $Distro wslpath -u "$ScriptWinPath")\" && bash \"$(wsl -d $Distro wslpath -u "$ScriptWinPath")\""
