#!/usr/bin/env bash
set -euo pipefail

# Syncs Surveillance_Tracker_Bot packages & maps into ~/wahab_ros_work so
# gui/surveillance_app.exe launcher cards work seamlessly out of the box.
#
# KEY FIX: Also overrides turtlebot3_gazebo/launch/turtlebot3_world.launch.py
# so the app's Gazebo card launches our surveillance world (with TurtleBot)
# instead of the stock turtlebot3_world.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ROS2_WS="$PROJECT_ROOT/ros2_ws"
TARGET_WS="$HOME/wahab_ros_work"

echo "[1/6] Syncing ROS 2 packages into $TARGET_WS/src..."
mkdir -p "$TARGET_WS/src" "$HOME/maps"
for pkg in surveillance_sim vision_perception custom_navigation; do
  rm -rf "$TARGET_WS/src/$pkg"
  cp -a "$ROS2_WS/src/$pkg" "$TARGET_WS/src/$pkg"
done

echo "[2/6] Copying sim_world map to $HOME/maps/sim_world.*..."
cp -f "$ROS2_WS/maps/sim_world.pgm" "$HOME/maps/sim_world.pgm"
cp -f "$ROS2_WS/maps/sim_world.yaml" "$HOME/maps/sim_world.yaml"

echo "[3/6] Ensuring ~/yolo_env virtual environment (system site-packages)..."
if [ ! -f "$HOME/yolo_env/bin/activate" ]; then
  python3 -m venv --system-site-packages "$HOME/yolo_env"
fi

echo "[4/6] Overriding turtlebot3_world.launch.py -> surveillance_world..."
TB3_LAUNCH_DIR="$TARGET_WS/src/turtlebot3_simulations/turtlebot3_gazebo/launch"
if [ -d "$TB3_LAUNCH_DIR" ]; then
  cat > "$TB3_LAUNCH_DIR/turtlebot3_world.launch.py" << 'PYEOF'
# OVERRIDE: Redirects the Flutter app Gazebo card to our surveillance world.
# Original turtlebot3_world.launch.py launches turtlebot3_world.world (stock).
# This version launches surveillance_sim surveillance_world.launch.py instead,
# with robot:=true and bridge_clock:=true so the TurtleBot3 Waffle spawns
# inside the surveillance world and /clock is bridged for use_sim_time.

from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from ament_index_python.packages import get_package_share_directory
import os


def generate_launch_description():
    surveillance_sim_share = get_package_share_directory('surveillance_sim')

    surveillance_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(surveillance_sim_share, 'launch', 'surveillance_world.launch.py')
        ),
        launch_arguments={
            'robot': 'true',
            'bridge_clock': 'true',
            'slam': 'false',
            'rviz': 'false',
            'localization': 'false',
            'nav': 'false',
            'rosbridge': 'false',
            'yolo': 'false',
        }.items(),
    )

    return LaunchDescription([surveillance_launch])
PYEOF
  echo "  -> Override applied."
else
  echo "  WARNING: $TB3_LAUNCH_DIR not found. App Gazebo card may launch stock world."
fi

echo "[5/6] Building $TARGET_WS with colcon..."
set +u
source /opt/ros/jazzy/setup.bash
set -u
cd "$TARGET_WS"
colcon build --symlink-install --packages-select surveillance_sim vision_perception custom_navigation turtlebot3_gazebo

echo "[6/6] Verifying overlay..."
set +u
source "$TARGET_WS/install/setup.bash"
set -u
TB3_PREFIX=$(ros2 pkg prefix turtlebot3_gazebo 2>/dev/null || echo "FAILED")
echo "  turtlebot3_gazebo resolves to: $TB3_PREFIX"
if [[ "$TB3_PREFIX" == *wahab_ros_work* ]]; then
  echo "  -> Overlay active. App Gazebo card will launch surveillance world."
else
  echo "  WARNING: Overlay not active. App may launch stock world."
fi

echo ""
echo "Done! $TARGET_WS is built and synchronized."
echo "You can now run surveillance_app.exe and press the Gazebo card."
