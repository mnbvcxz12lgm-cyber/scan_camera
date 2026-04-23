#!/usr/bin/env python3
"""Background-subtraction motion detector with adaptive background model."""

import logging
import os
import sqlite3
import time
from datetime import datetime
from typing import Optional, Tuple

import cv2
import numpy as np

from camera_loader import RTSPCamera
from config import MotionConfig, load_motion

logger = logging.getLogger(__name__)


class MotionDetector:
    def __init__(self, rtsp_url: str, config: MotionConfig = None):
        self.config = config or load_motion()
        self.rtsp_url = rtsp_url
        self.threshold = self.config.threshold
        self.process_interval = self.config.process_interval
        self.diff_ema_alpha = self.config.diff_ema_alpha
        self.blur_kernel_size = self.config.blur_kernel_size
        self.diff_noise_threshold = self.config.diff_noise_threshold
        self.morph_kernel_size = self.config.morph_kernel_size
        self.bg_update_alpha = self.config.bg_update_alpha
        self.bg_skip_update_threshold_mult = self.config.bg_skip_update_threshold_mult
        self.bg_update_area_ratio = self.config.bg_update_area_ratio
        self.mask_rows = self.config.mask_rows
        self.mask_cols = self.config.mask_cols

        run_id = int(time.time())
        self.run_dir = os.path.join(self.config.base_dir, str(run_id))
        self.output_dir = os.path.join(self.run_dir, "motion_frames")
        self.db_path = os.path.join(self.run_dir, f"motion_log_{run_id}.db")

        self._prepare_environment()
        self.conn = sqlite3.connect(self.db_path)
        self.cursor = self.conn.cursor()
        self._setup_database()

    def _prepare_environment(self):
        os.makedirs(self.output_dir, exist_ok=True)
        logger.info("Prepared run directory: %s", self.run_dir)

    def _setup_database(self):
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS motion_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                image_path TEXT NOT NULL,
                diff_value REAL NOT NULL,
                event_group_id INTEGER NOT NULL
            )
        ''')
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS diff_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                diff_value REAL NOT NULL
            )
        ''')
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS event_groups (
                group_id INTEGER PRIMARY KEY AUTOINCREMENT,
                start_time TEXT NOT NULL,
                end_time TEXT,
                frame_count INTEGER DEFAULT 0
            )
        ''')
        self.conn.commit()
        logger.info("Database setup complete.")

    def _preprocess(self, frame: np.ndarray) -> np.ndarray:
        """Blur and mask timestamp overlay region."""
        processed = cv2.GaussianBlur(frame, (self.blur_kernel_size, self.blur_kernel_size), 0)
        processed[0:self.mask_rows, 0:self.mask_cols] = 0
        return processed

    def _compute_diff(self, processed: np.ndarray, background_f64: np.ndarray) -> Tuple[np.ndarray, float]:
        """Compute diff_sum and binary mask between processed frame and background."""
        background_8u = cv2.convertScaleAbs(background_f64)
        frame_diff = cv2.absdiff(background_8u, processed)

        _, thresh_diff = cv2.threshold(frame_diff, self.diff_noise_threshold, 255, cv2.THRESH_BINARY)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                          (self.morph_kernel_size, self.morph_kernel_size))
        thresh_diff = cv2.morphologyEx(thresh_diff, cv2.MORPH_OPEN, kernel)
        thresh_diff = cv2.morphologyEx(thresh_diff, cv2.MORPH_CLOSE, kernel)

        gray_mask = cv2.cvtColor(thresh_diff, cv2.COLOR_BGR2GRAY)
        _, binary_mask = cv2.threshold(gray_mask, 0, 255, cv2.THRESH_BINARY)

        diff_sum = float(np.sum(frame_diff[binary_mask > 0]))
        return binary_mask, diff_sum

    def _update_background(self, processed: np.ndarray, background_f64: np.ndarray,
                           diff_sum: float, binary_mask: np.ndarray) -> np.ndarray:
        """Update background model with adaptive skip logic."""
        frame_area = processed.shape[0] * processed.shape[1]
        motion_area = float(np.count_nonzero(binary_mask))

        if (diff_sum <= self.threshold * self.bg_skip_update_threshold_mult
                or motion_area > frame_area * self.bg_update_area_ratio):
            cv2.accumulateWeighted(processed, background_f64, self.bg_update_alpha)
        else:
            logger.debug("Diff (%.2f) > %sx Threshold. Skipping background update.",
                         diff_sum, self.bg_skip_update_threshold_mult)

        return background_f64

    def _save_motion_frame(self, frame: np.ndarray, binary_mask: np.ndarray,
                           diff_sum: float, timestamp: str, event_group_id: int,
                           current_time: float):
        """Overlay red mask, save image, and record in DB."""
        overlay = frame.copy()
        overlay[binary_mask > 0] = [0, 0, 255]
        frame_with_mask = cv2.addWeighted(overlay, 0.2, frame, 0.8, 0)

        filename = f"motion_{int(current_time * 1000)}.jpg"
        filepath = os.path.join(self.output_dir, filename)
        cv2.imwrite(filepath, frame_with_mask)

        self.cursor.execute(
            "INSERT INTO motion_events (timestamp, image_path, diff_value, event_group_id) "
            "VALUES (?, ?, ?, ?)",
            (timestamp, filepath, diff_sum, event_group_id),
        )

    def _close_event_group(self, timestamp: str, event_group_id: int, frame_count: int):
        """Close the current event group."""
        self.cursor.execute(
            "UPDATE event_groups SET end_time = ?, frame_count = ? WHERE group_id = ?",
            (timestamp, frame_count, event_group_id),
        )
        logger.info("Ended event group: #%s, Frames captured: %s", event_group_id, frame_count)
        self.cursor.execute("SELECT COUNT(*) FROM event_groups")
        total = self.cursor.fetchone()[0]
        logger.info("Total continuous motion events so far: %s", total)

    def run(self):
        camera = RTSPCamera(self.rtsp_url, reconnect_interval=self.config.reconnect_interval,
                            buffer_size=self.config.buffer_size)
        avg_background: Optional[np.ndarray] = None
        ema_diff_sum: Optional[float] = None
        last_process_time = 0.0

        current_event_group_id = None
        is_in_event = False
        event_frame_count = 0

        logger.info("Connecting to camera: %s", self.rtsp_url)

        try:
            with camera:
                logger.info("Waiting for stream connection...")
                retry_count = 0
                while not camera.is_opened() and retry_count < 10:
                    time.sleep(1)
                    retry_count += 1

                if not camera.is_opened():
                    logger.error("Failed to connect to camera.")
                    return

                logger.info("Camera connected. Threshold: %.2f. Press Ctrl+C to stop.", self.threshold)

                while True:
                    current_time = time.time()

                    if current_time - last_process_time >= self.process_interval:
                        ret, frame = camera.read()
                        if ret:
                            processed = self._preprocess(frame)
                            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

                            if avg_background is None:
                                avg_background = processed.copy().astype("float")
                                last_process_time = current_time
                                continue

                            binary_mask, raw_diff = self._compute_diff(processed, avg_background)

                            if ema_diff_sum is None:
                                ema_diff_sum = raw_diff
                            else:
                                ema_diff_sum = self.diff_ema_alpha * raw_diff + (1 - self.diff_ema_alpha) * ema_diff_sum

                            diff_sum = ema_diff_sum
                            avg_background = self._update_background(processed, avg_background,
                                                                     diff_sum, binary_mask)

                            self.cursor.execute(
                                "INSERT INTO diff_logs (timestamp, diff_value) VALUES (?, ?)",
                                (timestamp, diff_sum),
                            )

                            if diff_sum > self.threshold:
                                logger.info("[%s] Motion detected! Diff: %.2f > %.2f",
                                            timestamp, diff_sum, self.threshold)

                                if not is_in_event:
                                    self.cursor.execute(
                                        "INSERT INTO event_groups (start_time) VALUES (?)",
                                        (timestamp,),
                                    )
                                    current_event_group_id = self.cursor.lastrowid
                                    is_in_event = True
                                    event_frame_count = 0
                                    logger.info("Started new event group: #%s", current_event_group_id)

                                self._save_motion_frame(frame, binary_mask, diff_sum,
                                                       timestamp, current_event_group_id, current_time)
                                event_frame_count += 1
                            elif is_in_event:
                                self._close_event_group(timestamp, current_event_group_id, event_frame_count)
                                is_in_event = False

                            self.conn.commit()

                        last_process_time = current_time

                    time.sleep(0.05)

        except KeyboardInterrupt:
            logger.info("Stopped by user.")
            if is_in_event and current_event_group_id is not None:
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                self.cursor.execute(
                    "UPDATE event_groups SET end_time = ?, frame_count = ? WHERE group_id = ?",
                    (ts, event_frame_count, current_event_group_id),
                )
                self.conn.commit()
        except Exception as e:
            logger.error("Error: %s", e)
        finally:
            self._print_final_stats()
            self.conn.close()
            logger.info("Database connection closed.")

    def _print_final_stats(self):
        try:
            self.cursor.execute("SELECT COUNT(*) FROM event_groups")
            total_events = self.cursor.fetchone()[0]
            self.cursor.execute("SELECT COUNT(*) FROM motion_events")
            total_frames = self.cursor.fetchone()[0]
            logger.info("FINAL: %s events, %s frames saved", total_events, total_frames)
        except Exception:
            pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

    cfg = load_motion()
    RTSP_URL = "rtsp://admin:admin123@192.168.18.117:554/live/ch00_0"

    detector = MotionDetector(rtsp_url=RTSP_URL, config=cfg)
    detector.run()
