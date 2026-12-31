# T07：本地镜头观察（固定支持类别）

教师在「多步骤模式 → 摄像头找物」中只能选择球、书、杯子、瓶子、泰迪熊玩偶。家长在配对原书课堂的原页实物活动还可选择经受控测试的苹果（apple）；只有当前原页确实出现该完整实物词、家长明确选择并审核时才加入。目标保存在发布的工作流快照中，旧课堂继续使用旧快照。这里不是开放世界视觉问答，也不是服装、颜色、字母或任意词汇辨识。

- 本地模型仍是原固定 SHA-256 的 EfficientDet Lite0，通用类别一一对应 `sports ball`、`book`、`cup`、`bottle`、`teddy bear`；原书额外支持 `apple`。其他模型标签未自动启用。
- 摄像头仍由孩子主动开启，处理本地画面，至少 3 帧且连续覆盖 500ms、每帧新鲜且符合中央完整物体约束、达到目标阈值（0.65）才产生本次镜头观察；弱识别、未知类别、设备不可用或超时保持未验证。仅旧通用五类在目标完全未出现且分数至少 0.8 时可展示其他物体确认分支，不计为答错；额外原书 apple 不会扩大通用其他物体范围，原书活动仅确认自己的精确目标，不因其他物体结束；不确定不代表未掌握。
- 后端按当前活动发布版本接受精确目标 slug 或 `other`，拒绝其他任意字符串和非球云端事件。既有球类视觉服务只在球活动可用，且仍需要家长授权和本次确认；非球目标不传送云端图像。
- 浏览器端分类器输出不等于现场真实三维物体、学习者主动拿出或长期能力：实体物品、物品照片、屏幕或印刷品都可能生成相同类别结果。保留“找实物”的练习指令，成功反馈描述为镜头识别观察；历史 physical_correct 结果码和课堂分支保持不变，家长与教研统计归入观察，不记作计分答对。仅镜头观察结课不会生成计分复习；包含独立计分选择题的结课仍正常生成 1/7 日复习。历史事件、已开始或结束的复习记录未删除；旧的仅观察且未开课的计分复习不再被当作计分推荐。真实摄像头、真实光照及移动设备性能尚需真机验证。本地模型若加载失败，应走未验证分支，不应模拟正确结果。

旧 `my-toys` 球流程及分支仍保留，可独立运行。教研演练模拟已选目标，不打开摄像头。教师可以把图片/跟读活动作为替代分支。

Camera permission is user-paced; the **20-second local startup budget** begins only after permission is granted. It covers video playback, same-origin worker loading, WASM resolution and detector creation. The configured response window then has its own independent timer. The fixed CPU MediaPipe detector runs in a classic Web Worker, not in the React UI thread; one snapshot (ImageBitmap) is transferred at a time and closed after inference. No queued frames, no network image upload in this local lane. End-to-end freshness includes snapshot creation and worker transfer; a stale result or wrong sequence cannot extend a hold or count as evidence. Skip, Stop, Back, backgrounding and timeout release camera tracks and terminate the worker even when inference or snapshot creation is stalled. Late snapshots are closed; late permission grants are stopped. Unsupported Worker/ImageBitmap, initialization errors and unavailable assets use the existing unverified path rather than blocking the main thread or silently switching providers. The existing explicitly authorized legacy cloud-assist lane is separate; original-unit activities do not expose it.

The production-bundle browser test `tests/camera_startup_browser.py` uses synthetic camera streams and a deterministic worker transport to verify startup/answer clocks and cancellation races. `tests/camera_responsiveness_browser.py` loads the real pinned detector in mobile-width Chromium and imposes a test-only 1.2s inference stall (2.5s for deadline) in the worker; CDP sends input independently while inference is in flight. It verifies release/progress, no late event, repeated start and no external request. Historical main-thread baseline can be reproduced with the old bundle and `SFB_VISION_BASELINE=1`. These drills are not real handset performance, actual camera or accuracy evidence. On 2026-12-31, the controlled 1.2s stall on the earlier main-thread bundle delayed Skip-to-release/progress to about 1.5s; the worker version completed Skip in about 121ms, Stop in 38ms, family navigation in 56ms, history Back in 24ms and background pause in 27ms in one isolated Chromium run. A 1s answer deadline released during the 2.5s worker stall (about 1.33s including browser/API observation). Timing describes a controlled regression drill, not a handset benchmark.

For the hosted pilot, check the actual HTTPS asset delivery in addition to `/api/health`: the same-origin `/vendor/vision-worker.js` must load as a classic worker, `/vendor/ball-detector.tflite` must match the SHA-256 in `frontend/scripts/prepare-vision.mjs`, and both `/vendor/wasm/vision_wasm_{internal,nosimd_internal}.{js,wasm}` variants must be served successfully (WASM with `application/wasm`). A green API health endpoint does not prove these assets are present or that the handset can initialize its detector. `tests/unit_object_browser.py` supports `SFB_UNIT_OBJECT_TLS=1` with the disposable Caddy/OpenSSL pilot settings and a pinned local certificate; this runs the same parent-prep → original page → actual local worker → ungraded evidence → parent-history flow through HTTPS and checks the worker/model/WASM responses.


## 本地浏览器模型对照（不接真实相机）

评测脚本 tests/vision_model_eval.py 与测试照片 tests/fixtures/vision-eval/ 一同固定。先正常构建 frontend；脚本使用同一锁定 npm 版本 MediaPipe Tasks Vision SDK 与构建后的 WASM、同一 CPU VIDEO 配置（scoreThreshold 0.4、maxResults 4）以及从产品 vision-targets.ts 编译的帧规则。浏览器由受控 canvas 新鲜帧驱动，摄像头和麦克风无需启用，禁用外部请求。仅测试照片及检测输出参与评测，不采集/上传用户画面。每个源照片有正常、调暗、边缘小框和不匹配类别四种场景；另有每类首张照片模拟显示屏，以及空场景。原有五类 54 个场景及错配顺序保持；新增苹果照片及旧五类照片对苹果的交叉反例，原书额外类不启用其他物体确认。每场景使用同一 2.2 秒窗口，最多计算该场景是否满足完整、中央、稳定的新鲜目标框一次；重复帧不是独立样本。其他物体稳定只意味着可展示确认按钮，不自动计分。

复现（桌面 Windows 示例，Linux 可自行设置相应可执行文件路径）：

    cd frontend
    npm ci
    npm run build
    cd ..
    # SFB_CHROME 指定本机 Chrome 可执行文件，SFB_NODE 指定 Node
    # SFB_VISION_REPORT 可选，指向独立工作区的 JSON 输出
    # SFB_VISION_CANDIDATE_DIR 可选，存放下列固定文件
    python tests/vision_model_eval.py

候选模型来自 [Google MediaPipe 官方任务文档](https://developers.google.com/edge/mediapipe/solutions/vision/object_detector)；[Lite2 模型说明及哈希](https://huggingface.co/litert-community/MediaPipe-ObjectDetector-EfficientDet-Lite2) 和 [SSD MobileNet V2 模型说明及哈希](https://huggingface.co/litert-community/MediaPipe-ObjectDetector-SSD-MobileNet-V2) 明确 Apache-2.0，并指向固定版本的 Google Storage 原件。候选仅放置在独立评测目录，不修改生产模型文件：

| 文件名 | 官方固定版本 |
| --- | --- |
| lite2-int8.tflite | [Lite2 int8](https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite2/int8/1/efficientdet_lite2.tflite) |
| lite2-float32.tflite | [Lite2 float32](https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite2/float32/1/efficientdet_lite2.tflite) |
| ssd-mobilenet-v2-float32.tflite | [SSD float32](https://storage.googleapis.com/mediapipe-models/object_detector/ssd_mobilenet_v2/float32/1/ssd_mobilenet_v2.tflite) |

脚本逐字节校验官方哈希；默认只测当前固定 Lite0，指定候选目录即对照全部候选。模拟屏幕由同一照片加边框合成，不是拍摄真实打印品。计时仅为 Windows 390px Chromium WASM 推理，不是手机端启动、播放、联网或课堂整体时延。正常照片/调暗照片识别率不是通用准确率；不把模拟屏幕识别当作真实三维物体证明。

### 2026-12-30 实测结果（11 张照片、每模型 54 个场景）

| 模型 | 正常+调暗目标保持 | 不匹配/小边缘/空场景误接受目标 | 模拟显示屏保持 | CPU WASM 推理中位数/P95 |
| --- | ---: | ---: | ---: | ---: |
| lite0-float32 | 7/22 | 0/27 | 2/5 | 64.2 / 69.1 ms |
| lite2-int8 | 6/22 | 0/27 | 2/5 | 156.6 / 163.1 ms |
| lite2-float32 | 6/22 | 0/27 | 2/5 | 179.5 / 188.5 ms |
| ssd-mobilenet-v2-float32 | 6/22 | 0/27 | 2/5 | 49.0 / 54.6 ms |

结论：保持 Lite0 固定权重和原阈值。Lite2 两种精度耗时增加且在这组样本未改善目标保持；SSD 更快，但也未提升目标保持，暂不切换。当前 Lite0 的正常+调暗样本分项：球 0/4、书 0/4、杯子 4/4、瓶子 1/6、泰迪熊 2/4。这些是取样场景数，不是模型通用准确率、现场实时成功率或真实手机成绩。古籍和异形玻璃瓶尤其不代表现代教材和普通水杯；古瓶输出了 vase，不能将花瓶或其他近邻类别擅自改成 bottle。不同类别、实际家庭光照与手机需继续扩展评测，球/书没有在当前样本取得可靠保持。

四个模型都在 5 个模拟显示屏场景中的 2 个（杯子和泰迪熊）满足保持，证明二维图像识别不能验证物理实物；此处是合成屏幕而非实物照片与真实打印品对照。tests/local_vision_browser.py 用当前 Lite0 在真实 React/FastAPI/PostgreSQL 课堂中重放模拟屏幕杯子，观察成功并保留历史事件码，家长能力记录和教师统计观察 1、答对 0、有效计分 0，不生成计分复习；同一课堂刷新保留、不发送像素、不请求外部服务。另保留已知弱球图的超时/图片选择回退。

每场景汇总见 tests/fixtures/vision-eval/evaluation-summary.json。运行脚本可生成包含全部实际帧分数、类别、耗时的详细报告；这些采样只来自公开授权测试照片，不来自用户相机。

### 中央裁剪实验（2026-12-30）

在同样 11 张照片、54 个场景上，每个场景交错运行原图、中央 80% 与中央 60% 取景（宽高同比例，重采样回 640×480），共 162 个场景试次。固定 Lite0/CPU/VIDEO、类别置信和稳定时长阈值；裁剪框先检查裁剪边界，再按原视频坐标映射，原中央位置、面积及稳定重叠规则不变。只用于评测，不改变生产相机或上传行为。

| 取景 | 正常+调暗目标保持 | 不匹配/边缘/空场景误接受目标 | 模拟显示屏保持 |
| --- | ---: | ---: | ---: |
| 原图 | 7/22 | 0/27 | 2/5 |
| 中央 80% | 4/22 | 0/27 | 2/5 |
| 中央 60% | 2/22 | 0/27 | 1/5 |

这两个裁剪都没有带来原图未识别的稳定目标，尤其球和书仍是 0/4，各样本原始目标类别在 0.4 检测阈值以上未输出。部分原来满足保持的杯子、瓶子和泰迪熊因裁剪丢失或不满足原图完整取景约束。保留全图识别及回退，不上线 ROI；不降低阈值或把二维显示识别视为实物证明。古籍不能代表现代教材，仍需合法普通物品照片和真实手机验证。该交错实验不是五次重复性能基准，推理时延仅放在数据报告作描述，不作速度提升结论。

复现：正常构建 frontend，设置 SFB_VISION_ROI=1、SFB_VISION_REPORT 指向独立报告文件，运行 tests/vision_model_eval.py。默认不设置 ROI 则仍是原先全图评测。汇总见 tests/fixtures/vision-eval/roi-evaluation-summary.json。


### 2026-12-31 原书追加苹果（仅观察）

候选评估先在独立临时环境用同一固定 Lite0 权重、原 CPU VIDEO 配置、0.65 目标置信门槛、中心完整框和新鲜连续保持规则，检验公开 CC0 的 9 张原物品照片（44 场景），另独立检验 2 张香蕉照片（13 场景）。照片全部按等比例适配 560×400，置于 640×480 中性背景，保留整张图、不据识别框裁剪、去除 EXIF。原照片 SHA-256、作者、来源、派生摘要和逐场景结果见 `tests/fixtures/vision-eval/candidate-screening-20261231.json`。结果为：

| 候选 | 正常保持 | 调暗保持 | 决定 |
| --- | ---: | ---: | --- |
| apple | 2/4 | 3/4 | 仅配对原书、经家长选择的精确原页词 |
| banana（含独立补测） | 0/4 | 2/4 | 暂不开放 |
| orange | 0/1 | 0/1 | 暂不开放；原页 orange 也可能指颜色 |
| bowl | 0/2 | 0/2 | 暂不开放 |

候选初筛及补测均没有反例目标保持；这只是固定照片集合的受控观察，不代表一般准确率。四张苹果照片全部保留（包括未识别金黄色苹果的失败样本），不只挑成功帧。最终产品规则重放 83 个受控场景：旧五类正常/调暗保持 7/22（与此前一致）、旧五类目标未匹配/边缘/空场景 0/31（含苹果四个反例；这四个苹果反例也没有产生通用其他物体候选），新增苹果正常/调暗保持 4/8、反例 0/16，模拟屏幕苹果 0/1；并行回归负载下另有一张原先可保持的普通光照苹果图未满足连续新鲜帧条件。没有降低阈值或宣称普遍准确率。家长选词匹配完整英文单词而非 pineapple/apples 等子串，仍需核对是实际物品词义。流程不要求尝食、购买或找不安全物品，允许直接跳过。原页活动新增苹果时，Draft/发布快照的校验限定在 paired private pupil page 的 w-unit-object-*，不能从一般教研视觉步骤或五类 legacy other 路径启用。原书事件保持 unit_object_observed / unit_object_unverified，不计理解、词汇掌握或评分复习；实际活动页源不可验证会降为未验证。固定 Worker、模型、阈值没有改变。超出旧运行时支持类别的课程发布后，如需回滚，应使用正式发布前备份；不需要数据库迁移。

使用 `SFB_UNIT_OBJECT_TARGET=apple` 与 `SFB_UNIT_OBJECT_TLS=1` 运行原书浏览器测试，通过真实 worker 在合成全图画面观察苹果；先小边缘不提交、第二页仍以球为独立目标且不把苹果判为错误；家长报告分别记观察与未验证。普通 cup 测试仍默认路径。此项不证明实物、物理手机、实际教材授权或生产环境。
