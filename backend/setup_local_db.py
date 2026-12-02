"""Analytics database: schema, demo data, maintenance (Step 12).

The schema follows the project doc (Flutter_ROS_Surveillance_App_Documen, ch. 6):

    VIDEOS 1─n PERSONS 1─n ACTIVITIES n─1 BUILDINGS

plus three additions for the live ROS feed:
    videos.source      'demo' | 'live' | 'video'   (so demo rows can be removed)
    activities.alerted the "Staying >= 5 s" alert fired for this episode
    persons.tracker_id BIGINT (live visits use the visit start time as the id)

Usage (inside WSL, with ~/db_env):
    python setup_local_db.py               create the tables (safe to repeat)
    python setup_local_db.py --seed        + 7 days of demo data
    python setup_local_db.py --clear-demo  remove the demo data, keep live data
    python setup_local_db.py --reset       DROP everything and recreate

The API (main.py) also creates the tables on start-up, and the app's
Database screen has "Load demo data" / "Remove demo data" buttons.
"""
import argparse
import datetime as dt
import os
import random

import psycopg2

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://surveillance:surveillance@localhost:5432/surveillance")

ACTIVITY_TYPES = ("Walking", "Running", "Staying")
LIVE_BUILDING = "Restricted Area"

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    video_id    SERIAL PRIMARY KEY,
    video_name  TEXT NOT NULL UNIQUE,
    video_date  DATE NOT NULL,
    fps         REAL,
    source      TEXT NOT NULL DEFAULT 'video'
);
CREATE TABLE IF NOT EXISTS buildings (
    building_id   SERIAL PRIMARY KEY,
    building_name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS persons (
    person_id  SERIAL PRIMARY KEY,
    video_id   INTEGER NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
    tracker_id BIGINT NOT NULL,
    UNIQUE (video_id, tracker_id)
);
CREATE TABLE IF NOT EXISTS activities (
    activity_id    SERIAL PRIMARY KEY,
    person_id      INTEGER NOT NULL REFERENCES persons(person_id) ON DELETE CASCADE,
    building_id    INTEGER NOT NULL REFERENCES buildings(building_id),
    activity_type  TEXT NOT NULL
                   CHECK (activity_type IN ('Walking', 'Running', 'Staying')),
    activity_date  DATE NOT NULL,
    start_time_sec REAL NOT NULL,
    end_time_sec   REAL NOT NULL,
    duration_sec   REAL NOT NULL,
    alerted        BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS activities_date_idx ON activities (activity_date);
CREATE INDEX IF NOT EXISTS activities_person_idx ON activities (person_id);
"""

DROP = "DROP TABLE IF EXISTS activities, persons, buildings, videos CASCADE;"


def connect():
    return psycopg2.connect(DATABASE_URL)


def create_schema(conn):
    with conn, conn.cursor() as cur:
        cur.execute(SCHEMA)


def reset(conn):
    with conn, conn.cursor() as cur:
        cur.execute(DROP)
    create_schema(conn)


def building_id(cur, name):
    cur.execute(
        "INSERT INTO buildings (building_name) VALUES (%s) "
        "ON CONFLICT (building_name) DO UPDATE SET building_name = EXCLUDED.building_name "
        "RETURNING building_id", (name,))
    return cur.fetchone()[0]


def clear_demo(conn):
    """Deletes demo videos (persons and activities go with them)."""
    with conn, conn.cursor() as cur:
        cur.execute("DELETE FROM videos WHERE source = 'demo'")
        n = cur.rowcount
        cur.execute(
            "DELETE FROM buildings b WHERE NOT EXISTS "
            "(SELECT 1 FROM activities a WHERE a.building_id = b.building_id)")
    return n


def seed_demo(conn, days=7, seed=None, today=None):
    """Adds `days` days of recorded-video demo data ending today.

    Returns the number of activities inserted. Replaces earlier demo data.
    """
    rng = random.Random(seed)
    today = today or dt.date.today()
    buildings = ["Main Gate", "Lab Block", "Library", "Parking"]
    weights = {"Walking": 0.55, "Staying": 0.25, "Running": 0.20}
    durations = {"Walking": (3, 40), "Running": (2, 12), "Staying": (5, 120)}
    clear_demo(conn)
    inserted = 0
    with conn, conn.cursor() as cur:
        b_ids = [building_id(cur, b) for b in buildings]
        for d in range(days - 1, -1, -1):
            day = today - dt.timedelta(days=d)
            for cam in range(1, rng.randint(1, 2) + 1):
                cur.execute(
                    "INSERT INTO videos (video_name, video_date, fps, source) "
                    "VALUES (%s, %s, %s, 'demo') RETURNING video_id",
                    (f"demo_cam{cam}_{day.isoformat()}.mp4", day, 30.0))
                video_id = cur.fetchone()[0]
                b_id = b_ids[rng.randrange(len(b_ids))]
                for tracker in range(1, rng.randint(4, 16) + 1):
                    cur.execute(
                        "INSERT INTO persons (video_id, tracker_id) VALUES (%s, %s) "
                        "RETURNING person_id", (video_id, tracker))
                    person_id = cur.fetchone()[0]
                    t = rng.uniform(0, 500)
                    for _ in range(rng.randint(1, 4)):
                        kind = rng.choices(list(weights), list(weights.values()))[0]
                        dur = round(rng.uniform(*durations[kind]), 1)
                        cur.execute(
                            "INSERT INTO activities (person_id, building_id, activity_type, "
                            "activity_date, start_time_sec, end_time_sec, duration_sec, alerted) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                            (person_id, b_id, kind, day, round(t, 1), round(t + dur, 1),
                             dur, kind == "Staying" and dur >= 5))
                        inserted += 1
                        t += dur
    return inserted


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true", help="drop and recreate all tables")
    ap.add_argument("--seed", action="store_true", help="add 7 days of demo data")
    ap.add_argument("--clear-demo", action="store_true", help="remove demo data")
    args = ap.parse_args()
    conn = connect()
    try:
        if args.reset:
            reset(conn)
            print("Tables dropped and recreated.")
        else:
            create_schema(conn)
            print("Tables ready.")
        if args.clear_demo:
            print(f"Removed {clear_demo(conn)} demo videos.")
        if args.seed:
            print(f"Inserted {seed_demo(conn)} demo activities.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
