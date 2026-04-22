# Scan Camera

IoT 摄像头安全扫描与运动检测框架。支持多协议端口扫描、RTSP 弱口令探测、实时视频流捕获、运动检测告警，并提供 Web 可视化仪表盘。

## 工作流程

```
scanner.py  ──扫描目标设备开放端口和服务──►  发现 RTSP/HTTP 等服务
     │
     ▼
rtsp_grabber.py  ──探测 RTSP 弱口令──►  获取有效的 RTSP URL
     │
     ▼
motion_detector.py  ──实时运动检测──►  motion/<timestamp>/ 保存检测结果和截图
     │
     ▼
app.py  ──Web 仪表盘──►  http://localhost:8001 查看统计、曲线和异常截图
```

## 模块说明

| 文件 | 说明 |
|------|------|
| `scanner.py` | 多协议扫描框架，支持 HTTP/HTTPS (80/443)、RTSP (554)、自定义端口 (8899/9898) |
| `rtsp_grabber.py` | RTSP 弱口令探测，验证凭证并截取视频帧 |
| `camera_loader.py` | 多线程 RTSP 流捕获类，后台线程持续读取最新帧，支持自动重连 |
| `motion_detector.py` | 基于背景差分的运动检测，记录到 SQLite，保存标注截图 |
| `app.py` | FastAPI Web 仪表盘，展示运动数据统计、差异曲线 (ECharts) 和异常截图画廊 |
| `test_camera_loader.py` | 摄像头连通性和帧捕获测试脚本 |

## 安装

```bash
pip install -r requirements.txt
```

## 使用

### 1. 扫描目标设备

修改 `scanner.py` 中的 `TARGET` IP 后运行：

```bash
python scanner.py
```

输出 JSON 格式的扫描报告 (`scan_report_<ip>.json`)。

### 2. 探测 RTSP 弱口令

```bash
python rtsp_grabber.py --target 192.168.18.108 --port 554
```

### 3. 运动检测

修改 `motion_detector.py` 中的 `RTSP_URL` 和参数后运行：

```bash
python motion_detector.py
```

检测结果保存在 `motion/<timestamp>/` 目录下，包含：
- `motion_frames/` — 运动标注截图
- `motion_log_<timestamp>.db` — SQLite 数据库 (diff_logs, motion_events, event_groups)

### 4. 启动 Web 仪表盘

```bash
python app.py
```

访问 http://localhost:8001，仪表盘自动加载最新的运动检测数据库，每 5 秒刷新。

## 运动检测参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `threshold` | 10000000 | 运动判定阈值 (像素差异总和) |
| `process_interval` | 0.5s | 帧处理间隔 |
| `diff_ema_alpha` | 0.35 | 差异值的指数滑动平均系数 |
| `bg_update_alpha` | 0.05 | 背景模型更新权重 |
| `bg_skip_update_threshold_mult` | 1000 | 显著运动时跳过背景更新的倍数 |
| `morph_kernel_size` | 17 | 形态学去噪核大小 |

## 依赖

- Python 3.x
- opencv-python, numpy, requests, urllib3, fastapi, uvicorn
