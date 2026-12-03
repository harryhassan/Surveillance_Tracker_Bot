<#
.SYNOPSIS
Helper script to build and launch ROS 2 Jazzy + Gazebo Harmonic with Hybrid GPU Rendering inside WSL2 Ubuntu 24.04 from Windows PowerShell.

.PARAMETER Task
The action to perform: 'launch' (default), 'mapping', 'nav', 'full', 'rqt', 'standalone', 'build', 'test', 'topics', or 'bash'.
#>
param(
    [ValidateSet("launch", "mapping", "nav", "full", "rqt", "standalone", "build", "test", "topics", "bash")]
    [string]$Task = "launch",
    [string]$Distro = $(if ($env:SURVEILLANCE_WSL_DISTRO) { $env:SURVEILLANCE_WSL_DISTRO } else { "Ubuntu-24.04" })
)

$GpuEnv = "export GALLIUM_DRIVER=d3d12 && export MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA"
$RosEnv = "export ROS_DOMAIN_ID=30 && source /opt/ros/jazzy/setup.bash"

switch ($Task) {
    "launch" {
        Write-Host "Launching ROS 2 Surveillance Simulation (GUI with Hybrid GPU Rendering) via WSL2 [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$GpuEnv && $RosEnv && if [ ! -f install/setup.bash ]; then colcon build --symlink-install; fi && source install/setup.bash && ros2 launch surveillance_sim surveillance_world.launch.py"
    }
    "mapping" {
        Write-Host "Launching Surveillance Simulation + TurtleBot3 Waffle + SLAM + RViz2 via WSL2 [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$GpuEnv && $RosEnv && if [ ! -f install/setup.bash ]; then colcon build --symlink-install; fi && source install/setup.bash && ros2 launch surveillance_sim surveillance_world.launch.py bridge_clock:=true robot:=true slam:=true rviz:=true"
    }
    "nav" {
        Write-Host "Launching Surveillance Simulation + TB3 Waffle + AMCL Localization + Custom Navigation + RViz2 [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$GpuEnv && $RosEnv && if [ ! -f install/setup.bash ]; then colcon build --symlink-install; fi && source install/setup.bash && ros2 launch surveillance_sim surveillance_world.launch.py bridge_clock:=true robot:=true localization:=true nav:=true rviz:=true"
    }
    "full" {
        Write-Host "Launching Full Integrated Stack (Gazebo + TB3 + AMCL + Custom Navigation + YOLO + ROSBridge + RViz2) [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$GpuEnv && $RosEnv && if [ ! -f install/setup.bash ]; then colcon build --symlink-install; fi && source install/setup.bash && ros2 launch surveillance_sim surveillance_world.launch.py bridge_clock:=true robot:=true localization:=true nav:=true rosbridge:=true yolo:=true rviz:=true"
    }
    "rqt" {
        Write-Host "Launching ROS 2 Simulation with RQt Camera Preview (Hybrid GPU Rendering) via WSL2 [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$GpuEnv && $RosEnv && if [ ! -f install/setup.bash ]; then colcon build --symlink-install; fi && source install/setup.bash && ros2 launch surveillance_sim surveillance_world.launch.py rqt:=true"
    }
    "standalone" {
        Write-Host "Launching Standalone Gazebo Harmonic World (Hybrid GPU Rendering) via WSL2..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$GpuEnv && $RosEnv && gz sim -r src/surveillance_sim/worlds/surveillance_world.sdf"
    }
    "build" {
        Write-Host "Building ROS 2 workspace in WSL2..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$RosEnv && colcon build --symlink-install"
    }
    "test" {
        Write-Host "Running pytest suite across vision_perception and custom_navigation..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$RosEnv && if [ -f install/setup.bash ]; then source install/setup.bash; fi && python3 -m pytest -q src/vision_perception src/custom_navigation"
    }
    "topics" {
        Write-Host "Listing active ROS 2 topics [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "$RosEnv && source install/setup.bash && ros2 topic list"
    }
    "bash" {
        Write-Host "Opening interactive bash shell with GPU acceleration configured ($Distro) [Domain 30]..." -ForegroundColor Cyan
        wsl -d $Distro --cd $PSScriptRoot bash -lc "export ROS_DOMAIN_ID=30 && exec bash"
    }
}
