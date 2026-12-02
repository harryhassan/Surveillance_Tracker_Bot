#!/usr/bin/env python3
"""
Mock publisher for the surveillance app (see INTERFACES.md).

Fakes every app-facing topic with the exact types/values of the contract,
so the app can be built and tested before teammates' nodes exist:

  yolo    /person_activity, /yolo/annotated/compressed, /goal_pose
  camera  /surveillance_camera/image_raw/compressed
  loc     /map, /amcl_pose            (+ listens to /initialpose)
  nav     /planned_path, /smoothed_path, /nav_status  (+ listens to /goal_pose)

Each group YIELDS automatically while another node publishes its key topic
(e.g. the real YOLO node on /person_activity), so it can run next to real
nodes. Nothing is ever published on /cmd_vel or /odom.

Run:  python3 mock_ros.py              (all groups)
      python3 mock_ros.py --only yolo,nav
"""
import argparse
import heapq
import math
import signal
import sys

import cv2
import numpy as np
import rclpy
import rclpy.signals
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped
from nav_msgs.msg import OccupancyGrid, Path
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String

# ---------------------------------------------------------------- the world
RES = 0.05                 # m per cell
W, H = 200, 160            # 10 m x 8 m
OX, OY = -5.0, -4.0        # map origin (bottom-left corner), metres

ROBOT_START = (-3.5, -2.5)
P_WALK_FROM = (1.0, 3.0)   # person scenario (right-hand room)
P_STAY = (3.0, 0.5)
P_RUN_TO = (4.5, -3.0)
CYCLE = 30.0               # s: walk 0-8, stay 8-17, run 17-21, absent 21-30
GOAL_AFTER_STAY = 5.0      # s, the "Staying >= 5 s" rule
ROBOT_SPEED = 0.35         # m/s along the smoothed path


def build_map():
    """Occupancy grid, row 0 = bottom (y = OY), as in nav_msgs/OccupancyGrid."""
    g = np.zeros((H, W), np.int8)

    def rect(x0, y0, x1, y1, v=100):
        c0, c1 = int(round((x0 - OX) / RES)), int(round((x1 - OX) / RES))
        r0, r1 = int(round((y0 - OY) / RES)), int(round((y1 - OY) / RES))
        g[max(r0, 0):min(r1, H), max(c0, 0):min(c1, W)] = v

    t = 0.1
    rect(-5, -4, 5, -4 + t); rect(-5, 4 - t, 5, 4)      # outer walls
    rect(-5, -4, -5 + t, 4); rect(5 - t, -4, 5, 4)
    rect(0, -4, t, -0.5); rect(0, 0.7, t, 4)            # wall with 1.2 m door
    rect(-3, 1, -2, 2)                                   # box
    rect(2, -2.5, 3.2, -1.8)                             # table
    rect(3.5, 2.5, 5, 4, -1)                             # unexplored corner
    return g


# ---------------------------------------------------------------- planning
DS = 2                     # plan on a 0.1 m grid
PRES = RES * DS


def planning_grid(g):
    blocked = (g.reshape(H // DS, DS, W // DS, DS) != 0).any(axis=(1, 3))
    inflated = blocked.copy()
    r = 2                                                # 0.2 m robot radius
    padded = np.pad(blocked, r, constant_values=True)
    for dr in range(-r, r + 1):
        for dc in range(-r, r + 1):
            if dr * dr + dc * dc <= r * r:
                inflated |= padded[r + dr:r + dr + blocked.shape[0],
                                   r + dc:r + dc + blocked.shape[1]]
    return inflated


def to_cell(x, y):
    return int((y - OY) / PRES), int((x - OX) / PRES)


def to_world(rc):
    return OX + (rc[1] + 0.5) * PRES, OY + (rc[0] + 0.5) * PRES


def nearest_free(occ, rc):
    rows, cols = np.nonzero(~occ)
    i = np.argmin((rows - rc[0]) ** 2 + (cols - rc[1]) ** 2)
    return int(rows[i]), int(cols[i])


def astar(occ, start, goal):
    """8-connected A* with octile heuristic. Returns a list of cells or []."""
    nr, nc = occ.shape
    if not (0 <= start[0] < nr and 0 <= start[1] < nc) or occ[start]:
        start = nearest_free(occ, start)
    if not (0 <= goal[0] < nr and 0 <= goal[1] < nc) or occ[goal]:
        goal = nearest_free(occ, goal)

    def h(a):
        dr, dc = abs(a[0] - goal[0]), abs(a[1] - goal[1])
        return max(dr, dc) + (math.sqrt(2) - 1) * min(dr, dc)

    steps = [(-1, 0, 1), (1, 0, 1), (0, -1, 1), (0, 1, 1),
             (-1, -1, math.sqrt(2)), (-1, 1, math.sqrt(2)),
             (1, -1, math.sqrt(2)), (1, 1, math.sqrt(2))]
    openq = [(h(start), 0.0, start)]
    came, cost = {start: None}, {start: 0.0}
    while openq:
        _, g_, cur = heapq.heappop(openq)
        if cur == goal:
            path = []
            while cur is not None:
                path.append(cur)
                cur = came[cur]
            return path[::-1]
        if g_ > cost[cur]:
            continue
        for dr, dc, w in steps:
            n = (cur[0] + dr, cur[1] + dc)
            if not (0 <= n[0] < nr and 0 <= n[1] < nc) or occ[n]:
                continue
            if dr and dc and (occ[cur[0] + dr, cur[1]] or occ[cur[0], cur[1] + dc]):
                continue                                 # no corner cutting
            ng = g_ + w
            if ng < cost.get(n, math.inf):
                cost[n], came[n] = ng, cur
                heapq.heappush(openq, (ng + h(n), ng, n))
    return []


def line_free(occ, a, b):
    n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 2) + 1
    for t in np.linspace(0, 1, n):
        if occ[int(round(a[0] + (b[0] - a[0]) * t)), int(round(a[1] + (b[1] - a[1]) * t))]:
            return False
    return True


def prune(occ, cells):
    """Line-of-sight pruning → the raw A* waypoints (red path)."""
    if len(cells) < 3:
        return cells
    out, i = [cells[0]], 0
    while i < len(cells) - 1:
        j = len(cells) - 1
        while j > i + 1 and not line_free(occ, cells[i], cells[j]):
            j -= 1
        out.append(cells[j])
        i = j
    return out


def smooth(pts, n=200):
    """Chaikin corner cutting + uniform resampling → ~n points (green path)."""
    p = np.asarray(pts, float)
    if len(p) < 2:
        return p
    for _ in range(4):
        q = [p[0]]
        for a, b in zip(p[:-1], p[1:]):
            q += [0.75 * a + 0.25 * b, 0.25 * a + 0.75 * b]
        q.append(p[-1])
        p = np.asarray(q)
    seg = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    s = np.linspace(0, seg[-1], n)
    return np.c_[np.interp(s, seg, p[:, 0]), np.interp(s, seg, p[:, 1])]


def quat_from_yaw(yaw):
    return 0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2)


# ------------------------------------------------------------------- node
class MockRos(Node):
    GROUPS = ('yolo', 'camera', 'loc', 'nav')

    def __init__(self, only):
        super().__init__('surveillance_mock')
        self.enabled = set(only) if only else set(self.GROUPS)
        self.grid = build_map()
        self.occ = planning_grid(self.grid)
        self.t0 = self.now_s()
        self.robot = [ROBOT_START[0], ROBOT_START[1], 0.0]   # x, y, yaw
        self.path = None          # smoothed path being followed (N x 2)
        self.path_i = 0
        self.raw = []
        self.status = 'idle'
        self.goal_sent_cycle = -1
        self.yielding = {}

        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.pub = {
            'activity': self.create_publisher(String, '/person_activity', 10),
            'annotated': self.create_publisher(CompressedImage, '/yolo/annotated/compressed', 1),
            'goal': self.create_publisher(PoseStamped, '/goal_pose', 10),
            'camera': self.create_publisher(
                CompressedImage, '/surveillance_camera/image_raw/compressed', 1),
            'map': self.create_publisher(OccupancyGrid, '/map', latched),
            'amcl': self.create_publisher(PoseWithCovarianceStamped, '/amcl_pose', 10),
            'planned': self.create_publisher(Path, '/planned_path', latched),
            'smoothed': self.create_publisher(Path, '/smoothed_path', latched),
            'nav_status': self.create_publisher(String, '/nav_status', 10),
        }
        # Key topic per group: if someone else publishes it, the group yields.
        self.key_topic = {'yolo': '/person_activity',
                          'camera': '/surveillance_camera/image_raw/compressed',
                          'loc': '/amcl_pose', 'nav': '/planned_path'}

        self.create_subscription(PoseStamped, '/goal_pose', self.on_goal, 10)
        self.create_subscription(PoseWithCovarianceStamped, '/initialpose',
                                 self.on_initial_pose, 10)

        self.create_timer(0.5, self.tick_activity)     # 2 Hz
        self.create_timer(0.2, self.tick_images)       # 5 fps
        self.create_timer(0.2, self.tick_robot)        # 5 Hz
        self.create_timer(1.0, self.tick_slow)         # paths, status, yield check
        self.create_timer(10.0, self.publish_map)      # re-send for late joiners
        self.check_yield()
        self.publish_map()
        self.get_logger().info(
            f'Mock running: groups {sorted(self.enabled)}. '
            f'Person cycle {CYCLE:.0f} s, goal after {GOAL_AFTER_STAY:.0f} s of Staying.')

    # ---------------------------------------------------------- helpers
    def now_s(self):
        return self.get_clock().now().nanoseconds / 1e9

    def active(self, group):
        return group in self.enabled and not self.yielding.get(group, False)

    def check_yield(self):
        for g, topic in self.key_topic.items():
            if g not in self.enabled:
                continue
            others = self.count_publishers(topic) - 1      # minus ourselves
            y = others > 0
            if y != self.yielding.get(g, False):
                self.yielding[g] = y
                if y:
                    self.get_logger().warn(
                        f'Real publisher on {topic}: mock "{g}" paused.')
                else:
                    self.get_logger().info(f'Mock "{g}" active ({topic}).')

    def header(self, msg, frame='map'):
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = frame
        return msg

    def person(self):
        """(visible, label, x, y, stay_seconds) for the current moment."""
        t = (self.now_s() - self.t0) % CYCLE

        def lerp(a, b, f):
            return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
        if t < 8:
            return True, 'Walking', *lerp(P_WALK_FROM, P_STAY, t / 8), 0.0
        if t < 17:
            return True, 'Staying', *P_STAY, t - 8
        if t < 21:
            return True, 'Running', *lerp(P_STAY, P_RUN_TO, (t - 17) / 4), 0.0
        return False, '', 0.0, 0.0, 0.0

    # ---------------------------------------------------------- yolo
    def tick_activity(self):
        if not self.active('yolo'):
            return
        visible, label, x, y, stay = self.person()
        if not visible:
            return                                   # contract: nothing when nobody
        self.pub['activity'].publish(String(data=label))
        cycle = int((self.now_s() - self.t0) // CYCLE)
        if label == 'Staying' and stay >= GOAL_AFTER_STAY and self.goal_sent_cycle != cycle:
            self.goal_sent_cycle = cycle
            g = self.header(PoseStamped())
            g.pose.position.x, g.pose.position.y = float(x), float(y)
            g.pose.orientation.w = 1.0
            self.pub['goal'].publish(g)
            self.get_logger().warn(
                f'Person Staying {stay:.1f} s → goal ({x:.2f}, {y:.2f}) sent to /goal_pose')

    # ---------------------------------------------------------- images
    def render(self, annotate):
        scale = 3                                    # px per cell → 600 x 480
        img = np.full((H, W, 3), 70, np.uint8)
        img[self.grid == 100] = (30, 30, 30)
        img[self.grid == -1] = (110, 110, 110)
        img = cv2.resize(img[::-1], (W * scale, H * scale), interpolation=cv2.INTER_NEAREST)

        def px(x, y):
            return int((x - OX) / RES * scale), int((H - (y - OY) / RES) * scale)
        visible, label, x, y, stay = self.person()
        if visible:
            cx, cy = px(x, y)
            cv2.circle(img, (cx, cy), 10, (200, 180, 160), -1)
            if annotate:
                color = {'Walking': (80, 200, 80), 'Running': (0, 160, 255),
                         'Staying': (60, 60, 255)}[label]
                cv2.rectangle(img, (cx - 22, cy - 30), (cx + 22, cy + 30), color, 2)
                text = f'{label} {stay:.1f}s' if label == 'Staying' else label
                cv2.putText(img, text, (cx - 22, cy - 36), cv2.FONT_HERSHEY_SIMPLEX,
                            0.55, color, 2)
                cv2.putText(img, f'grid ({x:.1f}, {y:.1f})', (cx - 22, cy + 48),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1)
        tag = 'MOCK YOLO' if annotate else 'MOCK CAMERA'
        cv2.putText(img, f'{tag}  t={self.now_s() - self.t0:6.1f}s', (10, 22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
        ok, jpg = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 70])
        msg = self.header(CompressedImage(), 'surveillance_camera')
        msg.format = 'jpeg'
        msg.data = jpg.tobytes()
        return msg

    def tick_images(self):
        if self.active('yolo'):
            self.pub['annotated'].publish(self.render(True))
        if self.active('camera'):
            self.pub['camera'].publish(self.render(False))

    # ---------------------------------------------------------- map / pose
    def publish_map(self):
        if not self.active('loc') or self.count_publishers('/map') > 1:
            return
        m = self.header(OccupancyGrid())
        m.info.resolution = RES
        m.info.width, m.info.height = W, H
        m.info.origin.position.x, m.info.origin.position.y = OX, OY
        m.info.origin.orientation.w = 1.0
        m.data = self.grid.flatten().tolist()
        self.pub['map'].publish(m)

    def on_initial_pose(self, msg):
        if not self.active('loc'):
            return
        p, q = msg.pose.pose.position, msg.pose.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        self.robot = [p.x, p.y, yaw]
        self.path = None
        self.get_logger().info(f'Initial pose set: ({p.x:.2f}, {p.y:.2f}, {math.degrees(yaw):.0f}°)')

    def tick_robot(self):
        if self.path is not None and self.active('nav') and self.active('loc'):
            step = max(1, int(round(ROBOT_SPEED * 0.2 /
                                    max(1e-6, self.path_len / len(self.path)))))
            nxt = min(self.path_i + step, len(self.path) - 1)
            a, b = self.path[self.path_i], self.path[nxt]
            if np.linalg.norm(b - a) > 1e-6:
                self.robot[2] = math.atan2(b[1] - a[1], b[0] - a[0])
            self.robot[0], self.robot[1] = float(b[0]), float(b[1])
            self.path_i = nxt
            if nxt == len(self.path) - 1:
                self.path = None
                self.status = 'reached'
                self.get_logger().info('Goal reached.')
        if self.active('loc'):
            m = self.header(PoseWithCovarianceStamped())
            m.pose.pose.position.x, m.pose.pose.position.y = self.robot[0], self.robot[1]
            (m.pose.pose.orientation.x, m.pose.pose.orientation.y,
             m.pose.pose.orientation.z, m.pose.pose.orientation.w) = quat_from_yaw(self.robot[2])
            m.pose.covariance[0] = m.pose.covariance[7] = 0.02
            m.pose.covariance[35] = 0.01
            self.pub['amcl'].publish(m)

    # ---------------------------------------------------------- navigation
    def on_goal(self, msg):
        if not self.active('nav'):
            return
        if msg.header.frame_id != 'map':
            self.get_logger().error(
                f'/goal_pose frame_id is "{msg.header.frame_id}", contract says "map". Ignored.')
            return
        gx, gy = msg.pose.position.x, msg.pose.position.y
        self.status = 'planning'
        cells = astar(self.occ, to_cell(self.robot[0], self.robot[1]), to_cell(gx, gy))
        if not cells:
            self.status = 'failed'
            self.get_logger().error(f'No path to ({gx:.2f}, {gy:.2f}).')
            return
        self.raw = [to_world(c) for c in prune(self.occ, cells)]
        self.raw[0] = (self.robot[0], self.robot[1])
        self.path = smooth(self.raw)
        self.path_len = float(np.sum(np.linalg.norm(np.diff(self.path, axis=0), axis=1)))
        self.path_i = 0
        self.status = 'following'
        self.publish_paths()
        self.get_logger().info(
            f'Planned to ({gx:.2f}, {gy:.2f}): {len(self.raw)} waypoints, {self.path_len:.1f} m.')

    def make_path(self, pts):
        p = self.header(Path())
        for x, y in pts:
            ps = PoseStamped()
            ps.header = p.header
            ps.pose.position.x, ps.pose.position.y = float(x), float(y)
            ps.pose.orientation.w = 1.0
            p.poses.append(ps)
        return p

    def publish_paths(self):
        if not self.active('nav') or not self.raw:
            return
        self.pub['planned'].publish(self.make_path(self.raw))
        self.pub['smoothed'].publish(self.make_path(
            self.path if self.path is not None else smooth(self.raw)))

    def tick_slow(self):
        self.check_yield()
        if self.active('nav'):
            self.publish_paths()
            self.pub['nav_status'].publish(String(data=self.status))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--only', default='',
                    help='comma list of groups: ' + ','.join(MockRos.GROUPS))
    args = ap.parse_args(rclpy.utilities.remove_ros_args(sys.argv)[1:])
    only = [g.strip() for g in args.only.split(',') if g.strip()]
    bad = set(only) - set(MockRos.GROUPS)
    if bad:
        ap.error(f'unknown group(s): {", ".join(sorted(bad))}')
    # Ctrl+C / SIGINT (how the app stops processes) → KeyboardInterrupt, so we
    # exit cleanly instead of rclpy shutting the context down mid-callback.
    # Installed explicitly: background jobs (`python3 mock_ros.py &`) start
    # with SIGINT ignored, and Python would otherwise keep ignoring it.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    rclpy.init(signal_handler_options=rclpy.signals.SignalHandlerOptions.NO)
    node = MockRos(only)
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
