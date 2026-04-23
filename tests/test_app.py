"""Tests for app module — FastAPI endpoints."""

import os
import sqlite3
import tempfile

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def _setup_motion_dir(tmp_path, monkeypatch):
    """Redirect MOTION_DIR to a temp dir so tests don't touch real data."""
    motion_dir = tmp_path / "motion"
    motion_dir.mkdir()
    monkeypatch.setattr("app.MOTION_DIR", str(motion_dir))


def test_list_runs_empty(tmp_path):
    client = TestClient(app)
    resp = client.get("/api/runs")
    assert resp.status_code == 200
    assert resp.json()["runs"] == []


def test_list_runs_with_data(tmp_path):
    motion_dir = tmp_path / "motion"
    run_dir = motion_dir / "12345"
    run_dir.mkdir()
    (run_dir / "motion_log_12345.db").touch()

    client = TestClient(app)
    resp = client.get("/api/runs")
    data = resp.json()
    assert len(data["runs"]) == 1
    assert data["runs"][0]["id"] == "12345"


def test_get_data_no_db(tmp_path):
    client = TestClient(app)
    resp = client.get("/api/data")
    data = resp.json()
    assert "error" in data


def test_get_data_with_seeded_data(tmp_path, seeded_db):
    """Manually seed the DB that the dashboard would discover."""
    import app as app_module
    # Put the seeded DB in the expected location
    motion_dir = tmp_path / "motion"
    run_dir = motion_dir / "99999"
    run_dir.mkdir()
    import shutil
    shutil.copy2(seeded_db, run_dir / "motion_log_99999.db")

    client = TestClient(app)
    resp = client.get("/api/data")
    data = resp.json()
    assert "error" not in data
    assert data["stats"]["total_events"] == 1
    assert data["stats"]["total_frames"] == 3
    assert len(data["diff_curve"]) == 20
    assert len(data["images"]) == 3


def test_get_data_specific_run(tmp_path, seeded_db):
    motion_dir = tmp_path / "motion"
    run_dir = motion_dir / "77777"
    run_dir.mkdir()
    import shutil
    shutil.copy2(seeded_db, run_dir / "motion_log_77777.db")

    client = TestClient(app)
    resp = client.get("/api/data/77777")
    data = resp.json()
    assert "error" not in data
    assert data["stats"]["total_events"] == 1


def test_get_data_run_not_found(tmp_path):
    client = TestClient(app)
    resp = client.get("/api/data/99999")
    assert resp.status_code == 404


def test_config_endpoint():
    client = TestClient(app)
    resp = client.get("/api/config")
    data = resp.json()
    assert "threshold" in data
    assert "refresh_interval_ms" in data
    assert "image_limit" in data
