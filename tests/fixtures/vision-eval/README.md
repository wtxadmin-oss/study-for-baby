# T07 视觉评测照片（只用于测试，不是课堂教材）

manifest.json 固定每张下载文件的公开来源、许可、下载 URL、下载字节与测试 JPEG 的 SHA-256。Wikimedia 文件页面明确 CC0；Met 图片通过逐条 collection API 查询确认 isPublicDomain=true 后取得 primaryImageSmall（Met Open Access CC0）。下载的原始字节保留在独立评测工作区，不进入仓库。物体照片不含人物或儿童；原文版权已进入公有领域的古籍照片来自 Met 开放收藏。标识可能出现在普通物品上，仅用于内部技术测试。

11 张互不相同的源照片：球 2（足球、篮球）、书 2（古籍外观，非现代教材）、杯子 2、瓶子 3（古玻璃瓶与现代水瓶）、泰迪熊 2。每张原图按比例缩到 584×424 以内，居中贴到灰色 640×480 帧，以 JPEG 90 保存；不按模型结果裁剪，不带入 EXIF。这个集合小且有选择偏差，不能用于泛化准确率或孩子掌握率。

LICENSE: [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) / [Met Open Access policy](https://www.metmuseum.org/policies/frequently-asked-questions-image-and-data-resources)。作者、作品标题与其他授权说明参见 manifest 对应页面。模型权重由 Google 提供，未存放于此。
