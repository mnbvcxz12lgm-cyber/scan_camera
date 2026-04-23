import logging
import os
import shutil
import time

import cv2

from camera_loader import RTSPCamera
from config import load_scan

logger = logging.getLogger(__name__)


def test_camera_capture(camera_ip: str = None):
    cfg = load_scan()
    camera_ip = camera_ip or cfg.target
    rtsp_url = f"rtsp://admin:admin123@{camera_ip}:554/live/ch00_0"
    output_dir = f"captured_frames_{camera_ip}"

    if os.path.exists(output_dir):
        shutil.rmtree(output_dir)
    os.makedirs(output_dir)
    logger.info("Output directory: %s", output_dir)

    logger.info("Connecting to camera: %s", rtsp_url)
    camera = RTSPCamera(rtsp_url, reconnect_interval=2, buffer_size=1)

    try:
        with camera:
            logger.info("Waiting for stream connection...")
            retry_count = 0
            while not camera.is_opened() and retry_count < 10:
                time.sleep(1)
                retry_count += 1
                logger.info("Connecting... (%d/10)", retry_count)

            if not camera.is_opened():
                logger.error("Failed to connect to camera.")
                return

            logger.info("Camera connected. Starting capture...")
            start_time = time.time()
            last_save_time = 0.0
            frames_saved = 0

            while time.time() - start_time < 100:
                current_time = time.time()
                if current_time - last_save_time >= 1.0:
                    ret, frame = camera.read()
                    if ret:
                        h, w = frame.shape[:2]
                        filename = os.path.join(output_dir, f"frame_{int(current_time)}.jpg")
                        cv2.imwrite(filename, frame)
                        frames_saved += 1
                        last_save_time = current_time
                        logger.info("Saved frame %d: %s (%dx%d) | FPS: %.2f",
                                    frames_saved, filename, w, h, camera.fps)
                    else:
                        logger.info("Frame not ready yet...")
                time.sleep(0.01)

            logger.info("Test completed. Frames saved: %d in %s", frames_saved, os.path.abspath(output_dir))

    except Exception as e:
        logger.error("Error during test: %s", e)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    test_camera_capture()
