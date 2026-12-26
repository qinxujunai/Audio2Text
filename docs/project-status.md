# 项目交付状态

## 2026-12-26 源码候选

正式下载保留 v2.3.2。12 月 8 日合入了 macOS 相关代码。此后新增的千问识别和音轨分段仍需通过目标机器的验收。

- 本地应用的「识别模型」新增 [Qwen3-ASR 0.6B](https://github.com/QwenLM/Qwen3-ASR) 试用选项，采用 [sherpa-onnx 的 CPU 推理接口](https://github.com/k2-fsa/sherpa-onnx/blob/master/python-api-examples/offline-qwen3-asr-decode-files.py)。保留桌面端的 SenseVoice 默认值和原 CUDA 选项。千问只支持 CPU，选择后需手动下载并保存。中文、英文和混合音频都走本机分段推理。时间轴对应分段边界，不能当作逐字对齐结果。
- 只下载[固定版本的转换文件](https://huggingface.co/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/tree/68818b2313fe77bd06f6a7c5068ff3ef59d02b8a)。六个文件共 987,015,347 字节。逐个核对长度和 SHA-256，校验后再替换对应文件，整组通过才可启用。下载会连接 Hugging Face 及其 CDN。模型存放在工作区的 runtime/models/qwen3-asr 下。关闭应用后残留的 .part 文件可在下次下载时续传。下载失败可检查剩余空间、网络和来源可达性。下载不会发送音频。主动发起的外部校对和摘要仍沿用各自的服务配置。
- 仅限原本地设置权限。GET /v1/local/qwen3-asr 查看状态，POST 同一路径只接受 action 为 start 或 pause 的 JSON。下载不接收自定义地址，也不自动修改转写偏好。
- 同一台 Linux CPU、每个引擎 3 线程，用 [SenseVoice 示例](https://huggingface.co/FunAudioLLM/SenseVoiceSmall/tree/3a2c3f2061d13149951b81310803041396fd224f/example) zh.mp3 和 en.mp3 拼接约 12.8 秒。各单次推理，SenseVoice 约 1.9 秒，千问约 14.9 秒。千问识别对了「开放时间」，但英文出现误识。样本不足以判断整体准确率，维持[原评测门槛](transcription-benchmark.md)。增加纯数字静音回归，保留微弱人声与时间轴。
- [yt-dlp 的 B 站修复](https://github.com/yt-dlp/yt-dlp/commit/3a5a0766257299e7f57e77881efc8650b6feef13)随 2026.12.12 引入。直连 DASH 音轨按 10 MiB 请求，检查范围与总长。优先交付文字，后台补原视频。模拟服务验证包括中断重试、普通完整响应、错误范围和内容变化。尚未重跑五平台 60 条链接三轮实测。
- 浏览器助手的存活检测在 Windows 上只轮询进程句柄。依据 [Python 的 os.kill 说明](https://docs.python.org/3/library/os.html#os.kill)及 [Microsoft 的等待接口](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitforsingleobject)。

## 2026-10-28：2.3.2 发布

结果页在本地网页和 Windows 客户端提供校对与手动 AI 摘要入口；摘要使用已保存的模型配置分段生成，提供原文依据，独立保存，不修改原文。请求只在用户点击生成后发起，界面提前说明服务、发送范围和可能的费用；取消不能撤回已经发送的请求。结果页移除底部重复标题，处理页不再显示按平均速度推算的剩余时间。

- 冻结源码 `a82d87b`；正式 [v2.3.2 Release](https://github.com/qinxujunai/Audio2Text/releases/tag/v2.3.2) 安装包 SHA-256 为 `39aa0b1ebb908a332705ceca74375047b742bbaf7d7097708cced0506b305c7c`。该文件通过[干净 Windows 验收](https://github.com/qinxujunai/Audio2Text/actions/runs/40695707967)，已安装本机并核对历史、设置与校对、摘要入口；真实外部模型未调用，摘要结果仍须用户核对原文。
- 本机升级备份 `workspace/temp/product-rollback-20261028-214503/`。产品官网[手动部署](https://github.com/qinxujunai/Audio2Text/actions/runs/40701273440)成功，匿名完整下载安装包与上述摘要一致；Release 自动触发的部署失败记录保留。
- [主分支质量检查](https://github.com/qinxujunai/Audio2Text/actions/runs/40701027778)通过。
- 产品官网补充中英文摘要说明，包含手动发起、服务费用与核对原文的边界；官网回归 19 项通过。

## 2026-10-28：接手入口与当前状态

- 本机 `clean-main` 与 GitHub `origin/clean-main` 均以最近仓库提交为准；构建中 Cargo.toml 换行变化已核实无语义差异，恢复前的副本保存在本机证据目录。同步前的本地工作保存在 `backup/local-20261027`。
- 2.3.1 的历史安装包 SHA-256 为 `90f294be738856dfb1b4241f1f7c4f4c8403a3ccb905f64bc3006b4d1c04218a`。源码冻结提交、测试、实机与隔离 Windows 验收及网站下载复核见下面的 2026-10-27 交付记录；日期不代表重新运行了基准。当前正式版本见上方 2.3.2 记录。
- 本地回滚位置为 `workspace/temp/product-rollback-20261027-142252/`。私有样本和用户数据留在本机；不要重新部署已关闭的云端预览，也不要修改个人网站仓库。

## 2026-10-27：2.3.1 交付记录

- 云端基线 `1017b31`，版本冻结提交 `e6787556531c7489ef609ed31598bfb2b7df75aa`；Windows 安装包 SHA-256 `90f294be738856dfb1b4241f1f7c4f4c8403a3ccb905f64bc3006b4d1c04218a`。本机项目环境 pip check 通过，后端和 unittest 各 394 项、1 项跳过，TypeScript 与前端构建通过。
- 相同 60 条三轮 141/180 完整、零超时、五平台每轮有完整成功；每条完整状态与 2.3.0 一致，validator 通过。[基准证据](platform-benchmark-20261027.md)。
- 冻结安装包的打包后 CUDA、模型发现、校对和下载检查通过；本机 2.3.1 升级、历史保留、原生窗口、新 B 站 CUDA 转写及原视频播放通过；回滚 `workspace/temp/product-rollback-20261027-142252/`。首次构建因 Cargo.toml 换行变化被冻结检查拒绝，复用经哈希验证的 sidecar 重建通过。
- [干净 Windows 同文件验收](https://github.com/qinxujunai/Audio2Text/actions/runs/40526076993)通过。[v2.3.1 正式 Release](https://github.com/qinxujunai/Audio2Text/releases/tag/v2.3.1)已发布；手动 Pages `40528976210` 成功，线上版本及匿名完整下载 SHA-256 与验收文件一致。安装包未签名；历史 39 次样本失败保留。


<!-- project-doc-status:start -->
> 文档维护同步：**2026-10-23** · 项目维护文档 · [最新状态](project-status.md) · [文档索引](README.md)
> v2.3.1 已正式发布；历史验证仍以各自测试日期和安装包摘要为准。
<!-- project-doc-status:end -->

更新：2026-10-27。本页区分源码、安装版与公开交付；以下旧表记录 2.3.0 历史状态，最新交付见上节。

| 层面 | 已核对状态 |
| --- | --- |
| 升级源码 | 发布冻结 `a192250`，包含后台原视频画质修复 `f7b9b33`；默认分支合入 2.3，后续交接文档提交不冒称安装来源。 |
| 本地安装版 | 2.3.0，安装来源 `a192250`，目录 `D:\Apps\万象成文`。真实 CUDA、DeepSeek 合成校对、普通/最大化窗口、原生保存、新 B 站流程及历史保留通过；已正常重启，9222 调试端口关闭。 |
| 已验收安装包 | 109907373 字节；SHA-256 `a4a7a62ccf597210587bf2a4f837aa78c7ad62d2c4cf9813634c91a6b3d2b1a3`。本机与[干净 Windows 同文件验收](https://github.com/qinxujunai/Audio2Text/actions/runs/39811228460)通过，公开同一文件。 |
| 公开 Release | [v2.3.0 正式版](https://github.com/qinxujunai/Audio2Text/releases/tag/v2.3.0)，2026-10-23 发布，非草稿、非预发布；安装包与校验文件已上传且摘要一致。 |
| 官网 | [GitHub Pages](https://qinxujunai.github.io/Audio2Text/) 手动部署 [39812322694](https://github.com/qinxujunai/Audio2Text/actions/runs/39812322694)成功。线上桌面/手机、中英文、品牌资源、12 秒演示播放通过；下载明确指向 v2.3.0。从官网链接重新下载 109907373 字节，SHA-256 与上述验收包一致。 |

## 本轮验证（2026-10-22）

用户明确授权恢复并执行附件任务。相同 60 条样本三轮完成：141/180 完整、零超时，五个平台每轮都有完整成功；39 次失败保留分母，validator `passed: true`。后台原视频画质回退修复后，真实样本恢复 1280×692，与旧原视频 SHA-256 相同，文字及文本附件哈希不变。394 项后端（1 跳过）、32 项浏览器回归、TypeScript、构建与 npm 正式依赖审计通过。详见[本轮报告](platform-benchmark-20261022.md)。

## 历史阻断（下述记录已由本轮补测更新）

- 五平台 60 条独立链接、三轮 180 次：137 次完整、4 次超时，正式提取门槛未通过。旧失败保留。多连接定向复核只完成 1/3，不引入 aria2 运行依赖，不降低清晰度换取通过。详见 [平台报告](platform-benchmark-20261021.md)。
- 最新云端检查 [39715929608](https://github.com/qinxujunai/Audio2Text/actions/runs/39715929608) 因 npm 官方安全审计端点网络超时失败，后续类型/构建/后端检查未在这次运行中执行。不能把先前通过的检查当成本次通过。
- 已用分支并发组取消重复及过期 CI；`npm ci` 关闭重复审计后约 9 秒完成，独立审计约 30 秒超时。显式安全审计仍保留，没有放宽安全门槛。

## 2026-10-22 超时根因与修复（本机三轮已复核）

旧 4 次超时都在哔哩哔哩下载阶段：转写前要先下完整段原视频。现先下音轨交付文字，原视频在后台补齐，且保留渐进式原画质优先。新安装版同一样本 25.452 秒出文字，92.970 秒原视频就绪，1280×692 实际播放通过；基准 B 站 57/57 完整、零超时。后台失败仍只影响原视频，文字保留；`video_deferred` 如实表明基准不计后台原视频耗时。

## 后续工作边界

本轮按用户明确授权完成源码、冻结构建、实际安装、干净 Windows 同文件验收、正式 Release、默认分支合并、手动 Pages 与官网下载摘要闭环。官网不等同云端演示后端，未将后者宣称为本次新部署。没有新依据时不重复整个基准或准确率测试，只补受影响部分。

原 10 条历史 Capture 与加密设置哈希不变；新增一条 B 站验收记录。实际系统 DPI 为 144，最大化外层 1100px、工作区 980px、整组高度 820px；正常退出码 0 后重新正常启动。安全审计 0 漏洞；[Quality Gate](https://github.com/qinxujunai/Audio2Text/actions/runs/39807590791)通过。安装包仍未签名，链接可见性限制见本轮失败逐项报告。

本轮回滚：`workspace/temp/product-rollback-20261022-235642/`，包含原程序、元数据、升级清单和保留的验收安装包。详细证据在本地 `tests_runtime/product-upgrade/benchmark-20261023/`；旧 `product-rollback-20261021-085958` 和旧失败报告原样保留。不公开私人分享参数、正文、密钥或原始服务错误。

参见：[实施记录](release-2.3.0.md)、[官网维护](site-maintenance-20261021.md)、[小红书兼容验证](xiaohongshu-mobile-20261021.md)。
