#!/usr/bin/env bash
set -o pipefail

CONTROLLER_MODE="${1:-hybrid}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROS_WS="$(cd "$SCRIPT_DIR/.." && pwd)"

export GALLIUM_DRIVER=d3d12
export MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA
export ROS_DOMAIN_ID=30
export TURTLEBOT3_MODEL=waffle

source /opt/ros/jazzy/setup.bash
cd "$ROS_WS"
colcon build --symlink-install --packages-select surveillance_sim custom_navigation
source "$ROS_WS/install/setup.bash"

ros2 launch surveillance_sim surveillance_world.launch.py \
  bridge_clock:=true robot:=true slam:=false rosbridge:=true yolo:=false rviz:=true &
SIM_PID=$!

cleanup() {
  kill -INT "$SIM_PID" 2>/dev/null || true
  wait "$SIM_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

sleep 5
ros2 run custom_navigation auto_map_manager --ros-args -p "controller_mode:=$CONTROLLER_MODE"
