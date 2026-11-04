# 漫画自动补色/转写实项目 - 完整总结

> 版本基准：2026-10-29 · 核对方式：**逐条比对源码与实际文件**，速度数字为本次真机实测
> （3 页 × 2 阶段，1152×896 输入，ComfyUI 已预热）。

## 一、项目概述

**主链路**：下载黑白漫画 → 批量补色 → 可选转写实 → 可选超分 → 打包（CBZ/PDF/HTML）

**输入**：真实黑白漫画页（有网点、黑块、气泡、灰度，不是纯线稿）
**输出**：保持构图/分镜/文字位置不变的彩色漫画；可选照片写实风格；可选超分放大

**形态**：
- `comic_downloader_gui.py` 是 Tkinter 单文件 GUI（约 5270 行），负责下载、管理、参数界面
- GUI 通过拼命令行调用 `batch_colorize.py` 子进程（不是直接调函数）
- `batch_colorize.py` 分三阶段调 `core.py`，`core.py` 通过 HTTP 提交工作流给 ComfyUI

**已具备的能力**（不止于补色）：批量 URL 下载、追更（增量补新页）、漫画管理窗口
（移动/删除/重命名/查重/封面整理）、下载历史与失败重试、日译中翻译。

---

## 二、三个管线的完整配置

### 2.1 上色管线（Qwen-Image 2.1）

| 项 | 值 | 实测/说明 |
|---|---|---|
| DiT 主模型 | `Qwen21-noctQUncensoredRealismBuiltOn_v40Base_int8_convrot.safetensors` | 6.76 GiB |
| TE 文本编码器 | `qwen3vl_8b_int8_convrot.safetensors` | 8.71 GiB |
| VAE | `qwen_image_2.1_vae_bf16.safetensors` | 0.63 GiB（644 MiB） |
| 步数 | 20 | `config.COLORIZE_STEPS` |
| CFG | 1.0 | cfg=1.0 时负向条件不参与计算 |
| Sampler / Scheduler | euler / simple | |
| 种子 | 每页随机 | `--seed 0` 时随机，>0 时固定 |
| SageAttention | `PathchSageAttentionKJ`，`sage_attention="auto"` | 依赖 ComfyUI-KJNodes |
| 分辨率 | **默认「原生」**（=0，保持原图尺寸） | 可选 1.0/1.5/2.0/3.0 MP |
| 显存护栏 | `MAX_LATENT_MP = 2.4` | 超限直接 `ValueError`，不是变慢而是 OOM |
| 提示词 | `给图一这页黑白漫画上色，保持所有线条、人物、分镜格、对话框、文字、网点、效果线、构图完全不变，只添加自然的漫画色彩。` | `config.COLORIZE_PROMPT` |

**TE 为什么不能用 4B**：8B 的 `embed_tokens` 是 `[151936, 4096]`，4B 是 `[151936, 2560]`，
隐层维度不同，接不上 Qwen2.1 的 DiT。Krea2 用的才是 4B（见 2.2），两者不可互换。

**提示**：`分辨率` 这个参数的语义是「参考图/潜变量尺寸」，不是输出像素尺寸——它同时决定
输出分辨率和显存峰值。实测 1200×1800 原生 = 2.16MP，峰值 7.32GB / 可用 7.37GB。
「原生」是目前唯一完整实测验证过的路径。

### 2.2 转写实管线（Krea2，当前默认引擎）

| 项 | 值 | 说明 |
|---|---|---|
| DiT 主模型 | `Krea2\Krea2-moodyREDKrea2NsfwSfw_krea2V10_fp8.safetensors` | 12.24 GiB，**使用者特意选定**，不是社区原版的替代 |
| TE | `qwen3vl_4b_fp8_scaled.safetensors` | 4.88 GiB，`CLIPLoader type="krea2"` |
| VAE | `qwen_image_vae.safetensors` | 0.24 GiB（不能用 `qwen_image_2.1_vae`） |
| LoRA | `Krea2-功能\Krea2_Anything2RealCharacters-V3.safetensors` | 0.21 GiB（218 MiB），强度 1.0 |
| 主采样 | 8 步 / cfg 1.0 / euler + simple / denoise 1.0 | 与主采样共用同一 seed（社区就是一个 Seed 节点接两个 KSampler） |
| 精修 | `ImageScaleBy` 1.2× → `VAEEncode` → KSampler 4 步 / denoise 0.18 / er_sde | |
| 分辨率 | **0 = 跟随原图**（社区是固定 1.5MP） | 超大页由 `MAX_LATENT_MP` 护栏降到安全上限并告警，不再直接判死。原因见下 |
| 文本/参考图编码 | **`Easy_QwenEdit2509`（`easy`，默认，社区同款）** | 备选 `TextEncodeKrea2OstrisEdit`（`ostris`）。差异实测见下 |
| 参考图对齐 | `image1` 与 `latent_image` 接同一张图，`auto_resize="crop"` | 同尺寸时 crop 不实际裁剪，作用只是把参考图对齐到与主 latent 同尺寸 |
| KV 缓存 | **必须 `kv_cache=True`** | 见下方说明 |
| SageAttention | `PathchSageAttentionKJ`，**常开** | 社区原版没有，是我们加的提速补丁（单页省十几秒）。不设开关：要对比就临时改这一行 |
| 精修护栏 | 放大后超过 2.4MP 自动降回 1.0×并告警 | 不会直接 OOM |

#### 两处「与社区不一致 → 实测打脸 → 改回来」的地方

之前默认用的是 ostris 节点 + 固定 1.5MP，看着只是「参考图裁切方式不同」和「1.5MP
是社区值」，实测才发现都不是小事（同图同 seed，1200×1800 大页，均带精修）：

| 口径 | ssim ↑ | edge_f1 ↑ | 高频比 |
|---|---|---|---|
| ostris + 跟随原图（**旧默认的一半**） | 0.2008 | 0.1469 | 0.333 |
| **easy + 跟随原图（现在的默认）** | **0.4225** | **0.2722** | 0.333 |
| easy + 固定 1.5MP（旧的批量口径） | 0.3187 | 0.2238 | 0.239 |

- **ostris 为什么差**：它内部按 **1MP 上限**缩参考图（且从不放大），而主 latent 在
  大页上能到 2.18MP——参考 token 网格与目标网格对不上，编辑模型的对齐就漂了，
  页越大越明显。Easy 节点则把参考图对齐到主 latent 尺寸。
  （Easy 额外塞的 `concat_latent_image` 对 Krea2 无效：Krea2 的 `concat_keys` 是空的）
- **1.5MP 为什么差**：社区那 1.5MP 是**最终出图尺寸**（SaveImage 直接存）。我们写实
  是就地覆盖，写回时还要缩回原图尺寸，于是「1.5MP 生成 → 放大回 2.18MP」等于先降
  采样再插值，白亏一次。
- 顺带核对：Easy 那套 Qwen-Edit 系统提示词对 Krea2 确实无效（`comfy/text_encoders/
  krea2.py` 的 `template_end` 会把 system+user 前缀整段剥掉）；Easy 的 `system_prompt`
  传空串即可。

#### 修复后的「批量 == 测试」核对

同图同 seed（12345）跑批量链路与 A/B 脚本：`edge_f1` 0.2735 vs 0.2722（一致），
`ssim` 0.4095 vs 0.4225——差的 0.013 来自写回缩放（1216×1792 → 1200×1800）与白点
后处理，属就地覆盖的必要代价。**随机 seed 会带来 ±0.02~0.05 的指标波动**
（同一套参数 0.3908 / 0.4095 都出现过），不要拿单页指标下结论。

**kv_cache 为什么必须开**：它不是性能开关，是正确性开关。Anything2Real-V3 是用
ai-toolkit 的 kv_cache 选项训的；关掉后参考 token 每步都跟着进序列重算注意力，表现为
**白色雪花光斑 + 对白文字被撕碎 + 换种子画风漂移**。开启后伪影消失、文字保住，
单页耗时也从 86s 降到 64s。

**denoise 为什么是 1.0**：Krea2 是编辑模型，latent 从噪声起步，原图只经
`reference_latents` 注入，所以 1.0 是它的正常态，不是「重画到底」。

### 2.3 超分管线

| 项 | 值 |
|---|---|
| 选项 | 不超分 / 普通 ×1.5（lanczos）/ VOSR2 ×2 / ×3 / ×4 |
| 默认 | 不超分（VOSR2 首次运行要拉约 7GB 模型） |
| tile_size | 512 |
| vae_tile_size | 1024 |
| 约束 | VOSR2 的 `upscale` 是 Int 输入，只吃整数倍；×1.5 走 lanczos，质量不如 VOSR2 但灵活 |

### 2.4 实测速度（本次真机）

| 阶段 | 单页纯处理 | 3 页吞吐 | 条件 |
|---|---|---|---|
| 上色 | 18.6 – 24.4 s | 21.1 s/页 | 1152×896（1.03MP）原生分辨率，SageAttention 开 |
| 转写实 | 66 – 73 s | — | 1.5MP 主采样 + 1.2× 精修（2.16MP） |

3 页跑完上色+转写实共 6 个作业，墙钟 4m32s。页尺寸变大（如 2.16MP）上色耗时约翻倍。

**本次复核（口径修正后的数字）**：800×1200（0.96MP）三页上色，真实执行时间
36.1 / 36.4 / 36.4 s；单页转写实 71.5 s。这里的「真实执行时间」由 ComfyUI
`/history` 的 `execution_start → execution_success` 时间戳算出，**不含排队**
（详见 3.9）。比上表偏高的原因未追查到底，可能是换用 6.76 GiB 新底模后的
正常代价，也可能是旧值本身混入了不同的测量条件——建议以后一律按新口径重测。

---

## 三、本次改动汇总

### 3.1 流水线提交（去队列空档）

- `core.py` 拆出 `submit_colorize/wait_colorize`、`submit_realistic_krea2/wait_realistic_krea2`、`submit_upscale/wait_upscale`
- `batch_colorize.py` 三个阶段都改成流水线，`MAX_IN_FLIGHT = 2`：提前提交前 2 页，边等边提交下一页
- `colorize()` / `make_realistic_krea2()` / `upscale()` 保留为同步包装（提交+等待），兼容旧调用

**关于收益**：ComfyUI 对队列作业本身是**串行执行**的，流水线能省掉的只是「提交/回传/落盘」
这段空档，不是把两页并行算。实测 3 页上色吞吐 21.1 s/页 vs 单页纯处理 24.4 s，
收益在几秒/页量级。此前文档写的「总时间减少 15–20%」本次未能复现，建议按「去掉空档」
理解，不要按百分比对外承诺。

### 3.2 三阶段批量处理

阶段 1 全部上色 → 阶段 2 全部转写实 → 阶段 3 全部超分。8GB 显存放不下三个模型，
按阶段跑可以把模型加载/卸载从 `N×3` 次降到 `3` 次。

### 3.3 模型替换

上色模型从 `qwen-image-2.1NVFP4.safetensors`（3.91 GiB）换成
`Qwen21-noctQUncensoredRealismBuiltOn_v40Base_int8_convrot.safetensors`（6.76 GiB）。
原因是实测新模型效果更好，特定器官和服饰的处理失误更少；代价是模型更大、耗时更长。

### 3.4 转写实引擎替换（Qwen → Krea2）

- 新增 `make_realistic_krea2()`，`config.REAL_ENGINE = "krea2"` 为默认
- 旧 Qwen 链路保留可回退（`--real-engine qwen` / 改 config 一行）
- **`--realistic-*` 系列参数对 Krea2 无效**：Qwen 口径的 denoise 0.35 套到编辑模型上
  等于只重画三成，画风会和 LoRA 打架，所以 krea2 分支直接忽略它们，参数只从
  `config.KREA2_*` 单一来源读取
- 续跑缓存指纹因此改为直接取 `config.KREA2_*` 实际值，换引擎/换编码节点必定重跑

### 3.5 GUI 优化

1. **隐藏 ComfyUI 黑窗口**：`core.py` 用 `subprocess.CREATE_NO_WINDOW`，GUI 侧用 `0x08000000`
2. **补色窗口加「打开输出目录」按钮**：补色运行中也能打开
3. **补色窗口非模态**：`transient` 但不 `grab_set`，可同时操作主窗口

### 3.6 自动启停 ComfyUI

- 批量任务开始时自动拉起；用 `.comfy_owner.json` 记录「这台实例是我们起的」
- 用户手动开的实例，结束时**不关**
- 只有自己起的才在任务结束后关闭；空闲 5 分钟（可配）自动关
- GUI 有「完成后自动关 ComfyUI」复选框，默认勾选
- 单实例文件锁 + 端口探测，防止并发启动多个

### 3.7 稳定性与缺陷修复（累计）

- GUI 后端三轮扫雷共修 **27 个真实缺陷**，典型如：
  补色计数器未初始化导致进度窗必卡死、后台线程读 Tk 变量导致参数中途漂移、
  步数框手打非数字直接崩、两部漫画译名撞车会静默下错书、历史面板空态提示被挤成 0 高度
- 新增 `core.check_krea2_assets()`：开跑前核对 Krea2 四件套是否在盘上
  （缺文件时 ComfyUI 只会在执行到该节点时报 `Value not in list`，且不说是哪个目录）
- 新增模型替换前提检查与显存护栏（超限时降级并告警，不直接崩）

### 3.8 流水线/三阶段改造引入的回归（已修复）

改造本身是对的，但带进来四个会伤到正确性的问题，均已修掉：

| 回归 | 后果 | 处理 |
|---|---|---|
| 状态文件在**写回之前**取签名 | `_write_back` 就地覆盖原图，size/mtime 都变，下次 `_sig` 必然对不上 → 续跑**永不命中**，每页每次重跑，而上色不可逆（二次染色） | 三个阶段改为写回后重新算 `_sig(src, p_all)` |
| 成功计数按「阶段×页」累加 | 一页跑满三个阶段被记成 3 张，GUI「成功 N 张」翻三倍 | 改为按页去重（`ok_files` 集合，且任一阶段失败即不计成功） |
| `--real-engine qwen` 直接 `raise` | config 里写着的「可回退 qwen」变成一点就炸的死路 | 改为同步执行 `make_realistic`，`pid=None` 表示结果已就绪 |
| 提交（submit）阶段无异常保护 | 提交失败发生在 while 循环**外面**，一次失败整批崩掉、前面全白跑 | 三处提交点接住异常记该页失败并继续；循环条件带上队列，避免剩余页被丢弃 |

另外，改造后测试桩全部失效：`tools/test_resume.py` 打的是 `colorize/make_realistic/upscale`，
而代码改调 `submit_*/wait_*`，桩被绕过 → 测试静默变成真机跑（慢到像卡死，且失败时
分不清是护栏坏了还是 GPU 出错）。已补上 `submit/wait` 一组桩，同步桩保留给 Qwen 回退路径。

### 3.10 写实链路回归社区口径（v3.13.3）

核对「实际批量跑的是不是当时测试那套」时发现四处偏离，均已处理：

| 偏离 | 影响 | 处理 |
|---|---|---|
| 默认编码节点是 ostris，社区是 Easy_QwenEdit2509 | 大页 ssim 0.20 → 0.42 的差距 | `config.KREA2_ENCODE = "easy"` |
| 写实分辨率固定 1.5MP，而写回还要缩回原尺寸 | 大页 ssim 0.42 → 0.32、高频比 −28% | `config.KREA2_RESOLUTION = 0`（跟随原图）；超大页改为降采样并告警，不再抛 ValueError 判死 |
| 精修用了 `seed+1`，社区两个采样器共用一个 seed | 多引入一点无谓随机 | 改为同一 seed |
| `make_realistic_krea2()` 被改坏了 | 函数体只剩参数解析和显存护栏，**没有构造工作流也没有 return**，调用方拿到 None。A/B 脚本 `p, el = ...` 直接 TypeError，还被 except 吞成一句 FAIL | 改为委托 `submit_realistic_krea2` + `wait_realistic_krea2`，工作流只有一处实现 |

新增一道预检：`core.check_krea2_node()` 在开跑前确认 `Easy_QwenEdit2509` 已注册
（插件缺失时 ComfyUI 要等排到那个节点才报 Node not found，第一页已经废了）。
SageAttention 补丁保持**常开**，不设开关。

> 指纹影响：`p_real` 里含 `enc=` 与 `res=`，改这两个默认值会让**还没写实**的页按新
> 口径跑；**已经写实**的页受不可逆护栏保护，不会重画（只会提示「写实参数已变，
> 保留旧结果」）。想按新口径重做，得先恢复写实前的彩色图。

**1. 单页耗时改为「真实执行时间」**（本次最重要的一处修正）

原来 `done_color xxx 195.2s` 这种数字是「提交 → 返回」的墙钟。流水线队列深度是 2，
后提交的页在 ComfyUI 里排队等前一页，于是**别人的运行时间被算到它头上**：
实测 0004 报 195.2s，真实推理只有 45s 左右。这一列忽长忽短，完全不能用来比较参数。

现在 `core._exec_seconds()` 直接读 ComfyUI `/history` 里自带的毫秒时间戳
（`execution_start` → `execution_success`），三个 `wait_*` 都接受 `timing=` 字典回填。
日志口径变成：

```
[PROGRESS] done_color 0002.png 36.4s (排队37s) [2/3] ETA 00:36
```

排队时间单独标出、不混进执行时间。真机复核：三页都是 36.1~36.4s（此前会报 36s / 73s / 73s）。

**2. 机器可读进度行（GUI 据此画确定进度条）**

后端每完成一页发一条：`[PROGRESS] progress stage=color done=4 total=12 eta=312`，
阶段开始时先发 `done=0`（界面这才知道总数）。每阶段结束再发一行
`perf stage=color pages=3 avg=36.3s min=36.1s max=36.4s`。

GUI 侧：`_parse_cz_progress()` 解析 → 管理窗口补色窗改成
**确定进度条 + 阶段/计数/百分比 + ETA + 最近 6 行日志**（原来只有一个被反复覆盖的
label，200 页的任务完全是黑盒）；主窗口补色阶段也从 indeterminate 走马灯切成
确定进度条（`_apply_progress`）。

**3. 队列健壮性**

| 改动 | 原因 |
|---|---|
| 提交失败自动重试 3 次（间隔 3s，`_retry_submit`） | ComfyUI 刚被拉起时端口还没听完，第一次提交失败很常见，以前直接判整页死刑 |
| 新增 `core.ComfyLost` + 掉线重排一次（`_requeue_lost`） | 掉线不是这一页的错。整批串在同一条队列上，进程一没后面几十页全部超时；现在重连后把该页重排到队尾一次，第二次仍失败才判死（防死循环） |
| 新增 `core.clear_comfy_queue()`，GUI 取消/超时收尾时调用 | 只 kill 子进程没用——已提交的任务不受子进程生死影响，会继续吃 GPU，还会挡住后面的新任务 |
| `_wait` 轮询 2s → 1s（掉线判据同步 6 次 → 18 次，时长不变） | 完成时刻在两次轮询间均匀分布，2s 间隔平均白等 1s，200 页就是 200s |
| 环境提示只打一次（`_notice_once`） | 「复用已在运行的 ComfyUI」原本每页打一次，200 页日志里占 200 行，真正的报错被冲到后面 |

### 3.11 成品文字崩坏定位 + 续跑连坐作废修复（v3.13.4）

**定位结论：文字崩坏发生在写实（Krea2）阶段，上色阶段文字完好。**

用合成测试页（含日文对白气泡）做了分段对照：上色输出文字逐字完好
（「こんにちは、これはテストです。」清晰可读），写实输出变成乱码
（「こ たれはアストで」，整行丢失 + 错字）。真实成品（10375，42 页）正文对白
大面积同类乱码，画面照片化正常。机理：写实是 denoise=1.0 **全重画**，小号
对白被模型按"画风"幻觉重写；`enc`（ostris/easy）与写实分辨率（跟随原图/1.5MP）
三种口径实测**全部崩**，与这两处配置无关。

⚠ 附带更正：v3.13.3 的 A/B 结论有误导——当时 easy 口径的高 ssim（0.42）其实是
把整个气泡连同文字**删掉**换来的（输入有文字、输出没有，text_corr 接近 0 是
因为没有可比内容，当时没看输出内容）。两类口径的文字处理都失败，只是失败方式
不同（ostris 乱码 / easy 删除）。

**续跑连坐作废缺陷（加重因素，已修）**：旧版续跑判定用整串 `p_all` 指纹，
写实/超分参数一变（含本日 `enc`/`res` 改动），**上色缓存判定被连坐作废**，
落到 `_is_colored` 平均饱和度兜底——灰调/素雅的上色输出（阈值 0.10）会被
误判成线稿**再染色一遍**，文字平白多挨一次全重画。修复：

- 分阶段指纹：每阶段完成时记录 `rec.f_color / f_real / f_up`（完成时刻的
  文件指纹 + 该阶段参数），读取端核对"当前文件与哪个阶段的输出一致"，
  该阶段及之前全部有效；写实/超分参数变化不再影响上色判定。
- 旧状态文件自动迁移（sig 命中时补记最后阶段的 f_*）。
- warn 分支不再把新参数冒充成已完成参数覆盖 `stages.color`（旧行为会污染
  状态，导致之后每次跑都重复误报）；`sig` 同样只在参数一致时刷新。
- 文件已被写实/超分覆盖时明确告警跳过，不再有把照片当线稿染色的路径。
- 测试：resume 30/30（新增 13a）· self-test 76/76（make_html 断言对齐
  base64 内嵌契约）· 真机验证：改写实参数续跑，上色命中缓存（skip_color）。

**文字崩坏的根因（v3.13.5 已修）：Easy_QwenEdit2509 的 `vl_size`**。

社区工作流用默认 `vl_size=384`——给 Qwen3-VL 视觉塔"看"的参考图被压到
384²≈0.15MP。DiT 的 reference latent 是全分辨率的（所以结构对齐、人脸、构图
都好），但**文字的识读只能靠视觉塔**：1200×1800 页上 30px 的对白字压完只剩
~6px，模型读不清，只能删字（vl=384 彩页实测连气泡带字整段消失）或按画风
幻觉重写（乱码）。提到 1024 后同图同 seed 变成逐字正确、个别字缺失
（「こんにちは」「これは」「です。」全对，缺「テスト」中间一拍），照片化
不受影响；1536 无进一步收益且更慢。`config.KREA2_VL_SIZE = 1024`，
写实指纹含 `vl=`，A/B 脚本支持 `--vl-size`。写实单页约 +5s。

**文字崩坏的候选对策（未实施，需决策）**：
1. 文字贴回：写实后把上色输出的文字框像素贴回（`text_boxes` 定位 + 羽化混合）。
   demo 实测三行原文全部恢复、衔接自然。之前否决的理由是"写实后还有重构/超分，
   坐标失效"——但当前成品**没有超分阶段**（就地覆盖），且 VOSR2 是整数倍放大，
   坐标可精确映射，"超分后贴回"同样可行。
2. 接受现状：封面/大字页可用，正文小字放弃。
3. 事后 OCR 补字（超出本工具范围）。

---

## 四、文件结构

```
E:/ComicTool/
├── core.py                    # ComfyUI HTTP 封装（约 1474 行）
│   ├── 生命周期：ensure_comfyui / done_comfyui / keep_comfyui_running / shutdown_now
│   ├── 上色：colorize() 同步包装 ← submit_colorize() + wait_colorize()
│   ├── 转写实：make_realistic_krea2() ← submit_realistic_krea2() + wait_realistic_krea2()
│   │           另有 Qwen 旧链路 make_realistic()（可回退）
│   ├── 超分：upscale() ← submit_upscale() + wait_upscale()
│   ├── 预检：check_krea2_assets()
│   └── 计时/队列：_exec_seconds()（真实执行时长）、clear_comfy_queue()、ComfyLost
├── config.py                  # 全部配置参数（约 168 行）
├── batch_colorize.py          # 批量脚本：三阶段流水线 + 续跑状态（约 946 行）
├── comic_downloader_gui.py    # 主 GUI（约 5470 行）
├── postproc.py                # 补色后处理（白边/注入等，约 137 行）
├── tools/                     # 自检与审计
│   ├── audit_calls.py         # 静态审计：调用签名/未定义名/漏 global/未初始化累加
│   ├── test_resume.py         # 续跑护栏测试（19 项）
│   ├── ui_audit.py            # Tkinter 几何审计（多尺寸 0 问题）
│   ├── test_lifecycle.py      # ComfyUI 启停生命周期测试
│   └── wiring_audit.py        # 接线审计
├── experiments/               # A/B 实验与素材（k2_ab.py / realistic_ab.py / metrics.py）
├── docs/                      # 历史设计与验收文档
├── .backup/                   # 历次大改前的备份快照
└── logs/                      # 日志
```

**自检入口**：`python comic_downloader_gui.py --self-test`（当前 71 项全过）。

---

## 五、已知问题和限制

1. **8GB 显存是硬边界**：三个模型不能同时驻留，必须分三阶段跑；
   上色分辨率护栏 `MAX_LATENT_MP = 2.4`，转写实精修超限会自动降回 1.0×
2. **转写实的文字是重画出来的，不是贴回**：字形一定与原文有出入。
   （曾经实现过文字贴回，已按使用者意见彻底移除——重构和超分后分辨率变化，
   原坐标失去意义，贴回没有实际价值）
3. **Qwen 转写实链路已弃用但保留**：默认走 Krea2；Qwen 链路仍可用 `--real-engine qwen` 回退。
   它**不享受流水线**（走同步提交，队列会有空档），但不会报错
4. **超分倍率**：VOSR2 只支持整数倍（×2/×3/×4）；非整数倍（×1.5）只能走 lanczos 普通缩放
5. **上色分辨率只验证过「原生」**：1.0/1.5/2.0/3.0MP 档位存在但未完整实测
6. **底模与社区工作流不一致**：社区原版是 `Krea2-ultra_v16_int8_convrot`，本机用的是
   `Krea2-moodyRED V10 fp8`（使用者特意选定）。换底模只改 `config.KREA2_DIT` 一行，
   但 DIT/TE/VAE 三者必须成套（TE 必须 krea2 类型，VAE 必须同 latent 空间）
7. **13.1GB 底模放不进 8GB 显存**：ComfyUI 会逐层换出，转写实单页 66–73s，远高于上色
8. **ETA 是外推值**：按本阶段已完成页的**平均真实耗时**估剩余页数，前几页样本少会偏；
   阶段切换（上色→转写实→超分）耗时量级不同，ETA 会明显跳变，属正常
9. **取消补色不是立刻停**：`interrupt` 要等当前这一步采样结束才生效（通常几秒）；
   已在排队的任务会马上被撤掉

---

## 六、环境信息

- ComfyUI：`D:\AI\ComfyUI_Original_New\ComfyUI`，API `http://127.0.0.1:8188`
- ComfyUI Python：`.venv\Scripts\python.exe`（Python 3.13.15）
- torch 2.14.0+cu130（CUDA 13.0）
- GPU：NVIDIA GeForce RTX 5060，8151 MiB（8GB）
- 关键插件：`ComfyUI-Krea2-Ostris-Edit`（模型补丁+编码）、`ComfyUI-Apt_Preset`
  （Easy 编码节点，备选）、`ComfyUI-KJNodes`（SageAttention / ImageScaleBy）、
  `ComfyUI-VOSR2`（超分）、`ComfyUI-Manager`
- 模型根目录：`D:\AI\ComfyUI_Original_New\ComfyUI\models`

---

## 七、待优化项

1. 上色分辨率档位的完整实测（目前只有「原生」验证充分）
2. 打包格式切换后旧包的清理策略（同一目录可能残留多种格式的旧包）
3. 速度基准按 3.9 的新口径重测一遍（2.4 的旧值口径不一致，已标注待复核）
4. Qwen 转写实回退链路仍是同步执行，不享受流水线（可用但慢）

> 已完成的旧条目：~~补色进度条实时更新~~（3.9 已实现确定进度条 + ETA）；
> ~~Qwen 转写实链路接入流水线~~（改为同步执行可用，不再抛错，见 3.8）

---

## 八、本版修订说明（相对初稿）

| 初稿写法 | 核对结果 | 处理 |
|---|---|---|
| 上色 40–54 秒/页 | 实测 18.6–24.4 s/页（1.03MP 原生） | 改为实测值并标注条件 |
| 转写实 68 秒/页 | 实测 66–73 s/页 | 保留，标注测量条件 |
| 流水线提升 15–20% | ComfyUI 串行执行，实测吞吐仅从 24.4 降到 21.1 s/页 | 改为「去掉空档」并注明百分比未复现 |
| 「VOSR2 不支持 1.5 倍」 | 界面有「普通 ×1.5」选项（走 lanczos） | 改为区分 VOSR2 与 lanczos |
| 「4b 不兼容」未给理由 | 8B hidden=4096，4B hidden=2560 | 补上维度证据 |
| 主 GUI「6000+ 行」 | 实际 5273 行 | 更正 |
| 待优化「自动下载模块（现在靠浏览器手动导出）」 | 下载器、追更、管理窗口都已实现 | 删除该条 |
| 缺 TE/分辨率/护栏等关键配置 | 补入 `MAX_LATENT_MP`、分辨率语义、精修护栏 | 已补 |

**顺带修掉的两个代码缺陷**（本次核对时发现）：

1. `core.py` 里有两个同名 `def colorize`，前一个（816 行）是重构残留的残缺实现——
   只做参数校验就隐式返回 `None`，被后一个定义完全遮蔽。已删除，并把其中有价值的
   resolution 语义说明合并进 `submit_colorize` 的文档串。
2. `batch_colorize.py` 三个阶段都在 `wait_*()` **之前**取 `time.time()`，
   导致日志里第一页恒为 `0.0s`。已改为等待返回后再计时——但那还只是修了一半：
   「提交→返回」仍包含排队时间，流水线里后提交的页会把前一页的运行时间算进来
   （0004 报 195.2s，真实 45s）。真正的修法见 3.9：改用 ComfyUI 自带的
   `execution_start → execution_success` 时间戳，排队时间单独标出。
   本文 2.4 的速度数字已按新口径复核并补注。

**另修一处注释腐烂**：`comic_downloader_gui.py` 里有一段写「必须先贴回文字再超分，
这个顺序由 `paste_stage=pre` 保证」——文字贴回功能早已按使用者意见彻底删除，
这段注释却还在把它描述成硬约束，会直接误导后续维护。已删除。
