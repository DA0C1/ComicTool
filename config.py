# -*- coding: utf-8 -*-
"""配置"""
import os
# ComfyUI
COMFY_HOST = "127.0.0.1"
COMFY_PORT = 8188
COMFY_DIR = r"D:\AI\ComfyUI_Original_New\ComfyUI"
COMFY_INPUT = os.path.join(COMFY_DIR, "input")

# 模型（已验证最优）
# 换底模前先确认这三者必须**成套**匹配，否则工作流连节点校验都过不去：
#   - DIT 必须是 Qwen-Image 2.1 架构的 DiT（UNETLoader 加载，latent 通道数 64、
#     空间压缩 8x）。换架构（SDXL/Flux/Pony 之类）不是改文件名能解决的，
#     连 UNETLoader/CLIPLoader 的节点类型和采样参数都得重写。
#   - TE 必须是 qwen_image 类型的文本编码器（CLIPLoader type="qwen_image"）。
#   - VAE 必须与 DIT 同一 latent 空间，且能编解码 8x 压缩的特征图——img2img
#     的 latent 由它 VAEEncode 出来，不匹配会直接出噪点。
# 换同架构的新 DiT 权重（例如更写实的 Qwen-Image 微调版）可以直接改 DIT 试。
DIT = "Qwen21-noctQUncensoredRealismBuiltOn_v40Base_int8_convrot.safetensors"
TE = "qwen3vl_8b_int8_convrot.safetensors"
VAE = "qwen_image_2.1_vae_bf16.safetensors"

# 上色参数
# 10 步：030 同 seed A/B（新提示词 + shift3.1）——
#   8 步：sat 0.152 / SSIM 0.737 / 边缘 0.826（结构明显掉，不用）
#   10 步：sat 0.143 / SSIM 0.752 / 边缘 0.859，81s
#   12 步：sat 0.145 / SSIM 0.754 / 边缘 0.867，91s
# 10 步与 12 步差距在噪声内，单页省约 10s（约 11%）。
COLORIZE_STEPS = 12
COLORIZE_CFG = 1.5
# 官方 Qwen-Image 蓝图在 UNET 之后接 ModelSamplingAuraFlow(shift=3.1)；
# 我们的上色工作流之前漏了这个节点。补上后同页同 seed：结构 SSIM 0.741→0.754，
# 饱和度/边缘密度不变，耗时不变。shift 只改噪声日程，不引入额外重采样。
COLORIZE_SHIFT = 3.1
# 提示词用**正向描述**：只说「要什么」（上色、保留线条网点、配色自然）。
# 旧版把「保持所有线条/人物/分镜/文字/网点/效果线/构图完全不变」堆成一句，
# 实测结构分反而更低（0.657 vs 0.741）——约束越堆，模型越容易顾此失彼。
COLORIZE_PROMPT = ("给图一这页黑白漫画上色。保留原有线条、网点与对白文字，配色自然，"
                   "明暗层次清晰，符合场景氛围。")
# 负面词只保留「驱动上色」的几项。旧表里的「文字变形/错字/重绘人物」等：
#   1) 文字已由贴回保证，写这些只会让模型去动文字；
#   2) 扩散模型对否定词的理解不可靠，"不要X"经常等于把 X 再提一次。
# 实测：短负面词（本行）sat 0.146 / SSIM 0.741；旧长表 sat 0.168 / SSIM 0.657；
# 完全去掉负面词 sat 0.122 / SSIM 0.731——颜色掉太多，所以保留这五项。
COLORIZE_NEG = "黑白, 灰度, 单色, 褪色, 低饱和"

# ---------------------------------------------------------------- 文字气泡贴回
# 写实阶段会把文字重画成错字/糊字（实测 030/036 页）。三种贴法对照后选定
# 「整气泡贴回」：从**原稿**找白底气泡，把原稿的气泡框（白底+原字）整块盖回写实图。
# 依据：Krea2 本来就没写实化气泡内部，整框贴回不损失写实感，但文字 100% 正确；
# 只贴笔画会让错字与原字重叠糊成一团（已否决），只贴内部会有白底边框色差。
# 官方 Krea2 漫画上色工作流与 ComicRestyler 走的也是「去字→上色→贴回」。
TEXT_RESTORE = True
TEXT_BUBBLE_WHITE_MIN = 185        # 白底判定：RGB 三通道最小值 ≥ 该值
TEXT_BUBBLE_MIN_AREA_RATIO = 0.004 # 气泡面积占页比例下限（低于此是字内白洞）
TEXT_BUBBLE_MAX_AREA_RATIO = 0.22  # 上限（高于此是整页留白）
TEXT_BUBBLE_MIN_INK = 30           # 气泡框内最少墨迹像素（防把空白块当气泡）
TEXT_BUBBLE_DARK_THRESH = 110      # 墨迹灰度阈值
TEXT_BUBBLE_DETECT_SCALE = 2       # 检测时的缩图倍数（BFS 提速，框再映射回原尺寸）
# ---------------------------------------------------------------- 固定工作分辨率
# 改这条链路前先看实验结论（work/_res_sweep/sweep.json，030 一页 12 组）：
# 旧链路每一步都在重采样——原稿 1175x1700 → 内部缩到 1.5MP → 二采放大 1.2x →
# 贴回时再 LANCZOS 缩回 1175x1700。四次重采样里任何一次的取整差都会变成掩膜
# 与画面的错位，而且错位量随页面变大而变大。
# 所以全流程只认**一个**工作网格：输入先缩到这个网格，上色、写实、贴回都在
# 同一网格上做，输出尺寸 == 工作网格，贴回时零重采样。
#
# WORK_MP 是工作网格的**面积**（兆像素，1024² 口径），与 ComfyUI
# ImageScaleToTotalPixels(megapixels=...) 完全同口径。为什么是 1.5 而不是更高：
#   1.5MP 掩膜 IoU 0.812、边缘密度比旧链路高 7%、耗时 98.7s；
#   2.0MP 直接崩（IoU 0.617、质心偏移 36px）——模型在这个尺寸上开始重排版面，
#   不是画质更好而是根本不守参考图。
WORK_MP = 1.5
# WORK_STEPS 是 Krea2 349 节点的 resolution_steps（VAE 8 倍下采样口径）。
# 网格的宽另按 32 对齐（Qwen 上色节点的取整口径），高由宽按原图比例推导后
# 再按 8 对齐——见 core.canon_size 的注释。1175x1700 → 1056x1528，比例误差 0.01%。
WORK_STEPS = 8

# 分辨率上限（MP = 百万像素）。这是 8GB 显存的硬护栏，不是画质偏好：
#   实测 1200×1800（2.16MP，即 resolution=0 原生）上色峰值 7.32GB / 可用 7.37GB，
#   余量只剩约 70MB。再大就是 OOM，不是变慢。
# resolution=0 表示用原图尺寸（只按 32 取整），这是当前唯一实测验证过的路径。
MAX_LATENT_MP = 2.4

# 转写实参数（两阶段：先上色再写实，低权重保文字）
# 口径：下面三个常量是「不指定预设时的兜底值」。
#   - GUI：总是按 REALISTIC_PRESET 选中档位显式下发 --realistic-denoise/strength/steps，
#          所以改界面上的档位才影响 GUI 跑出来的结果；
#   - CLI：不传 --realistic-* 时才用这里的值。
REALISTIC_LORA = "Qwen21-漫转真Anime2Real _Alpha.safetensors"
REALISTIC_STRENGTH = 0.4
REALISTIC_STEPS = 15
# denoise 决定「重绘多少」。
# 2026-10-29 之前写实流根本没用上 img2img：latent 接的是 TextEncodeQwenImage21
# 的全零输出，等于「从噪声跑 5 步 txt2img」，所以无论怎么调都是灰糊一片、文字
# 全毁。改成 VAEEncode 之后 denoise 才真正生效，文字相关从 0.01 回到 0.82。
REALISTIC_DENOISE = 0.35  # 低denoise保构图和文字
# CFG：prompt 是否真的生效的开关。1.0 = 负向条件完全绕过、正向只有一条，
# 实测换「照片级写实」prompt 与默认 prompt 跑出逐位相同的结果；>1 才有引导，
# 代价是每步两次前向（约 2.5~3 倍耗时）。
REALISTIC_CFG = 1.0
# 注意：**不要**再做「文字区贴回」。写实之后还要走重构/超分，分辨率与版面都会变，
# 原图里文字框的坐标在新分辨率下不成立；按老坐标贴回等于把一块错位的旧画面糊上去。
# 文字能不能保住，只能靠模型侧（低 denoise + 参考图条件）解决。
# 正向表述：只描述「要什么」。旧版结尾的「不要重绘文字」把"重绘文字"这个词
# 又喂给模型一次，扩散模型对否定词的理解并不可靠，容易反而去动文字。
REALISTIC_PROMPT = ("将这张彩色漫画轻微写实化。保留所有文字、对话框、人物与构图，"
                    "提升皮肤质感和真实光影，轻度照片感。")

# 写实参数预设（GUI「写实强度」下拉的档位表）
# 2026-10-29 修正 img2img 接线后重新校准：denoise 现在是**真的**生效。
#   - denoise 0.30~0.45：构图/文字/五官几乎不动，只是把平涂换成有笔触的上色感
#   - denoise 0.55~0.70：质感明显更强，但参考图条件仍把画风锁在漫画/动画区间
#   - 再往上（0.8+）不会更「照片」，只会更慢；且画面不会突破参考图风格
#   - LoRA 强度不是越高越好：Anime2Real 到 0.7 就开始洗淡墨迹，1.0 直接崩
#     （SSIM 0.000 / 结构分 0.391），0.35~0.45 是它的安全区
REALISTIC_PRESETS = {
    "保脸优先":   {"denoise": 0.30, "strength": 0.35, "steps": 15},
    "默认平衡":   {"denoise": 0.35, "strength": 0.40, "steps": 15},
    "质感更强":   {"denoise": 0.60, "strength": 0.45, "steps": 15},
}
# 注意：这三个档位**只对 Qwen 链路生效**。Krea2 引擎不吃这套数值，它跑的是社区
# 实测的固定参数（见下面 KREA2_*），理由是 Krea2 的 denoise 语义与 Qwen 完全不同
# （见 KREA2_DENOISE 注释），把 0.35 硬套过去等于让编辑模型只重画三成——
# 既不像照片又把原图网点糊成一片。所以 batch_colorize 里 krea2 分支不读这几个值。
# GUI「写实强度」下拉的默认档：必须是 REALISTIC_PRESETS 的键，否则 GUI 回落到
# 「默认平衡」并在自检里报错。改这里等于改界面默认值。
REALISTIC_PRESET = "默认平衡"

# ======================= 转写实后端：Krea2 编辑模型 =======================
# 实际下发的是整合包里的 V3 工作流（workflows/k2_v3_api.json）。采样参数
# （步数/cfg/sampler/denoise/LoRA 强度/vl_size/kv_cache/精修）全部写在 JSON 里，
# 由社区调好；Python 侧只做四件事：换输入图、注入 seed/prompt、换底模、
# 写工作网格（349 megapixels / 346 scale_by）。
# 所以这里不再保留 KREA2_STEPS/CFG/DENOISE/SAMPLER/REFINE/VL_SIZE/KV_CACHE
# 这些"看着能调、实际不生效"的旋钮——它们只会让人以为改了有用。
REAL_ENGINE = "krea2"

# 底模四件套必须成套：TE 必须是 krea2 类型（qwen3vl_4b 系列），VAE 必须能编出
# 16 通道 8x latent（qwen_image_vae，不能用 qwen_image_2.1_vae）。
KREA2_DIT = r"Krea2\Krea2-moodyREDKrea2NsfwSfw_krea2V10_fp8.safetensors"
KREA2_TE = "qwen3vl_4b_fp8_scaled.safetensors"
KREA2_VAE = "qwen_image_vae.safetensors"
KREA2_LORA = r"Krea2-功能\Krea2_Anything2RealCharacters-V3.safetensors"

# prompt 只描述「要变成什么」，版面由 reference_latents 管。
KREA2_PROMPT = "transform the image to realistic photograph"

# 编码节点：社区工作流固定用 Easy_QwenEdit2509。保留这个键只为开跑前检查
# 节点是否装了；改它不会改变工作流内容。
KREA2_ENCODE = "easy"

# 路径
INPUT_DIR = r"E:\ComicTool\input"
OUTPUT_DIR = r"E:\ComicTool\output"
LOG_DIR = r"E:\ComicTool\logs"
