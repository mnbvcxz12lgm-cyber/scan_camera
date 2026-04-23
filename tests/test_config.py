"""Tests for config module."""

from config import (
    ScanConfig, RTSPConfig, MotionConfig, DashboardConfig,
    load_scan, load_rtsp, load_motion, load_dashboard,
)


def test_scan_defaults():
    cfg = ScanConfig()
    assert cfg.target == "192.168.18.108"
    assert (80, False) in cfg.http_ports
    assert (443, True) in cfg.http_ports
    assert cfg.rtsp_port == 554
    assert len(cfg.custom_ports) == 2


def test_rtsp_defaults():
    cfg = RTSPConfig()
    assert "/live/ch00_0" in cfg.default_paths
    assert "admin" in cfg.usernames
    assert "" in cfg.passwords
    assert cfg.transport == "tcp"


def test_motion_defaults():
    cfg = MotionConfig()
    assert cfg.threshold == 1000000.0
    assert cfg.process_interval == 0.5
    assert cfg.mask_rows == 40
    assert cfg.mask_cols == 350
    assert cfg.base_dir == "motion"


def test_dashboard_defaults():
    cfg = DashboardConfig()
    assert cfg.port == 8001
    assert cfg.refresh_interval_ms == 5000
    assert cfg.image_limit == 50


def test_load_functions():
    assert isinstance(load_scan(), ScanConfig)
    assert isinstance(load_rtsp(), RTSPConfig)
    assert isinstance(load_motion(), MotionConfig)
    assert isinstance(load_dashboard(), DashboardConfig)
