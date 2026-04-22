from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
import sqlite3
import json
import os

app = FastAPI()

# 挂载基础 motion 文件夹以提供不同运行批次的图片服务
os.makedirs("motion", exist_ok=True)
app.mount("/motion", StaticFiles(directory="motion"), name="motion")

def get_latest_run_dir():
    base_dir = "motion"
    if not os.path.exists(base_dir):
        return None
    
    # 获取所有的子目录（即运行批次的时间戳目录）
    subdirs = [d for d in os.listdir(base_dir) if os.path.isdir(os.path.join(base_dir, d))]
    if not subdirs:
        return None
        
    # 按名称（时间戳）降序排序，取最新的
    subdirs.sort(reverse=True)
    return os.path.join(base_dir, subdirs[0])

def get_db_path():
    latest_dir = get_latest_run_dir()
    if not latest_dir:
        return None
        
    # 在最新目录下查找 .db 文件
    files = [f for f in os.listdir(latest_dir) if f.endswith(".db")]
    if not files:
        return None
    
    return os.path.join(latest_dir, files[0])

@app.get("/api/data")
def get_data():
    db_path = get_db_path()
    if not db_path or not os.path.exists(db_path):
        return {"error": "Database not found. Please run motion_detector.py first."}
        
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # 1. 获取基础统计
        cursor.execute("SELECT COUNT(*) FROM event_groups")
        total_events = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM motion_events")
        total_frames = cursor.fetchone()[0]
        
        # 2. 获取所有的 diff 日志用于画图
        cursor.execute("SELECT timestamp, diff_value FROM diff_logs ORDER BY id")
        diff_logs = [{"time": row[0], "value": row[1]} for row in cursor.fetchall()]
        
        # 3. 获取事件组（异常事件），并在曲线上标记
        cursor.execute("SELECT group_id, start_time, end_time, frame_count FROM event_groups")
        event_groups = [
            {
                "id": row[0], 
                "start": row[1], 
                "end": row[2] if row[2] else row[1], 
                "frames": row[3]
            } 
            for row in cursor.fetchall()
        ]
        
        # 4. 获取一些具体的异常图片记录用于展示
        cursor.execute("SELECT timestamp, image_path, diff_value, event_group_id FROM motion_events ORDER BY id DESC LIMIT 50")
        images = [
            {
                "time": row[0],
                "path": row[1].replace("\\", "/"), # 修复 windows 路径问题以便 web 展示
                "diff": row[2],
                "group_id": row[3]
            }
            for row in cursor.fetchall()
        ]
        
        conn.close()
        
        return {
            "stats": {
                "total_events": total_events,
                "total_frames": total_frames
            },
            "diff_curve": diff_logs,
            "events": event_groups,
            "images": images,
            "db_used": db_path
        }
    except Exception as e:
        return {"error": str(e)}

@app.get("/", response_class=HTMLResponse)
def read_root():
    html_content = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Motion Detection Dashboard</title>
        <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
        <style>
            body { font-family: Arial, sans-serif; margin: 0; padding: 20px; background-color: #f5f7fa; }
            .container { max-width: 1200px; margin: 0 auto; }
            .header { text-align: center; margin-bottom: 30px; }
            .stats-card { display: flex; justify-content: space-around; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); margin-bottom: 20px; }
            .stat-item { text-align: center; }
            .stat-value { font-size: 24px; font-weight: bold; color: #4CAF50; }
            .stat-label { color: #666; font-size: 14px; }
            .chart-container { background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); margin-bottom: 20px; }
            #main-chart { width: 100%; height: 400px; }
            .gallery { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 15px; }
            .img-card { background: white; padding: 10px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
            .img-card img { width: 100%; height: auto; border-radius: 4px; }
            .img-info { margin-top: 10px; font-size: 12px; color: #555; }
            .refresh-btn { display: block; width: 200px; margin: 0 auto 20px; padding: 10px; text-align: center; background: #2196F3; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 16px;}
            .refresh-btn:hover { background: #1976D2; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>Motion Detection Dashboard</h1>
                <p id="db-status">Loading data...</p>
            </div>
            
            <button class="refresh-btn" onclick="fetchData()">Refresh Data</button>

            <div class="stats-card">
                <div class="stat-item">
                    <div class="stat-value" id="stat-events">0</div>
                    <div class="stat-label">Total Anomalous Events</div>
                </div>
                <div class="stat-item">
                    <div class="stat-value" id="stat-frames">0</div>
                    <div class="stat-label">Frames Captured</div>
                </div>
            </div>

            <div class="chart-container">
                <div id="main-chart"></div>
            </div>

            <h2 style="color: #333;">Recent Motion Frames</h2>
            <div class="gallery" id="image-gallery">
                <!-- Images will be injected here -->
            </div>
        </div>

        <script>
            let myChart = echarts.init(document.getElementById('main-chart'));

            async function fetchData() {
                try {
                    const response = await fetch('/api/data');
                    const data = await response.json();

                    if (data.error) {
                        document.getElementById('db-status').innerText = data.error;
                        document.getElementById('db-status').style.color = 'red';
                        return;
                    }

                    document.getElementById('db-status').innerText = 'Using database: ' + data.db_used;
                    document.getElementById('stat-events').innerText = data.stats.total_events;
                    document.getElementById('stat-frames').innerText = data.stats.total_frames;

                    renderChart(data.diff_curve, data.events);
                    renderGallery(data.images);
                } catch (error) {
                    console.error('Error fetching data:', error);
                }
            }

            function renderChart(curveData, events) {
                const times = curveData.map(item => item.time.split(' ')[1]); // Just use time part
                const values = curveData.map(item => item.value);

                // Create mark areas for events
                const markAreas = events.map(ev => {
                    return [
                        { name: `Event #${ev.id}`, xAxis: ev.start.split(' ')[1] },
                        { xAxis: ev.end.split(' ')[1] }
                    ];
                });

                const option = {
                    title: { text: 'Pixel Difference Over Time', left: 'center' },
                    tooltip: { trigger: 'axis' },
                    xAxis: { type: 'category', data: times, boundaryGap: false },
                    yAxis: { type: 'value', name: 'Absolute Diff Sum' },
                    dataZoom: [{ type: 'inside', start: 0, end: 100 }, { start: 0, end: 100 }],
                    series: [
                        {
                            name: 'Difference',
                            type: 'line',
                            data: values,
                            smooth: true,
                            itemStyle: { color: '#2196F3' },
                            areaStyle: {
                                color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                                    { offset: 0, color: 'rgba(33,150,243,0.5)' },
                                    { offset: 1, color: 'rgba(33,150,243,0.1)' }
                                ])
                            },
                            markArea: {
                                itemStyle: { color: 'rgba(255, 173, 177, 0.4)' },
                                data: markAreas
                            },
                            // Add a threshold line (approximate)
                            markLine: {
                                data: [{ yAxis: 10000000, name: 'Threshold' }],
                                lineStyle: { color: 'red', type: 'dashed' }
                            }
                        }
                    ]
                };

                myChart.setOption(option);
            }

            function renderGallery(images) {
                const gallery = document.getElementById('image-gallery');
                gallery.innerHTML = '';

                images.forEach(img => {
                    const card = document.createElement('div');
                    card.className = 'img-card';
                    card.innerHTML = `
                        <img src="/${img.path}" alt="Motion Frame" onerror="this.src='https://via.placeholder.com/250x150?text=Image+Not+Found'">
                        <div class="img-info">
                            <strong>Time:</strong> ${img.time.split(' ')[1]}<br>
                            <strong>Diff:</strong> ${img.diff.toLocaleString(undefined, {maximumFractionDigits: 0})}<br>
                            <strong>Event Group:</strong> #${img.group_id}
                        </div>
                    `;
                    gallery.appendChild(card);
                });
            }

            // Initial fetch
            fetchData();
            
            // Auto refresh every 5 seconds
            setInterval(fetchData, 5000);
            
            // Handle window resize
            window.addEventListener('resize', function() {
                myChart.resize();
            });
        </script>
    </body>
    </html>
    """
    return html_content

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
