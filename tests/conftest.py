"""Shared pytest fixtures for scan_camera tests."""

import os
import sqlite3
import tempfile

import pytest


@pytest.fixture
def tmp_db(tmp_path):
    """Create a temporary SQLite DB with the motion detector schema."""
    db_path = tmp_path / "test_motion.db"
    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS motion_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            image_path TEXT NOT NULL,
            diff_value REAL NOT NULL,
            event_group_id INTEGER NOT NULL
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS diff_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            diff_value REAL NOT NULL
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS event_groups (
            group_id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_time TEXT NOT NULL,
            end_time TEXT,
            frame_count INTEGER DEFAULT 0
        )
    ''')
    conn.commit()
    yield str(db_path)
    conn.close()


@pytest.fixture
def seeded_db(tmp_db):
    """Return a DB path with sample data inserted."""
    conn = sqlite3.connect(tmp_db)
    c = conn.cursor()
    # Insert some diff_logs
    for i in range(20):
        c.execute("INSERT INTO diff_logs (timestamp, diff_value) VALUES (?, ?)",
                  (f"2026-01-01 12:00:{i:02d}", float(i * 1000)))
    # Insert an event group
    c.execute("INSERT INTO event_groups (start_time, end_time, frame_count) VALUES (?, ?, ?)",
              ("2026-01-01 12:00:05", "2026-01-01 12:00:15", 3))
    # Insert motion events
    for i in range(3):
        c.execute("INSERT INTO motion_events (timestamp, image_path, diff_value, event_group_id) VALUES (?, ?, ?, ?)",
                  (f"2026-01-01 12:00:0{i}", f"motion/frames/img_{i}.jpg", 5000.0 + i * 1000, 1))
    conn.commit()
    conn.close()
    return tmp_db
