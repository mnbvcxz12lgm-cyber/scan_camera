# Refactoring Plan

## Current State Summary

6 Python files, ~59KB total. A 4-stage pipeline for IoT camera scanning, credential probing, motion detection, and web visualization. No tests, no shared configuration, all target IPs/URLs hardcoded in `__main__` blocks.

---

## Identified Issues

### A. Configuration & Hardcoding (Severity: High)

1. **Target IP/URL scattered across 4 files** — `scanner.py:373`, `rtsp_grabber.py:129`, `motion_detector.py:285`, `test_camera_loader.py:8`. Every run requires editing multiple files.
2. **No shared config** — Thresholds, paths, intervals are duplicated or inconsistent. Motion detector's `__main__` block sets `bg_skip_update_threshold_mult=1000` while the class default is `4.0`; similarly `morph_kernel_size` defaults to `15` in class but `17` in `__main__`.
3. **Dashboard threshold hardcoded** — `app.py:219` has `markLine` at `10000000`, decoupled from the detector's actual threshold.
4. **Credential dictionary inline** — `rtsp_grabber.py:22-23` has two hardcoded username/password pairs.
5. **OPENCV_FFMPEG_CAPTURE_OPTIONS set in two places** — `rtsp_grabber.py:32` and `camera_loader.py:50`, with different patterns (grabber overwrites unconditionally, loader checks first).

### B. Error Handling & Robustness (Severity: High)

6. **Bare `except:` clauses** — `scanner.py:68` (in `grab_banner`), `scanner.py:212` (in `_test_rtsp_path`), `scanner.py:281` (in `_print_final_stats`). These swallow all exceptions including `KeyboardInterrupt` and `SystemExit`.
7. **Silent exception swallowing** — `rtsp_grabber.py:49` catches all exceptions with just `pass`.
8. **Mutable default argument** — `rtsp_grabber.py:15`: `paths: List[str] = None` is correct (not `[]`), but `scanner.py:32`: `ScanResult.vulnerabilities: List[str] = None` uses `__post_init__` which is fine but unusual.
9. **No input validation** — `motion_detector.py` accepts threshold/params with no range checks. Invalid kernel sizes will crash OpenCV.
10. **Database connection leak risk** — `app.py` opens/closes DB per request with no connection pooling or error isolation; if `conn.close()` in `get_data()` is skipped due to early return, connection leaks.

### C. Architecture & Design (Severity: Medium)

11. **Module coupling via side-effect files** — Modules communicate only through filesystem (JSON, JPG, SQLite). No shared state or service layer. This is acceptable for the pipeline use case but makes testing impossible without live hardware.
12. **`RTSPGrabber` duplicates `RTSPCamera` concerns** — Both open RTSP streams, set TCP transport, capture frames. `RTSPGrabber` does its own `cv2.VideoCapture` management instead of reusing `RTSPCamera`. They have different URL formats and different timeout handling.
13. **`ScannerManager._generate_report` uses `__import__`** — `scanner.py:354` does `__import__('datetime').datetime.now()` instead of a top-level import.
14. **`MotionDetector.run()` is a 150-line monolith** — The main loop mixes frame processing, DB writes, event group state machine, image saving, and console output. Hard to test, hard to extend.
15. **No logging in scanner.py or rtsp_grabber.py** — They use `print()` throughout while `camera_loader.py` properly uses `logging`.
16. **`app.py` has a 200-line inline HTML template** — The dashboard HTML/CSS/JS is embedded as a Python string. No way to edit it independently, no hot-reload, poor IDE support.

### D. Code Quality & Naming (Severity: Low-Medium)

17. **Mixed language** — Comments and docstrings are in Chinese (`camera_loader.py`, `motion_detector.py`), `scanner.py` has bilingual headers, `rtsp_grabber.py` and `app.py` use English variable names with Chinese console output. Pick one convention.
18. **Magic numbers** — `motion_detector.py:143` (mask region 40x350), `app.py:219` (threshold 10000000), `app.py:74` (LIMIT 50), `app.py:253` (5000ms interval), `scanner.py:64` (recv 1024), `scanner.py:169` (resp[:500]).
19. **Inconsistent naming** — `grab_banner` vs `_test_rtsp_path` (public vs private for internal helpers); `avg_background` vs `background_8u`; `found_cred` vs `found_streams`; `process_interval` vs `diff_ema_alpha`.
20. **Unused imports** — `scanner.py:10-11` imports `base64` and `hashlib` but never uses them. `scanner.py:18` imports `ET` (xml.etree) but never uses it.
21. **Redundant code** — `scanner.py:55-71` (`grab_banner`) is defined in the base class but never called by any subclass.

### E. Security (Severity: Medium)

22. **Credentials logged to console** — `rtsp_grabber.py:106` prints found credentials in plaintext.
23. **SSL verification disabled globally** — `scanner.py:21` suppresses all InsecureRequestWarning.
24. **No rate limiting** — `rtsp_grabber.py` hammers the target with no delay between credential attempts.
25. **SQL injection not a risk** (parameters are parameterized), but no schema migration strategy exists if the DB schema changes.

---

## Refactoring Steps (Ordered by Dependency)

### Phase 1: Foundation — Configuration & Logging (Low Risk)

**Step 1.1 — Create `config.py`**
- Extract all configurable values into a single `dataclass` or `pydantic BaseSettings`:
  - Target IP, ports, RTSP paths
  - Default credentials dictionary
  - Motion detection parameters (thresholds, intervals, kernel sizes)
  - Dashboard settings (refresh interval, image limit)
- Support loading from environment variables and/or a `.env` file
- Files changed: NEW `config.py`
- Verification: Import `config.py`, confirm all values accessible

**Step 1.2 — Unify logging**
- Replace all `print()` calls in `scanner.py`, `rtsp_grabber.py`, and `motion_detector.py` with `logging.getLogger(__name__)`
- `camera_loader.py` already uses logging — keep as-is
- Files changed: `scanner.py`, `rtsp_grabber.py`, `motion_detector.py`
- Risk: None (behavior unchanged, output goes to same stream by default)
- Verification: Run each module, confirm log output matches previous print output

**Step 1.3 — Update `__main__` blocks to use `config.py`**
- Replace hardcoded IPs/URLs/params in all `__main__` blocks with `config.py` values
- Files changed: `scanner.py`, `rtsp_grabber.py`, `motion_detector.py`, `test_camera_loader.py`
- Risk: Low — same values, different source
- Verification: Run each module with default config, confirm identical behavior

### Phase 2: Error Handling & Code Cleanup (Low Risk)

**Step 2.1 — Fix bare except clauses**
- Replace `except:` with `except Exception:` throughout
- Add specific exception types where appropriate (socket.timeout, cv2.error, sqlite3.Error)
- Files changed: `scanner.py` (3 sites), `rtsp_grabber.py` (1 site), `motion_detector.py` (1 site)
- Risk: Very low
- Verification: Grep for `except:` — should return zero matches

**Step 2.2 — Remove unused imports and dead code**
- Remove `base64`, `hashlib`, `ET` from `scanner.py`
- Remove unused `grab_banner` from `BaseScanner` (or mark it as used if it should be)
- Clean up `camera_loader.py:126` (commented-out `time.sleep`)
- Files changed: `scanner.py`, `camera_loader.py`
- Risk: None
- Verification: `python -c "import scanner"` succeeds

**Step 2.3 — Fix `__import__` anti-pattern**
- Add `from datetime import datetime` to `scanner.py` top-level imports
- Replace `__import__('datetime').datetime.now()` with `datetime.now()`
- File changed: `scanner.py`
- Risk: None
- Verification: Grep for `__import__` — zero matches

**Step 2.4 — Fix mutable default in ScanResult**
- `ScanResult` already uses `__post_init__` pattern — this is fine. No change needed.
- Actually just verify this is correct: yes, it is. Skip this step.

### Phase 3: Module Consolidation (Medium Risk)

**Step 3.1 — Make `RTSPGrabber` reuse `RTSPCamera`**
- Replace `RTSPGrabber.check_stream()` internal `cv2.VideoCapture` logic with `RTSPCamera`
- `RTSPGrabber` becomes a thin orchestrator: iterate credentials/paths, delegate stream capture to `RTSPCamera`
- Remove duplicate `OPENCV_FFMPEG_CAPTURE_OPTIONS` setting from `rtsp_grabber.py`
- File changed: `rtsp_grabber.py`
- Risk: Medium — `RTSPCamera` manages a background thread and connection lifecycle which is heavier than the current one-shot approach. Need to ensure the grabber creates/destroys `RTSPCamera` instances cleanly per URL attempt.
- Verification: Run `python rtsp_grabber.py --target <IP>` against a live camera, confirm frames are captured

**Step 3.2 — Extract `MotionDetector.run()` into smaller methods**
- Split the monolithic loop into:
  - `_process_frame(frame, timestamp)` → returns (diff_sum, binary_mask)
  - `_update_background(processed_frame, avg_background, diff_sum, binary_mask)` → returns updated background
  - `_handle_event_state(diff_sum, timestamp)` → manages event group state machine
  - `_save_motion_frame(frame, binary_mask, diff_sum, timestamp, event_group_id)` → saves image + DB record
  - `_log_diff(timestamp, diff_sum)` → DB insert
- The main loop becomes ~20 lines of orchestration
- File changed: `motion_detector.py`
- Risk: Medium — refactoring the main loop requires care to preserve the state machine logic (especially the background update skip/force conditions and event group open/close)
- Verification: Run `python motion_detector.py` against a live camera, compare DB output schema and event group behavior with pre-refactor

**Step 3.3 — Fix DB connection handling in `app.py`**
- Use `try/finally` or context manager (`with sqlite3.connect(...)`) to guarantee `conn.close()`
- Consider adding connection pooling or at least a helper function
- File changed: `app.py`
- Risk: Low
- Verification: Grep for `sqlite3.connect` — confirm all paths have guaranteed close

### Phase 4: Dashboard Improvements (Low-Medium Risk)

**Step 4.1 — Extract HTML template to a file**
- Move inline HTML from `app.py` into `templates/index.html`
- Use `Jinja2Templates` or simple `open().read()` to load it
- File changed: `app.py` (shrink by ~160 lines), NEW `templates/index.html`
- Risk: Low — same HTML, different location
- Verification: Run `python app.py`, confirm dashboard renders identically

**Step 4.2 — Make dashboard threshold dynamic**
- Add `/api/config` endpoint that returns the threshold from `config.py`
- Frontend fetches threshold and uses it for the `markLine`
- File changed: `app.py`, `templates/index.html`
- Risk: Low
- Verification: Change threshold in config, refresh dashboard, confirm markLine moves

**Step 4.3 — Support selecting a specific run directory**
- Add `/api/runs` to list available run directories
- Add `/api/data/{run_id}` to load a specific run's DB
- Add a dropdown in the UI to switch between runs
- Files changed: `app.py`, `templates/index.html`
- Risk: Low-Medium — new endpoints, no existing behavior changes
- Verification: Create multiple run directories, test dropdown switching

### Phase 5: Testing Infrastructure (Medium Risk)

**Step 5.1 — Add unit test structure**
- Create `tests/` directory
- Add `tests/__init__.py`, `tests/conftest.py`
- Add `pytest` to `requirements.txt`
- File changed: NEW `tests/`, `requirements.txt`
- Verification: `pytest tests/ -v` runs (even with 0 tests)

**Step 5.2 — Unit tests for pure logic**
- Test `ScanResult` dataclass creation and `__post_init__`
- Test `ScannerManager._generate_report()` output format
- Test `MotionDetector` threshold/state logic (mock the camera and DB)
- Test `config.py` loading and defaults
- Files changed: NEW `tests/test_scanner.py`, `tests/test_motion_detector.py`, `tests/test_config.py`
- Risk: None — new files only
- Verification: `pytest tests/ -v` passes

**Step 5.3 — Integration tests for API**
- Test `app.py` endpoints with a test SQLite DB
- Test `/api/data` with missing/empty DB
- Test `/api/runs` endpoint
- Files changed: NEW `tests/test_app.py`
- Risk: None — new files only
- Verification: `pytest tests/ -v` passes

---

## Dependency Graph

```
Phase 1 (Foundation)
  1.1 config.py ─── no dependencies
  1.2 logging    ─── no dependencies (parallel with 1.1)
  1.3 main blocks ─── depends on 1.1

Phase 2 (Cleanup)
  2.1 bare except ─── no dependencies (parallel with 2.2, 2.3)
  2.2 unused imports ─── no dependencies (parallel)
  2.3 __import__   ─── no dependencies (parallel)

Phase 3 (Consolidation)
  3.1 RTSPGrabber reuse ─── depends on 1.2 (logging), 2.1 (error handling)
  3.2 MotionDetector split ─── depends on 1.1 (config), 1.2 (logging)
  3.3 app.py DB fix ─── no dependencies (parallel with 3.1, 3.2)

Phase 4 (Dashboard)
  4.1 Extract template ─── depends on 1.1 (config)
  4.2 Dynamic threshold ─── depends on 1.1, 4.1
  4.3 Run selector      ─── depends on 4.1

Phase 5 (Testing)
  5.1 Test structure   ─── no dependencies
  5.2 Unit tests       ─── depends on 1.1, 3.2 (refactored code)
  5.3 API tests        ─── depends on 4.1 (template extraction)
```

**Parallelism**: Steps within the same phase that share no dependencies can be done in parallel.

---

## Risk Summary

| Step | Risk | Mitigation |
|------|------|------------|
| 1.1 | Low | New file, no existing code changes |
| 1.2 | Low | Mechanical print→logging replacement |
| 1.3 | Low | Same values, different source |
| 2.1-2.3 | Very Low | Trivial fixes |
| 3.1 | **Medium** | `RTSPGrabber` behavior change — test against live camera |
| 3.2 | **Medium** | Large method extraction — preserve state machine invariants |
| 3.3 | Low | Small targeted fix |
| 4.1 | Low | File move, no logic change |
| 4.2-4.3 | Low-Medium | New UI features, no regression on existing behavior |
| 5.1-5.3 | None | New files only |

**Highest risk areas**: Steps 3.1 and 3.2. Both involve restructuring core runtime behavior. Test against live camera hardware after each.

---

## What This Plan Does NOT Cover

- **Language unification** (Chinese vs English) — requires a project-level decision
- **Adding .env file support** — optional, Phase 1.1 can use plain dataclass first
- **Docker/containerization** — out of scope
- **Authentication/authorization on the dashboard** — out of scope
- **Rewriting the pipeline as a single orchestrated workflow** — the current standalone-module design is intentional per CLAUDE.md
