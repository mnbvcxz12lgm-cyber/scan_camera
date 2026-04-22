import cv2
import time
import os
import shutil
import sqlite3
import numpy as np
from datetime import datetime
from camera_loader import RTSPCamera

class MotionDetector:
    def __init__(self,
                 rtsp_url: str,
                 base_dir: str = "motion",
                 threshold: float = 1000000.0,
                 process_interval: float = 0.5,
                 diff_ema_alpha: float = 0.35,
                 blur_kernel_size: int = 3,
                 diff_noise_threshold: int = 7,
                 morph_kernel_size: int = 15,
                 bg_update_alpha: float = 0.06,
                 bg_skip_update_threshold_mult: float = 4.0,
                 bg_update_area_ratio: float = 0.5):
        """
        初始化移动侦测器。

        :param rtsp_url: str, 摄像头的 RTSP 视频流地址
        :param base_dir: str, 运动事件输出根目录
        :param threshold: float, 判断运动的总差异阈值
        :param process_interval: float, 帧处理时间间隔（秒）
        :param diff_ema_alpha: float, diff_sum 的指数滑动平均系数
        :param blur_kernel_size: int, 帧高斯模糊内核大小
        :param diff_noise_threshold: int, 二值化过滤微小差异的阈值
        :param morph_kernel_size: int, 形态学操作（开闭运算）的椭圆内核大小
        :param bg_update_alpha: float, 背景模型更新的移动平均权重
        :param bg_skip_update_threshold_mult: float, 判定为显著运动时 diff_sum 的阈值倍数（超过此倍数则跳过背景更新）
        :param bg_update_area_ratio: float, 当运动区域面积占比超过此值时，即便 diff_sum 很高也强制更新背景（应对切换拍摄模式）
        """
        self.rtsp_url = rtsp_url
        self.threshold = threshold
        self.process_interval = process_interval
        self.blur_kernel_size = blur_kernel_size
        self.diff_noise_threshold = diff_noise_threshold
        self.morph_kernel_size = morph_kernel_size
        self.diff_ema_alpha = diff_ema_alpha
        self.bg_update_alpha = bg_update_alpha
        self.bg_skip_update_threshold_mult = bg_skip_update_threshold_mult
        self.bg_update_area_ratio = bg_update_area_ratio
        
        # 使用当前时间戳作为本次运行的独立文件夹名称
        run_id = int(time.time())
        self.run_dir = os.path.join(base_dir, str(run_id))
        self.output_dir = os.path.join(self.run_dir, "motion_frames")
        self.db_path = os.path.join(self.run_dir, f"motion_log_{run_id}.db")
        
        self._prepare_environment()
        self._setup_database()
        
    def _prepare_environment(self):
        """创建本次运行的专属目录"""
        os.makedirs(self.output_dir, exist_ok=True)
        print(f"[*] Prepared run directory: {self.run_dir}")

    def _setup_database(self):
        """建立 SQLite 数据库表"""
        self.conn = sqlite3.connect(self.db_path)
        self.cursor = self.conn.cursor()
        
        # 保存图片的记录表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS motion_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                image_path TEXT NOT NULL,
                diff_value REAL NOT NULL,
                event_group_id INTEGER NOT NULL
            )
        ''')
        
        # 记录所有像素差异的表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS diff_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                diff_value REAL NOT NULL
            )
        ''')
        
        # 记录连续事件组的表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS event_groups (
                group_id INTEGER PRIMARY KEY AUTOINCREMENT,
                start_time TEXT NOT NULL,
                end_time TEXT,
                frame_count INTEGER DEFAULT 0
            )
        ''')
        
        self.conn.commit()
        print("[*] Database setup complete.")

    def run(self):
        camera = RTSPCamera(self.rtsp_url, reconnect_interval=2, buffer_size=1)
        
        avg_background = None
        ema_diff_sum = None  # 用于记录 diff_sum 的指数滑动平均值
        last_process_time = 0
        
        current_event_group_id = None
        is_in_event = False
        event_frame_count = 0
        
        print(f"[*] Connecting to camera: {self.rtsp_url}")
        
        try:
            with camera:
                print("[*] Waiting for stream connection...")
                retry_count = 0
                while not camera.is_opened() and retry_count < 10:
                    time.sleep(1)
                    retry_count += 1
                
                if not camera.is_opened():
                    print("[-] Failed to connect to camera.")
                    return

                print("[+] Camera connected successfully!")
                print(f"[*] Starting motion detection (Threshold: {self.threshold}). Press Ctrl+C to stop.")
                
                while True:
                    current_time = time.time()
                    
                    # 根据设定的时间间隔处理帧
                    if current_time - last_process_time >= self.process_interval:
                        ret, frame = camera.read()
                        
                        if ret:
                            # 直接使用彩色图进行计算，避免转换为灰度图带来的信息丢失
                            processed_frame = frame.copy()
                            # 可以选择应用高斯模糊减少噪点
                            processed_frame = cv2.GaussianBlur(processed_frame, (self.blur_kernel_size, self.blur_kernel_size), 0)
                            
                            # 屏蔽左上角时间戳区域 (40行, 350列)，不参与差异计算
                            processed_frame[0:40, 0:350] = 0
                            
                            timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                            
                            if avg_background is None:
                                # 初始化背景模型（需要转为浮点型以保证计算精度）
                                avg_background = processed_frame.copy().astype("float")
                                last_process_time = current_time
                                continue
                                
                            # 将背景模型转回 8 位无符号整型以便于计算差分
                            background_8u = cv2.convertScaleAbs(avg_background)
                            
                            # 计算当前帧与背景模型的绝对差值 (RGB三通道)
                            frame_diff = cv2.absdiff(background_8u, processed_frame)
                            
                            # 过滤微小噪点：对差异图进行二值化
                            _, thresh_diff = cv2.threshold(frame_diff, self.diff_noise_threshold, 255, cv2.THRESH_BINARY)
                            
                            # 使用开闭运算过滤掉很小的散点噪点
                            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (self.morph_kernel_size, self.morph_kernel_size))
                            thresh_diff = cv2.morphologyEx(thresh_diff, cv2.MORPH_OPEN, kernel)
                            thresh_diff = cv2.morphologyEx(thresh_diff, cv2.MORPH_CLOSE, kernel)
                            
                            # 生成用于计算总和以及绘制的2D二值掩码 (只要任一通道有差异即保留)
                            gray_mask = cv2.cvtColor(thresh_diff, cv2.COLOR_BGR2GRAY)
                            _, binary_mask = cv2.threshold(gray_mask, 0, 255, cv2.THRESH_BINARY)
                            
                            # 计算对应二值化掩码区域内的真实差异总和
                            current_diff_sum = np.sum(frame_diff[binary_mask > 0])
                            
                            # 对 diff_sum 进行指数滑动平均滤波
                            if ema_diff_sum is None:
                                ema_diff_sum = current_diff_sum
                            else:
                                ema_diff_sum = self.diff_ema_alpha * current_diff_sum + (1 - self.diff_ema_alpha) * ema_diff_sum
                            
                            diff_sum = ema_diff_sum
                            
                            # 如果差异大于 bg_skip_update_threshold_mult 倍阈值，说明有显著运动物体，为了防止背景被“污染”，不将其更新进背景模型
                            # 但是如果 binary_mask 面积占比大于 bg_update_area_ratio 认为是切换拍摄模式了，更新背景模型
                            if diff_sum <= self.threshold * self.bg_skip_update_threshold_mult or np.count_nonzero(binary_mask) > processed_frame.shape[0] * processed_frame.shape[1] * self.bg_update_area_ratio:
                                # 更新背景模型: cv2.accumulateWeighted
                                cv2.accumulateWeighted(processed_frame, avg_background, self.bg_update_alpha)
                            else:
                                print(f"[{timestamp_str}] Diff ({diff_sum:.2f}) > 2x Threshold. Skipping background update.")
                            
                            # 记录所有的 diff 值
                            self.cursor.execute(
                                "INSERT INTO diff_logs (timestamp, diff_value) VALUES (?, ?)",
                                (timestamp_str, float(diff_sum))
                            )
                                
                            if diff_sum > self.threshold:
                                print(f"[{timestamp_str}] Motion detected! Diff: {diff_sum:.2f} > {self.threshold}")
                                
                                # 如果当前不在事件中，开启一个新的事件组
                                if not is_in_event:
                                    self.cursor.execute(
                                        "INSERT INTO event_groups (start_time) VALUES (?)",
                                        (timestamp_str,)
                                    )
                                    current_event_group_id = self.cursor.lastrowid
                                    is_in_event = True
                                    event_frame_count = 0
                                    print(f"  --> Started new event group: #{current_event_group_id}")
                                
                                # 绘制半透明的红色掩膜层
                                overlay = frame.copy()
                                overlay[binary_mask > 0] = [0, 0, 255]  # 在运动区域涂上红色 (BGR格式)
                                alpha_blend = 0.2
                                frame_with_mask = cv2.addWeighted(overlay, alpha_blend, frame, 1 - alpha_blend, 0)
                                
                                # 保存图片
                                filename = f"motion_{int(current_time*1000)}.jpg"
                                filepath = os.path.join(self.output_dir, filename)
                                cv2.imwrite(filepath, frame_with_mask)
                                
                                # 记录保存的图片
                                self.cursor.execute(
                                    "INSERT INTO motion_events (timestamp, image_path, diff_value, event_group_id) VALUES (?, ?, ?, ?)",
                                    (timestamp_str, filepath, float(diff_sum), current_event_group_id)
                                )
                                
                                event_frame_count += 1
                                
                            else:
                                # 如果当前在事件中，且本次低于阈值，则结束事件组
                                if is_in_event:
                                    self.cursor.execute(
                                        "UPDATE event_groups SET end_time = ?, frame_count = ? WHERE group_id = ?",
                                        (timestamp_str, event_frame_count, current_event_group_id)
                                    )
                                    is_in_event = False
                                    print(f"  --> Ended event group: #{current_event_group_id}, Frames captured: {event_frame_count}")
                                    
                                    # 打印统计信息
                                    self.cursor.execute("SELECT COUNT(*) FROM event_groups")
                                    total_events = self.cursor.fetchone()[0]
                                    print(f"[*] Total continuous motion events so far: {total_events}")
                            self.conn.commit()
                        
                        last_process_time = current_time
                        
                    time.sleep(0.05)

        except KeyboardInterrupt:
            print("\n[*] Stopped by user.")
            
            # 处理退出时还处于事件组中的情况
            if is_in_event:
                timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                self.cursor.execute(
                    "UPDATE event_groups SET end_time = ?, frame_count = ? WHERE group_id = ?",
                    (timestamp_str, event_frame_count, current_event_group_id)
                )
                self.conn.commit()
                
        except Exception as e:
            print(f"\n[-] Error: {e}")
        finally:
            self._print_final_stats()
            self.conn.close()
            print("[*] Database connection closed.")

    def _print_final_stats(self):
        try:
            self.cursor.execute("SELECT COUNT(*) FROM event_groups")
            total_events = self.cursor.fetchone()[0]
            
            self.cursor.execute("SELECT COUNT(*) FROM motion_events")
            total_frames = self.cursor.fetchone()[0]
            
            print("\n" + "="*40)
            print("FINAL STATISTICS:")
            print(f"Total continuous motion events: {total_events}")
            print(f"Total frames saved: {total_frames}")
            print("="*40 + "\n")
        except:
            pass

if __name__ == "__main__":
    RTSP_URL = "rtsp://admin:admin123@192.168.18.117:554/live/ch00_0"
    
    # 阈值需要根据实际画面分辨率和环境调整，这里给一个大致的初始值
    # 假设 1280x720 图像，如果 1% 的像素发生 50 的灰度变化，差异值约为 1280*720*0.01*50 = 460800
    THRESHOLD = 10000000
    
    detector = MotionDetector(
        rtsp_url=RTSP_URL,
        base_dir="motion",
        threshold=THRESHOLD,
        process_interval=0.5,
        diff_ema_alpha=0.35,
        blur_kernel_size=3,
        diff_noise_threshold=7,
        morph_kernel_size=17,
        bg_update_alpha=0.05,
        bg_skip_update_threshold_mult=1000,
        bg_update_area_ratio=0.5
    )
    detector.run()