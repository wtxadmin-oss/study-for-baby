# study-for-baby

儿童英语互动课堂。当前开发从《My Toys》S04 “Show me the ball.” 开始。

## Git 分支

- `upstreammain`：保留已对齐的上游基线；目前没有独立上游，先从初始提交建立。
- `main`：稳定主线，验证通过后再合并。
- `dev`：日常开发和集成，首版代码放这里。
- `fixed/<简短描述>`：从对应目标分支切出的修复分支，例如 `fixed/camera-timeout`。没有修复任务时不创建空分支。

## 架构与课程闭环

```text
React 教研端 → FastAPI 预览 / 演练 / 发布 ─┐
                                          ├─ 共用课堂状态机
React 手机端 → FastAPI 开课 / 事件 / 恢复 ─┘
                         ↓
                 PostgreSQL 版本、会话、事件

图片、英语音频、识别模型由前端同源提供；图像帧留在浏览器。
```

- 前后端分离，浏览器只调用同源 `/api`。一个 FastAPI 服务按模块组织，不拆微服务。
- 教研使用 `/?mode=studio`。加载模板后修改标题、台词、图卡素材和答案，生成预览。演练用正式课堂同一个规则函数，不创建正式会话或学习记录。修改草稿会使当前预览失效；确认发布只接受该预览的快照，已发布版本发生变化时返回 409，不覆盖。
- My Toys 可用单步或完整课；启动时的已有版本不变。My Colors 是独立的图片课模板，默认未发布，通过工作台确认发布后才进课堂列表。生成新素材或活动类型仍是开发工作，不提供任意流程编排。
- 已发布课程不覆盖；旧会话继续绑定原版本，只有新学员拿到新版本。服务端按快照校验活动和答案；正式返回不包含正确选项 ID。相同事件 ID 与相同内容重复发送不会重复记录；同 ID 不同内容会拒绝。
- 新课堂恢复绑定发起浏览器的 HttpOnly cookie（持续 24 小时，不支持跨设备）。旧版本已经签发的会话仍可用原 ID 恢复至过期。网络失败可重试同一课堂；刷新只恢复已经提交到数据库的进度，不会假装未送达的点击已保存。
- 「镜头不清、无摄像头、超时、其他物体、图片答对」是不同证据；不推断听懂或长期掌握。不记录学员姓名，不上传画面和录音。

### 开发环境验收

1. 教研选择 My Toys 完整课，分别模拟球、其他物体、无摄像头和超时。演练不改变版本，也不增加正式会话/事件数。确认发布同一草稿后，正式规则应与演练一致。
2. 教研单独发布 My Colors：找红色圆形，再找另一边的红色方形。发布一个修改了答案的新版，旧 Colors 仍用旧答案，新 Colors 用新答案；My Toys 版本与行为不受影响。
3. 在独立测试数据库验证重启和断网：答题请求送达前失败，重载保留原活动且没有答题行；服务端提交后响应丢失，重载恢复下一活动且仅有一条答题行。
4. 托管的静态手机试玩与这里的真实后端不同，不连接本机数据库。本项目当前只适合本机或受控开发预览。正式多人部署仍需人员认证、数据保留与删除策略、HTTPS 及目标设备验收；不要直接公开本机数据库或教研入口。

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

摄像头需要 HTTPS 或 localhost、且需要手动授权；移动端优先后置镜头。只有点击后才开启，不申请麦克风。构建或开发启动时从已锁定的 npm 依赖复制 WASM，并准备固定版本的检测模型；课中从同一站点加载这些文件。离线构建可用 `STUDY_DETECTOR_MODEL_FILE` 提供相同模型，必须通过固定摘要校验。`STUDY_REQUIRE_VISION=1` 可在视觉资源准备失败时阻止构建；否则图卡回退仍可用。受控环境可通过 `VITE_DETECTOR_MODEL_URL` 和 `VITE_VISION_WASM_URL` 指向自管同源资产。原 My Toys V2 保持只用球做实物确认的规则；新建快照也可以记录稳定识别的部分其他物体。不确定、权限拒绝、超时或模型不可用时不声称实物找对。

`frontend/public/audio/` 含六条本地合成的短台词（FFmpeg / Flite）。台词和音频 ID 必须精确匹配。更新台词时清除不匹配的录音，改用可用的本机英语语音或文字；修改音频或图卡需要新的资源 ID，不能覆盖旧版所引用的资源。托管走 HTTPS 时，按部署方式传递受信协议或设 `STUDY_SECURE_COOKIE=1`。

### 从模板复制新课、加一道听音题

教研工作台选一门图卡课（例如 My Colors），点「复制为新课程」，写独立标识（如 `colors-listening`），编辑标题、素材和选项。生成预览、演练并确认后才发布为新课 V1；草稿留在此页，刷新教研页面不会恢复未发布草稿。每门课分别发布和版本化，不改模板原课。没有上传素材或新增相机模板的功能。

勾选「启用听音选图」后，可从已打包的台词挑一条；选项应能明确匹配这条台词。听力题放在示范前，正式课不显示台词，音频播放到结尾才开放选图。播放失败时可重播或跳过；跳过单独记为未验证，不算答错。记录来自浏览器报告的播放完成和本次选图，不能证明音量、实际注意力或长期掌握。普通活动的文字辅助不变；听力题可跳过继续。

部署验收必须使用独立的远程测试数据库和 HTTPS，不能公开本机 E 盘数据库。静态试玩不连后台；多人试课或跨设备结果是单独的上线范围，需先接入人员认证及记录归属、权限和保留策略。
