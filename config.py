"""Project-wide configuration for scan_camera."""

import os
from dataclasses import dataclass, field
from typing import List


@dataclass
class ScanConfig:
    target: str = "192.168.18.108"
    http_ports: List[tuple] = field(default_factory=lambda: [
        (80, False),   # (port, use_ssl)
        (443, True),
    ])
    rtsp_port: int = 554
    custom_ports: List[tuple] = field(default_factory=lambda: [
        (8899, "ospf-lite"),
        (9898, "monkeycom"),
    ])
    timeout: int = 5


@dataclass
class RTSPConfig:
    default_paths: List[str] = field(default_factory=lambda: [
        "/live/ch00_0", "/live/ch01_0", "/stream1",
    ])
    usernames: List[str] = field(default_factory=lambda: ["admin"])
    passwords: List[str] = field(default_factory=lambda: ["", "admin123"])
    transport: str = "tcp"


@dataclass
class MotionConfig:
    threshold: float = 1000000.0
    process_interval: float = 0.5
    diff_ema_alpha: float = 0.35
    blur_kernel_size: int = 3
    diff_noise_threshold: int = 7
    morph_kernel_size: int = 15
    bg_update_alpha: float = 0.06
    bg_skip_update_threshold_mult: float = 4.0
    bg_update_area_ratio: float = 0.5
    mask_rows: int = 40
    mask_cols: int = 350
    base_dir: str = "motion"
    reconnect_interval: int = 2
    buffer_size: int = 1


@dataclass
class DashboardConfig:
    host: str = "0.0.0.0"
    port: int = 8001
    refresh_interval_ms: int = 5000
    image_limit: int = 50


def load_scan() -> ScanConfig:
    return ScanConfig(target=os.getenv("SCAN_TARGET", ScanConfig.target))


def load_rtsp() -> RTSPConfig:
    return RTSPConfig()


def load_motion() -> MotionConfig:
    return MotionConfig()


def load_dashboard() -> DashboardConfig:
    return DashboardConfig()
