# study-for-baby

儿童英语互动课堂。当前开发从《My Toys》S04 “Show me the ball.” 开始。

## Git 分支

- `upstreammain`：保留已对齐的上游基线；目前没有独立上游，先从初始提交建立。
- `main`：稳定主线，验证通过后再合并。
- `dev`：日常开发和集成，首版代码放这里。
- `fixed/<简短描述>`：从对应目标分支切出的修复分支，例如 `fixed/camera-timeout`。没有修复任务时不创建空分支。

## S04 教学闭环

- `frontend/` 是 React，`backend/` 是 FastAPI。前端只通过同源 `/api` 调用后端，(localhost) 两个进程分别启动。
- 后端只使用 PostgreSQL。旧课堂固定在创建时的发布版本；发布新台词不覆盖旧版本。学习结果和事件保存在数据库。可在 24 小时内按同一会话恢复；不记录学员姓名，不上传画面和录音。
- 教研工作台 `/?mode=studio`：输入本机教研密钥，读取当前正式版，改台词、预览，再确认发布。预览不写数据库。前一个版本已被其他人发布时，需要重新读取再预览，不会盲目覆盖。
- **只用于本机或受控开发预览**：教研密钥不是正式人员认证。公开手机摄像头测试站不接入这个库；生产开放前还需要登录、授权、数据保留策略和部署验收。

### 在教研工作台启用《My Toys》完整小课

1. 打开「教研工作台」，读取当前正式版。
2. 将「课堂流程」从「单步」切成「完整小课」，预览再确认发布。升级数据库不会替你发布，也不会改掉旧课程。
3. 新开课堂进入示范（黑白足球）、听指令找实物球、认一张新图（红色游戏球与蓝色卡车）。没用摄像头或没识别到球时可先补做图片题，再进入新图题。
4. 课堂回顾分别列出实物找球、图片补做、换图再认。镜头未核实不是答错；换图表现只代表本次练习，不代表长期掌握。

旧课堂仍用自己绑定的流程和台词。若想让新课堂恢复单步，在教研端重新发布「单步」版本，不回滚数据表。公开手机摄像头站只用于单项试玩。

### Windows 本机（不用 Docker）

先确认本机 PostgreSQL 正常运行；项目实例为 `127.0.0.1:15432`，库名 `study_for_baby`。如果 Windows 重启后它没启动，用项目实例的 `pg_ctl`：

```powershell
& 'E:\study-for-baby-postgres\pgsql\bin\pg_ctl.exe' -D 'E:\study-for-baby-postgres\data' -l 'E:\study-for-baby-postgres\postgresql.log' -w start
```

后端（从仓库根目录，首次创建虚拟环境使用已安装的 `uv`）：

```powershell
uv venv --python 3.12 backend/.venv
uv pip install --python .\backend\.venv\Scripts\python.exe -r backend/requirements.txt
.\scripts\start-local.ps1
```

脚本使用当前 Windows 账号的 DPAPI 凭据，首次运行建立教研密钥，不把密码或密钥写进 Git。需要输入教研密钥时，可在**自己的本机终端**执行 `.\scripts\start-local.ps1 -ShowEditorKey`，不要把结果发到聊天或日志。数据目录和凭据不属于仓库。

前端（另开一个终端）：

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

打开 `http://localhost:5173`，点「教研工作台」。如果脚本使用其他 API 端口，给 Vite 进程设置 `STUDY_API_TARGET`；开发代理默认使用 `http://127.0.0.1:8000`。若终端不允许执行脚本，请遵循该设备的 PowerShell 策略，不需要关闭系统策略。

### 其他环境与验证

在后端进程设置 `STUDY_DATABASE_URL`，或设置 PostgreSQL 标准的 `PGHOST`、`PGPORT`、`PGDATABASE`、`PGUSER`、`PGPASSWORD`。教研端另需配置随机的 `STUDY_EDITOR_KEY`（至少 24 字符），否则教研关闭。运行 `python -m migrate` 后，用 `python -m uvicorn main:app --host 127.0.0.1 --port 8000` 启动。迁移可重复执行，不会把当前版本重置为 V1。

后端测试：安装 `backend/requirements-test.txt`，设置 `STUDY_TEST_DATABASE_URL` 指向**测试库**后执行 `python -m pytest -q`。测试用随机临时 schema，不修改正式 schema。前端：`npm ci && npm run build`。

摄像头需要 HTTPS 或 localhost、且需要手动授权；移动端优先后置镜头。只有点击后才开启，不申请麦克风。默认加载官方固定版本的模型和 WASM，可用 `VITE_DETECTOR_MODEL_URL` 和 `VITE_VISION_WASM_URL` 改为同源静态资源。模型只检测 `sports ball`；权限拒绝、超时或模型不可用则切换图片，并与实物结果分开记录。
