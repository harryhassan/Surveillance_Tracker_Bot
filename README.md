# Surveillance_Tracker_Bot — Complete Integrated Project

This directory merges the **Tracker-Bot** ROS 2 Jazzy + Gazebo Harmonic simulation & YOLO perception stack with the **IoT Project Hamza** Flutter Desktop GUI (`surveillance_app.exe`), FastAPI/PostgreSQL & AI backends, and a full 3-stage **`custom_navigation`** path-planning and path-following package (`A* + LOS Pruner -> Cubic Spline Smoother -> Adaptive Pure-Pursuit/PID & MPC Controller`).

---

## Directory Layout

- **`ros2_ws/`** — Complete ROS 2 Jazzy workspace:
  - `src/surveillance_sim/` — 16m × 16m Gazebo Harmonic `surveillance_world.sdf`, dual cameras (`surveillance_camera`, `corner_camera`), animated `human_subject` actor, TurtleBot3 Waffle spawn & bridges (`tb3_bridge.yaml`), `slam_toolbox` mapping, `nav2_amcl`/`nav2_map_server` static localization, RViz2 config (`mapping.rviz`), and unified launch entrypoints.
  - `src/vision_perception/` — YOLOv8 person detector (`yolo_node`), activity classifier (`/person_activity`), annotated JPEG streams, and `/goal_pose` publisher.
  - `src/custom_navigation/` — 3-stage navigation stack:
    1. **`planner_node`** (`IAStarPlannerNode`): Live `/map` inflation + 8-connected A* + Bresenham LOS pruning -> `/planned_path` (`TRANSIENT_LOCAL`) & `/nav_status`.
    2. **`smoother_node`** (`PathSmootherNode`): Arc-length parameterized `CubicSpline` smoother with obstacle-clearance blending -> `/smoothed_path` (`TRANSIENT_LOCAL`).
    3. **`tb3_mpc_controller`** (`SmartPathControllerNode`): Curvature-adaptive Pure-Pursuit + PID heading controller (`controller_mode:=hybrid`, default) and optional constrained LTV-MPC (`controller_mode:=mpc`) + `/scan` obstacle safety shield -> `/cmd_vel` & `/nav_status`.
  - `maps/sim_world.{pgm,yaml}` — Static 0.05 m/cell map generated deterministically from `surveillance_world.sdf` (`origin: [-8.5, -8.5, 0.0]`) via `ros2_ws/scripts/generate_sim_map.py`.
- **`gui/`** — Pre-built Windows Flutter Desktop GUI (`surveillance_app.exe` + `data/`).
- **`backend/`** — FastAPI + PostgreSQL analytics backend (`main.py`, `setup_local_db.py`), AI Commander backend (`ai_server.py`, `app_schema.json`), and ROS mock harness (`mock_ros.py`).
- **`scripts/`** — WSL workspace synchronization (`sync_wsl_workspace.ps1`, `install_nav_to_wsl.sh`) and optional backend setup (`setup_backend_wsl.sh`).
- **`launch_project.ps1`** — Single-command PowerShell entrypoint for full stack, navigation, SLAM mapping, GUI, sync, and tests.

---

## Quick Start (Windows + WSL2 Ubuntu-24.04, `ROS_DOMAIN_ID=30`)

### 1. Build & Run Tests
```powershell
.\launch_project.ps1 -Mode sync
.\launch_project.ps1 -Mode test
```

### 2. Launch Full Integrated System (Simulation + Custom Navigation + YOLO + ROSBridge + Flutter GUI)
```powershell
.\launch_project.ps1 -Mode full
```
Or switch controller mode to receding-horizon MPC:
```powershell
.\launch_project.ps1 -Mode full -ControllerMode mpc
```

### 3. Individual Modes
- `.\launch_project.ps1 -Mode sim` — Gazebo + TB3 Waffle + AMCL (`sim_world.yaml`) + `custom_navigation` + RViz2 (no GUI).
- `.\launch_project.ps1 -Mode mapping` — Gazebo + TB3 Waffle + `slam_toolbox` + RViz2 for live SLAM mapping.
- `.\launch_project.ps1 -Mode gui` — Launch `gui\surveillance_app.exe` and control nodes individually via its Launcher screen (after running `-Mode sync`).

### Optional: Analytics DB & AI Commander Backend
Run inside WSL2 (from the repository root) once if using the GUI Launcher's **Database API** (`:8000`) or **AI Commander** (`:5050`) cards:
```bash
bash ./scripts/setup_backend_wsl.sh
```

---

## Sharing & First-Time Setup on Another PC

All scripts and the Flutter GUI resolve paths dynamically relative to the cloned folder (no hardcoded user paths). Anyone on Windows 11 with **WSL2 (`Ubuntu-24.04`)**, **ROS 2 Jazzy**, and **Gazebo Harmonic** can run the project as follows:

1. **Clone the repository:**
   ```powershell
   git clone https://github.com/harryhassan/Surveillance_Tracker_Bot.git
   cd Surveillance_Tracker_Bot
   ```
2. **Sync & build the ROS 2 workspace inside WSL2 (one-time per update):**
   ```powershell
   .\launch_project.ps1 -Mode sync
   ```
   *(If your WSL distro has a different name, pass `-Distro <YourDistroName>` or set `$env:SURVEILLANCE_WSL_DISTRO = "<YourDistroName>"` before running.)*
3. **Run the project:**
   - **Full stack + GUI:** `.\launch_project.ps1 -Mode full`
   - **Auto-Map mode:** `.\launch_project.ps1 -Mode auto`
   - **GUI only:** double-click `gui\surveillance_app.exe` (or run `.\launch_project.ps1 -Mode gui`) and use the **Launcher** tab to start individual nodes.
   - **Web UI:** `.\launch_project.ps1 -Mode web` (opens `http://localhost:8085`)
