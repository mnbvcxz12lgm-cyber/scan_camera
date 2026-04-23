"""FastAPI web dashboard for motion detection results."""

import os
import sqlite3
from contextlib import contextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from config import load_dashboard, load_motion

app = FastAPI()
dashboard_cfg = load_dashboard()
motion_cfg = load_motion()

MOTION_DIR = motion_cfg.base_dir
os.makedirs(MOTION_DIR, exist_ok=True)
app.mount("/motion", StaticFiles(directory=MOTION_DIR), name="motion")


@contextmanager
def _db_connection(db_path: str):
    """Yield a sqlite3 connection guaranteed to close."""
    conn = sqlite3.connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_latest_run_dir() -> str:
    if not os.path.exists(MOTION_DIR):
        return None
    subdirs = [d for d in os.listdir(MOTION_DIR)
               if os.path.isdir(os.path.join(MOTION_DIR, d))]
    if not subdirs:
        return None
    subdirs.sort(reverse=True)
    return os.path.join(MOTION_DIR, subdirs[0])


def _find_db(run_dir: str) -> str:
    if not run_dir:
        return None
    files = [f for f in os.listdir(run_dir) if f.endswith(".db")]
    return os.path.join(run_dir, files[0]) if files else None


@app.get("/api/runs")
def list_runs():
    if not os.path.exists(MOTION_DIR):
        return {"runs": []}
    subdirs = sorted([d for d in os.listdir(MOTION_DIR)
                      if os.path.isdir(os.path.join(MOTION_DIR, d))], reverse=True)
    runs = []
    for d in subdirs:
        run_path = os.path.join(MOTION_DIR, d)
        db = _find_db(run_path)
        runs.append({"id": d, "db": db})
    return {"runs": runs}


@app.get("/api/config")
def get_config():
    return {
        "threshold": motion_cfg.threshold,
        "refresh_interval_ms": dashboard_cfg.refresh_interval_ms,
        "image_limit": dashboard_cfg.image_limit,
    }


@app.get("/api/data")
def get_data():
    db_path = _find_db(get_latest_run_dir())
    if not db_path or not os.path.exists(db_path):
        return {"error": "Database not found. Please run motion_detector.py first."}

    try:
        with _db_connection(db_path) as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT COUNT(*) FROM event_groups")
            total_events = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM motion_events")
            total_frames = cursor.fetchone()[0]

            cursor.execute("SELECT timestamp, diff_value FROM diff_logs ORDER BY id")
            diff_logs = [{"time": row[0], "value": row[1]} for row in cursor.fetchall()]

            cursor.execute("SELECT group_id, start_time, end_time, frame_count FROM event_groups")
            event_groups = [
                {
                    "id": row[0],
                    "start": row[1],
                    "end": row[2] if row[2] else row[1],
                    "frames": row[3],
                }
                for row in cursor.fetchall()
            ]

            cursor.execute(
                "SELECT timestamp, image_path, diff_value, event_group_id "
                "FROM motion_events ORDER BY id DESC LIMIT ?",
                (dashboard_cfg.image_limit,),
            )
            images = [
                {
                    "time": row[0],
                    "path": row[1].replace("\\", "/"),
                    "diff": row[2],
                    "group_id": row[3],
                }
                for row in cursor.fetchall()
            ]

        return {
            "stats": {"total_events": total_events, "total_frames": total_frames},
            "diff_curve": diff_logs,
            "events": event_groups,
            "images": images,
            "db_used": db_path,
        }
    except Exception as e:
        return {"error": str(e)}


@app.get("/api/data/{run_id}")
def get_data_for_run(run_id: str):
    run_path = os.path.join(MOTION_DIR, run_id)
    if not os.path.isdir(run_path):
        raise HTTPException(status_code=404, detail="Run not found")

    db_path = _find_db(run_path)
    if not db_path or not os.path.exists(db_path):
        return {"error": "No database found for this run."}

    # Reuse same logic as get_data but with specific db_path
    try:
        with _db_connection(db_path) as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT COUNT(*) FROM event_groups")
            total_events = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM motion_events")
            total_frames = cursor.fetchone()[0]

            cursor.execute("SELECT timestamp, diff_value FROM diff_logs ORDER BY id")
            diff_logs = [{"time": row[0], "value": row[1]} for row in cursor.fetchall()]

            cursor.execute("SELECT group_id, start_time, end_time, frame_count FROM event_groups")
            event_groups = [
                {"id": r[0], "start": r[1], "end": r[2] if r[2] else r[1], "frames": r[3]}
                for r in cursor.fetchall()
            ]

            cursor.execute(
                "SELECT timestamp, image_path, diff_value, event_group_id "
                "FROM motion_events ORDER BY id DESC LIMIT ?",
                (dashboard_cfg.image_limit,),
            )
            images = [
                {"time": r[0], "path": r[1].replace("\\", "/"), "diff": r[2], "group_id": r[3]}
                for r in cursor.fetchall()
            ]

        return {
            "stats": {"total_events": total_events, "total_frames": total_frames},
            "diff_curve": diff_logs,
            "events": event_groups,
            "images": images,
            "db_used": db_path,
        }
    except Exception as e:
        return {"error": str(e)}


@app.get("/", response_class=HTMLResponse)
def read_root():
    html_path = os.path.join(os.path.dirname(__file__), "templates", "index.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=dashboard_cfg.host, port=dashboard_cfg.port)
