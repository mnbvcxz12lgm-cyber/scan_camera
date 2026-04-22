import cv2
import time
import os
import shutil
from camera_loader import RTSPCamera


def test_camera_capture(camera_ip="192.168.18.117"):
    # 使用之前探测到的有效 URL
    RTSP_URL = f"rtsp://admin:admin123@{camera_ip}:554/live/ch00_0"
    OUTPUT_DIR = f"captured_frames_{camera_ip}"
    
    # 确保输出目录存在
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)
        print(f"[*] Created output directory: {OUTPUT_DIR}")
    else:
        # 清理旧文件
        shutil.rmtree(OUTPUT_DIR)
        os.makedirs(OUTPUT_DIR)
        print(f"[*] Cleaned output directory: {OUTPUT_DIR}")

    print(f"[*] Connecting to camera: {RTSP_URL}")
    
    # 初始化相机
    # 注意：这里 reconnect_interval 设置为 2 秒，以便更快重试
    # buffer_size 设置为 1，确保获取最新帧
    camera = RTSPCamera(RTSP_URL, reconnect_interval=2, buffer_size=1)
    
    try:
        # 启动后台采集线程
        with camera:
            # 等待连接建立
            print("[*] Waiting for stream connection...")
            retry_count = 0
            while not camera.is_opened() and retry_count < 10:
                time.sleep(1)
                retry_count += 1
                print(f"[*] Connecting... ({retry_count}/10)")
            
            if not camera.is_opened():
                print("[-] Failed to connect to camera.")
                return

            print("[+] Camera connected successfully!")
            print("[*] Starting capture loop for 10 seconds...")
            
            start_time = time.time()
            last_save_time = 0
            frames_saved = 0
            
            # 运行 10 秒钟
            while time.time() - start_time < 100:
                current_time = time.time()
                
                # 每秒保存一帧
                if current_time - last_save_time >= 1.0:
                    ret, frame = camera.read()
                    
                    if ret:
                        # 生成文件名
                        filename = os.path.join(OUTPUT_DIR, f"frame_{int(current_time)}.jpg")
                        cv2.imwrite(filename, frame)
                        
                        frames_saved += 1
                        last_save_time = current_time
                        
                        # 打印状态
                        h, w = frame.shape[:2]
                        print(f"[+] Saved frame {frames_saved}: {filename} ({w}x{h}) | FPS: {camera.fps:.2f}")
                    else:
                        print("[!] Frame not ready yet...")
                
                # 短暂休眠避免空转
                time.sleep(0.01)
                
            print("\n[+] Test completed.")
            print(f"[*] Total frames saved: {frames_saved}")
            print(f"[*] Files are located in: {os.path.abspath(OUTPUT_DIR)}")

    except Exception as e:
        print(f"[-] Error during test: {e}")

if __name__ == "__main__":
    test_camera_capture(camera_ip="192.168.18.117")
