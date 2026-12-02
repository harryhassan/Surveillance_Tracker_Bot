#!/usr/bin/env python3
"""Generate a ROS 2 nav2_map_server PGM + YAML map directly from surveillance_world.sdf."""

from __future__ import annotations

import argparse
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Tuple

import numpy as np


LIDAR_HEIGHT_M = 0.172  # TurtleBot3 Waffle LDS scan height in base_link
MAP_RESOLUTION = 0.05
MAP_EXTENT_M = 8.5  # [-8.5, +8.5] -> 340 x 340 cells around 16m x 16m room


def parse_static_boxes(
    sdf_path: Path, lidar_z: float = LIDAR_HEIGHT_M
) -> List[Tuple[str, float, float, float, float, float]]:
    """Extract (name, cx, cy, sx, sy, yaw) for static boxes intersecting the LiDAR plane."""
    tree = ET.parse(sdf_path)
    root = tree.getroot()
    boxes: List[Tuple[str, float, float, float, float, float]] = []

    for model in root.findall(".//world/model"):
        name = model.attrib.get("name", "")
        static_el = model.find("static")
        if static_el is None or (static_el.text or "").strip().lower() != "true":
            continue

        pose_el = model.find("pose")
        if pose_el is None or not pose_el.text:
            continue
        vals = [float(v) for v in pose_el.text.split()]
        cx, cy, cz = vals[0], vals[1], vals[2]
        yaw = vals[5] if len(vals) >= 6 else 0.0

        box_el = model.find(".//collision/geometry/box/size")
        if box_el is None or not box_el.text:
            box_el = model.find(".//visual/geometry/box/size")
        if box_el is None or not box_el.text:
            continue

        sx, sy, sz = [float(v) for v in box_el.text.split()]
        z_min = cz - sz / 2.0
        z_max = cz + sz / 2.0
        if not (z_min <= lidar_z <= z_max):
            continue

        boxes.append((name, cx, cy, sx, sy, yaw))

    return boxes


def rasterize_sdf_map(
    sdf_path: Path,
    resolution: float = MAP_RESOLUTION,
    extent_m: float = MAP_EXTENT_M,
) -> Tuple[np.ndarray, float, float]:
    """Rasterize static SDF obstacles into a ROS PGM uint8 array (row 0 = top / +Y).

    Returns:
        (pgm_grid, origin_x, origin_y)
    """
    origin_x = -float(extent_m)
    origin_y = -float(extent_m)
    size = int(round((2.0 * extent_m) / resolution))

    # World coordinates for every cell center (row 0 in image -> max Y)
    xs = origin_x + (np.arange(size) + 0.5) * resolution
    ys = origin_y + (np.arange(size)[::-1] + 0.5) * resolution
    grid_x, grid_y = np.meshgrid(xs, ys)

    # Interior free vs exterior unknown
    inside_room = (np.abs(grid_x) <= 8.0) & (np.abs(grid_y) <= 8.0)
    pgm = np.where(inside_room, np.uint8(254), np.uint8(205))

    boxes = parse_static_boxes(sdf_path)
    if not boxes:
        raise ValueError(f"No static box obstacles found in {sdf_path}")

    for _name, cx, cy, sx, sy, yaw in boxes:
        dx = grid_x - cx
        dy = grid_y - cy
        cos_y = math.cos(-yaw)
        sin_y = math.sin(-yaw)
        local_x = dx * cos_y - dy * sin_y
        local_y = dx * sin_y + dy * cos_y
        hit = (np.abs(local_x) <= (sx / 2.0)) & (np.abs(local_y) <= (sy / 2.0))
        pgm[hit] = np.uint8(0)

    return pgm, origin_x, origin_y


def write_pgm_and_yaml(
    pgm: np.ndarray,
    origin_x: float,
    origin_y: float,
    resolution: float,
    output_dir: Path,
    map_name: str = "sim_world",
) -> Tuple[Path, Path]:
    """Write binary P5 PGM and nav2_map_server YAML metadata."""
    output_dir.mkdir(parents=True, exist_ok=True)
    height, width = pgm.shape
    pgm_path = output_dir / f"{map_name}.pgm"
    yaml_path = output_dir / f"{map_name}.yaml"

    header = f"P5\n{width} {height}\n255\n".encode("ascii")
    pgm_path.write_bytes(header + pgm.tobytes())

    yaml_text = (
        f"image: {map_name}.pgm\n"
        f"mode: trinary\n"
        f"resolution: {resolution:.3f}\n"
        f"origin: [{origin_x:.3f}, {origin_y:.3f}, 0.0]\n"
        f"negate: 0\n"
        f"occupied_thresh: 0.65\n"
        f"free_thresh: 0.196\n"
    )
    yaml_path.write_text(yaml_text, encoding="utf-8")
    return pgm_path, yaml_path


def main() -> None:
    default_sdf = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "surveillance_sim"
        / "worlds"
        / "surveillance_world.sdf"
    )
    default_out = Path(__file__).resolve().parents[1] / "maps"

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdf", type=Path, default=default_sdf)
    parser.add_argument("--out", type=Path, default=default_out)
    parser.add_argument("--name", default="sim_world")
    parser.add_argument("--resolution", type=float, default=MAP_RESOLUTION)
    parser.add_argument("--extent", type=float, default=MAP_EXTENT_M)
    args = parser.parse_args()

    pgm, ox, oy = rasterize_sdf_map(args.sdf, resolution=args.resolution, extent_m=args.extent)
    pgm_path, yaml_path = write_pgm_and_yaml(
        pgm, ox, oy, args.resolution, args.out, map_name=args.name
    )
    occ_cells = int(np.sum(pgm == 0))
    free_cells = int(np.sum(pgm == 254))
    print(f"Generated {pgm_path} ({pgm.shape[1]}x{pgm.shape[0]}), {yaml_path}")
    print(f"Occupied cells: {occ_cells}, Free cells: {free_cells}")


if __name__ == "__main__":
    main()
