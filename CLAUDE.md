# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

IoT camera security scanning and motion detection framework. Pipeline: scan network devices → probe RTSP credentials → capture stream → detect motion → visualize on web dashboard.

## Running

```bash
# Install dependencies
pip install -r requirements.txt

# 1. Scan target device (edit TARGET IP in scanner.py first)
python scanner.py

# 2. Probe RTSP weak credentials
python rtsp_grabber.py --target <IP> --port 554

# 3. Run motion detection (edit RTSP_URL in motion_detector.py first)
python motion_detector.py

# 4. Start web dashboard
python app.py  # http://localhost:8001

# Test camera connectivity
python test_camera_loader.py
```

No test suite exists. `test_camera_loader.py` is a manual integration test that requires a live camera.

## Architecture

**Data flow:** `scanner.py` → `rtsp_grabber.py` → `motion_detector.py` → `app.py`

Each module is standalone and can run independently. They connect via:
- Scanner outputs JSON report (`scan_report_<ip>.json`)
- RTSP grabber outputs captured frames as JPGs
- Motion detector outputs to `motion/<unix_timestamp>/` containing `motion_frames/` and a SQLite DB
- Dashboard reads the latest motion run directory's `.db` file

**Key classes:**

- `RTSPCamera` (`camera_loader.py`) — Background thread continuously reads frames into a single-slot buffer protected by `threading.Lock`. Always returns the most recent frame (no queue backlog). Supports context manager and auto-reconnect. Forces TCP transport via `OPENCV_FFMPEG_CAPTURE_OPTIONS` env var.

- `MotionDetector` (`motion_detector.py`) — Background-subtraction detector using RGB frames (not grayscale). Applies Gaussian blur → absdiff → binary threshold → morphological open/close → EMA smoothing. Background model updates adaptively: skips update when diff exceeds `bg_skip_update_threshold_mult * threshold` (prevents "polluting" background with moving objects), but forces update when motion area exceeds `bg_update_area_ratio` (handles camera mode switches). Masks out top-left 40×350 pixel region (camera timestamp overlay).

- `ScannerManager` (`scanner.py`) — Strategy pattern: `BaseScanner` ABC with `HTTPScanner`, `RTSPScanner`, `CustomPortScanner` implementations. Each scanner produces a `ScanResult` dataclass.

- `RTSPGrabber` (`rtsp_grabber.py`) — Tries no-auth first, then reuses found credentials across paths, then falls back to credential dictionary. Uses TCP transport.

**SQLite schema** (created by MotionDetector):
- `diff_logs` — every frame's diff value with timestamp
- `motion_events` — saved frames with path, diff value, and event group ID
- `event_groups` — continuous motion episodes with start/end time and frame count

**Dashboard** (`app.py`) — Single-file FastAPI app with inline HTML/JS. ECharts for diff curve with event mark areas. Auto-refreshes every 5 seconds. Mounts `motion/` as static file directory. Threshold line hardcoded at 10000000 in the chart config.

## Important Details

- All target IPs and RTSP URLs are hardcoded in `__main__` blocks — must be edited before running.
- Motion detector's threshold is resolution-dependent; README has calculation guidance.
- Dashboard always loads the latest run directory (sorted by timestamp name); there's no way to select a specific run.
- Windows path backslashes in DB are converted to forward slashes for web display (`app.py:78`).
