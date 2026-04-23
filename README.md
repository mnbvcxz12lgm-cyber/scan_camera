# Scan Camera

IoT 摄像头安全扫描与运动检测框架。支持多协议端口扫描、RTSP 弱口令探测、实时视频流捕获、运动检测告警，并提供 Web 可视化仪表盘。

## 工作流程

```
scanner.py          扫描目标设备开放端口和服务  →  scan_report_<ip>.json
     │
     ▼
rtsp_grabber.py     探测 RTSP 弱口令           →  有效的 RTSP URL + 截图
     │
     ▼
motion_detector.py  实时运动检测                →  motion/<timestamp>/ (截图 + SQLite)
     │
     ▼
app.py              Web 仪表盘                  →  http://localhost:8001
```

各模块独立运行，通过文件系统（JSON、JPG、SQLite）传递数据。

## 项目结构

```
scan_camera/
├── config.py              # 集中配置（目标 IP、端口、阈值等）
├── scanner.py             # 多协议扫描（HTTP/HTTPS/RTSP/自定义端口）
├── rtsp_grabber.py        # RTSP 弱口令探测
├── camera_loader.py       # 多线程 RTSP 流捕获类
├── motion_detector.py     # 基于背景差分的运动检测
├── app.py                 # FastAPI Web 仪表盘
├── test_camera_loader.py  # 摄像头连通性测试脚本
├── templates/
│   └── index.html         # 仪表盘前端模板
├── tests/
│   ├── conftest.py        # 测试 fixtures
│   ├── test_config.py     # 配置模块测试
│   ├── test_scanner.py    # 扫描器测试
│   └── test_app.py        # API 端点测试
├── requirements.txt
└── CLAUDE.md
```

## 安装

```bash
# 创建 conda 环境（Python >= 3.10）
conda create -n camera_scan python=3.10 -y
conda activate camera_scan

# 安装依赖
pip install -r requirements.txt
```

**依赖：** opencv-python, numpy, requests, urllib3, fastapi, uvicorn, pytest, httpx

## 配置

所有配置集中在 `config.py`，包含四组参数：

| 配置类 | 说明 | 关键字段 |
|--------|------|----------|
| `ScanConfig` | 扫描目标 | `target`, `http_ports`, `rtsp_port`, `custom_ports` |
| `RTSPConfig` | RTSP 探测 | `default_paths`, `usernames`, `passwords` |
| `MotionConfig` | 运动检测 | `threshold`, `process_interval`, 各种算法参数 |
| `DashboardConfig` | 仪表盘 | `host`, `port`, `refresh_interval_ms`, `image_limit` |

扫描目标 IP 支持环境变量覆盖：

```bash
SCAN_TARGET=192.168.1.100 python scanner.py
```

## 使用

### 1. 扫描目标设备

```bash
python scanner.py
```

对 `config.py` 中指定的目标执行多协议扫描，输出 `scan_report_<ip>.json`。

### 2. 探测 RTSP 弱口令

```bash
python rtsp_grabber.py --target 192.168.18.108 --port 554
```

尝试无认证、已知凭证、字典爆破，发现有效流后截取一帧验证。

### 3. 运动检测

修改 `motion_detector.py` 中的 `RTSP_URL` 后运行：

```bash
python motion_detector.py
```

结果保存在 `motion/<timestamp>/` 目录下：
- `motion_frames/` — 红色掩膜标注的运动截图
- `motion_log_<timestamp>.db` — SQLite 数据库

**SQLite 表结构：**

| 表名 | 说明 |
|------|------|
| `diff_logs` | 每帧差异值与时间戳 |
| `motion_events` | 保存的运动截图记录（路径、diff 值、事件组 ID） |
| `event_groups` | 连续运动事件组（起止时间、帧数） |

### 4. 启动 Web 仪表盘

```bash
python app.py
```

访问 http://localhost:8001，功能包括：
- 自动加载最新一次运动检测数据，每 5 秒刷新
- ECharts 差异曲线图，红色区域标记运动事件区间
- 运动截图画廊（最近 50 张）
- 下拉切换历史运行批次

## 运动检测参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `threshold` | 1000000 | 运动判定阈值（像素差异总和） |
| `process_interval` | 0.5s | 帧处理间隔 |
| `diff_ema_alpha` | 0.35 | 差异值指数滑动平均系数 |
| `blur_kernel_size` | 3 | 高斯模糊核大小 |
| `diff_noise_threshold` | 7 | 二值化去噪阈值 |
| `morph_kernel_size` | 15 | 形态学开闭运算核大小 |
| `bg_update_alpha` | 0.06 | 背景模型更新权重 |
| `bg_skip_update_threshold_mult` | 4.0 | 超过阈值倍数时跳过背景更新（防止运动物体污染背景） |
| `bg_update_area_ratio` | 0.5 | 运动区域面积占比超过此值时强制更新背景（应对拍摄模式切换） |
| `mask_rows` / `mask_cols` | 40 / 350 | 左上角时间戳遮罩区域 |

## 运行测试

```bash
pytest tests/ -v
```

测试覆盖配置加载、扫描器数据结构、API 端点（空数据 / 有数据 / 指定运行 / 404），共 16 个用例。
