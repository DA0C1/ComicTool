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
COLORIZE_STEPS = 20
COLORIZE_CFG = 1.0
COLORIZE_PROMPT = "给图一这页黑白漫画上色，保持所有线条、人物、分镜格、对话框、文字、网点、效果线、构图完全不变，只添加自然的漫画色彩。"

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
REALISTIC_PROMPT = "将这张彩色漫画轻微写实化，保持所有文字、对话框、人物、构图、位置完全不变，只提升皮肤质感和真实光影，轻度照片感，不要重绘文字。"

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
# 社区「K2-漫画转真实-V3」方案（2026-10-29 引入）。与上面 Qwen 链路是**两种范式**：
#
#   Qwen 链路：低 denoise 的 img2img。输入 latent 就是原图，denoise 决定保留多少，
#              参考图 latent 同时锁住结构**和画风**——所以 denoise 调到 0.95 也
#              变不成照片，这是架构决定的，不是参数没调对。
#   Krea2 链路：编辑模型 + Anything2Real LoRA。denoise=1.0 从纯噪声重画，原图信息
#              全部靠 conditioning 里的 reference_latents 注入（Krea2OstrisEditModelPatch
#              把参考 latent 拼成 t=0 的序列 token）。所以「照片感」来自 LoRA，
#              参考图只提供内容/版面，画风不再被锁死。
#
# REAL_ENGINE 是分叉开关：GUI/CLI 未显式指定时走这里。要回退 Qwen 链路就改成 "qwen"。
REAL_ENGINE = "krea2"

# 底模：**这是特意选定的版本，不是社区原版的临时替代**。
# 社区工作流写的是 `Krea2-ultra_v16_int8_convrot`，但本机用的是下面这个 fp8 合并版，
# 是使用者对比后主动挑的（同为 Krea2 架构，UNETLoader 直读，13.1GB / 942 张量，
# 文件头完整）。当前线上效果全部由它产生，不要以「还原社区配置」为由换掉它。
# 换底模只需换这一行——DIT/TE/VAE 三者必须成套：TE 必须是 krea2 类型
# （CLIPLoader type="krea2"，qwen3vl_4b 系列），VAE 必须能编出 16 通道 8x latent
# （qwen_image_vae 与 Krea2/Wan 系同 latent 空间，不能用 qwen_image_2.1_vae）。
KREA2_DIT = r"Krea2\Krea2-moodyREDKrea2NsfwSfw_krea2V10_fp8.safetensors"
KREA2_TE = "qwen3vl_4b_fp8_scaled.safetensors"
KREA2_VAE = "qwen_image_vae.safetensors"
KREA2_LORA = r"Krea2-功能\Krea2_Anything2RealCharacters-V3.safetensors"
# LoRA 强度：社区工作流给的是满值 1.0。Krea2 的转真 LoRA 与 Qwen 的 Anime2Real
# 不是一回事（后者 0.7 就洗淡墨迹），这个可以足量上。
KREA2_LORA_STRENGTH = 1.0

# 第一遍：编辑模型全量重画。10 步 / cfg 1.0 / euler+simple 是社区工作流原值
# （Krea2_Ostris_Edit.json 的 KSampler: seed42/fixed, steps 10, cfg 1, euler, simple, denoise 1）。
# cfg=1.0 时负向条件完全不参与（和 Qwen 链路同理），prompt 只作正向语义。
# 早前这里是 8 步（据称给 krea2_turbo 调的），本机底模不是 turbo，8 步字形没画准；
# 实测 10 步比 8 步整体锐度 +24%（026: 4748→5881，已高于原图 5484），文字不劣化。
# 20 步反而更差（036 密字掉字更严重），不是越多越好。
KREA2_STEPS = 10
KREA2_CFG = 1.0
# denoise：社区工作流走 1.0。Krea2 是编辑模型，latent 从纯噪声起步，原图只通过
# reference_latents 参与——所以 denoise 不是「重画多少」的旋钮，1.0 就是它的正常态。
# 之前为了保字试过 0.65~0.85 的中间档：原图像素漏进 latent 后会和 LoRA 的画风打架，
# 出来是「半调色 + 塑料感」，反而不如全量重画干净。文字能不能保住取决于
# kv_cache（见下）而不是 denoise。保留这个参数只为排障，正常不要动。
KREA2_DENOISE = 1.0
KREA2_SAMPLER = "euler"
KREA2_SCHEDULER = "simple"
# prompt 只描述「要变成什么」，不要重复「保持构图」——版面由 reference_latents 管，
# 写太多约束反而会让模型退化成轻微重绘。
KREA2_PROMPT = "transform the image to realistic photograph"

# 文本/参考图编码节点二选一：
#   "ostris" = 插件自带 TextEncodeKrea2OstrisEdit（官方实现，参考图按面积缩到 1024²，
#              不改宽高比；negative 需要额外零化）
#   "easy"   = 社区工作流用的 Easy_QwenEdit2509（apt_preset 插件；参考图按输出尺寸
#              crop 对齐，并额外塞 concat_latent_image）
# 两者对 Krea2 的实际差别只有参考图裁切方式：ComfyUI 的 Krea2 文本编码器会把
# system/user 前缀整段剥掉（comfy/text_encoders/krea2.py 的 template_end 逻辑），
# 所以 Easy 节点那套 Qwen-Edit 模板/系统提示词在这条链路上**根本不生效**。
#
# ⚠ 但「裁切方式」不是小事，实测（同图同 seed，均带精修）：
#     1.03MP 小页：ssim 0.4324(ostris) vs 0.4410(easy) —— 几乎无差
#     2.18MP 大页：ssim 0.2008(ostris) vs 0.4225(easy)；edge_f1 0.147 vs 0.272
#   原因是 ostris 节点内部把参考图按 **1MP 上限** 缩回（_fit_area，且从不放大），
#   而主 latent 是按 KREA2_RESOLUTION 算的（大页能到 2.18MP）：参考 token 网格与
#   目标网格对不上，编辑模型的对齐就漂了，页越大越明显。Easy 节点则是把参考图
#   对齐到**与主 latent 完全同尺寸**（社区工作流里 image1 与 latent_image 接同一
#   张图，所以 auto_resize="crop" 实际不裁，只是同尺寸对齐）。
#   另：Easy 额外塞的 concat_latent_image 对 Krea2 无效（Krea2 的 concat_keys 是
#   空的，见 comfy/model_base.py），不是差异来源。
# 结论：**默认用社区同款 easy**，只有排障/对比时才切 ostris。
# 切这个会改变续跑指纹里的 enc=，但写实阶段不可逆，已有结果的页不会被重画
# （只会提示「写实参数已变，保留旧结果」），安全。
KREA2_ENCODE = "easy"
# kv_cache 只在 LoRA 用 ai-toolkit 的 kv_cache 选项训练时才能开，否则结果会崩。
# kv_cache：**必须是 True**，这不是性能开关，是正确性开关。
# 插件文档把它写成「LoRA 用 ai-toolkit 的 kv_cache 训练时才开，普通编辑 LoRA 默认关」，
# 而 Anything2RealCharacters-V3 恰恰就是用 kv_cache 训的。关掉之后参考 token 每一步
# 都跟着进序列重算注意力，结果是：画面上叠满白色雪花光斑、对白文字被撕成碎片、
# 同一组参数换个种子就从「照片」跳到「动画 + 噪点」。
# 开启后（实测同参数同种子）伪影消失、文字逐字保住、单页 86s → 64s。
KREA2_KV_CACHE = True

# Easy_QwenEdit2509 的视觉塔处理分辨率（vl_size，面积口径 vl_size²）：
# 社区工作流用默认 384，但**实测 384 是文字崩坏的根源**——整页参考图被压到
# 约 0.15MP 喂给 Qwen3-VL，1200×1800 页上 30px 的对白字压完只剩 ~6px，模型
# 读不清就只能删字（气泡整个消失）或按画风幻觉重写（乱码）。提到 1024 后
# 同图同 seed 从「整段删除/乱码」变成「逐字正确、个别字缺失」，照片化不受
# 影响（DiT 的 reference latent 本来就是全分辨率，这里只影响视觉塔的识读）。
# 1536 无 further 收益且更慢（~172s vs ~154s），取 1024。
KREA2_VL_SIZE = 1024

# 分辨率：社区工作流是 ImageScaleToTotalPixels(megapixels=1.5) —— 按**面积**缩放到
# 1.5MP，不是短边。_ref_latent_size 的口径是 resolution² = 目标面积，所以
# sqrt(1.5e6) ≈ 1225。这个值同时决定参考图与 latent 的尺寸（两者必须一致）。
#
# ⚠ 但社区那 1.5MP 是**最终出图尺寸**（SaveImage 直接存 1.5MP）。我们的写实是
#   就地覆盖：_write_back 会把输出再缩回原图尺寸（keep_size）。于是「1.5MP 生成 →
#   放大回 2.18MP」= 先降采样再插值，实测（1200×1800 大页，easy 编码）:
#       跟随原图 res=0 : ssim 0.4225  edge_f1 0.2722  高频比 0.333
#       固定 1.5MP     : ssim 0.3187  edge_f1 0.2238  高频比 0.239
#   页越大亏得越多，这正是「A/B 测出来很好、批量跑出来糊」的第二个原因
#   （第一个是上面 KREA2_ENCODE 默认成了 ostris）。
# 所以默认改成 0 = **跟随原图**，不做无谓的降采样；超大页由 MAX_LATENT_MP 护栏
# 自动降到安全上限并告警（见 submit_realistic_krea2），不会直接判死。
KREA2_RESOLUTION = 0

# 第二遍精修：**默认关闭**。
# 社区/官方参考图 Krea2_Ostris_Edit.json（插件自带 workflow/ 目录，16 节点）逐节点读出：
#   只有 1 个 KSampler，steps 10 / cfg 1 / euler / simple / denoise 1，没有第二遍。
# 我们这遍是「解码 → 1.2 倍放大 → 重编码 → denoise 0.18 er_sde 4 步 → 缩回原尺寸」，
# 多了解码重编码和一次放大降采样，实测是净损失：
#   026: 精修开 锐度 4748 / 精修关 5881（原图 5484）
#   036: 精修开 锐度 4603 / 精修关 5739
# 想复现旧口径用 --krea2-refine on 打开。
KREA2_REFINE = False
KREA2_REFINE_STEPS = 4
KREA2_REFINE_DENOISE = 0.18
KREA2_REFINE_SAMPLER = "er_sde"
KREA2_REFINE_SCALE = 1.2

# 补色后处理（见 postproc.py）
# E2 实测：15/20/28 步对结构分与高频比几乎无影响（0.716/0.715/0.706），
# 网点变淡与白底泛米黄来自 denoise=1.0 的完全重绘，只能在后处理上补。
# POSTPROC_WHITEN：白点归一化强度。1.0 = 按原图纯白区把输出拉回纯白。
#   已验证：白底染色指标 0.054 → 0.020，彩色区饱和度不受影响，且幂等（重跑无副作用）。
POSTPROC_WHITEN = 1.0
# POSTPROC_INJECT：墨迹高频回注强度（把原图线条/文字叠回写实结果，保真对白）。
#   写实(Krea2)走 denoise=1.0 完全重绘，会把漫画文字/网点糊掉——这正是 EVA 第一章
#   跑批发现的问题。reinject_ink_detail 已用 sat_gate=0.20 门控：输出已上色的区域不回注，
#   所以彩色块不会被黑白网点浑浊。实测 inject=0.7 文字恢复最佳、无脏污/重影副作用。
#   此值同时作用于补色与写实两阶段（均为 denoise=1.0 重绘，都需要回注保线条）。
POSTPROC_INJECT = 0.7

# 路径
INPUT_DIR = r"E:\ComicTool\input"
OUTPUT_DIR = r"E:\ComicTool\output"
LOG_DIR = r"E:\ComicTool\logs"
