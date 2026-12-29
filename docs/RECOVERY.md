# 完整课堂恢复包与独立试点验收（T09）

PostgreSQL 保存课程版本、家长会话、学习证据及所有者关系；它不保存所有文件。不能把 `pg_dump` 成功等同于孩子还能继续阅读。完整恢复包同时保存以下同一时点的五个私有文件树：

| 配置 | 个人 Windows 默认目录 |
|---|---|
| `STUDY_KNOWLEDGE_STORAGE` | `E:\study-for-baby-knowledge\objects` |
| `STUDY_FAMILY_MEDIA_STORAGE` | `E:\study-for-baby-knowledge\family-media` |
| `STUDY_READING_STORAGE` | `E:\study-for-baby-knowledge\open-readers` |
| `STUDY_TTS_STORAGE` | `E:\study-for-baby-knowledge\narration` |
| `STUDY_MATERIAL_STORAGE` | `E:\study-for-baby-knowledge\materials` |

最后一项是教研上传的已审核版本素材，不能与知识文档 `objects` 混淆。`open-readers` 的子目录（包括按版本摘要保留的文件）也会被完整复制。只复制这五棵树，不自动复制 E 根目录、应用源码、`.env`、DPAPI 配置、账号密码、API Key、令牌配置或 PostgreSQL 的运行数据目录。恢复时从独立的安全配置重新提供数据库凭证和管理员/审核员密钥。

**保密：恢复包仍包含私人教材、媒体和数据库中的身份与会话数据，应存储于受保护位置，不能上传到公开 GitHub、站点或公司服务器。** POSIX 上脚本创建 0700 顶层目录；Windows 上必须提前确认父目录 ACL 仅允许授权账户访问。哈希能发现文件损坏或不一致，不是数字签名，不防攻击者同时替换包内容与清单。只恢复自己生成、可信保管的包；PostgreSQL dump 属于可执行数据库恢复输入。

## 1. 创建同一恢复点（E 盘，人工停写）

1. 先停止个人 FastAPI、教研任务、自动备课队列和其他写入者，关闭 DBeaver 对该库的连接；**保留 PostgreSQL 运行**。等待 in-flight 任务结束后停止服务。脚本会拒绝数据库中存在其他会话或文件在复制过程中发生变化的情况，但无法阻止其他程序在两次检查之间写入；`--quiesced` 是操作者确认，而不是自动停服/数据库与文件的原子快照保证。
2. 核对实际运行源码为干净、已提交版本，记录其准确 SHA；五个路径必须正是当前实例实际使用的目录。此前从未使用的根目录可以确认无数据后创建为空目录，不能为了绕过错误将现有资产移走或替换成空目录。如果此前某个课程已引用的文件缺失，脚本会中止并提示类型。数据库对象、教研材料与读本版本按引用哈希校验（私有 PDF 的已上传记录和已发布课程都必须匹配该家庭的摘要路径，同内容的其他家庭副本不可替代；开放读本只接受匹配的历史摘要或匹配的旧固定文件），家长上传校验数据库记录的大小（该表目前没有保存内容哈希），同时对所有现存文件生成独立 SHA-256。语音缓存允许未成功生成的提示没有文件；已缓存的 MP3 则必须全部按哈希复制。
3. 备份父目录先手动创建于个人 E 盘、受保护且不在五个资产树内。使用与源数据库兼容的 `pg_dump` / `pg_restore` / `psql`。凭证从当前仅供本操作使用的进程环境 `PGPASSWORD` 或安全保存的 `PGPASSFILE` 提供，勿上命令行或日志。此脚本连接目标固定为 `127.0.0.1`，不接受连接串、外网服务器或继承的 PG service/hostaddr。

在 `E:\study-for-baby` 项目根目录，用实际运行版本填写 `$revision`，例如（只是本地命令模板，尚未对 E 盘执行）：

```powershell
$py = '.\backend\.venv\Scripts\python.exe'
$pg = 'E:\study-for-baby-postgres\pgsql\bin'
$revision = (git rev-parse HEAD).Trim() # 仅当 HEAD 正是停服前的干净版本
& $py .\scripts\recovery_bundle.py backup `
  --bundle 'E:\study-for-baby-recovery\backup-20261228-01' `
  --assets 'E:\study-for-baby-knowledge' --pg-bin $pg `
  --port 15432 --database study_for_baby --user study_baby `
  --revision $revision --quiesced
# 必须成功后才能标记备份完成；检查目录与清单，无需启动应用。
& $py .\scripts\recovery_bundle.py verify --bundle 'E:\study-for-baby-recovery\backup-20261228-01'
```

包包括 `database.dump`（custom format；无 owner、ACL 重建）、`assets/` 五个完整文件树、`manifest.json`（格式版本、UTC 创建时间、应用 commit SHA、dump 大小/摘要及每个相对路径的大小/摘要）。没有完成清单的目录是不完整备份，不能恢复。脚本不覆盖任何已有包；出错后保留不完整目录以便私下排查，用新目录重试。备份成功也要单独做实际恢复演练。不要把 PostgreSQL 的活动数据目录用复制方式当成可恢复备份。

## 2. 恢复到干净的独立目标，不替换 E 盘正常库

创建一个独立的本地 PostgreSQL 测试实例和干净空库，如 `study_for_baby_restore_20261228`，示例端口 15433（**不是**现有 15432）。恢复只允许名称前缀 `study_for_baby_restore_` 或测试专用 `sfb_restore_`，要求无用户 schema/对象与其他 DB 连接。选一个尚不存在的 E 盘资产目录，不得指向现有 `E:\study-for-baby-knowledge`，也不能在原备份目录内。确认测试实例/账户后：

```powershell
& $py .\scripts\recovery_bundle.py restore `
  --bundle 'E:\study-for-baby-recovery\backup-20261228-01' `
  --assets 'E:\study-for-baby-restore-20261228' --pg-bin $pg `
  --port 15433 --database study_for_baby_restore_20261228 --user study_baby `
  --quiesced
```

先校验输入包，拒绝链接/junction、路径穿越、不完整包及同名输出，再复制校验五个文件树，最后用一个 PostgreSQL 事务恢复并再次核对文件/引用。没有 `--clean`、`--create` 或覆盖原数据库指令。数据库事务不涵盖文件系统；失败后不要启动该恢复目标，留下私有目录并使用新的空目标重新演练，不应假定失败后能原地继续。数据库角色/授权及密钥需要独立重新配置，不从备份包恢复。确认恢复程序使用记录的同一应用版本，在该版本运行通过后再考虑数据库迁移。

以兼容的应用 revision 启动临时 FastAPI 时，明确设置五个 `STUDY_*_STORAGE` 指向新恢复目录、数据库仅指向独立目标；不能直接运行固定为正常 15432/E 盘目录的 `start-local.ps1`。禁止继承公司或正式服务配置；验证步骤关闭模型、搜索和语音等远程调用。检验课堂快照、原书 PDF 渲染、原缓存 MP3、家庭文件和教研素材读取、学习历史与答题幂等性。失败不能用重新拉取出版社文件、生成新配音、删除课程或格式化数据库掩盖。

## 3. 已实现的独立验收（开发环境可复跑）

`tests/test_recovery_bundle.py` 的非数据库测试直接运行；真实恢复测试默认跳过，必须明确标记一个**完全可丢弃**、仅绑定回环地址的临时 PostgreSQL 集群。测试会在该集群创建唯一命名的合成源库、目标库，并为数据库-only 阴性对照删除后重建测试目标。不可指向 E 盘正常实例或任何公司环境。清理该临时集群后才算验收结束。Windows 测试临时目录同样应选择 E 盘。

```bash
# 在独立临时 PostgreSQL 集群中执行，示例值不对应正式实例
SFB_DISPOSABLE_RECOVERY=1 \
SFB_RECOVERY_TEST_PORT=25479 \
SFB_RECOVERY_TEST_USER=sfb_qa \
SFB_RECOVERY_TEST_PG_BIN=/path/to/disposable/pgsql/bin \
python -m pytest -q tests/test_recovery_bundle.py
```

2026-12-28 在独立云开发机的 PostgreSQL 17.12 和项目 Python 依赖上通过 15 项测试（含现有依赖弃用警告）。实际 `pg_dump` / `pg_restore`、FastAPI 入口、PDFium 渲染、缓存 MP3、私有 WAV、教研图片、知识文件、两家庭同摘要私有 PDF（含未发布上传及已发布课堂）及学习证据均参与测试。合成原书 PDF 为人工构造的空白页，用受控教学文本夹具生成课程；真实绘本内容和语音供应商未调用。数据库-only 对照可恢复课程进度和证据，但无法提取离线原页、缓存语音与文件；完整包恢复原始页图摘要、缓存 MP3/私有文件/教研图片字节，重发既有答题事件仍只有一条，另一个家庭无权读取。测试也确认源库活跃连接、跨家庭同摘要但所属路径缺失、缺失引用、损坏/额外文件、路径穿越、symlink、已有目录和非空库拒绝。

这证明了当前**合成数据**恢复链路，不表示 E 盘现有个人资产已备份、手机真机通过或公共 HTTPS 服务已部署。

## 4. 独立云试点验收边界

- 真实部署在独立个人租户/服务器，React 静态构建经同一个 HTTPS 入口调用 FastAPI，独立 PostgreSQL 不开放公网端口，五个资产根持久化独立存储。使用单向、受保护的可信备份导入方案；此脚本只连接同机回环 PostgreSQL，不负责向网络上传备份。
- 配置密钥由试点平台秘密管理，Token Plan 私人原型令牌不能用于公开试点，也不能放进镜像、页面或公开仓库。真实外部模型或 ASR/TTS 服务必须另行授权和验收。
- 公网试点上线前验证真实 HTTPS 下家长隔离、教材私有访问、原版本锁定、离线恢复、反向代理请求大小/限流、麦克风/摄像头/音频授权和真机体验；成人合成账户验收不强制真实孩子参与。移除测试入口、默认密钥、合成任务配置；先小范围授权使用，不把静态手机演示当成完整生产链路。

## 5. 旧版到新版、独立回滚演练（2026-12-29）

此前 E 盘最后核实的源码为 `8135318a6c7894ebf29a01b6e0bb988a28763bd1`（tree `cc4c67e1a2cad72ec44c0b79172986a6fab28b6e`），旧合成库迁移到 022。当前代码基线 `7ecd799d564ef0871e2c9c1e6fd7c7743e5e10ce`（tree `3fcff92b5d8758ddf6cdc7f24dc9178345ce578e`）包含 023/024。不能用“当前版本备份再恢复到当前版本”替代不同应用版本之间的升级演练。

`tests/rehearse_release_upgrade.py` 在**独立、可丢弃、回环 PostgreSQL 18 集群**中执行以下三条路径，创建唯一名称的三份合成数据库和五根文件目录，不接触本机 E 盘或公司服务器：

1. 精确旧源码通过原 API 建立私有原书、媒体、知识文件、已审核图片、语音缓存，保存一节已完成课、一节已答题但中断的课和一个已开始的未完成复习；旧版备份程序创建五根和数据库的同一恢复包。
2. 新代码恢复到新空库和新文件根，核对旧迁移账本与各持久化业务表内容摘要，再运行 023/024 并重跑迁移验证幂等。经正常家长入口恢复旧课、回看原页（含真实 390px React 浏览器刷新与原页图片加载），验证已提交事件 ID 重放不重复计分，旧复习可完成。最后另开一个新的配套练习册课堂验证新功能。
3. 从**未修改的原始恢复包**再次恢复至独立第三份空库和文件根，使用旧应用停留在 022，重复家长恢复、原始字节、答题幂等和复习完成检查。这不是把旧 App 指向已升到 024 的库，也不会覆盖升级目标。

复跑（在独立 Linux 开发机，远离正式 PostgreSQL；先构建当前前端、确保 Python 依赖和 Chromium 可用）：

```bash
# 必须核对下方 tree 与上面的旧版 tree 一致；如果没有该 Git 对象，
# 先获取项目自己历史中的精确旧 revision，不用主分支替代。
git rev-parse '8135318a6c7894ebf29a01b6e0bb988a28763bd1^{tree}'
old="$(mktemp -d)"
git archive 8135318a6c7894ebf29a01b6e0bb988a28763bd1 | tar -xf - -C "$old"
(cd frontend && npm run build)
SFB_DISPOSABLE_UPGRADE=1 \
SFB_UPGRADE_OLD_ROOT="$old" \
SFB_UPGRADE_PORT=25479 \
SFB_UPGRADE_USER=sfb_qa \
SFB_UPGRADE_PG_BIN=/path/to/disposable/pgsql18/bin \
SFB_CHROME=/path/to/chromium-headless-shell \
python tests/rehearse_release_upgrade.py
```

已实际用 PostgreSQL 18.7（Debian 18.7-1.pgdg13+5，和先前个人 E PostgreSQL 版本号一致）通过。重新部署前仍需只读核对 Windows 实际运行 revision、版本账本、数据库和资产真实路径；确认允许停写的时间后单独备份真实数据并验证恢复，不自动停止当前运行服务。Windows 本机 ASR 权重安装、实际手机体验及公网持久化也分别验收，不以本次合成通过代替。
