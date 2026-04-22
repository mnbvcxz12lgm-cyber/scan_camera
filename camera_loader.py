
import cv2
import threading
import time
import logging
from typing import Tuple, Optional, Any

# 配置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class RTSPCamera:
    """
    RTSP 视频流捕获类，专为深度学习视频分析设计。
    特点：
    1. 多线程采集：后台线程持续读取最新帧，确保主程序拿到的是实时画面，避免缓冲区积压导致延迟。
    2. 自动重连：网络波动或流中断时自动尝试重连。
    3. 线程安全：使用 Lock 保护帧数据的读写。
    4. 优雅退出：支持 context manager (with 语句) 和手动 stop。
    """
    
    def __init__(self, rtsp_url: str, reconnect_interval: int = 5, buffer_size: int = 1):
        """
        初始化 RTSP 相机
        :param rtsp_url: RTSP 流地址
        :param reconnect_interval: 重连间隔（秒）
        :param buffer_size: 缓冲区大小（这里主要指 OpenCV 内部 buffer，实际上本类只保留最新一帧）
        """
        self.rtsp_url = rtsp_url
        self.reconnect_interval = reconnect_interval
        self.buffer_size = buffer_size
        
        self.cap = None
        self.grabbed = False
        self.frame = None
        self.read_lock = threading.Lock()
        self.stopped = False
        self.thread = None
        self.fps = 0
        self.frame_count = 0
        self.start_time = 0
        
        # 针对 OpenCV 的 RTSP 优化参数
        self.os_environ_set = False

    def _setup_environment(self):
        """设置 OpenCV 环境变量以优化 RTSP 连接"""
        import os
        # 强制使用 TCP 传输，比 UDP 更稳定，适合安防监控
        if not os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS"):
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
            self.os_environ_set = True

    def start(self):
        """启动视频流捕获线程"""
        if self.thread is not None and self.thread.is_alive():
            logger.warning("Camera thread is already running.")
            return self

        self._setup_environment()
        self.stopped = False
        self.thread = threading.Thread(target=self._update, daemon=True)
        self.thread.start()
        logger.info(f"Started camera thread for {self.rtsp_url}")
        return self

    def _connect(self):
        """连接 RTSP 流（内部方法）"""
        if self.cap is not None:
            self.cap.release()
            
        logger.info(f"Connecting to RTSP stream...")
        try:
            self.cap = cv2.VideoCapture(self.rtsp_url)
            
            if self.cap.isOpened():
                # 尝试设置缓冲区大小，减少延迟 (部分后端支持)
                self.cap.set(cv2.CAP_PROP_BUFFERSIZE, self.buffer_size)
                logger.info("RTSP stream connected successfully.")
                return True
            else:
                logger.error("Failed to open RTSP stream.")
                return False
        except Exception as e:
            logger.error(f"Error connecting to stream: {e}")
            return False

    def _update(self):
        """后台线程：持续读取帧"""
        while not self.stopped:
            if self.cap is None or not self.cap.isOpened():
                if not self._connect():
                    time.sleep(self.reconnect_interval)
                    continue
            
            try:
                ret, frame = self.cap.read()
                
                if not ret:
                    # 读取失败，可能是流断开
                    logger.warning("Frame read failed. Reconnecting...")
                    if self.cap:
                        self.cap.release()
                    time.sleep(self.reconnect_interval)
                    continue
                
                # 更新帧
                with self.read_lock:
                    self.grabbed = ret
                    self.frame = frame
                    self.frame_count += 1
                    
                # 计算 FPS (可选，用于调试)
                if self.frame_count % 100 == 0:
                    current_time = time.time()
                    if self.start_time == 0:
                        self.start_time = current_time
                    else:
                        elapsed = current_time - self.start_time
                        if elapsed > 0:
                            self.fps = 100 / elapsed
                        self.start_time = current_time
                
                # 简单的流控，避免 CPU 占用过高 (如果处理速度远慢于采集速度)
                # time.sleep(0.001)
            except Exception as e:
                logger.error(f"Error reading frame: {e}")
                time.sleep(self.reconnect_interval)

    def read(self) -> Tuple[bool, Optional[Any]]:
        """
        获取最新的一帧
        :return: (grabbed, frame)
        """
        with self.read_lock:
            if not self.grabbed:
                return False, None
            # 返回帧的副本，防止在处理时被后台线程修改（虽然 Python GIL 某种程度上保护，但 copy 更安全）
            return True, self.frame.copy()

    def stop(self):
        """停止捕获并释放资源"""
        self.stopped = True
        if self.thread is not None:
            self.thread.join(timeout=1.0)
        
        if self.cap is not None:
            self.cap.release()
        
        logger.info("Camera stopped and resources released.")

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()

    def is_opened(self):
        return self.cap is not None and self.cap.isOpened()

# ================= 使用示例 =================

if __name__ == "__main__":
    # 使用之前发现的有效 URL
    RTSP_URL = "rtsp://admin:admin123@192.168.18.108:554/live/ch00_0"
    
    print(f"[*] Initializing camera with URL: {RTSP_URL}")
    
    # 模拟深度学习分析循环
    try:
        # 使用 with 语句自动管理资源
        with RTSPCamera(RTSP_URL) as cam:
            # 等待连接建立
            print("[*] Waiting for stream connection...")
            retry_count = 0
            while not cam.is_opened() and retry_count < 10:
                time.sleep(1)
                retry_count += 1
            
            if not cam.is_opened():
                print("[-] Failed to connect to camera after 10 seconds.")
                exit(1)
                
            print("[+] Camera connected! Starting analysis loop (Press Ctrl+C to stop)...")
            
            last_process_time = time.time()
            process_interval = 0.1 # 模拟处理耗时，例如 10 FPS 的处理速度
            
            while True:
                current_time = time.time()
                
                # 只有当达到处理间隔时才读取并处理，模拟真实的 AI 推理场景
                if current_time - last_process_time >= process_interval:
                    ret, frame = cam.read()
                    
                    if ret:
                        # --- 在这里添加深度学习代码 ---
                        # results = model.predict(frame)
                        # ---------------------------
                        
                        # 简单打印信息代替实际处理
                        h, w = frame.shape[:2]
                        print(f"[Analysis] Frame captured: {w}x{h} | Camera FPS: {cam.fps:.2f}", end='\r')
                        
                        # 如果需要显示（注意：在无头服务器上会报错，这里仅作代码演示）
                        # cv2.imshow('RTSP Stream', frame)
                        # if cv2.waitKey(1) & 0xFF == ord('q'):
                        #     break
                        
                        last_process_time = current_time
                    else:
                        print("[!] No frame received, waiting...", end='\r')
                        time.sleep(0.1)
                else:
                    # 避免空转占用 CPU
                    time.sleep(0.01)
                    
    except KeyboardInterrupt:
        print("\n[*] Stopped by user.")
    except Exception as e:
        print(f"\n[-] Error: {e}")
