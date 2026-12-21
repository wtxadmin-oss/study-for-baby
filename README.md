# study-for-baby

儿童英语互动课堂。当前开发从《My Toys》S04 “Show me the ball.” 开始。

## Git 分支

- `upstreammain`：保留已对齐的上游基线；目前没有独立上游，先从初始提交建立。
- `main`：稳定主线，验证通过后再合并。
- `dev`：日常开发和集成，首版代码放这里。
- `fixed/<简短描述>`：从对应目标分支切出的修复分支，例如 `fixed/camera-timeout`。没有修复任务时不创建空分支。

## 当前可运行的内容

`frontend/` 与 `backend/` 独立运行、独立构建。当前原型用开发代理把浏览器的 `/api` 交给 FastAPI，不在 React 里写教学判分。课堂包含英语提示、球的浏览器本地识别、图片兜底、当前页面刷新恢复。**仅用于本机/合成数据演示**：无账号和生产权限，进度存于单进程内存，重启后丢失，一小时过期；不要公开部署或录入儿童个人数据。

### 本地启动（两个终端，Node.js 24 + Python 3.12）

后端（Windows PowerShell）：

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

macOS/Linux 把 `py -3.12` 换成 `python3`，把 `.\.venv\Scripts\python.exe` 换成 `.venv/bin/python`。

前端（另开终端，从仓库根目录；如果 PowerShell 限制 npm.ps1，在 Windows 用 npm.cmd）：

```sh
cd frontend
npm ci
npm run dev
```

打开终端给出的 `http://localhost:5173`。后端文档：`http://127.0.0.1:8000/docs`。两端可独立测试：后端 `python -m pytest -q`（虚拟环境中），前端 `npm run build`。

### 摄像头与边界

- 只有用户点击后才申请摄像头，不申请麦克风；原始画面只进本地检测器。默认从公开 CDN 加载版本固定的模型与 WASM，不向其发送画面。可用 `VITE_DETECTOR_MODEL_URL`、`VITE_VISION_WASM_URL` 指到自行托管的资源；给真实家庭试用前需完成同源资产和隐私审查。
- 现场试验只检测模型标签 `sports ball`。连续 3 帧 >= 0.65 才记录实物识别，阈值是原型值，未校准。不要把通用汽车识别当作玩具车识别。超时、设备或模型不可用时切到图片；图片得分与实物证据分开。无法播放本机英文语音时保留文本。
- 先在 Windows Chrome/Edge 用成人和实物验收：举球、举错/遮挡不误判、拒绝授权可继续、离开摄像头步骤后摄像头释放。实时语音、教研编辑/发布、PostgreSQL、家长端和正式部署不在这次提交。
