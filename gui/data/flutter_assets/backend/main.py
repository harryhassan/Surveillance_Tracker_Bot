"""Analytics API for the dashboard's Database section (Step 12).

FastAPI + PostgreSQL. Started by the app's Launcher ("Analytics API") inside
WSL; reachable from Windows at http://localhost:8000 (docs: /docs).

Read endpoints follow the project doc (ch. 6.2); the rest are additions:

    GET    /api/health                  DB reachable? totals, latest date
    GET    /api/people/by-date?date=    unique persons on a day
    GET    /api/activities/by-date?date=   Walking/Running/Staying breakdown
    GET    /api/activities/by-video?video_id=
    GET    /api/videos                  videos with activity counts
    GET    /api/activities/recent?limit=
    GET    /api/activities/all?search=&activity=&date=&alerted=&limit=&offset=
    GET    /api/activities/max-day      busiest day
    POST   /api/activities/live         one finished episode from the app
    DELETE /api/activities/live?date=   remove one day of live data
    POST   /api/admin/seed-demo         replace demo data with 7 fresh days
    DELETE /api/admin/demo              remove demo data
"""
import contextlib
import datetime as dt
from typing import List, Literal, Optional

import psycopg2
import psycopg2.extras
import psycopg2.pool
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import setup_local_db as db

_pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None


def _get_pool():
    global _pool
    if _pool is None:
        _pool = psycopg2.pool.ThreadedConnectionPool(1, 8, db.DATABASE_URL)
        conn = _pool.getconn()
        try:
            db.create_schema(conn)
        finally:
            _pool.putconn(conn)
    return _pool


@contextlib.contextmanager
def cursor():
    """A dict cursor in a transaction; 503 if PostgreSQL is unreachable."""
    pool = None
    try:
        pool = _get_pool()
        conn = pool.getconn()
    except psycopg2.OperationalError as e:
        raise HTTPException(503, f"PostgreSQL unreachable: {str(e).strip()}")
    broken = False
    try:
        with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            yield cur
    except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
        broken = True  # don't hand a dead connection to the next request
        raise HTTPException(503, f"PostgreSQL connection lost: {str(e).strip()}")
    finally:
        pool.putconn(conn, close=broken)


@contextlib.asynccontextmanager
async def lifespan(_app):
    try:
        _get_pool()
        print("[API] PostgreSQL connected, tables ready.", flush=True)
    except psycopg2.OperationalError as e:
        print(f"[API] ERROR: PostgreSQL unreachable ({str(e).strip()}). "
              "Run backend/setup_wsl.sh once, then restart.", flush=True)
    yield
    if _pool is not None:
        _pool.closeall()


app = FastAPI(title="Surveillance Analytics API", version="1.0", lifespan=lifespan)
# The web build of the dashboard runs on another origin.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])


# ------------------------------------------------------------------ models

ActivityType = Literal["Walking", "Running", "Staying"]


class Health(BaseModel):
    ok: bool
    total_activities: int
    total_people: int
    latest_date: Optional[dt.date]
    has_demo: bool
    has_live: bool


class PeopleByDate(BaseModel):
    date: dt.date
    count: int


class ActivityStat(BaseModel):
    activity_type: ActivityType
    count: int
    total_duration_sec: float


class Video(BaseModel):
    video_id: int
    video_name: str
    video_date: dt.date
    fps: Optional[float]
    source: str
    activity_count: int


class ActivityRecord(BaseModel):
    activity_id: int
    person_id: int
    tracker_id: int
    building_name: str
    video_id: int
    video_name: str
    source: str
    activity_type: ActivityType
    activity_date: dt.date
    start_time_sec: float
    end_time_sec: float
    duration_sec: float
    alerted: bool


class RecordPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[ActivityRecord]


class MaxActivityDay(BaseModel):
    date: Optional[dt.date]
    count: int


class LiveActivity(BaseModel):
    """One finished episode from the dashboard's /person_activity log."""
    activity_type: ActivityType
    activity_date: dt.date
    start_time_sec: float = Field(ge=0, le=86400, description="seconds since local midnight")
    end_time_sec: float = Field(ge=0, le=86400 * 2)
    alerted: bool = False
    tracker_id: int = Field(description="visit id: a person stays one visit until nobody is seen")
    building_name: str = db.LIVE_BUILDING


class Created(BaseModel):
    activity_id: int
    person_id: int


# --------------------------------------------------------------- endpoints

_RECORD_SELECT = """
SELECT a.activity_id, a.person_id, p.tracker_id, b.building_name, v.video_id,
       v.video_name, v.source, a.activity_type, a.activity_date,
       a.start_time_sec, a.end_time_sec, a.duration_sec, a.alerted
FROM activities a
JOIN persons p   ON p.person_id = a.person_id
JOIN videos v    ON v.video_id = p.video_id
JOIN buildings b ON b.building_id = a.building_id
"""


def _stats(rows):
    """Always all three labels, in a fixed order (zeros included)."""
    by = {r["activity_type"]: r for r in rows}
    return [ActivityStat(activity_type=t,
                         count=by[t]["count"] if t in by else 0,
                         total_duration_sec=float(by[t]["total"]) if t in by else 0.0)
            for t in db.ACTIVITY_TYPES]


@app.get("/api/health", response_model=Health)
def health():
    with cursor() as cur:
        cur.execute("""
            SELECT (SELECT COUNT(*) FROM activities) AS total_activities,
                   (SELECT COUNT(*) FROM persons) AS total_people,
                   (SELECT MAX(activity_date) FROM activities) AS latest_date,
                   EXISTS (SELECT 1 FROM videos WHERE source = 'demo') AS has_demo,
                   EXISTS (SELECT 1 FROM videos WHERE source = 'live') AS has_live""")
        return Health(ok=True, **cur.fetchone())


@app.get("/api/people/by-date", response_model=PeopleByDate)
def people_by_date(date: dt.date):
    with cursor() as cur:
        cur.execute("SELECT COUNT(DISTINCT person_id) AS n FROM activities "
                    "WHERE activity_date = %s", (date,))
        return PeopleByDate(date=date, count=cur.fetchone()["n"])


@app.get("/api/activities/by-date", response_model=List[ActivityStat])
def activities_by_date(date: dt.date):
    with cursor() as cur:
        cur.execute("SELECT activity_type, COUNT(*) AS count, SUM(duration_sec) AS total "
                    "FROM activities WHERE activity_date = %s GROUP BY activity_type",
                    (date,))
        return _stats(cur.fetchall())


@app.get("/api/activities/by-video", response_model=List[ActivityStat])
def activities_by_video(video_id: int):
    with cursor() as cur:
        cur.execute("SELECT a.activity_type, COUNT(*) AS count, SUM(a.duration_sec) AS total "
                    "FROM activities a JOIN persons p ON p.person_id = a.person_id "
                    "WHERE p.video_id = %s GROUP BY a.activity_type", (video_id,))
        return _stats(cur.fetchall())


@app.get("/api/videos", response_model=List[Video])
def videos():
    with cursor() as cur:
        cur.execute("""
            SELECT v.video_id, v.video_name, v.video_date, v.fps, v.source,
                   COUNT(a.activity_id) AS activity_count
            FROM videos v
            LEFT JOIN persons p ON p.video_id = v.video_id
            LEFT JOIN activities a ON a.person_id = p.person_id
            GROUP BY v.video_id ORDER BY v.video_date DESC, v.video_name""")
        return cur.fetchall()


@app.get("/api/activities/recent", response_model=List[ActivityRecord])
def recent(limit: int = Query(10, ge=1, le=200)):
    with cursor() as cur:
        cur.execute(_RECORD_SELECT + " ORDER BY a.activity_date DESC, a.end_time_sec DESC, "
                    "a.activity_id DESC LIMIT %s", (limit,))
        return cur.fetchall()


@app.get("/api/activities/all", response_model=RecordPage)
def all_activities(
        search: str = "",
        activity: Optional[ActivityType] = None,
        date: Optional[dt.date] = None,
        alerted: Optional[bool] = None,
        limit: int = Query(25, ge=1, le=500),
        offset: int = Query(0, ge=0)):
    where, args = [], []
    s = search.strip()
    if s:
        if s.isdigit():  # a person id, or part of a name
            where.append("(a.person_id = %s OR b.building_name ILIKE %s "
                         "OR v.video_name ILIKE %s)")
            args += [int(s), f"%{s}%", f"%{s}%"]
        else:
            where.append("(b.building_name ILIKE %s OR v.video_name ILIKE %s "
                         "OR a.activity_type ILIKE %s)")
            args += [f"%{s}%"] * 3
    if activity:
        where.append("a.activity_type = %s")
        args.append(activity)
    if date:
        where.append("a.activity_date = %s")
        args.append(date)
    if alerted is not None:
        where.append("a.alerted = %s")
        args.append(alerted)
    sql_where = (" WHERE " + " AND ".join(where)) if where else ""
    with cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM (" + _RECORD_SELECT + sql_where + ") q", args)
        total = cur.fetchone()["n"]
        cur.execute(_RECORD_SELECT + sql_where +
                    " ORDER BY a.activity_date DESC, a.start_time_sec DESC, a.activity_id DESC"
                    " LIMIT %s OFFSET %s", args + [limit, offset])
        return RecordPage(total=total, limit=limit, offset=offset, items=cur.fetchall())


@app.get("/api/activities/max-day", response_model=MaxActivityDay)
def max_day():
    with cursor() as cur:
        cur.execute("SELECT activity_date AS date, COUNT(*) AS count FROM activities "
                    "GROUP BY activity_date ORDER BY count DESC, activity_date DESC LIMIT 1")
        row = cur.fetchone()
        return MaxActivityDay(**row) if row else MaxActivityDay(date=None, count=0)


@app.post("/api/activities/live", response_model=Created, status_code=201)
def add_live(a: LiveActivity):
    if a.end_time_sec < a.start_time_sec:
        raise HTTPException(422, "end_time_sec is before start_time_sec")
    with cursor() as cur:
        cur.execute(
            "INSERT INTO videos (video_name, video_date, fps, source) "
            "VALUES (%s, %s, NULL, 'live') ON CONFLICT (video_name) "
            "DO UPDATE SET source = 'live' RETURNING video_id",
            (f"live_{a.activity_date.isoformat()}", a.activity_date))
        video_id = cur.fetchone()["video_id"]
        cur.execute(
            "INSERT INTO persons (video_id, tracker_id) VALUES (%s, %s) "
            "ON CONFLICT (video_id, tracker_id) DO UPDATE SET tracker_id = EXCLUDED.tracker_id "
            "RETURNING person_id", (video_id, a.tracker_id))
        person_id = cur.fetchone()["person_id"]
        cur.execute(
            "INSERT INTO buildings (building_name) VALUES (%s) ON CONFLICT (building_name) "
            "DO UPDATE SET building_name = EXCLUDED.building_name RETURNING building_id",
            (a.building_name,))
        b_id = cur.fetchone()["building_id"]
        cur.execute(
            "INSERT INTO activities (person_id, building_id, activity_type, activity_date, "
            "start_time_sec, end_time_sec, duration_sec, alerted) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING activity_id",
            (person_id, b_id, a.activity_type, a.activity_date, a.start_time_sec,
             a.end_time_sec, round(a.end_time_sec - a.start_time_sec, 2), a.alerted))
        return Created(activity_id=cur.fetchone()["activity_id"], person_id=person_id)


@app.delete("/api/activities/live")
def delete_live(date: dt.date):
    """Removes one day of live data (used by test_api.py to clean up)."""
    with cursor() as cur:
        cur.execute("DELETE FROM videos WHERE source = 'live' AND video_name = %s",
                    (f"live_{date.isoformat()}",))
        return {"removed_videos": cur.rowcount}


@app.post("/api/admin/seed-demo")
def seed_demo():
    with _raw_conn() as conn:
        return {"inserted": db.seed_demo(conn)}


@app.delete("/api/admin/demo")
def delete_demo():
    with _raw_conn() as conn:
        return {"removed_videos": db.clear_demo(conn)}


@contextlib.contextmanager
def _raw_conn():
    try:
        pool = _get_pool()
        conn = pool.getconn()
    except psycopg2.OperationalError as e:
        raise HTTPException(503, f"PostgreSQL unreachable: {str(e).strip()}")
    try:
        yield conn
    finally:
        pool.putconn(conn)
