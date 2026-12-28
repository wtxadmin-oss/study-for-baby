# T07：本地实物观察（固定支持类别）

教师在「多步骤模式 → 摄像头找物」中只能选择球、书、杯子、瓶子、泰迪熊玩偶。目标保存在发布的工作流快照中，旧课堂继续使用旧快照。这里不是开放世界视觉问答，也不是服装、颜色、字母或任意词汇辨识。

- 本地模型仍是原固定 SHA-256 的 EfficientDet Lite0，类别一一对应 `sports ball`、`book`、`cup`、`bottle`、`teddy bear`。
- 摄像头仍由孩子主动开启，处理本地画面，连续 3 帧达到目标阈值（0.65）才产生本次实物观察；弱识别、未知类别、设备不可用或超时保持未验证。其他已支持物体在目标完全未出现且分数至少 0.8 时可触发其他物体分支，不计为答错；不确定不代表未掌握。
- 后端按当前活动发布版本接受精确目标 slug 或 `other`，拒绝其他任意字符串和非球云端事件。既有球类视觉服务只在球活动可用，且仍需要家长授权和本次确认；非球目标不传送云端图像。
- 浏览器端分类器输出不等于现场真实物体、学习者主动拿出或长期能力。测试使用合成类别结果和合成课堂证据；实际相机、实际光照条件、移动设备性能和识别准确率尚需真机验证。本地模型若加载失败，应走未验证分支，不应模拟正确结果。

旧 `my-toys` 球流程及分支仍保留，可独立运行。教研演练模拟已选目标，不打开摄像头。教师可以把图片/跟读活动作为替代分支。

Camera permission is user-paced; the **20-second local startup budget** begins only after permission is granted. It covers video playback, SDK import, WASM resolution and detector creation. If startup fails or expires, the stream is stopped, a late detector is closed, and the activity takes its existing unavailable/unverified path (picture fallback or the published workflow's next step). The child's configured response window begins only after the detector is ready. Stop, skip and backgrounding continue to invalidate older async operations; a late permission grant is stopped without recording an attempt. The production-bundle browser test `tests/camera_startup_browser.py` uses synthetic camera streams/SDK promises to verify these races; it is not evidence of real handset camera performance.

For the hosted pilot, check the actual HTTPS asset delivery in addition to `/api/health`: the same-origin `/vendor/ball-detector.tflite` must match the SHA-256 in `frontend/scripts/prepare-vision.mjs`, and both `/vendor/wasm/vision_wasm_{internal,nosimd_internal}.{js,wasm}` variants must be served successfully (WASM with `application/wasm`). A green API health endpoint does not prove these assets are present or that the handset can initialize its detector.
