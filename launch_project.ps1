<#
.SYNOPSIS
Unified launcher for the merged Surveillance_Tracker_Bot project (ROS 2 Jazzy + Gazebo Harmonic + Custom Navigation + Flutter GUI).

.PARAMETER Mode
  full    - Syncs WSL workspace, launches ROSBridge + Gazebo + TB3 Waffle + AMCL + Custom Navigation + YOLO + RViz2, and opens the Flutter GUI
  sim     - Launches Gazebo + TB3 Waffle + AMCL Localization + Custom Navigation + RViz2 (no Flutter GUI)
  mapping - Launches Gazebo + TB3 Waffle + slam_toolbox + RViz2 for SLAM mapping
  auto    - Launches Gazebo + TB3 Waffle + RViz2 + auto_map_manager (auto-maps if no map, then hands over to AMCL)
  nav     - Alias for sim
  gui     - Opens the prebuilt Flutter Desktop GUI (gui/surveillance_app.exe)
  web     - Serves the compiled Flutter Web UI (flutter_ui/build/web) on http://localhost:8085 and opens Chrome/Edge
  sync    - Syncs packages & sim_world map into WSL ~/wahab_ros_work and builds
  test    - Builds ros2_ws and runs the pytest suite across vision_perception and custom_navigation
#>
param(
    [ValidateSet("full", "sim", "mapping", "auto", "nav", "gui", "web", "sync", "test")]
    [string]$Mode = "full",
    [ValidateSet("hybrid", "mpc")]
    [string]$ControllerMode = "hybrid",
    [string]$Distro = $(if ($env:SURVEILLANCE_WSL_DISTRO) { $env:SURVEILLANCE_WSL_DISTRO } else { "Ubuntu-24.04" })
)

$Root = $PSScriptRoot
$RosWs = Join-Path $Root "ros2_ws"
$GuiExe = Join-Path $Root "gui\surveillance_app.exe"
$GpuEnv = "export GALLIUM_DRIVER=d3d12 && export MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA"
$RosEnv = "export ROS_DOMAIN_ID=30 && source /opt/ros/jazzy/setup.bash"

switch ($Mode) {
    "sync" {
        & (Join-Path $Root "scripts\sync_wsl_workspace.ps1") -Distro $Distro
    }
    "test" {
        & (Join-Path $RosWs "run_sim.ps1") -Task test
    }
    "gui" {
        if (-not (Test-Path $GuiExe)) { throw "GUI binary not found at $GuiExe" }
        Start-Process -FilePath $GuiExe -WorkingDirectory (Split-Path $GuiExe -Parent)
    }
    "web" {
        $WebDir = Join-Path $Root "flutter_ui\build\web"
        if (-not (Test-Path $WebDir)) { throw "Web release not found at $WebDir" }
        Write-Host "Serving Flutter Web UI at http://localhost:8085 ..." -ForegroundColor Cyan
        Start-Process "http://localhost:8085"
        python -m http.server 8085 --directory $WebDir
    }
    "mapping" {
        & (Join-Path $RosWs "run_sim.ps1") -Task mapping
    }
    "auto" {
        Write-Host "Launching Surveillance Sim + TB3 Waffle + Auto-Map Orchestrator + ROSBridge ($ControllerMode) [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $RosWs bash -lc "sed -i 's/\r$//' scripts/run_auto_mode.sh && bash scripts/run_auto_mode.sh $ControllerMode"
    }
    { $_ -in @("sim", "nav") } {
        Write-Host "Launching Surveillance Sim + TB3 Waffle + AMCL + Custom Navigation ($ControllerMode) [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $RosWs bash -lc "$GpuEnv && $RosEnv && if [ ! -f install/setup.bash ]; then colcon build --symlink-install; fi && source install/setup.bash && ros2 launch surveillance_sim surveillance_world.launch.py bridge_clock:=true robot:=true localization:=true nav:=true controller_mode:=$ControllerMode rviz:=true"
    }
    "full" {
        Write-Host "Opening Flutter GUI and launching Full Integrated Stack ($ControllerMode) [Domain 30]..." -ForegroundColor Cyan
        if (Test-Path $GuiExe) {
            Start-Process -FilePath $GuiExe -WorkingDirectory (Split-Path $GuiExe -Parent)
        }
        wsl -d $Distro --cd $RosWs bash -lc "$GpuEnv && $RosEnv && if [ ! -f install/setup.bash ]; then colcon build --symlink-install; fi && source install/setup.bash && ros2 launch surveillance_sim surveillance_world.launch.py bridge_clock:=true robot:=true localization:=true nav:=true controller_mode:=$ControllerMode rosbridge:=true yolo:=true rviz:=true"
    }
}
