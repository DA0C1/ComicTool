# -*- coding: utf-8 -*-
# ============================================================
# v3.15 2026-10-30 界面重构：尺寸伸缩 + 视觉重做
#   U1  底部操作条移出滚动区：旧版按钮行和设置一起滚动，900px 高度下要滚到底
#       才看得见「开始下载」。现在固定在下沿，主操作永远可见。
#   U2  新增 FlowRow 流式行容器：Tk 的 pack/grid 都不会折行，一行挤五六个控件时
#       窗口一拉窄就把末尾控件挤出屏幕（旧版 1024 宽「管理/关于」消失就是这个）。
#       现在按可用宽度自动折行，720x560 也不溢出（巡检 0 问题）。
#   U3  三张卡片分区（素材与下载 / 自动补色 / 任务总览），标题带色条与副标题，
#       层级靠亮度差 + 1px 描边而不是阴影（Tk 没有阴影）。
#   U4  DPI 感知 + 窗口几何持久化：高分屏不再被系统位图放大变糊；退出时记住
#       尺寸和位置（含多屏越界校验），下次打开原样。对话框统一按屏幕缩放并居中。
#   U5  ttk 控件全面深色化：原先只有「翻译引擎」一个下拉用了 Dark 样式，其余是
#       ttk 默认浅色，在深色面板上像一块白补丁；进度条收细、滚动条收窄。
#
# v3.14 2026-10-30 本地素材导入 + 补色前输入预检
#   I1  新增「导入本地素材…」：把 目录/多图/PDF/CBZ 整理成补色批次目录，统一
#       重命名为 0001.png…。补色管线是按字典序遍历的，命名乱序等于页序错乱。
#   I2  PDF 拆页优先抽内嵌原图（不重采样、不损细节），并识别「一页图 + 夹空白页」
#       的 calibre 式排版：自动跳过空白页（EVA 第1卷 349 个 PDF 页 → 174 逻辑页），
#       否则页序整体错位、还会混进一堆纯白页。
#   I3  导入时按饱和度决定转不转灰度（阈值 0.10，与 batch_colorize._is_colored
#       逐字同口径）：彩页保原彩、正文转灰度。旧流程无差别转灰度会把彩扉页洗掉。
#   I4  补色前自动预检 intake.inspect_dir：低分辨率 / 跨页横图 / 重复页 / 图标级
#       小图 / 读不出。error 级默认拒绝启动（default=no），warn 级提示后放行。
#   I5  预检只抽样 24 页算饱和度（必含前 6 页，封面扉页都在前面）：全量解码
#       173 页要 8.6 秒，抽样后 1.5 秒——它卡在「点补色」到「GPU 启动」之间。
#   I6  线程纪律：导入线程只碰纯数据，所有 Tk 调用回到主线程。踩过 worker 里
#       直接 src_var.get() 抛 "main thread is not in main loop"——Tcl 是单线程的。
# ============================================================
# v3.7.0 2026-10-27 漫集 MangaKit 补色质量闭环（打通与 colorize_batch.ps1 的参数断层）
#   Q1  文字贴回升级：TextPasteMethod 默认 union（OCR ∪ 启发式；OCR 依赖缺失自动降级），
#       文字还原率 6.1% -> 100%（基准页实测）
#   Q2  气泡白底还原：AI 会把对话气泡内部涂成彩色，按"内含文字的大面积白连通域"识别
#       并还原白底黑字，气泡白度 1.3% -> 99.6%
#   Q3  拼接策略可切换：新增「接缝同步(MultiDiffusion)」开关 -> ps1 -TileSync md
#       （接缝指标 1.26/1.26 -> 0.94/0.89，代价显存 +约 3GB）
#   Q4  CLIP 自动选参考：开启后交给 ps1 -AutoRef（视觉相似度匹配），关闭退回页号邻近
#   Q5  默认步数 25 -> 40（实测质量收益明显）
#   Q6  修复：主界面日志区 grid 行号与补色设置行冲突（row 10/11 重复，控件重叠）
#   Q7  修复：管理窗口补色线程未收到 tile 参数，触发 NameError（该入口此前不可用）
#   Q8  新增常量 MANGANINJA_TILE_SYNC / MD_OVERLAP / TEXT_METHOD / CLIP_REF，并纳入设置持久化
# ============================================================
# 修改记录（任务单：漫画下载器修复任务单_交接执行AI.md）
#   2026-09-24 P0-1  UA 改为请求级 headers，消除共享 Session 并发写竞态
#   2026-09-24 P0-2  start_download 增加运行中重复启动拦截
#   2026-09-24 P1-3  取消分支返回独立状态，汇总拆分 成功/失败/取消
#   2026-09-24 P1-4  新增 final_failed 最终失败口径（终检补拉回计）
#   2026-09-24 P1-5  get_connector 接线 _download_one，注册即生效
#   2026-09-24 P1-6  窗口拉取改 as_completed 边返回边落盘，拉取侧节流
#   2026-09-24 P1-7  配置/缓存/日志迁移 %APPDATA%\ComicDownloader（自动迁移旧文件）
#   2026-09-24 P1-8  _flush_loop 逐条 try/except，单条异常不再中断整批
#   2026-09-24 P1-9  HTTP 错误包装为中文提示（404/5xx/网络）
#   2026-09-24 P2-9   settings.json / translate_cache.json 原子写（tmp + os.replace）
#   2026-09-24 P2-10 日志区换 tk.Text + 深色 ttk.Scrollbar
#   2026-09-24 P2-11 关于/提示对话框自绘深色 TopLevel
#   2026-09-24 P2-12 主按钮 hover 提亮 #6aa3ff，输入控件选中高亮
#   2026-09-24 P2-14 标题栏带版本号，新增「关于」对话框（版本/构建日期/支持站点）
#   2026-09-24 P2-15 高级选项默认折叠（▾/▴ 切换）
#   2026-09-24 P2-16 翻译额度常驻状态卡（剩余 N 字符/未知）
#   2026-09-24 P2-17 CBZ 打包失败显式提示
#   2026-09-24 P2-18 粘贴改为光标处插入
#   2026-09-24 P2-19 批量失败后「重试失败」按钮（仅重交失败链接）
#   2026-09-24 P2-20 下载完成通知（弹窗置顶，可 _no_notify 关闭）
#   2026-09-24 P2-21 长路径总长校验（out_root+final_name >240 拦截并提示）
#   2026-09-24 P2-22 风控刷新接口窗口内回传复用；fallback 在 api3/api2/api5 轮换
#   2026-09-24 P2-23 open_folder 的 os.startfile 异常防护
#   2026-09-24 P2-24 翻译缓存上限 2000 条，超限淘汰最旧
#   2026-09-24 P2-26 JUNK_TITLES 统一包含匹配
#   2026-09-24 P2-27 settings.json / 下载日志.txt 写 utf-8-sig
#   2026-09-24 P2-28 新增 --self-test 核心逻辑自检（9 项断言）
#   2026-09-24 P2-29 版本管理：APP_VERSION 常量 + 源码固定回写 E:\ComicTool
#   2026-09-24 P2-33 图片接口显式表单 Content-Type（缺省返回 0 致整本空下载）；0 页不再写 .done
#   2026-09-24 P2-34 空页未刷到新接口时轮换 fallback 接口；每本开始重置风控刷新状态防跨本串扰
#   2026-09-24 P2-30 build.bat 固化构建流程；清理根目录旧 exe/build/spec.bak/err 日志
#   2026-09-24 P2-31 链接输入框首次使用占位提示
#   2026-09-24 P2-32 并发/限速输入 FocusOut 即时校验，非法标红提示
# ============================================================
# v3.5.1 2026-09-24 漫集 MangaKit 全面检查优化（性能/质量/体验/健壮性）
#   P3.5.1-1  base64 响应改字节流（resp.content）直解，省 32.4% 解码开销；_parse_base64_payload 抽取复用
#   P3.5.1-2  PNG 落盘压缩级 6→3（compress_level），耗时省 23.1%，体积不变（无损）
#   P3.5.1-3  CBZ/图片扩展名、超时、失败阈值等魔法数字集中为常量（HTTP_TIMEOUT/IMAGE_EXTS/…）
#   P3.5.1-4  管理窗口扫描改 os.scandir 单次遍历（_manager_scan_entries），扫描提速约 1.3x
#   P3.5.1-5  下载进度消息节流（0.15s 合并），3000 页消息量减少约 87.5%
#   P3.5.1-6  限速改单侧计费（仅拉取侧），实测吞吐由设定值 50% 恢复至 100%
#   P3.5.1-7  翻译缓存改脏标记延迟写盘（批内 1 次落盘），写盘次数省约 98%
#   P3.5.1-8  连续写失败达阈值（磁盘不足/损坏）立即中止，避免无限循环空拉
#   P3.5.1-9  翻译/LLM 请求改共享 Session（连接复用 keep-alive），不再每次新建连接
#   P3.5.1-10 管理窗口默认根目录改用当前保存目录（原恒为空退化为用户主目录）
#   P3.5.1-11 模块级 check_updates 改名 read_done_mark，消除与类方法同名歧义
#   P3.5.1-12 配置损坏自动备份 .corrupt-时间戳 后降级，避免覆盖丢失原始配置
#   P3.5.1-13 退出时显式关闭单实例端口锁；长函数拆分（_download_one/_build_ui 抽子函数）
#   P3.5.1-14 _parse_page_vars/_probe_missing_pages 抽取复用；_manager_manga_info 合并两次 listdir
#   P3.5.1-15 --self-test/--smoke-test 断言补强（v3.5.1 新常量与函数回归覆盖）
# ============================================================
# v3.6.1+ 2026-09-28 漫集 MangaKit 整合优化（版本号暂不计，待确认正式版再记）
#   C1  补色开关化：下载设置区「下载完成后自动补色」Checkbutton 常驻可勾选；
#       管理窗口「补色」旁新增「补色设置」入口，按需启停补色
#   C2  模型预热与卸载：ComfyUI 冷启动期间给出「模型加载中」反馈，批任务完成后
#       释放显存，避免下一次冷启动前显存被占满
#   C3  缓存与日志清理：error.log 超 2MB 按 error.log.1/.2/.3 轮转，启动时清理超
#       30 天旧日志，不污染 E 盘正式目录
#   C4  --self-test/--smoke-test 新增启停、日志清理、补色命令拼装断言
#   注：本段的「彩页检测 / 参考池 / 参考图三职责分离」已于 2026-10-29 整体删除。
#       参考图方案本身已放弃（会把人物发色强行同化），后端不再接收任何参考图，
#       因此这套只服务于参考图选择的代码没有任何生产调用方，留着只会误导维护者。
# ============================================================
# v3.6.1 2026-09-28 漫集 MangaKit 补色工作流完善（一键补色 → 彩色CBZ → 状态追踪）
#   注：本段 V3.6.1-2（另存彩色CBZ）/ V3.6.1-5（自定义参考图）/ V3.6.1-7（彩色CBZ断言）
#       所述功能均已在 2026-10-29（v3.13.1）移除，仅作历史记录保留。
#   V3.6.1-1  漫画管理窗口新增「补色」操作：对已下载漫画目录一键触发 MangaNinja 补色，
#             独立于下载流程，弹窗实时显示进度与结果（第X/Y张、单张均耗、预计剩余）
#   V3.6.1-2  补色完成后自动将 *_colorized.png 打包为彩色版 CBZ 导出：条目名还原为
#             页序（0001.png…）并与 cover.png 封面同构，输出与正文 CBZ 同级，
#             命名 <漫画名>_colorized.cbz 区分
#   V3.6.1-3  补色进度细化：解析 infer_fp16.py 输出的 [PROGRESS] 行，显示当前第几张/
#             总张数、单张耗时、预估剩余时间；ps1 增加 -OnlyFiles 支持只处理待补线稿
#   V3.6.1-4  补色失败自动重试一次（seed 不变），仍失败则跳过并统计报错
#   V3.6.1-5  参考图可自定义：设置区参考图支持目录内任意文件名（自动解析为
#             out_dir/文件名）或绝对路径，不再限定 cover.png
#   V3.6.1-6  补色状态追踪：colorized 目录内写 .colorized.json 记录已完成线稿，
#             重复触发自动跳过已完成项，避免重复消耗推理时间
#   V3.6.1-7  --self-test/--smoke-test 新增彩色CBZ/状态追踪/跳过逻辑断言
# ============================================================
# v3.6.0 2026-09-24 漫集 MangaKit 集成 MangaNinja 本地上色（下载 → 自动补色 → 导出闭环）
#   V3.6.0-1  新增「自动补色」设置区：启用开关、MangaNinja 脚本/conda Python 路径、
#             参考图来源（默认首页封面 cover.png）、补色输出目录、步数/seed/channels_last
#   V3.6.0-2  下载成功（saved>0）且启用补色时，自动以封面为参考图、目录内 PNG 序列为线稿，
#             调用 colorize_batch.ps1（单参考图+多线稿目录模式）补色并导出，UI 实时显示进度
#   V3.6.0-3  补色产出写 <输出目录>/colorized/，与原下载目录隔离；失败不中断下载结果展示
#   V3.6.0-4  --self-test 新增补色参数常量/路径断言；--smoke-test 新增 run_manganinja_colorize 注册断言
# ============================================================
# v3.5.2 2026-09-24 漫集 MangaKit 测试驱动优化（真实站点 e2e + 压力/边界测试）
#   P3.5.2-1  终检仍有失败页时不写 .done（防批量重跑跳过致缺页永久丢失；重跑断点续爬只补缺失页）；
#             缺页时 CBZ 明确提示暂缺页，补全重跑自动重建；metadata 与 .done 解耦始终写入
#   P3.5.2-2  _probe_missing_pages 断点探测扩展名补 jpeg（无 PIL 环境落盘 .jpeg 后续爬误判缺失重复拉取）
# ============================================================
# v3.5.0 2026-09-24 漫集 MangaKit N7/N8/N9 落地（保持名称不变）
#   N7  内置轻量预览与坏页标记：漫画管理窗口缩略图预览、逐页解码校验识别坏页、
#       .badpages.json 持久化标记、双击大图预览
#   N8  批量管理：删除(回收站优先)/移动/重命名/查重/封面整理，操作前二次确认
#   N9  站点模板新增 smallcolor（web.smallcolor.cfd，实测 HTTP 200 可用）
#   FIX save_image_convert 解码失败清理补上 png_path，防半成品被误判正常页
# ============================================================
# v3.4.0 2026-09-24 漫集 MangaKit 品牌化 + 产品完善落地（N1-N6 + 5.2）
#   N1  站点适配模板化：xiaoxiaocomic 逻辑抽象为站点 JSON 配置，新站点免改代码
#   N2  翻译引擎切换 UI：MyMemory / 自定义 LLM API（endpoint+key+model），附额度显示
#   N3  技术债清理：docstring 非法转义 \C -> \\C；模块级状态加 threading.Lock
#   N4  追更检测：对已下载(.done)漫画检测源站新页并增量补下
#   N5  元数据输出：漫画名/译名/封面/来源/下载时间写入目录内 JSON
#   N6  下载历史面板：批次记录（时间/链接/结果/耗时/失败页）+ 一键重试失败项
#   5.2 界面品牌化：标题区品牌名+副标语、任务总览条、主按钮品牌色、日志清空/复制
# ============================================================
"""
漫画批量下载工具（GUI 版 v3）
============================
支持两种输入：
  1. 目录页（如 http://web.smallcolor.cfd/archives/10273/）：
     自动提取漫画名 -> 日译中 -> 自动跳转阅读页 -> 整本下载
  2. 阅读页（如 http://img.xiaoxiaocomic.top/?ur=comic/2026/10273）：直接下载

设计要点：
  - 广告规避：广告跳转均由页面 JS 触发，本工具用 requests 直连（不执行 JS），
    天然规避；只跟随 HTTP 层重定向，Referer 限定来源。
  - 占用优化：逐张下载落盘，不整本缓存内存；日志区有上限；会话用完即关。
  - 文件安全：目录名清洗、路径白名单校验、空文件/损坏文件自动删除重试、
    已存在且大小>0 的文件跳过（断点续爬）。
  - 内存防泄露：后台线程与 UI 通过队列单向通信，线程退出即清理引用；
    UI 定时批量刷新，避免回调积压。
"""

import argparse
import base64
import concurrent.futures
import hashlib
import html as html_mod
import json
import os
import queue
import random
import html
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import zipfile
from io import BytesIO
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

# 拖拽依赖：装了 tkinterdnd2 就启用，没装自动降级为「导入TXT」按钮
try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    _DND_OK = True
except Exception:
    _DND_OK = False
from PIL import Image, ImageTk

import requests

try:
    from PIL import Image
    HAS_PIL = True
except Exception:
    Image = None
    HAS_PIL = False

try:
    from PIL import ImageTk
    HAS_IMAGETK = True
except Exception:
    HAS_IMAGETK = False

# ---------------------------------------------------------------- 版本
APP_VERSION = "3.15.0"   # v3.15=界面重构（卡片式分区 + 自适应折行 + 底栏固定 + DPI/几何持久化）
                         # v3.14=本地素材导入(目录/多图/PDF/CBZ) + 补色前输入预检
                         # v3.13.1=参考图链路整体移除(-1400行) + 写实强度预设接入界面 + 单链路收口
                         # v3.13=文字贴回改为气泡优先(bubble)定位；OCR 后端修复（文字贴回后已随该功能一并移除）
                         # v3.12=权重预检与引擎降级 + 超分开关(VOSR2) + 批量层OOM降档/原子替换 + KV cache off 语义修正
                         # v3.12.1=修正 qwen21 不存在的补色LoRA + MOSS引擎路由 + 加载器字段名校验
BUILD_DATE = "2026-10-30"   # P2-14：构建日期（关于对话框展示）
TRANSLATE_CACHE_MAX = 2000   # P2-24：翻译缓存上限（条），超出按插入顺序淘汰最旧

# P3.5.1-3：v3.5.1 优化常量（集中管理魔法数字，便于统一调整）
HTTP_TIMEOUT = 30            # 页面/图片请求超时（秒）
TRANSLATE_MAX_LEN = 450      # 单次翻译文本长度上限（字符）
PNG_COMPRESS_LEVEL = 3       # PNG 落盘压缩级（3 级：速度/体积平衡，实测耗时省 23% 体积不变）
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
CBZ_EXTS = (".png", ".jpg", ".jpeg", ".webp")
MAX_NAME_LEN = 120           # 目录名最大长度（原内联 120）
FAIL_STREAK_LIMIT = 3        # 连续拉取/写入失败中止阈值
LOG_LIMIT = 500              # 日志区最大行数（原内联 500）
MSG_BATCH = 300              # 单次 UI 刷新最大消息数（原内联 300）
PROGRESS_THROTTLE = 0.15     # 进度消息节流间隔（秒）
SINGLETON_PORT = 37465       # 单实例回环端口锁

# V3.6.0：本地上色集成常量（下载→自动补色→打包闭环）
# 说明：ps1 / conda-python / 分块拼接 / 文字贴回 / CLIP 参考这一整套常量已随
# 「管理窗口 ps1 分支」一并删除——它们驱动的 pipeline/colorize_batch.ps1 从未存在过。
MANGANINJA_DEFAULT_STEPS = 10   # 下面 import config 后会与 COLORIZE_STEPS 同步
MANGANINJA_DEFAULT_SEED  = 0  # 0=随机
# v3.11：补色引擎 / 分辨率 / 风格（Qwen-Image-2.1 与 MOSS 走 ComfyUI，MangaNinja 走 ps1）
COLORIZE_BATCH_PY        = r"E:\ComicTool\batch_colorize.py"
COMFY_PYTHON_EXE         = r"D:\AI\ComfyUI_Original_New\ComfyUI\.venv\Scripts\python.exe"
# 分辨率：真的会传进 TextEncodeQwenImage21（见 core.colorize）。它不是画质旋钮，
# 而是「参考图/潜变量尺寸」——直接决定显存峰值。
# 实测 1200×1800 原生 = 2.16MP，峰值 7.32GB / 可用 7.37GB，再往上就是 OOM。
COLORIZE_RES_DEFAULT     = "原生"        # 原生=0：保持原图尺寸（唯一实测验证过的路径）
# 工作网格固定为 1.5MP（core.canon_size），上色阶段选别的尺寸只会让写回多一次
# 重采样。选项收成单值，旧配置里的 "1.5MP" 之类不会被恢复。
COLORIZE_RES_OPTIONS     = ("原生",)
COLORIZE_REALISTIC       = False        # False=平涂赛璐璐贴线稿；True=写实重绘
# v3.12：超分。补色阶段只出 1.5MP 左右，4K 靠一步式超分顶上去。
# 注意：VOSR2 首次运行要拉约 7GB 模型。
COLORIZE_UPSCALE_OPTIONS = ("不超分", "VOSR2 ×2", "VOSR2 ×3", "VOSR2 ×4")
COLORIZE_UPSCALE_DEFAULT = "不超分"     # 默认关：VOSR2 首次运行要拉约 7GB 模型
# VOSR2Upscale 的 upscale 是 Int 输入，只支持整数倍
COLORIZE_UPSCALE_LABELS  = {"不超分": (None, 1),
                             "VOSR2 ×2": ("vosr2", 2),
                             "VOSR2 ×3": ("vosr2", 3),
                             "VOSR2 ×4": ("vosr2", 4)}


def _upscale_args(label):
    """界面选项 -> (--upscale 值, 倍数)；认不出按不超分（绝不因脏配置崩）。"""
    return COLORIZE_UPSCALE_LABELS.get(str(label or "").strip(), (None, 1))


# 写实强度预设：denoise 是「重绘幅度」，也是写实流把文字/五官重画坏的第一变量。
# 数值的唯一来源是 config.REALISTIC_PRESETS，GUI 只负责选档和透传，不另存一份数值，
# 否则改了 config 界面还在用旧值，A/B 的结论就不可信。
try:
    import config as _app_cfg
    COLORIZE_REALISTIC_PRESETS = {
        str(k): dict(v) for k, v in (getattr(_app_cfg, "REALISTIC_PRESETS", {}) or {}).items()}
    COLORIZE_REALISTIC_DEFAULT = str(getattr(_app_cfg, "REALISTIC_PRESET", "") or "")
except Exception:
    # 打包/精简部署下 config.py 缺失也不能让整个界面起不来
    COLORIZE_REALISTIC_PRESETS = {}
    COLORIZE_REALISTIC_DEFAULT = ""
if not COLORIZE_REALISTIC_PRESETS:
    # config.py 缺失时的兜底表，数值必须与 config.REALISTIC_PRESETS 保持一致
    # （自检 v313_preset_fallback_sync 会比对，防止打包环境里悄悄跑另一套参数）
    COLORIZE_REALISTIC_PRESETS = {
        "保脸优先": {"denoise": 0.30, "strength": 0.35, "steps": 15},
        "默认平衡": {"denoise": 0.35, "strength": 0.40, "steps": 15},
        "质感更强": {"denoise": 0.60, "strength": 0.45, "steps": 15},
    }
if COLORIZE_REALISTIC_DEFAULT not in COLORIZE_REALISTIC_PRESETS:
    COLORIZE_REALISTIC_DEFAULT = "默认平衡"

# 上色步数跟随后端：GUI 会把 --steps 显式下发，写死一个旧值会盖掉 config 的
# 调优结果（12→10 步的收益在 GUI 上会完全消失）。
try:
    MANGANINJA_DEFAULT_STEPS = int(getattr(_app_cfg, "COLORIZE_STEPS",
                                           MANGANINJA_DEFAULT_STEPS))
except Exception:
    pass

# 补色子进程收尾判定。summary 行由 batch_colorize 输出：
#   [PROGRESS] summary ok=12 fail=0 skip=3 cached=3 total=15
_CZ_SUMMARY_RE = re.compile(
    r"summary\s+ok=(?P<ok>\d+)\s+fail=(?P<fail>\d+)\s+skip=(?P<skip>\d+)")
# 补色子进程的「空闲超时」：多久没有任何输出就判卡死。
# 注意这是**空闲**超时，不是整批总时长——整批总时长的写法是定时炸弹：
# 原来写 4 小时，而 200 页 × 85s ≈ 4.7 小时，跑到 4 小时整就正好把正在跑的那页
# 砍掉，前面全白干，而且用户完全不知道为什么。现在只要子进程还在吐 [PROGRESS]
# 就不算超时，只有 ComfyUI 真挂住（一页超 15 分钟没动静）才触发。
COLORIZE_IDLE_TIMEOUT_SEC = None

# 机器可读进度行（batch_colorize 每完成一页发一条）：
#   [PROGRESS] progress stage=color done=4 total=12 eta=312
# 有了它界面才能画**确定**进度条：以前整条补色只有一个走马灯（indeterminate），
# 用户既不知道第几页也不知道还剩多久，只能盯日志猜。
_CZ_PROGRESS_RE = re.compile(
    r"progress\s+stage=(?P<stage>\w+)\s+done=(?P<done>\d+)\s+"
    r"total=(?P<total>\d+)\s+eta=(?P<eta>\d+)")
_CZ_STAGE_CN = {"color": "上色", "real": "转写实", "up": "超分"}


def _fmt_dur(sec):
    """秒 -> mm:ss（超过 1 小时给 h:mm:ss）"""
    try:
        sec = int(max(0, sec))
    except (TypeError, ValueError):
        return "--"
    if sec >= 3600:
        return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)
    return "%02d:%02d" % (sec // 60, sec % 60)


def _parse_cz_progress(body):
    """解析进度行，返回 (stage, done, total, eta)；不是进度行返回 None。"""
    m = _CZ_PROGRESS_RE.search(body or "")
    if not m:
        return None
    try:
        return (m.group("stage"), int(m.group("done")),
                int(m.group("total")), int(m.group("eta")))
    except (TypeError, ValueError):
        return None


def _cz_progress_text(stage, done, total, eta, prefix=""):
    """进度行 -> 人话。total=0 时只报阶段（后端还没发总数）。"""
    cn = _CZ_STAGE_CN.get(stage, stage or "-")
    if not total:
        return f"{prefix}{cn}…"
    pct = done * 100.0 / total
    left = f" · 剩余 {_fmt_dur(eta)}" if eta > 0 else ""
    return f"{prefix}{cn} {done}/{total}（{pct:.0f}%）{left}"


# ---------------------------------------------------------------- 补色单链路
# 主界面「开始」和漫画管理窗口的「补色」都走这一条路径。历史上这里有两套实现：
# 一套调 batch_colorize.py，另一套调 pipeline/colorize_batch.ps1 —— 后者在本机
# 从未存在过，所以那条路径上的参考池/CLIP 匹配/彩色 CBZ 全部是空转。
_URL_RE = re.compile(r"https?://[^\s<>\"'，。；：！？、）】》」』]+", re.I)
_URL_TRAIL = ".,;:!?)]}>&=% ，。；：！？、）】》」』'\""


def _url_clean(cand):
    """去掉包裹符和尾部标点；成对的右括号保留（维基这类 URL 会用到）。"""
    s = html.unescape(cand).strip().strip("<>\"'")
    # 紧贴正文的中文：只在中文段前面是 ASCII 字母/数字/#/& 时裁掉。
    # 这样 .../a这是说明 会裁，而 .../路径 这种真中文路径会保留。
    m = re.search(r"(?<=[A-Za-z0-9#&])[\u4e00-\u9fff]+$", s)
    if m:
        s = s[:m.start()]
    while s and s[-1] in _URL_TRAIL:
        if s[-1] == ")" and s.count("(") >= s.count(")"):
            break
        if s[-1] == "]" and s.count("[") >= s.count("]"):
            break
        s = s[:-1]
    return s


def _url_valid(u):
    """只认 http/https + 有主机名；主机必须有域名点、localhost 或 IPv4。"""
    try:
        p = urlsplit(u)
        if p.scheme.lower() not in ("http", "https"):
            return False
        host = (p.hostname or "").strip()
        if not host:
            return False
        if "." not in host and host != "localhost" and not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host):
            return False
        _ = p.port          # 端口非法会抛 ValueError
        return True
    except Exception:
        return False


_TRACK_PARAMS = {"spm", "from", "share_token", "timestamp", "share_source"}


def _url_key(u):
    """归一化键：协议/主机小写、默认端口去掉、末尾斜杠去掉、去跟踪参数和 fragment。"""
    p = urlsplit(u)
    host = (p.hostname or "").lower()
    try:
        port = p.port
    except Exception:
        port = None
    netloc = host + (":%d" % port if port and port not in (80, 443) else "")
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if not k.lower().startswith("utm_") and k.lower() not in _TRACK_PARAMS]
    return urlunsplit((p.scheme.lower(), netloc, p.path.rstrip("/"), urlencode(q), ""))


_CHAPTER_NAME_RE = re.compile(
    r"(第\s*[\d一二三四五六七八九十百千零〇两]+\s*[话話集回巻卷册冊部篇期季])"
    r"|(\b(?:ch|vol|ep|chapter|episode)\.?\s*\d+)"
    r"|(\d+\s*[话話集回巻卷册冊季])"
    r"|(\d{2,4}\s*$)", re.I)


def _looks_like_chapter_name(text):
    s = (text or "").strip()
    if not s:
        return False
    if s.startswith(("名:", "名称:", "title:")):
        return True
    return bool(_CHAPTER_NAME_RE.search(s))


def parse_url_items(text):
    """解析输入：返回 (urls, overrides)。

    支持两种写法：
      https://a.com/1
      https://a.com/2 | 海贼王 第1091话
    竖线两侧哪边是链接都行；没有竖线的行按普通链接处理。
    """
    urls = extract_urls(text)
    overrides = {}
    for line in (text or "").splitlines():
        if "|" not in line:
            continue
        left, right = line.split("|", 1)
        for a, b in ((left, right), (right, left)):
            found = extract_urls(a)
            name = b.strip()
            # 只认「像章节名」的一侧：聊天里「推荐 | https://…」不会被误当目录名
            if found and _looks_like_chapter_name(name):
                overrides[found[0]] = name
                break
    return urls, overrides


def _extract(text):
    """返回 (urls, 候选数, 无效数, 重复数)。"""
    out, seen = [], set()
    cands = invalid = dup = 0
    for m in _URL_RE.finditer(text or ""):
        cands += 1
        u = _url_clean(m.group(0))
        if not _url_valid(u):
            invalid += 1
            continue
        k = _url_key(u)
        if k in seen:
            dup += 1
            continue
        seen.add(k)
        out.append(u)
    return out, cands, invalid, dup


def extract_urls(text):
    """从任意文本提取 http/https 链接：清洗边界 → 校验 → 归一化去重。"""
    return _extract(text)[0]


def extract_urls_report(text):
    """返回 (urls, 候选数, 无效数, 重复数)，供界面提示提取质量。"""
    return _extract(text)


def _build_colorize_cmd(line_dir, style="manga", steps=None, seed=0,
                        up_mode=None, up_factor=1, keep_versions=True,
                        pipeline_v2=True, **kwargs):
    """构造 batch_colorize.py 的命令行（v2 唯一管线）。"""
    cmd = [COMFY_PYTHON_EXE, COLORIZE_BATCH_PY,
           "--line-dir", line_dir,
           "--out-dir", line_dir,
           "--style", "realistic" if style == "realistic" else "manga",
           "--steps", str(int(steps or MANGANINJA_DEFAULT_STEPS)),
           "--keep-versions" if keep_versions else "--no-keep-versions"]
    if seed and int(seed) > 0:
        cmd += ["--seed", str(int(seed))]
    if up_mode:
        cmd += ["--upscale", up_mode, "--upscale-factor", str(int(up_factor or 1))]
    cmd += ["--v2"]
    return cmd


def comfy_queue_busy(timeout=1.5):
    """探测 ComfyUI 队列里有没有任务（正在跑或排队中）。

    为什么需要它：清理队列发的是 `/interrupt`，打断的是**此刻正在跑的那个任务**，
    不管它是谁提交的。任何"顺手清理一下"的路径都会把别人正在跑的出图实验整页打掉
    （ComfyUI 日志里只留一句 `Global interrupt (no prompt_id specified)`）。

    探测不到（ComfyUI 没起 / 端口不通 / 网络错误）一律按"不忙"处理：这种时候
    `/interrupt` 打不到任何东西，清理本身是空操作。
    只读，不改任何状态；也不触发 ComfyUI 启动。
    """
    import urllib.request as _u
    host, port = "127.0.0.1", 8188
    opener = None
    try:
        # 用 sys.modules 里已经加载的 core 读地址：core 若已在跑，说明地址就是
        # 用户在用的那份；没加载过也不主动 import（自检不该拉起后端模块）。
        _mod = sys.modules.get("core")
        if _mod is not None:
            host = getattr(_mod, "COMFY_HOST", host)
            port = getattr(_mod, "COMFY_PORT", port)
            opener = getattr(_mod, "_local_open", None)
        else:
            try:
                import config as _cfg   # 只有 host/port 这种纯常量，无副作用
                host = getattr(_cfg, "COMFY_HOST", host)
                port = getattr(_cfg, "COMFY_PORT", port)
            except Exception:
                pass
    except Exception:
        pass
    url = "http://%s:%s/queue" % (host, port)
    try:
        if opener is not None:
            raw = opener(url, timeout=timeout).read()
        else:
            # 不走系统代理：本机回环被代理挡掉的坑 core 里已经踩过一次
            raw = _u.build_opener(_u.ProxyHandler({})).open(
                url, timeout=timeout).read()
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    return bool(data.get("queue_running") or data.get("queue_pending"))


def _selftest_purge_allowed(purge_comfy=False):
    """自检能不能清 ComfyUI 队列：默认不能，必须 --purge-comfy 且队列空闲。

    自检本身不该有破坏性副作用。历史上这条路径会调 `core.clear_comfy_queue()`，
    把同时在跑的 GPU 实验整页打掉——那是别人的工作，不是本进程的任务。
    """
    if not purge_comfy:
        print("[SKIP purge] 自检默认不清理 ComfyUI 队列"
              "（需要时显式加 --purge-comfy，且队列必须空闲）", flush=True)
        return False
    if comfy_queue_busy():
        print("[SKIP purge] ComfyUI 有任务在跑，跳过清理", flush=True)
        return False
    return True


_JOB_HANDLE = None


def _ensure_job_object():
    """Windows Job：GUI 退出时自动杀掉所有补色子进程，避免孤儿进程抢锁/抢 GPU。"""
    global _JOB_HANDLE
    if _JOB_HANDLE:
        return _JOB_HANDLE
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [("ReadOperationCount", ctypes.c_ulonglong),
                        ("WriteOperationCount", ctypes.c_ulonglong),
                        ("OtherOperationCount", ctypes.c_ulonglong),
                        ("ReadTransferCount", ctypes.c_ulonglong),
                        ("WriteTransferCount", ctypes.c_ulonglong),
                        ("OtherTransferCount", ctypes.c_ulonglong)]

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class EXT(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC),
                        ("IoInfo", IO_COUNTERS),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        _JOB_HANDLE = k32.CreateJobObjectW(None, None)
        info = EXT()
        info.BasicLimitInformation.LimitFlags = 0x2000   # KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(_JOB_HANDLE, 9, ctypes.byref(info), ctypes.sizeof(info))
    except Exception:
        _JOB_HANDLE = None
    return _JOB_HANDLE


def _run_colorize_job(cmd, on_line=None, timeout=COLORIZE_IDLE_TIMEOUT_SEC,
                      should_stop=None, purge=False):
    """跑一个补色子进程，解析 [PROGRESS] 行，返回结构化结果。

    返回 {rc, ok_pages, fail_pages, skip_pages, elapsed, timed_out, cancelled, errors}
    判定口径只认后端自己打的 summary 行，不在 GUI 侧估算张数。

    超时口径是「空闲超时」而不是整批总时长：只要子进程还在输出就不算超时。
    看门狗必须独立成线程——for line in p.stdout 在子进程不说话时永远阻塞，
    之后的 p.wait(timeout=) 根本执行不到（第一版把超时写在那里的写法完全无效）。
    should_stop 用于「用户点了取消」：不传的话取消要等整本跑完才生效。

    purge：取消/超时后要不要清 ComfyUI 队列。**默认 False**——清理是破坏性动作
    （打断的是此刻正在跑的任务，不论是谁提交的），只有「用户主动取消自己刚提交的
    补色」这条路径才显式传 True。自检、CLI 批量、未来的自动化一律不传。
    """
    import subprocess as _sp
    res = {"rc": None, "ok_pages": 0, "fail_pages": 0, "skip_pages": 0,
           "elapsed": 0.0, "timed_out": False, "errors": [], "progress": None}
    t0 = time.time()
    timed_out = threading.Event()
    cancelled = threading.Event()
    stop_watch = threading.Event()
    wd = None
    p = None
    try:
        # cwd 必须是项目目录：batch_colorize 用相对路径找 workflows/config，
        # 从快捷方式/WMI 启动时 GUI 的 cwd 不一定是 E://ComicTool，会直接退出 1
        _cwd = os.path.dirname(os.path.abspath(cmd[1])) if len(cmd) > 1 else None
        p = _sp.Popen(cmd, stdout=_sp.PIPE, stderr=_sp.STDOUT,
                      text=True, encoding="utf-8", errors="replace",
                      cwd=_cwd,
                      creationflags=0x08000000)  # CREATE_NO_WINDOW：不弹黑窗口
        try:
            _job = _ensure_job_object()
            if _job:
                ctypes.windll.kernel32.AssignProcessToJobObject(_job, int(p._handle))
        except Exception:
            pass

        last_alive = {"t": time.time()}

        def _kill(proc=p):
            try:
                if proc.poll() is None:
                    proc.kill()
            except Exception:
                pass

        def _purge_comfy():
            """取消/超时后清空 ComfyUI 队列——**只有 purge=True 才做**。

            为什么要清理：子进程死了不影响 ComfyUI，已经提交的任务会继续跑
            （13GB 模型、几十秒一页），用户看到的是「我取消了，显卡还在转」。

            为什么要开关：`/interrupt` 打断的是当前正在跑的任务本身，不分提交者。
            自检/自动化里顺手清理，等于把机器上别人的实验整页打掉——这条路径已经
            真的这么干过（ComfyUI 日志 `Global interrupt (no prompt_id specified)`）。
            """
            if not purge:
                print("[SKIP purge] 本次调用未显式开启 purge，保留 ComfyUI 队列",
                      flush=True)
                return
            try:
                import core as _core
                _core.clear_comfy_queue()
            except Exception:
                pass

        def _watch():
            # 两个触发条件都要：用户点了取消（否则取消后要等到整本跑完才停），
            # 以及空闲超时（ComfyUI 挂死时 for line in stdout 会永远阻塞）。
            while not stop_watch.wait(2.0):
                if should_stop is not None and should_stop():
                    cancelled.set()
                    _kill()
                    _purge_comfy()
                    return
                if timeout and time.time() - last_alive["t"] > timeout:
                    timed_out.set()
                    _kill()
                    _purge_comfy()
                    return

        wd = threading.Thread(target=_watch, daemon=True)
        wd.start()

        for line in p.stdout:
            last_alive["t"] = time.time()      # 任何输出都算「还活着」
            line = (line or "").strip()
            if not line.startswith("[PROGRESS]"):
                continue
            body = line[len("[PROGRESS]"):].strip()
            m_sum = _CZ_SUMMARY_RE.search(body)
            if m_sum:
                res["ok_pages"] = int(m_sum.group("ok"))
                res["fail_pages"] = int(m_sum.group("fail"))
                res["skip_pages"] = int(m_sum.group("skip"))
            _pg = _parse_cz_progress(body)
            if _pg:
                res["progress"] = _pg      # 结束时也能拿到最后一条进度
            if body.startswith("error "):
                res["errors"].append(body[6:])
            if on_line:
                on_line(body)
        p.wait()
        res["rc"] = p.returncode
    except Exception as e:
        res["rc"] = -1
        res["errors"].append(str(e))
        if on_line:
            on_line(f"子进程异常：{e}")
    finally:
        stop_watch.set()      # 通知看门狗线程退出（它每 2s 检查一次）
        # stdout 管道必须显式关：不关的话每个补色任务泄漏一个句柄，
        # 管理窗口连续补十几部就攒出十几根管道（被 kill 的子进程不会替我们关）。
        try:
            if p is not None and p.stdout is not None:
                p.stdout.close()
        except Exception:
            pass
    res["timed_out"] = timed_out.is_set()
    res["cancelled"] = cancelled.is_set()
    res["elapsed"] = time.time() - t0
    if res["timed_out"] or res["cancelled"]:
        # 被看门狗杀掉的进程，退出码取决于平台（Windows 常是 1），
        # 一律归一成 -1，上层才好区分「超时」和「致命错误」。
        res["rc"] = -1
    return res


def _finish_comfyui_lifecycle(auto_close):
    """补色批次收尾时统一决定 ComfyUI 去留（主界面与管理窗口共用）。

    返回 True=已排定关闭，False=保持运行/非本工具实例，None=处理失败。
    """
    try:
        import core
    except Exception as e:
        print(f"[补色] 无法加载启停模块：{e}")
        return None
    try:
        # 实例可能是子进程代我们拉起的，先按令牌对账一次所有权
        core.refresh_ownership()
        if auto_close:
            return core.done_comfyui()
        core.keep_comfyui_running()
        return False
    except Exception as e:
        print(f"[补色] 启停处理失败：{e}")
        return None


# 日志轮转 / 磁盘空间保护常量
LOG_ROTATE_MAX_BYTES    = 2 * 1024 * 1024  # error.log 轮转阈值（2MB）
LOG_ROTATE_KEEP         = 3               # 轮转保留份数
LOG_CLEANUP_MAX_AGE     = 30 * 24 * 3600  # 过期日志清理阈值（30 天）
MIN_DISK_FREE_MB        = 200             # 下载前目标盘剩余空间安全阈值（MB，D 包防崩溃）

# 窗口品牌图标（内嵌 base64 PNG，免外部资源依赖；PhotoImage 直接解码）
_APP_ICON_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAADRUlEQVR4nO1a3U4TQRg9+1FbChgq"
    "1CK/jVFRQCIJMd75AMZL452JD+CFD+ED+ATGxHtvSHwBL/TKxBYDhYAEQaGlEINAC23XTBDodGd/"
    "293t7nhumv32m9k55/vpTLfAf8gNxcmg5+9UFW2Kt88UW5yUMJBuRgwKK3mr61aanSDo2UAykDfi"
    "Q3acgw4RL4LkIFmir8ePjG6GFfU8CZKDIDlItvRv5EuQHATJQZAcBMlBkByRVk00nABePTb2+bgC"
    "vPlkPtfsGPDiobHP+6/AXBaty4B8cQluY/KaNb+JAbdXcsGX4CH6u4HUZXO/CYtCBbIHTJqQS8SB"
    "oV6fBMi3QRl4Ef16nmR00w0wgoqPAjTyI3cfB+yX+OueGDDWZ70B1lTg4BiugUTGVmZBLm89yld7"
    "gGQPb1vfBUonrVmLiBfZcXaCxW2tbUpHAJEwovFOoMeHzAY1K8RaEShXeNt4CoiQtQbZrABmHMjq"
    "JE5RVYHlAm+LRoAbSa3vHUH9LwlKyCqsrDviZLJU/7ithbAo3h3kbZODfH9gW+neOO+zvgcc2ax/"
    "u8GK2Jte/yFxxACkNfa93+v4vK/gycwoZ7+VPEK++OP8+sFIgknL+XxZ20O+WEC1dh3AJe7eweEO"
    "8sVdBGInuLxdQrnC/+I2PtCJePTi8TNjXZpx2Y1D19dGrj8BQKWmYuHnEWfrIAXTw6c5z97aTQ/z"
    "ArBf7L41jAn0WSCzqY3mzOgp6ZupTnTH+KWsFEo4KNfCI0B2QxvNe/8EOPs08w+0AEuCPpBOxpDo"
    "6hALIMiYQAtQqapY+MVHlR2KZtPdmBqKa+p/fjNkGcAwL0jrp/f7EIvw58PVQtmT+vdcAFEjHLkS"
    "9S39PRcgt1XCcUMfECHjUQP0XADWBxa3jMmd1n9IM8BKdFd3vKt/XwSYN9neerH99VWARdYH2BlZ"
    "B15tgHwT4KSqItewH/Dj+9/Xd4NZHZLfd8r4U66GX4CMTpp7Xf8M51uwR69zUv1FhuHDy9uK9K/H"
    "CZKDIDmovh4gEc74EiQHQXJQ/YUsZVDPk4xuhhGN/AiSg0TGsGaBiBfZcQ4y9PgoVgYH+ZxgFkhq"
    "xSTtCivrVpxM3M4ZEdRgwS/8BQsMTjIfvdqqAAAAAElFTkSuQmCC"
)

# ---------------------------------------------------------------- 主题配色
# 分层用「亮度差 + 1px 描边」而不是阴影：Tk 没有阴影，靠色阶拉开层级最稳。
COLOR_BG      = "#0a0c12"   # 窗口底
COLOR_PANEL   = "#12151f"   # 面板 / 卡片（旧名保留：对话框与按钮底色共用）
COLOR_CARD    = "#12151f"   # 卡片底（与面板同色，靠描边分层）
COLOR_SURFACE = "#171b27"   # 卡片内区块（状态卡、日志底）
COLOR_INPUT   = "#1b2030"   # 输入框
COLOR_TRACK   = "#0d1017"   # 进度条槽 / 滚动条槽
COLOR_BAR     = "#0e121a"   # 底部固定操作条
COLOR_HOVER_BG = "#1f2536"  # 悬停底色
COLOR_PRIMARY = "#6f5cf5"
COLOR_PRIMARY_DARK = "#5a48dd"
COLOR_PRIMARY_HOVER = "#8f7dff"
COLOR_SUCCESS = "#20c997"
COLOR_WARN    = "#f5c451"
COLOR_ERROR   = "#f0705a"
COLOR_TEXT    = "#eef1f7"
COLOR_SUBTLE  = "#8b93ab"
COLOR_MUTED   = "#5e677f"
COLOR_BORDER  = "#242a3c"
COLOR_ACCENT  = "#9d8cff"

FONT = "Microsoft YaHei UI"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# 随机 UA 池：降低批量长下载被站点风控的概率
UA_POOL = [
    UA,
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:127.0) "
     "Gecko/20100101 Firefox/127.0"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
     "(KHTML, like Gecko) Version/17.4 Safari/605.1.15"),
]

JUNK_TITLES = (
    "please shut down", "to provide the reference", "don't give anyone",
    "404", "403", "forbidden", "not found", "温馨提示", "访问出错",
)

# 默认下载目录：优先机械盘 E:\漫画下载，其次脚本所在目录
DEFAULT_OUT_DIR = r"E:\漫画下载"
if not os.path.isdir(DEFAULT_OUT_DIR):
    try:
        DEFAULT_OUT_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
    except Exception:
        DEFAULT_OUT_DIR = os.getcwd()

# 优化项默认值（可在界面调整，写入 settings.json 持久化）
DEFAULT_CONCURRENCY = 4      # 页级并发数（默认 4：兼顾速度与站点风控）
DEFAULT_SPEED_MBPS = 0       # 带宽限速 MB/s，0 = 不限速

# 翻译引擎注册表：可切换/可扩展（MyMemory 免 key 接口 + 自定义 LLM API）
TRANSLATE_ENGINES = {
    "mymemory": "MyMemory（免费，每日 5000 字符额度）",
    "custom_llm": "自定义 LLM API（OpenAI 兼容 /chat/completions）",
}

# 翻译引擎当前配置（由 UI 设置项写入，启动时从 settings.json 恢复）
_engine_settings = {
    "engine": "mymemory",
    "llm_endpoint": "",
    "llm_key": "",
    "llm_model": "gpt-4o-mini",
}
_engine_settings_lock = threading.Lock()


def set_translate_engine(engine, endpoint="", key="", model="gpt-4o-mini"):
    """由 UI 调用：切换翻译引擎（仅更新内存；持久化由 start_download 统一保存）"""
    with _engine_settings_lock:
        _engine_settings.update({
            "engine": engine if engine in TRANSLATE_ENGINES else "mymemory",
            "llm_endpoint": (endpoint or "").strip(),
            "llm_key": (key or "").strip(),
            "llm_model": (model or "gpt-4o-mini").strip(),
        })
    return get_translate_engine()


def get_translate_engine():
    with _engine_settings_lock:
        return dict(_engine_settings)


# ---------------------------------------------------------------- 配置记忆
def app_dir():
    """软件所在目录（exe 与 py 通用）；仅用于默认下载目录等展示用途"""
    try:
        if getattr(sys, "frozen", False):
            return os.path.dirname(os.path.abspath(sys.executable))
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    except Exception:
        return os.getcwd()


def config_dir():
    """用户配置目录（%APPDATA%\\ComicDownloader），自动创建（P1-7）。
    打包版不再把 settings/缓存/日志写入程序目录（Program Files 等无写权限场景可正常工作）。"""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "ComicDownloader")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


# v3.6.1+（C5-2）：日志按大小轮转 + 过期日志清理
def rotate_log_file(path, max_bytes=LOG_ROTATE_MAX_BYTES, keep=LOG_ROTATE_KEEP):
    """error.log 超过 max_bytes 时轮转（error.log → error.log.1 → … → 删除最旧），保留 keep 份。"""
    try:
        if not os.path.isfile(path):
            return
        if os.path.getsize(path) < max_bytes:
            return
        for i in range(keep - 1, 0, -1):
            src = f"{path}.{i}"
            dst = f"{path}.{i + 1}"
            if os.path.exists(src):
                os.replace(src, dst)
        if os.path.exists(path):
            os.replace(path, f"{path}.1")
    except Exception:
        pass


def cleanup_old_logs(max_age_days=LOG_CLEANUP_MAX_AGE):
    """清理 config_dir 下超过 max_age_days 的日志（error.log* 轮转件），保留当天/近期日志。"""
    try:
        d = config_dir()
        cutoff = time.time() - int(max_age_days) * 86400
        for name in os.listdir(d):
            if not name.lower().endswith(".log") and ".log." not in name.lower():
                continue
            p = os.path.join(d, name)
            try:
                if os.path.isfile(p) and os.path.getmtime(p) < cutoff:
                    os.remove(p)
            except Exception:
                pass
    except Exception:
        pass


def migrate_legacy_config():
    """P1-7：启动时把旧位置（程序目录）的配置/缓存/日志复制迁移到 %APPDATA%，避免丢配置"""
    old = app_dir()
    new = config_dir()
    if os.path.abspath(old) == os.path.abspath(new):
        return
    for name in ("settings.json", "translate_cache.json", "error.log"):
        src = os.path.join(old, name)
        dst = os.path.join(new, name)
        try:
            if os.path.isfile(src) and not os.path.exists(dst):
                shutil.copy2(src, dst)
        except Exception:
            pass


def settings_path():
    return os.path.join(config_dir(), "settings.json")


def load_settings():
    try:
        # 必须用 utf-8-sig：save_settings 是带 BOM 写的（为了旧版记事本不乱码）。
        # 用 utf-8 读会让 json.load 在第一个字符就抛 JSONDecodeError，异常又被
        # 下面吞掉，表现就是「每次启动设置全丢、目录/链接/参数都回到默认值」，
        # 而日志里一句提示都没有——实测每次启动还会多生成一个 .corrupt 备份。
        with open(settings_path(), "r", encoding="utf-8-sig") as f:
            import json
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:
        # P3.5.1-12：配置损坏先备份再降级，避免后续保存覆盖丢失原始配置
        _backup_corrupt_config(settings_path())
        return {}


def _backup_corrupt_config(path):
    """P3.5.1-12：把损坏的配置文件备份为 .corrupt-<时间戳>（尽力而为）

    但要防住「每次启动都备份一份」：配置若长期读不动（例如编码/编码声明问题），
    旧实现会无限堆 .corrupt 文件——实测一天就堆了 18 个同内容副本。
    这里只保留最近 3 份，并且内容与上一份完全相同的直接跳过。
    """
    try:
        if not os.path.isfile(path):
            return
        folder = os.path.dirname(path) or "."
        base = os.path.basename(path)
        olds = sorted(f for f in os.listdir(folder)
                      if f.startswith(base + ".corrupt-"))
        try:
            with open(path, "rb") as f:
                cur = f.read()
        except Exception:
            cur = None
        if olds and cur is not None:
            try:
                with open(os.path.join(folder, olds[-1]), "rb") as f:
                    if f.read() == cur:
                        return          # 与最近一份完全相同，不再重复备份
            except Exception:
                pass
        bak = path + ".corrupt-" + time.strftime("%Y%m%d%H%M%S")
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
            olds.append(os.path.basename(bak))
        for old in olds[:-3]:           # 只留最近 3 份
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
    except Exception:
        pass


def _dpapi_protect(text):
    """VULN-FIX-V3：Windows DPAPI 加密（ctypes 调 CryptProtectData，无第三方依赖）。
    非 Windows / 加密失败时原样返回（降级明文），保证跨平台兼容。
    密文带 "dpapi:" 前缀，_dpapi_unprotect 据此识别。"""
    if not text:
        return text
    try:
        import ctypes
        from ctypes import wintypes

        class _DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD),
                        ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        raw = text.encode("utf-8")
        in_blob = _DATA_BLOB(len(raw), ctypes.cast(ctypes.c_char_p(raw),
                                                   ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        if crypt32.CryptProtectData(ctypes.byref(in_blob), None, None, None,
                                    None, 0, ctypes.byref(out_blob)):
            try:
                data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                return "dpapi:" + base64.b64encode(data).decode("ascii")
            finally:
                kernel32.LocalFree(out_blob.pbData)
    except Exception:
        pass
    return text


def _dpapi_unprotect(text):
    """VULN-FIX-V3：DPAPI 解密；无 "dpapi:" 前缀视为旧版明文原样返回（兼容升级）。"""
    if not text or not text.startswith("dpapi:"):
        return text
    try:
        import ctypes
        from ctypes import wintypes

        class _DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD),
                        ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        enc = base64.b64decode(text[len("dpapi:"):])
        in_blob = _DATA_BLOB(len(enc), ctypes.cast(ctypes.c_char_p(enc),
                                                   ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        if crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None,
                                      None, 0, ctypes.byref(out_blob)):
            try:
                data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                return data.decode("utf-8", errors="replace")
            finally:
                kernel32.LocalFree(out_blob.pbData)
    except Exception:
        pass
    return text


def save_settings_patch(**kw):
    """只更新若干键，其余保留。

    save_settings 是整文件覆盖，落盘窗口尺寸时若直接调它，会把链接、勾选项
    等等一并抹掉——所以统一走这个补丁式入口。
    """
    cur = load_settings()
    if not isinstance(cur, dict):
        cur = {}
    cur.update(kw)
    save_settings(cur)


_GEOM_RE = re.compile(r"^\s*(\d{3,5})x(\d{3,5})([+-]\d{1,5})([+-]\d{1,5})\s*$")


def _parse_geometry(text):
    """解析 "1280x900+120+60"；不合法返回 None（旧配置里可能什么都没有）"""
    m = _GEOM_RE.match(str(text or ""))
    if not m:
        return None
    try:
        return tuple(int(v) for v in m.groups())
    except Exception:
        return None


def _enable_dpi_awareness():
    """开 DPI 感知：高分屏 125%/150% 缩放下不糊、不被系统拉伸。

    必须在 tk.Tk() 之前调用。失败就安静降级（老系统没有 shcore）。
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)   # PROCESS_SYSTEM_DPI_AWARE
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def save_settings(data):
    try:
        # VULN-FIX-V3：LLM API Key 落盘前 DPAPI 加密，避免 settings.json 明文泄露凭据
        if isinstance(data, dict) and data.get("llm_key"):
            data = dict(data)
            data["llm_key"] = _dpapi_protect(data["llm_key"])
        path = settings_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8-sig") as f:   # P2-27：utf-8-sig 兼容旧记事本
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)   # P2-9：原子写，避免进程中断留下半截 JSON
    except Exception:
        pass


# ---------------------------------------------------------------- 翻译缓存
# 日译中结果落盘缓存：同名漫画只调一次 MyMemory，节省每日 5000 字符额度
_translate_cache = None
_translate_cache_lock = threading.Lock()
_translate_cache_dirty = False   # P3.5.1-7：翻译缓存脏标记（延迟到批尾一次性写盘）
_translate_failed = set()        # 本次运行内翻译失败的标题（内存级，不落盘）


def translate_cache_path():
    return os.path.join(config_dir(), "translate_cache.json")


def load_translate_cache():
    global _translate_cache, _translate_cache_dirty
    if _translate_cache is None:
        try:
            with open(translate_cache_path(), "r", encoding="utf-8") as f:
                _translate_cache = json.load(f)
        except Exception:
            _translate_cache = {}
        if not isinstance(_translate_cache, dict):
            _translate_cache = {}
        # 旧版本把「翻译失败」存成空串当负面缓存，还会落盘。那个设计有个致命后果：
        # 断网/填错 API key 导致的一次失败会永久钉住这个标题——用户修好 key 再跑，
        # 依旧命中空串直接返回 None，只能手工删缓存文件才能恢复。
        # 这里把历史遗留的空值清掉：负面缓存改为只在本次运行的内存里生效。
        _empty = [k for k, v in _translate_cache.items() if not v]
        for k in _empty:
            _translate_cache.pop(k, None)
        if _empty:
            _translate_cache_dirty = True
    return _translate_cache


def _mark_translate_dirty():
    """P3.5.1-7：标记翻译缓存待写盘（批量内多次命中只落盘一次）"""
    global _translate_cache_dirty
    _translate_cache_dirty = True


def save_translate_cache():
    """P3.5.1-7：仅当缓存变脏才写盘（读多写少场景大幅减少磁盘 IO）"""
    global _translate_cache_dirty
    if not _translate_cache_dirty:
        return
    try:
        cache = load_translate_cache()
        # P2-10：缓存无限增长 -> 超上限时按插入顺序淘汰最旧条目
        # 坑：cache 来自 json.load，是普通 dict，`popitem(last=False)` 会抛
        # TypeError（dict.popitem 不接受关键字参数），而这个异常会被外层 except
        # 吞掉 —— 结果是一旦超过上限，缓存**永远写不进盘**，且 dirty 标志永不复位，
        # 每次收尾都重试重失败，日译中缓存等于不存在（每次都重新烧 MyMemory 额度）。
        while len(cache) > TRANSLATE_CACHE_MAX:
            oldest = next(iter(cache), None)
            if oldest is None:
                break
            cache.pop(oldest, None)
        path = translate_cache_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)   # P2-9：原子写，避免半截缓存文件
        _translate_cache_dirty = False
    except Exception as e:
        print(f"[WARN] 翻译缓存写盘失败：{e}")


# ================================================================ 核心逻辑
def _http_status_hint(code):
    """把 HTTP 状态码翻译成用户可读的提示（P1-9：错误提示人性化）"""
    hints = {400: "请求无效", 401: "未授权", 403: "访问被拒绝（可能需登录或被风控）",
             404: "页面不存在", 408: "请求超时", 429: "请求过于频繁",
             500: "服务器错误", 502: "网关错误", 503: "服务暂不可用"}
    return hints.get(code, "网络异常")


_WIN_RESERVED = {"con", "prn", "aux", "nul",
                 *("com%d" % i for i in range(1, 10)),
                 *("lpt%d" % i for i in range(1, 10))}


def sanitize_dirname(name):
    name = re.sub(r'[\\/:*?"<>|]', "_", name).strip().strip(".")
    # Windows 保留设备名：目录叫 CON/AUX/NUL/COM1… 时 makedirs 直接失败
    # （"目录名无效"），整部漫画会以一条看不懂的错误结束，而标题看起来完全正常。
    if name and name.split(".")[0].lower() in _WIN_RESERVED:
        name = "_" + name
    return name[:MAX_NAME_LEN] if name else "comic"


def _resolve_out_dir(out_root, final_name, url=None):
    """同名不同书防护，返回 (目录名, 是否改名)。

    目标目录已存在、且它 .done 里记录的标题与本次不同 → 认定是**另一部**漫画
    恰好译成了同一个名字，自动加 " (2)" 序号另开目录。

    不这么做的话，_download_one 里「.done 存在 → 已下载过，跳过」会把这一部
    直接判成完成（ok=True、页数取的是上一部的），用户拿到别的内容，全程没有
    任何报错。没有 .done 的目录属于「上次没下完」：继续往里续爬才是对的。
    """
    cand = os.path.join(out_root, final_name)
    if not os.path.isdir(cand):
        return final_name, False
    try:
        with open(os.path.join(cand, ".done"), "r", encoding="utf-8") as f:
            info = json.load(f) or {}
        prev = info.get("name", "") or ""
        prev_url = info.get("url", "") or ""
    except Exception:
        return final_name, False
    # 标题相同但来源网址不同：是另一集/另一本，不能当成「已下载」跳过
    prev_key = info.get("url_key") or _url_key(prev_url)
    if url and prev_key and _url_key(url) != prev_key:
        n = 2
        while os.path.isdir(os.path.join(out_root, "%s (%d)" % (final_name, n))):
            n += 1
        return "%s (%d)" % (final_name, n), True
    if not prev or prev == final_name:
        return final_name, False
    n = 2
    while os.path.isdir(os.path.join(out_root, "%s (%d)" % (final_name, n))):
        n += 1
    return "%s (%d)" % (final_name, n), True


def clean_title(raw):
    """清洗标题：解码实体、去站点后缀、去杂志/页眉噪音"""
    raw = html_mod.unescape(raw or "").strip()
    raw = re.sub(r"^\s*(&raquo;|»)\s*", "", raw)
    raw = re.split(r"\s+-\s+(?:Small color|分享手冲快乐)", raw)[0].strip()
    raw = re.split(r"\s+[|丨]\s*", raw)[0].strip()
    return raw


def extract_comic_name_from_html(page_url, html):
    # 1. og:title
    m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.I)
    if not m:
        m = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']', html, re.I)
    if m:
        name = clean_title(m.group(1))
        if name and not any(j in name.lower() for j in JUNK_TITLES):   # P2-26：统一包含匹配口径
            return name
    # 2. <title>
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if m:
        name = clean_title(m.group(1))
        if name and not any(j in name.lower() for j in JUNK_TITLES):
            return name
    # 3. <h1>
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
    if m:
        name = clean_title(re.sub(r"<[^>]+>", "", m.group(1)))
        if name and not any(j in name.lower() for j in JUNK_TITLES):
            return name
    # 4. ur 参数末段
    m = re.search(r"[?&]ur=([^&\s]+)", page_url)
    if m:
        tail = m.group(1).strip("/").split("/")[-1]
        if tail:
            return sanitize_dirname(tail)
    # 5. URL 末段
    m = re.search(r"/([^/]+)/?$", page_url.split("?")[0])
    if m:
        return sanitize_dirname(m.group(1))
    return "comic"


def resolve_reader(page_url, session):
    """解析输入 URL：
    返回 (comic_name_or_None, reader_url, is_archive_page)
    目录页会同时提取漫画名与阅读链接；直接阅读页返回 (None, url, False)
    """
    low = page_url.lower()
    if "img.xiaoxiaocomic.top" in low or "?ur=" in low:
        return None, page_url, False

    try:
        resp = session.get(page_url, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        raise RuntimeError(
            f"打开页面失败（HTTP {code}）：{_http_status_hint(code)}，请检查链接或稍后重试") from None
    except requests.RequestException:
        # VULN-FIX-V6：网络层异常（连接失败/超时/DNS）人性化包装，不再裸抛英文异常
        raise RuntimeError("打开页面失败：网络连接异常，请检查网络后重试") from None
    html = resp.text

    # 阅读链接：优先 img.xiaoxiaocomic.top，其次任何 ?ur= 链接
    m = re.search(r'<a[^>]+href=["\']([^"\']*img\.xiaoxiaocomic\.top[^"\']*)["\']', html, re.I)
    if not m:
        m = re.search(r'<a[^>]+href=["\']([^"\']*\?ur=[^"\']+)["\']', html, re.I)
    if not m:
        title = ""
        mt = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        if mt:
            title = clean_title(mt.group(1))[:80]
        raise RuntimeError(f"目录页中未找到漫画阅读链接（页面标题: {title or '无'}），可能是结构变了或需登录")
    reader = m.group(1).strip()
    if reader.startswith("//"):
        reader = "http:" + reader
    if not reader.startswith("http"):
        reader = page_url.rsplit("/", 1)[0] + "/" + reader.lstrip("/")

    name = extract_comic_name_from_html(page_url, html)
    return name, reader, True


_translate_quota_left = None   # MyMemory 当日剩余额度（None=未知）

# P3.5.1-9：翻译/LLM 请求共享 Session（keep-alive 连接复用），不再每次新建连接
_translate_session = requests.Session()
_translate_session.headers.update({"User-Agent": UA})


def translate_ja_zh(text):
    """轻量日译中（MyMemory / 自定义 LLM API + 本地缓存 + 额度跟踪）。
    失败返回 None，由调用方降级用原名。"""
    global _translate_quota_left
    text = (text or "").strip()
    if not text or len(text) > TRANSLATE_MAX_LEN:
        return None
    # 当日额度已耗尽：直接降级，不再请求
    if _translate_quota_left is not None and _translate_quota_left <= 0:
        return None
    cache = load_translate_cache()
    with _translate_cache_lock:
        if text in cache:
            return cache[text] or None
        # 本次运行内失败过的标题不再重试（同一批里几十次重试毫无意义），
        # 但**绝不落盘**：失败往往是一次性的（断网、key 填错、接口抖动），
        # 一旦持久化，用户修好之后再跑还是拿不到译文。
        if text in _translate_failed:
            return None
    engine = get_translate_engine().get("engine", "mymemory")
    if engine == "custom_llm":
        out = _translate_custom_llm(text)
    else:
        out = _translate_mymemory(text)
    if not out:
        with _translate_cache_lock:
            _translate_failed.add(text)
        return None
    with _translate_cache_lock:
        cache[text] = out
        _translate_failed.discard(text)
    _mark_translate_dirty()
    return out


def _translate_mymemory(text):
    """MyMemory 免 key 接口翻译；返回译文或 None"""
    global _translate_quota_left
    try:
        r = _translate_session.get(
            "https://api.mymemory.translated.net/get",
            params={"q": text, "langpair": "ja|zh-CN"},
            timeout=15,
        )
        r.raise_for_status()
        # 剩余额度：优先响应头，其次响应体 quotaFinished
        try:
            q = r.headers.get("X-MyMemory-Remaining-Quota")
            if q is not None:
                _translate_quota_left = int(q)
        except Exception:
            pass
        data = r.json()
        if data.get("responseStatus") != 200 or data.get("quotaFinished"):
            return None
        return data.get("responseData", {}).get("translatedText", "").strip() or None
    except Exception:
        return None


def _translate_custom_llm(text):
    """自定义 LLM API（OpenAI 兼容 chat/completions）翻译；返回译文或 None"""
    cfg = get_translate_engine()
    endpoint = (cfg.get("llm_endpoint") or "").strip()
    key = (cfg.get("llm_key") or "").strip()
    model = (cfg.get("llm_model") or "gpt-4o-mini").strip()
    if not endpoint:
        return None
    url = endpoint if endpoint.startswith("http") else "https://" + endpoint
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    payload = {
        "model": model,
        "messages": [
            {"role": "system",
             "content": "你是一名日漫标题翻译助手。只输出简体中文译文，不要解释，不要引号。"},
            {"role": "user", "content": text},
        ],
        "temperature": 0.2,
        "max_tokens": 100,
    }
    try:
        r = _translate_session.post(url, json=payload, headers=headers, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        out = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
        if not out:
            return None
        # 清理可能的引号/前缀
        out = re.sub(r'^["“”‘’：:、\s]+|["“”‘’\s]+$', "", out)
        return out[:80] or None
    except Exception:
        return None


def _parse_page_vars(html):
    """P3.5.1-14：从阅读页 HTML 提取 (api_url, path_prefix)；缺失返回 (None, None)"""
    api = re.search(r'var\s+url\s*=\s*"([^"]+)"', html)
    path = re.search(r'var\s+url2\s*=\s*"([^"]+)"', html)
    if api and path:
        return api.group(1), path.group(1)
    return None, None


def fetch_page_vars(reader_url, session):
    try:
        resp = session.get(reader_url, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        raise RuntimeError(
            f"打开阅读页失败（HTTP {code}）：{_http_status_hint(code)}，请稍后重试") from None
    except requests.RequestException:
        # VULN-FIX-V6：网络层异常人性化包装
        raise RuntimeError("打开阅读页失败：网络连接异常，请检查网络后重试") from None
    html = resp.text
    api, path = _parse_page_vars(html)
    if api and path:
        return api, path
    m = re.search(r"[?&]ur=([^&\s]+)", reader_url)
    if m:
        prefix = m.group(1)
        if not prefix.endswith("/"):
            prefix += "/"
        # P2-22：fallback 接口在 api3/api2/api5 之间轮换，降低单一接口被风控概率（N3：加锁读取）
        with _fallback_lock:
            fb = _FALLBACK_APIS[_fallback_idx % len(_FALLBACK_APIS)]
        return fb, prefix
    raise RuntimeError("阅读页中未找到图片接口地址")


def refresh_reader(session, reader_url):
    """重新 GET 阅读页：刷新接口声明、更新 cookie（防风控返回 0）"""
    try:
        resp = session.get(reader_url, timeout=30)
        resp.raise_for_status()
        html = resp.text
        api, path = _parse_page_vars(html)
        if api and path:
            return api, path
    except Exception:
        pass
    return None, None


# P2-22：风控刷新后的接口状态（模块级回传，窗口内后续页优先复用刷新结果）
# N3：模块级共享状态加 threading.Lock，消除并发窗口竞态（读写均需持锁）
_refreshed_api = {"url": None, "prefix": None}
_fallback_idx = 0
_fallback_lock = threading.Lock()
_FALLBACK_APIS = [
    "http://api3.xiaoxiaocomic.top/base64clwebp.php",
    "http://api2.xiaoxiaocomic.top/base64clwebp.php",
    "http://api5.xiaoxiaocomic.top/base64clwebp.php",
]
# VULN-FIX-V4：单页图片大小上限（防恶意/异常接口返回超大 data: 拖垮内存）
MAX_IMAGE_BYTES = 60 * 1024 * 1024          # 60 MB（解码后）
MAX_IMAGE_B64_LEN = MAX_IMAGE_BYTES * 4 // 3 + 1024   # base64 文本上限（略留余量）


def _parse_base64_payload(bpayload):
    """P3.5.1-1：解析 data: 图片负载 -> (raw_bytes, ext)
    输入为字节串（resp.content 直取），省去文本解码；超长负载抛异常（VULN-FIX-V4）。"""
    header, _, b64 = bpayload.partition(b",")
    ext = "webp"
    mt = re.search(rb"image/(\w+)", header)
    if mt:
        ext = mt.group(1).decode("ascii", "replace")
    # VULN-FIX-V4：解码前先校验 base64 长度，拒绝超大响应
    if len(b64) > MAX_IMAGE_B64_LEN:
        raise RuntimeError("图片数据异常过大")
    raw = base64.b64decode(b64)
    return raw, ext


def fetch_page_image(session, api_url, path_prefix, page_no, reader_url=None, retries=3):
    """请求单页图片 -> (raw_bytes, ext, is_empty)
    is_empty=True 表示该页无内容（可能页尾，也可能被风控），由调用方计数判定
    """
    # 必须声明 global：下面有两处 `_fallback_idx += 1`。不声明时 Python 把它绑定成
    # 局部变量，`+=` 先读后写 → UnboundLocalError；其中一处还在 except 分支里，
    # 异常会直接冲出本函数 → 每个页面固定失败。后果是 P2-34 的「备选接口轮换」
    # 从来没能生效，主接口静默返回 0 时整本会被误判为空/页尾。
    global _fallback_idx
    body = path_prefix + str(page_no)
    last_err = None
    saw_empty = False   # 服务端是否明确回过空内容（区别于「请求一直失败」）
    for attempt in range(1, retries + 1):
        try:
            # 优先复用此前风控刷新得到的接口（窗口内跨页共享；N3：加锁读取）
            with _fallback_lock:
                if _refreshed_api["url"] and api_url != _refreshed_api["url"]:
                    api_url = _refreshed_api["url"]
                if _refreshed_api["prefix"] and path_prefix != _refreshed_api["prefix"]:
                    path_prefix = _refreshed_api["prefix"]
                    body = path_prefix + str(page_no)
            # 随机 UA，降低批量长下载被风控概率（请求级 headers：并发线程共享 session 时互不污染）
            # P2-24：显式声明表单 Content-Type，接口仅对带该头的请求返回图片数据（缺省返回 0）
            resp = session.post(api_url, data=body, timeout=30,
                                headers={"User-Agent": random.choice(UA_POOL),
                                         "Content-Type": "application/x-www-form-urlencoded"})
            resp.raise_for_status()
            text = resp.content.strip()
            if not text or text == b"0" or not text.startswith(b"data:"):
                # 疑似风控/空页：刷新阅读页拿新接口与 cookie 再试
                saw_empty = True
                got_new = False
                if reader_url:
                    new_api, new_prefix = refresh_reader(session, reader_url)
                    if new_api:
                        api_url = new_api
                        with _fallback_lock:
                            _refreshed_api["url"] = new_api
                        got_new = True
                    if new_prefix:
                        path_prefix = new_prefix
                        with _fallback_lock:
                            _refreshed_api["prefix"] = new_prefix
                        body = path_prefix + str(page_no)
                # P2-34：refresh 未换到新接口时，轮换 fallback 候选接口
                #         （防单一接口静默返回 0 时整本误判空下载；N3：加锁轮换）
                if not got_new and api_url in _FALLBACK_APIS:
                    with _fallback_lock:
                        _fallback_idx += 1
                        api_url = _FALLBACK_APIS[_fallback_idx % len(_FALLBACK_APIS)]
                if attempt < retries:
                    time.sleep(1.0)
                continue
            raw, ext = _parse_base64_payload(text)
            del text
            return raw, ext, False
        except Exception as e:
            last_err = e
            # fallback 接口请求异常时轮换到下一个候选接口再试（N3：加锁轮换）
            if api_url in _FALLBACK_APIS:
                with _fallback_lock:
                    _fallback_idx += 1
                    api_url = _FALLBACK_APIS[_fallback_idx % len(_FALLBACK_APIS)]
            if attempt < retries:
                time.sleep(min(0.5 * (2 ** (attempt - 1)), 4.0))
    # 重试耗尽必须区分两种情况，绝不能一律报「空页」：
    #   1) 服务端明确回过空内容（b"0" / 非 data:）-> 该页确实不存在，交给页尾判定；
    #   2) 每次都是请求异常（断网/超时/5xx）-> 这是失败，不是页尾。
    # 旧实现把两者都当空页，于是断网时连续 3 页「空」就被判成漫画已完结，
    # 既没有失败页可终检补拉，又照样写 .done 完成标记——后续重跑直接跳过，
    # 缺失的页永久丢。这是本文件最危险的一处静默数据丢失。
    if saw_empty:
        return None, None, True
    raise RuntimeError(f"拉取第 {page_no} 页失败：{last_err or '请求异常'}")


def save_image_convert(raw, ext, out_path):
    """保存图片。优先转 PNG（无损、通用，MangaNinja 等上色管线兼容性最好）。
    解码失败视为坏图：删除半成品并抛异常，由调用方计入失败重试，防止坏图入库。
    无 PIL 时退化为原格式保存（仅能按扩展名落盘，无法解码校验）。返回实际写入路径。
    """
    if HAS_PIL:
        png_path = ""   # P3.5.1-8：先初始化，避免解码失败时引用未定义变量
        try:
            img = Image.open(BytesIO(raw))
            img.load()  # 强制完整解码，拦截截断/伪图片
            png_path = os.path.splitext(out_path)[0] + ".png"
            # P3.5.1-2：压缩级 6→3（无损，耗时省约 23%，体积不变）
            img.save(png_path, "PNG", compress_level=PNG_COMPRESS_LEVEL)
            del img
            if os.path.getsize(png_path) > 0:
                return png_path
            try:
                os.remove(png_path)
            except OSError:
                pass
            raise RuntimeError("PNG 写入为空")
        except Exception:
            # 解码失败：清理可能残留的半成品（含 PNG 目标路径，防止半成品被误判为正常页），交给调用方重试计数
            try:
                for p in (out_path, png_path):
                    if p and os.path.exists(p):
                        os.remove(p)
            except OSError:
                pass
            raise RuntimeError("图片解码失败（疑似风控返回或数据损坏）")
    with open(out_path, "wb") as f:
        f.write(raw)
    return out_path


# ================================================================ 优化辅助
class RateLimiter:
    """简单带宽限速器（令牌桶近似）：全局累计字节，按目标速率校准等待。
    主线程按页 wait() 即可限制整体下载吞吐（含并发窗口）。"""

    def __init__(self, max_mbps=0):
        self.max_bps = (float(max_mbps) * 1024 * 1024) if max_mbps and max_mbps > 0 else 0
        self._lock = threading.Lock()
        self._start = time.time()
        self._bytes = 0.0

    def wait(self, nbytes):
        if self.max_bps <= 0 or nbytes <= 0:
            return
        with self._lock:
            self._bytes += nbytes
            elapsed = time.time() - self._start
            need = self._bytes / self.max_bps
        if need > elapsed:
            time.sleep(need - elapsed)


def make_cbz(out_dir, cbz_path):
    """把漫画目录内图片按页序打包为 CBZ（ZIP_STORED：PNG 已无损，不二次压缩）。
    封面 cover.png 排最前，其余按数字文件名自然序。返回 cbz_path 或 None。"""
    try:
        imgs = [f for f in os.listdir(out_dir)
                if f.lower().endswith(CBZ_EXTS)]
        if not imgs:
            return None

        def sort_key(f):
            base = f.rsplit(".", 1)[0]
            if base == "cover":
                return (0, "")
            if base.isdigit():
                return (1, int(base))
            return (2, base)

        imgs = sorted(imgs, key=sort_key)
        with zipfile.ZipFile(cbz_path, "w", zipfile.ZIP_STORED) as z:
            for f in imgs:
                z.write(os.path.join(out_dir, f), f)
        return cbz_path
    except Exception:
        return None


def _sorted_images(out_dir):
    """按页序返回图片文件列表"""
    imgs = [f for f in os.listdir(out_dir) if f.lower().endswith(CBZ_EXTS)]
    def sort_key(f):
        base = f.rsplit(".", 1)[0]
        if base == "cover": return (0, "")
        if base.isdigit(): return (1, int(base))
        return (2, base)
    return sorted(imgs, key=sort_key)


def make_pdf(out_dir, pdf_path):
    """把图片打包为 PDF（逐页流式写入，内存不随页数增长）。

    旧实现用 PIL 的 save_all：必须把所有页同时解码成 RGB 位图。现在成品是 2x
    （2112x3056），200 页 ≈ 3.8GB，跟 ComfyUI 抢内存时直接把机器拖进交换区。
    PyMuPDF 的 insert_image 按文件流式嵌入，峰值只跟单页有关；没有 PyMuPDF
    时退回旧实现并保留内存告警。
    """
    imgs = _sorted_images(out_dir)
    if not imgs:
        return None
    try:
        try:
            import pymupdf as fitz
        except Exception:
            import fitz
    except Exception:
        return _make_pdf_pil(out_dir, pdf_path, imgs)
    doc = None
    try:
        doc = fitz.open()
        # 300 DPI：2x 成品（2112x3056）落在 7.0x10.2 英寸，接近 B5 漫画开本。
        # 旧实现用 100 DPI，同样一张图会变成 21x30 英寸的海报页，打印和阅读器
        # 的「适应页面」都会显得别扭。
        dpi = 300.0
        for f in imgs:
            path = os.path.join(out_dir, f)
            try:
                with Image.open(path) as im:
                    w, h = im.size
                page = doc.new_page(width=w * 72.0 / dpi, height=h * 72.0 / dpi)
                page.insert_image(page.rect, filename=path)
            except Exception as e:
                # 单页坏图不能让整本 PDF 失败：跳过并明确报出是哪一页
                print(f"PDF 跳过坏页 {f}: {e}")
        if doc.page_count == 0:
            print("PDF打包失败：所有页都无法读取")
            return None
        doc.save(pdf_path, deflate=True, garbage=3)
        return pdf_path
    except Exception as e:
        print(f"PDF打包失败: {e}")
        return None
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass


def _make_pdf_pil(out_dir, pdf_path, imgs=None):
    """旧实现：没有 PyMuPDF 时的兜底（内存随页数线性增长，超过 800MB 会告警）。"""
    images = []
    try:
        imgs = imgs or _sorted_images(out_dir)
        if not imgs:
            return None
        est_mb = 0.0
        for f in imgs:
            with Image.open(os.path.join(out_dir, f)) as im:
                px = (im.size[0] or 0) * (im.size[1] or 0)
                est_mb += px * 3 / (1024 * 1024)
                rgb = im.convert("RGB") if im.mode != "RGB" else im.copy()
            images.append(rgb)
        if est_mb > 800:
            print(f"PDF打包：{len(images)} 页预计占用 {est_mb:.0f}MB 内存，"
                  f"若机器同时在跑补色可能变慢")
        images[0].save(pdf_path, save_all=True, append_images=images[1:], resolution=300)
        return pdf_path
    except Exception as e:
        print(f"PDF打包失败: {e}")
        return None
    finally:
        for im in images:
            try:
                im.close()
            except Exception:
                pass
        images.clear()


def make_html(out_dir, html_path):
    """生成单文件 HTML 阅读器（封面 + 原文/仅上色/写实三版本切换）。

    为什么搬走：这套阅读器已经从「把图竖排 base64 拼进去」长成「封面 + 版本
    切换 + 翻页 + 缩略图条 + 键盘操作 + 超限降级」，留在 GUI 里既没法脱离 Tk
    单测，也压不进这个文件。实现见 html_reader.py。

    签名保持不变：_PACK_MAP["HTML"]、_rebuild_existing_archives（补色后刷新已有
    打包）都按 (out_dir, html_path) 调用，改签名等于把这两处一起改坏。
    """
    try:
        import html_reader
        return html_reader.write_reader(out_dir, html_path)
    except Exception as e:
        print(f"HTML生成失败: {e}")
        return None


# ================================================================ 打包格式映射
# 唯一来源：界面下拉的标签 -> (扩展名, 打包函数)。
# 以前这个映射在「下载收尾」和「补色重打包」两处各写了一份，还都是裸 dict 下标，
# 加个格式时忘一处就是 KeyError —— 而且是在「全部页已下载完、只差打包」的时刻炸，
# 页在盘上、没有 .done、报错信息只有 KeyError。
_PACK_MAP = {
    "CBZ": (".cbz", make_cbz),
    "PDF": (".pdf", make_pdf),
    "HTML": (".html", make_html),
}


def _pack_maker(fmt):
    """标签 -> (扩展名, 打包函数)；认不出返回 (None, None)，由调用方处理。"""
    return _PACK_MAP.get(str(fmt or "").strip().upper(), (None, None))


def _rebuild_existing_archives(manga_dir):
    """刷新漫画目录旁边**已经存在**的打包文件，返回 [(路径, 是否成功, 说明)]。

    补色/写实/超分都是就地覆盖图片，包里的页不会自己更新：
    主界面流程知道用户选了什么格式、会主动重打；管理窗口面对的是历史下载目录，
    不知道当初打的什么格式——那就「已经存在哪个就刷新哪个」，绝不凭空生成
    用户没要过的格式。不这么做的话，补完色点开 .cbz 还是黑白页。
    """
    d = os.path.abspath(str(manga_dir).rstrip("/\\"))
    root, name = os.path.dirname(d), os.path.basename(d)
    res = []
    for fmt in _PACK_MAP:
        ext, maker = _PACK_MAP[fmt]
        target = os.path.join(root, name + ext)
        if not os.path.isfile(target):
            continue
        try:
            got = maker(d, target)
        except Exception as e:
            res.append((target, False, str(e)))
            continue
        res.append((target, bool(got), "" if got else "未生成文件"))
    return res


def _rename_sibling_archives(old_dir, new_dir):
    """漫画目录改名后，把旁边同名的 .cbz/.pdf/.html 一起改名。

    不跟着改的后果很具体：`_rebuild_existing_archives` 是按「目录名 + 扩展名」
    去找包的，改名之后它就找不到旧包了——旧包从此停在改名前的页面上，
    之后再补色也不会刷新，看起来却仍像是最新的。
    返回 (已改名的目标路径列表, 失败 [(路径, 原因)])。
    """
    root_o, root_n = os.path.dirname(old_dir), os.path.dirname(new_dir)
    base_o, base_n = os.path.basename(old_dir), os.path.basename(new_dir)
    if os.path.abspath(root_o) != os.path.abspath(root_n):
        return [], []
    done, fail = [], []
    for ext, _maker in _PACK_MAP.values():
        src = os.path.join(root_o, base_o + ext)
        dst = os.path.join(root_n, base_n + ext)
        if not os.path.isfile(src):
            continue
        if os.path.exists(dst):
            fail.append((src, "目标已存在"))
            continue
        try:
            os.replace(src, dst)
            done.append(dst)
        except Exception as e:
            fail.append((src, str(e)))
    return done, fail


# ================================================================ V3.6.1 补色状态追踪 + 彩色 CBZ 导出
# 已删除：_load_colorize_state / _save_colorize_state / make_colorized_cbz /
# export_colorized_cbz。它们是「补色输出到 colorized 子目录 + 另存 xxx_colorized.cbz」
# 这套旧产物模型的实现，与现行「就地覆盖 + 重打主 CBZ」并存只会互相打架。
# 续跑状态统一由 batch_colorize.py 的 .colorized.json 负责。


def count_done_pages(out_dir):
    """统计目录内已成功落盘的图片页数（断点续爬/已下载标记用）"""
    try:
        return len([f for f in os.listdir(out_dir)
                    if re.fullmatch(r"\d{4,}\.(png|jpg|jpeg|webp)", f.lower())])
    except Exception:
        return 0


VERSION_KEEP_COPIES = 3        # _versions 里每个阶段一份：original/color/real
AVG_PAGE_BYTES_FALLBACK = 2 * 1024 * 1024   # 目录里还没有页时的兜底估值


def fmt_bytes(n):
    """字节 -> 人话（给界面上的体积提示用）"""
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "-"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f%s" % (n, unit)) if unit == "B" else ("%.1f%s" % (n, unit))
        n /= 1024.0
    return "-"


def estimate_versions_bytes(manga_dir):
    """估算「留存三版本」会额外占用多少字节：页数 × 3 × 平均页大小。

    为什么要给用户这个数：版本留存是默认开启的，一本 200 页的书要多占
    0.8–1.2GB，500 本库就是几百 GB；管理窗口右侧有「清理版本缓存」入口。
    用户看不见这笔成本时，磁盘吃满的表现是「下载莫名中止」（abort 分支不写
    .done），跟版本留存完全看不出关联，极难排查。

    平均页大小取目录里**已有页**的均值；一页都没有（刚建的目录）按 2MB 兜底。
    """
    try:
        names = [n for n in os.listdir(manga_dir)
                 if n.lower().endswith(IMAGE_EXTS)
                 and os.path.isfile(os.path.join(manga_dir, n))]
        sizes = [os.path.getsize(os.path.join(manga_dir, n)) for n in names]
    except OSError:
        names, sizes = [], []
    avg = (sum(sizes) / float(len(sizes))) if sizes else float(AVG_PAGE_BYTES_FALLBACK)
    pages = count_done_pages(manga_dir) or len(names)
    return int(pages * VERSION_KEEP_COPIES * avg)



# ================================================================ V3.6.0 MangaNinja 自动补色
# V3.6.0 的 MangaNinja/ps1 补色分支已删除：它依赖的 pipeline/colorize_batch.ps1
# 从未存在于本机，管理窗口「补色」点进来只会弹「补色脚本不存在」。
# 现在管理窗口与主界面共用 _build_colorize_cmd / _run_colorize_job 这一条链路。

def write_run_log(out_dir, lines):
    """把本次下载的执行报告写入 out_dir/下载日志.txt（日志导出）"""
    try:
        # P2-27：utf-8-sig，旧版记事本打开不乱码
        with open(os.path.join(out_dir, "下载日志.txt"), "w", encoding="utf-8-sig") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass


# ================================================================ 元数据输出（N5）
def write_metadata(out_dir, meta):
    """N5：漫画元数据写入目录内 metadata.json（漫画名/译名/封面/来源/下载时间）
    兼容迁移：旧版曾输出「漫画信息.json」，检测到则重命名保留连续性。"""
    try:
        path = os.path.join(out_dir, "metadata.json")
        legacy = os.path.join(out_dir, "漫画信息.json")
        if os.path.isfile(legacy) and not os.path.isfile(path):
            try:
                os.replace(legacy, path)
            except OSError:
                pass
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return path
    except Exception:
        return None


# ================================================================ 下载历史（N6）
HISTORY_MAX = 200
_history_lock = threading.Lock()


def history_path():
    return os.path.join(config_dir(), "history.json")


def load_history():
    """N6：读取批次历史。文件为 utf-8-sig（含 BOM）写入，读取必须同编码，
    否则 json.load 遇 BOM 抛 JSONDecodeError 导致历史永远读不回。"""
    try:
        with open(history_path(), "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_history(entry):
    """N6：追加一条批次历史，超上限淘汰最旧，原子写"""
    try:
        with _history_lock:
            hist = load_history()
            hist.insert(0, entry)
            if len(hist) > HISTORY_MAX:
                hist = hist[:HISTORY_MAX]
            path = history_path()
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8-sig") as f:
                json.dump(hist, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
    except Exception:
        pass


# ================================================================ 站点适配模板（N1）
# 站点配置模板化：把站点适配逻辑抽象为「配置」，新站点通过 JSON 配置生效，无需改代码。
# 配置字段说明：
#   name                站点名（展示用）
#   domain              域名关键字列表（URL 命中任一即匹配该站点）
#   reader_url_hint     阅读页 URL 特征（子串；命中直接视为阅读页，跳过目录页解析）
#   reader_link_regex   目录页中提取阅读链接的正则（捕获组 1 为链接）
#   var_url_regex       阅读页中解析图片接口 var url 的正则
#   var_url2_regex      阅读页中解析路径前缀 var url2 的正则
#   post_body_format    POST body 模板：{prefix}=路径前缀, {page}=页码（如 "{prefix}{page}"）
#   need_content_type   是否需要显式 Content-Type: application/x-www-form-urlencoded
#   refresh_strategy    风控刷新策略："reader"=重新 GET 阅读页换接口；"none"=仅轮换 fallback
#   fallback_apis       fallback 候选接口列表（按序轮换）
DEFAULT_SITE_CONFIGS = [
    {
        "name": "xiaoxiaocomic",
        "domain": ["img.xiaoxiaocomic.top"],
        "reader_url_hint": ["?ur="],
        "reader_link_regex": r'<a[^>]+href=["\']([^"\']*(?:img\.xiaoxiaocomic\.top|\?ur=)[^"\']*)["\']',
        "var_url_regex": r'var\s+url\s*=\s*"([^"]+)"',
        "var_url2_regex": r'var\s+url2\s*=\s*"([^"]+)"',
        "post_body_format": "{prefix}{page}",
        "need_content_type": True,
        "refresh_strategy": "reader",
        "fallback_apis": [
            "http://api3.xiaoxiaocomic.top/base64clwebp.php",
            "http://api2.xiaoxiaocomic.top/base64clwebp.php",
            "http://api5.xiaoxiaocomic.top/base64clwebp.php",
        ],
    },
    {
        "name": "smallcolor",
        "domain": ["web.smallcolor.cfd", "smallcolor.cfd"],
        "reader_url_hint": ["?ur="],
        "reader_link_regex": r'<a[^>]+href=["\']([^"\']*(?:img\.xiaoxiaocomic\.top|\?ur=)[^"\']*)["\']',
        "var_url_regex": r'var\s+url\s*=\s*"([^"]+)"',
        "var_url2_regex": r'var\s+url2\s*=\s*"([^"]+)"',
        "post_body_format": "{prefix}{page}",
        "need_content_type": True,
        "refresh_strategy": "reader",
        "fallback_apis": [
            "http://api3.xiaoxiaocomic.top/base64clwebp.php",
            "http://api2.xiaoxiaocomic.top/base64clwebp.php",
            "http://api5.xiaoxiaocomic.top/base64clwebp.php",
        ],
    },
]

_site_configs_loaded = False
_site_configs = []


def read_done_mark(out_dir):
    """N4：读取 .done 标记，返回 (是否已下载, 现有页数, done 信息 dict)

    P3.5.1-11：原模块级函数名 check_updates 与类方法同名歧义，改名 read_done_mark"""
    try:
        p = os.path.join(out_dir, ".done")
        if not os.path.isfile(p):
            return (False, 0, {})
        with open(p, "r", encoding="utf-8") as f:
            info = json.load(f)
        return (True, count_done_pages(out_dir), info)
    except Exception:
        return (False, 0, {})


def site_configs_path():
    """站点配置外部覆盖文件：%APPDATA%\\ComicDownloader\\sites.json（追加/覆盖默认站点）"""
    return os.path.join(config_dir(), "sites.json")


def load_site_configs():
    """加载站点配置：内置默认 + 用户 sites.json（同名 domain 覆盖，新 domain 追加）"""
    global _site_configs, _site_configs_loaded
    if _site_configs_loaded:
        return _site_configs
    cfg_map = {}
    for cfg in DEFAULT_SITE_CONFIGS:
        for d in cfg.get("domain", []):
            cfg_map[d] = cfg
    try:
        with open(site_configs_path(), "r", encoding="utf-8") as f:
            extra = json.load(f)
        if isinstance(extra, dict):
            extra = [extra]
        for cfg in extra:
            if not isinstance(cfg, dict) or not cfg.get("domain"):
                continue
            for d in cfg.get("domain", []):
                cfg_map[d] = cfg
    except Exception:
        pass
    _site_configs = list(cfg_map.values())
    _site_configs_loaded = True
    return _site_configs


def get_site_config(url):
    """按 URL 域名匹配站点配置；未匹配返回 None"""
    low = url.lower()
    for cfg in load_site_configs():
        for d in cfg.get("domain", []):
            if d.lower() in low:
                return cfg
    return None


def _is_reader_url(cfg, url):
    """按配置判断是否阅读页链接"""
    low = url.lower()
    for hint in cfg.get("reader_url_hint", []):
        if hint.lower() in low:
            return True
    return False


def _cfg_regex(cfg, key):
    """编译配置中的正则；非法正则返回 None"""
    pat = cfg.get(key)
    if not pat:
        return None
    try:
        return re.compile(pat, re.I)
    except re.error:
        return None


def resolve_reader_list(page_url, session):
    """目录页 -> (标题, [(章节名, 阅读链接)])；单集/解析失败返回 ("", [])。"""
    try:
        resp = session.get(page_url, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
    except Exception:
        return "", []
    html = resp.text
    mt = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title = clean_title(mt.group(1)) if mt else ""
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.I | re.S):
        href = m.group(1).strip()
        if "img.xiaoxiaocomic.top" not in href and "?ur=" not in href:
            continue
        if href.startswith("//"):
            href = "http:" + href
        if not href.startswith("http"):
            continue
        text = html_mod.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        if not text or text in ("下一话", "上一话", "下一頁", "上一頁", "首页", "首頁", "目录", "目錄"):
            continue
        key = _url_key(href)
        if key in seen:
            continue
        seen.add(key)
        out.append((text, href))
    return title, out


def resolve_reader_cfg(cfg, page_url, session):
    """配置驱动：目录页 -> (漫画名或 None, 阅读链接, 是否目录页)
    与 resolve_reader 语义一致，但规则来自站点配置。"""
    if _is_reader_url(cfg, page_url):
        return None, page_url, False
    try:
        resp = session.get(page_url, timeout=30)
        resp.raise_for_status()
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        raise RuntimeError(
            f"打开页面失败（HTTP {code}）：{_http_status_hint(code)}，请检查链接或稍后重试") from None
    except requests.RequestException:
        # VULN-FIX-V6：网络层异常（连接失败/超时/DNS）人性化包装，不再裸抛英文异常
        raise RuntimeError("打开页面失败：网络连接异常，请检查网络后重试") from None
    html = resp.text
    rx = _cfg_regex(cfg, "reader_link_regex")
    m = rx.search(html) if rx else None
    if not m:
        title = ""
        mt = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        if mt:
            title = clean_title(mt.group(1))[:80]
        raise RuntimeError(f"目录页中未找到漫画阅读链接（页面标题: {title or '无'}），可能是结构变了或需登录")
    reader = m.group(1).strip()
    if reader.startswith("//"):
        reader = "http:" + reader
    if not reader.startswith("http"):
        reader = page_url.rsplit("/", 1)[0] + "/" + reader.lstrip("/")
    name = extract_comic_name_from_html(page_url, html)
    return name, reader, True


def fetch_page_vars_cfg(cfg, reader_url, session):
    """配置驱动：阅读页 -> (api_url, path_prefix)，规则来自站点配置"""
    try:
        resp = session.get(reader_url, timeout=30)
        resp.raise_for_status()
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        raise RuntimeError(
            f"打开阅读页失败（HTTP {code}）：{_http_status_hint(code)}，请稍后重试") from None
    except requests.RequestException:
        # VULN-FIX-V6：网络层异常人性化包装
        raise RuntimeError("打开阅读页失败：网络连接异常，请检查网络后重试") from None
    html = resp.text
    rx_url = _cfg_regex(cfg, "var_url_regex")
    rx_url2 = _cfg_regex(cfg, "var_url2_regex")
    api = rx_url.search(html) if rx_url else None
    path = rx_url2.search(html) if rx_url2 else None
    if api and path:
        return api.group(1), path.group(1)
    # 兜底：从阅读链接取路径前缀 + fallback 接口轮换
    m = re.search(r"[?&]ur=([^&\s]+)", reader_url)
    if m:
        prefix = m.group(1)
        if not prefix.endswith("/"):
            prefix += "/"
        fallback = cfg.get("fallback_apis") or []
        if fallback:
            with _fallback_lock:
                fb = fallback[_fallback_idx % len(fallback)]
            return fb, prefix
    raise RuntimeError("阅读页中未找到图片接口地址")


def fetch_page_image_cfg(cfg, session, api_url, path_prefix, page_no,
                         reader_url=None, retries=3):
    """配置驱动：拉取单页图片 -> (raw_bytes, ext, is_empty)
    规则（POST body 格式 / Content-Type / 风控刷新策略）来自站点配置。"""
    # 同 fetch_page_image：不声明 global 时 `_fallback_idx += 1` 会抛
    # UnboundLocalError，且有一处在 except 分支里（不被捕获）→ 整页必然失败。
    global _fallback_idx
    body_tpl = cfg.get("post_body_format", "{prefix}{page}")
    body = body_tpl.format(prefix=path_prefix, page=page_no)
    saw_empty = False   # 服务端是否明确回过空内容（区别于「请求一直失败」）
    fallback = cfg.get("fallback_apis") or []
    need_ct = bool(cfg.get("need_content_type", False))
    refresh_strategy = cfg.get("refresh_strategy", "reader")
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            # N1：优先复用此前风控刷新得到的接口（窗口内跨页共享；N3：加锁读取）
            with _fallback_lock:
                if _refreshed_api["url"] and api_url != _refreshed_api["url"]:
                    api_url = _refreshed_api["url"]
                if _refreshed_api["prefix"] and path_prefix != _refreshed_api["prefix"]:
                    path_prefix = _refreshed_api["prefix"]
                    body = body_tpl.format(prefix=path_prefix, page=page_no)
            hdrs = {"User-Agent": random.choice(UA_POOL)}
            if need_ct:
                hdrs["Content-Type"] = "application/x-www-form-urlencoded"
            resp = session.post(api_url, data=body, timeout=30, headers=hdrs)
            resp.raise_for_status()
            text = resp.text.strip()
            if not text or text == "0" or not text.startswith("data:"):
                # 疑似风控/空页：按配置刷新策略处理
                saw_empty = True
                got_new = False
                if refresh_strategy == "reader" and reader_url:
                    new_api, new_prefix = refresh_reader(session, reader_url)
                    if new_api:
                        api_url = new_api
                        with _fallback_lock:
                            _refreshed_api["url"] = new_api
                        got_new = True
                    if new_prefix:
                        path_prefix = new_prefix
                        with _fallback_lock:
                            _refreshed_api["prefix"] = new_prefix
                        body = body_tpl.format(prefix=path_prefix, page=page_no)
                if not got_new and fallback and api_url in fallback:
                    with _fallback_lock:
                        _fallback_idx += 1
                        api_url = fallback[_fallback_idx % len(fallback)]
                if attempt < retries:
                    time.sleep(1.0)
                continue
            header, _, b64 = text.partition(",")
            ext = "webp"
            mt = re.search(r"image/(\w+)", header)
            if mt:
                ext = mt.group(1)
            # VULN-FIX-V4：解码前先校验 base64 长度，拒绝超大响应
            if len(b64) > MAX_IMAGE_B64_LEN:
                raise RuntimeError("图片数据异常过大")
            raw = base64.b64decode(b64)
            del text, b64
            return raw, ext, False
        except Exception as e:
            last_err = e
            if fallback and api_url in fallback:
                with _fallback_lock:
                    _fallback_idx += 1
                    api_url = fallback[_fallback_idx % len(fallback)]
            if attempt < retries:
                time.sleep(min(0.5 * (2 ** (attempt - 1)), 4.0))
    # 重试耗尽必须区分两种情况，绝不能一律报「空页」：
    #   1) 服务端明确回了空内容（b"0" / 非 data:）-> 该页确实不存在，交给页尾判定；
    #   2) 每次都是请求异常（断网/超时/5xx）-> 这是失败，不是页尾。
    # 旧实现把两者都当空页，于是断网时连续 3 页「空」就被判成漫画已完结，
    # 既没有失败页可终检补拉，又照样写 .done 完成标记——后续重跑直接跳过，
    # 缺失的页永久丢。这是本文件最危险的一处静默数据丢失。
    if saw_empty:
        return None, None, True
    raise RuntimeError(f"拉取第 {page_no} 页失败：{last_err or '请求异常'}")


def _probe_missing_pages(out_dir, start_page, window):
    """P3.5.1-14：探测 [start_page, start_page+window*4) 内缺失页码（断点续爬跳过已存在）。
    返回 (缺失页列表, 探测终点)。"""
    missing = []
    probe = start_page
    while len(missing) < window and probe - start_page < window * 4:
        existed = False
        # P3.5.2-2：扩展名候选补 jpeg——无 PIL 环境原格式落盘 .jpeg 时，续爬不再误判缺失重复拉取
        for ext_cand in ("webp", "jpg", "jpeg", "png"):
            p = os.path.join(out_dir, f"{probe:04d}.{ext_cand}")
            if os.path.isfile(p) and os.path.getsize(p) > 0:
                existed = True
                break
        if not existed:
            missing.append(probe)
        probe += 1
    return missing, probe


# 源连接器注册表（多源架构）：程序化注册的站点优先（可覆盖内置配置模板）
SOURCE_REGISTRY = {}


def get_connector(url):
    """按 URL 匹配源连接器：优先程序化注册（SOURCE_REGISTRY），其次站点配置模板（N1）。
    未匹配返回 None（沿用既有单源逻辑）。返回 dict：{"resolve","vars","image","cfg"}。"""
    low = url.lower()
    for key, conn in SOURCE_REGISTRY.items():
        if key in low:
            return conn
    cfg = get_site_config(url)
    if cfg:
        return {
            "resolve": lambda u, s, c=cfg: resolve_reader_cfg(c, u, s),
            "vars": lambda u, s, c=cfg: fetch_page_vars_cfg(c, u, s),
            "image": lambda s, a, p, n, reader_url=None, retries=3, c=cfg: fetch_page_image_cfg(
                c, s, a, p, n, reader_url=reader_url, retries=retries),
            "cfg": cfg,
        }
    return None


# ================================================================ GUI
# ---- N7/N8：漫画管理辅助（模块级） ----
def _badpage_path(manga_dir):
    """N7：坏页标记文件路径（漫画目录内 .badpages.json，不污染正文图片）"""
    return os.path.join(manga_dir, ".badpages.json")


def _load_badpages(manga_dir):
    """N7：读取坏页标记集合，异常返回空集"""
    try:
        with open(_badpage_path(manga_dir), "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return set(int(x) for x in data if str(x).isdigit())
        if isinstance(data, dict):
            return set(int(x) for x in data.get("pages", []) if str(x).isdigit())
    except Exception:
        pass
    return set()


def _save_badpages(manga_dir, pages):
    """N7：持久化坏页标记；返回是否成功（原子写，断电不留半截 JSON）"""
    try:
        path = _badpage_path(manga_dir)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"pages": sorted(pages),
                       "updated": time.strftime("%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def _manager_scan_entries(base):
    """P3.5.1-4：单次 scandir 扫描漫画目录（比逐项 isdir+listdir 快，隐藏项跳过）。
    返回 (漫画目录列表, 错误信息或 None)"""
    out = []
    try:
        with os.scandir(base) as it:
            entries = sorted((e for e in it if not e.name.startswith(".")
                              and e.is_dir(follow_symlinks=False)),
                             key=lambda e: e.name.lower())
    except OSError as e:
        return out, "无法读取目录：%s" % e
    for e in entries:
        if _manager_is_manga(e.path):
            out.append(e.path)
    return out, None


def _manager_is_manga(d):
    """N7：目录是否漫画目录（含至少 2 张图片文件）"""
    try:
        names = os.listdir(d)
    except OSError:
        return False
    imgs = 0
    for n in names:
        if n.lower().endswith(IMAGE_EXTS):
            imgs += 1
            if imgs >= 2:
                return True
    return False


def _manager_badges(manga_dir):
    """列表徽标：是否下完、是否上过色、是否写过实。

    只读盘上的事实，不猜：.done = 下载完成；_versions/color|real 里有图 = 处理过。
    """
    done = os.path.isfile(os.path.join(manga_dir, ".done"))

    def _has(stage):
        p = os.path.join(manga_dir, "_versions", stage)
        if not os.path.isdir(p):
            return False
        try:
            return any(n.lower().endswith(IMAGE_EXTS) for n in os.listdir(p))
        except OSError:
            return False

    b = ["✓" if done else "…"]
    if _has("color"):
        b.append("色")
    if _has("real"):
        b.append("实")
    return "".join(b)


def _manager_list_title(manga_dir):
    """N7：列表标题（页数 + 坏页数 + 下载/处理徽标）"""
    pages = count_done_pages(manga_dir)
    bad = len(_load_badpages(manga_dir))
    name = os.path.basename(manga_dir.rstrip("/\\"))
    tail = "%d页, 坏%d" % (pages, bad) if bad else "%d页" % pages
    return "%s (%s) %s" % (name, tail, _manager_badges(manga_dir))


def _manager_manga_info(manga_dir):
    """N7：详情信息（页数/文件数/坏页数/大小/更新时间）"""
    pages = count_done_pages(manga_dir)
    bad = len(_load_badpages(manga_dir))
    try:
        names = os.listdir(manga_dir)
    except OSError:
        names = []
    total = sum(1 for f in names if f.lower().endswith(IMAGE_EXTS))
    try:
        size = sum(os.path.getsize(os.path.join(manga_dir, f))
                   for f in names
                   if os.path.isfile(os.path.join(manga_dir, f)))
    except OSError:
        size = 0
    try:
        mt = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(manga_dir)))
    except OSError:
        mt = "-"
    return "页数 %d ｜ 文件 %d ｜ 坏页 %d ｜ 大小 %.1fMB ｜ 更新 %s ｜ 留存三版本额外约 %s" % (
        pages, total, bad, size / 1048576.0, mt,
        fmt_bytes(estimate_versions_bytes(manga_dir)))


def _manager_first_image(manga_dir):
    """N7：取目录内第一张图片（排序）"""
    try:
        names = sorted(os.listdir(manga_dir))
    except OSError:
        return None
    exts = IMAGE_EXTS
    for n in names:
        if n.lower().endswith(exts):
            p = os.path.join(manga_dir, n)
            if os.path.isfile(p):
                return p
    return None


def _manager_load_thumb(label, img_path, max_w=320, max_h=420):
    """N7：加载缩略图到 Label（引用挂 label 防 GC）

    必须用 with 关掉源文件：Windows 上 PIL 的句柄要等 GC 才释放，
    实测「刚在管理窗口点过某部漫画，再去重命名/删除它就提示文件被占用」。
    """
    label.configure(text="", image="")
    if not HAS_IMAGETK or not HAS_PIL:
        label.configure(text="需 Pillow 支持")
        return
    try:
        from PIL import Image, ImageTk
        with Image.open(img_path) as im:
            im.thumbnail((max_w, max_h))
            photo = ImageTk.PhotoImage(im)
        label._tkimg = photo
        label.configure(image=photo)
    except Exception:
        label.configure(text="预览失败")


def _manager_show_big(win, img_path):
    """N7：双击大图预览（新窗口）"""
    if not img_path or not os.path.isfile(img_path):
        return
    if not HAS_IMAGETK or not HAS_PIL:
        messagebox.showinfo("提示", "需 Pillow 支持", parent=win)
        return
    try:
        from PIL import Image, ImageTk
        # 同 _manager_load_thumb：句柄必须在 with 里释放，否则大图预览之后
        # 这个目录在资源管理器里删不掉（文件被占用）。
        with Image.open(img_path) as im:
            im.thumbnail((900, 1100))
            photo = ImageTk.PhotoImage(im)
        w2 = tk.Toplevel(win)
        w2.title(os.path.basename(img_path))
        w2.configure(bg=COLOR_PANEL)
        w2.transient(win)
        lab = tk.Label(w2, image=photo, bg=COLOR_PANEL)
        lab._tkimg = photo
        lab.pack(padx=8, pady=8)
    except Exception:
        messagebox.showinfo("提示", "预览失败", parent=win)


def _recycle_path(path):
    """N8：优先移入回收站（send2trash → PowerShell VB FileSystem 兜底）"""
    if not os.path.exists(path):
        return True
    try:
        import send2trash
        send2trash.send2trash(path)
        return True
    except Exception:
        pass
    try:
        import subprocess
        esc = path.replace("'", "''")
        if os.path.isdir(path):
            vb = "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('%s','OnlyErrorDialogs','SendToRecycleBin')" % esc
        else:
            vb = "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('%s','OnlyErrorDialogs','SendToRecycleBin')" % esc
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Add-Type -AssemblyName Microsoft.VisualBasic; " + vb],
                           capture_output=True, timeout=60)
        return r.returncode == 0
    except Exception:
        return False


def _safe_delete_paths(paths, parent=None):
    """N8：批量删除（回收站优先），返回 (成功列表, 失败列表)"""
    ok, fail = [], []
    for p in paths:
        if not os.path.exists(p):
            continue
        if _recycle_path(p):
            ok.append(p)
        else:
            fail.append(p)
    return ok, fail


_DUP_SUFFIX_RE = re.compile(r"[\s_\-]*(\(\d+\)|（\d+）|副本|copy|备份|bak|\d+)$", re.I)


def _dir_identity(path):
    """目录身份：把「同一部漫画的多次下载」归到同一个键。

    常见重复副本长这样：「某某漫画」「某某漫画 (2)」「某某漫画-副本」
    「某某漫画_1」。去掉这些后缀后同名，才认为是同一部。
    """
    name = os.path.basename(os.path.abspath(path)).strip().lower()
    name = _DUP_SUFFIX_RE.sub("", name).strip(" _-")
    return name or os.path.basename(os.path.abspath(path)).strip().lower()


def _file_hash(path, limit_mb=8):
    """内容哈希（超过 limit_mb 只哈希头尾，避免把整本拖慢）。"""
    h = hashlib.sha1()
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        if size <= limit_mb * 1024 * 1024:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        else:
            h.update(f.read(limit_mb * 1024 * 1024 // 2))
            f.seek(-(limit_mb * 1024 * 1024 // 2), os.SEEK_END)
            h.update(f.read())
    h.update(b"|%d" % size)
    return h.hexdigest()


def _find_duplicates_by_size(dirs):
    """查重：**只在「同一部漫画的副本之间」**找内容完全相同的页。

    早先的实现直接跨目录按 (文件名, 大小) 分组，然后删掉除第一份以外的所有副本。
    这在多选不同漫画时是毁灭性的——不同漫画的 0001.png / cover.png / 空白页 / 广告页
    往往同名且同字节数，于是「查重」会把别的漫画的正常页删掉，而且走回收站也不易发现。

    现在的约束（三条同时满足才算重复）：
      1) 两个目录属于同一部漫画（目录名去掉 (2)/副本/-1 之类后缀后相同）；
      2) 两个目录共享足够多的页文件名（≥50% 且至少 3 个），确认是同一部而非巧合同名；
      3) 内容哈希一致（不是只看大小）。
    保留份数更多的那个目录里的副本，其余才算「多余」，且永远至少留一份。
    """
    entries = {}
    for d in dirs:
        if not os.path.isdir(d):
            continue
        try:
            names = [f for f in os.listdir(d)
                     if f.lower().endswith(IMAGE_EXTS)
                     and os.path.isfile(os.path.join(d, f))]
        except OSError:
            continue
        if names:
            entries[d] = set(names)

    groups = {}
    by_ident = {}
    for d in entries:
        by_ident.setdefault(_dir_identity(d), []).append(d)

    for _, dlist in by_ident.items():
        if len(dlist) < 2:
            continue          # 单部漫画内部不可能有重复页（页名唯一）
        for i in range(len(dlist)):
            for j in range(i + 1, len(dlist)):
                a, b = dlist[i], dlist[j]
                na, nb = entries[a], entries[b]
                shared = na & nb
                if len(shared) < 3 or len(shared) < 0.5 * min(len(na), len(nb)):
                    continue   # 只是同名不同书，不碰
                # 保留页数更多的那个目录里的副本
                keeper, other = (a, b) if len(na) >= len(nb) else (b, a)
                for f in sorted(shared):
                    pa, pb = os.path.join(keeper, f), os.path.join(other, f)
                    try:
                        if os.path.getsize(pa) != os.path.getsize(pb):
                            continue
                        if _file_hash(pa) != _file_hash(pb):
                            continue
                    except OSError:
                        continue
                    key = (f, os.path.getsize(pa), os.path.basename(keeper))
                    # keeper 永远排第一：调用方删的是 plist[1:]，顺序即「留谁」
                    groups.setdefault(key, [pa]).append(pb)
    return groups


def _manager_move_paths(paths, dest):
    """N8：批量移动（目标同名则跳过），返回 (成功列表, 失败[(路径,原因)])"""
    ok, fail = [], []
    for p in paths:
        if not os.path.exists(p):
            continue
        target = os.path.join(dest, os.path.basename(p.rstrip("/\\")))
        if os.path.abspath(p) == os.path.abspath(target):
            ok.append(p)
            continue
        if os.path.exists(target):
            fail.append((p, "目标已存在"))
            continue
        try:
            shutil.move(p, target)
            ok.append(p)
        except Exception as e:
            fail.append((p, str(e)))
    return ok, fail


def _manager_rename_path(path, new_name):
    """N8：重命名可行性校验，返回 (目标路径, 错误信息)；不执行实际重命名"""
    new_name = (new_name or "").strip()
    if not new_name:
        return None, "名称不能为空"
    if any(ch in new_name for ch in '<>:"/\\|?*'):
        return None, "名称含非法字符：< > : \" / \\ | ? *"
    # Windows 保留设备名（CON/PRN/AUX/NUL/COM1-9/LPT1-9）：os.rename 一定失败，
    # 报的还是「文件名无效」这种看不懂的错。下载侧 sanitize_dirname 会加下划线
    # 规避，这里直接拦住并告诉用户怎么改。
    if new_name.split(".")[0].strip().lower() in _WIN_RESERVED:
        return None, "%s 是 Windows 保留设备名，请改用别的名字（如 %s_）" % (new_name, new_name)
    if new_name != new_name.strip(".") or new_name.endswith(" "):
        return None, "名称不能以空格或点结尾"
    parent = os.path.dirname(path.rstrip("/\\"))
    target = os.path.join(parent, new_name)
    if os.path.abspath(path.rstrip("/\\")) == os.path.abspath(target):
        return None, "新名称与原名称相同"
    if os.path.exists(target):
        return None, "目标已存在：%s" % target
    return target, None


def _manager_find_cover(d):
    """N8：找封面候选（优先 cover/folder 命名，其次第一张图）"""
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return None
    exts = IMAGE_EXTS   # P3.5.1-3：统一扩展名常量
    for n in names:
        low = n.lower()
        if (low.startswith("cover") or low.startswith("folder")) and low.endswith(exts):
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    for n in names:
        if n.lower().endswith(exts):
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    return None


class FlowRow(tk.Frame):
    """横向流式容器：子控件左到右排，宽度不够自动折到下一行。

    为什么需要它：Tk 的 pack/grid 都不会折行，一行里挤五六个控件时，窗口一拉窄
    就把最后几个挤出可视区（旧版 1024 宽时「管理/关于」被推出屏幕就是这么来的）。
    子控件用 add() 登记，内部用 place 定位，宽度变化时重排。

    用法：
        row = FlowRow(parent, bg=COLOR_CARD)
        row.add(tk.Label(row, text="并发"), 0)
        row.add(tk.Spinbox(row), 8)
    """

    def __init__(self, master, gap=10, vgap=8, **kw):
        super().__init__(master, **kw)
        self._items = []          # [(widget, left_pad)]
        self._gap = gap
        self._vgap = vgap
        self._pending = None
        self._last_w = -1
        self._need_h = 0
        self.configure(height=36)     # 首帧兜底高度，第一次 relayout 会覆盖
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.bind("<Configure>", self._on_configure)

    # 往行里塞控件：pad 是它与前一个控件之间的间距（折行后变成行首缩进）
    def add(self, child, pad=10):
        try:
            pad = int(pad or 0)
        except Exception:
            pad = 0
        self._items.append((child, pad))
        self._schedule()
        return child

    def grid(self, **kw):
        r = super().grid(**kw)
        self._schedule()
        return r

    def grid_remove(self):
        r = super().grid_remove()
        self._last_w = -1
        return r

    def _schedule(self):
        if self._pending is None:
            try:
                self._pending = self.after_idle(self._relayout)
            except Exception:
                self._pending = None

    def _on_configure(self, event):
        if event.width != self._last_w:
            self._relayout()

    def _relayout(self):
        self._pending = None
        try:
            avail = self.winfo_width()
        except Exception:
            return
        if avail <= 1:
            return
        self._last_w = avail
        rows, cur, cur_w = [], [], 0
        for child, pad in self._items:
            try:
                if not child.winfo_exists():
                    continue
                cw, ch = child.winfo_reqwidth(), child.winfo_reqheight()
            except Exception:
                continue
            need = cw + pad
            if cur and cur_w + need > avail:
                rows.append(cur)
                cur, cur_w = [], 0
            cur.append((child, pad, cw, ch))
            cur_w += need
        if cur:
            rows.append(cur)
        y = 0
        for row in rows:
            row_h = max(c[3] for c in row) if row else 0
            x = 0
            for child, pad, cw, ch in row:
                x += pad
                try:
                    child.place(x=x, y=y + (row_h - ch) // 2, width=cw, height=ch)
                except Exception:
                    pass
                x += cw
            y += row_h + self._vgap
        total = max(0, y - self._vgap)
        if total != self._need_h:
            self._need_h = total
            try:
                self.configure(height=total)
            except Exception:
                pass


def _find_existing_source(out_root, page_url):
    """按 metadata.source 找已下载过的目录，避免同一 URL 因译名变化重复建目录。"""
    key = str(page_url or "").rstrip("/")
    try:
        for d in os.listdir(out_root):
            b = os.path.join(out_root, d)
            if not os.path.isdir(b) or d.startswith("_"):
                continue
            mp = os.path.join(b, "metadata.json")
            if not os.path.isfile(mp):
                continue
            try:
                m = json.load(open(mp, encoding="utf-8"))
            except Exception:
                continue
            if str(m.get("source") or "").rstrip("/") == key:
                return b
    except OSError:
        pass
    return None


class ComicDownloaderApp:
    def __init__(self, root):
        self.root = root
        root.title(f"漫集 MangaKit · 漫画批量整备工具 v{APP_VERSION}")
        # 尺寸按 DPI 缩放，并恢复上次的位置/大小（窗口被拖到副屏或拉大后，
        # 下次打开还是原样；旧版写死 840x780，每次都要手动调）。
        self.ui_scale = self._ui_scale()
        root.minsize(*self._min_size())
        root.geometry(self._initial_geometry())
        root.protocol("WM_DELETE_WINDOW", self._on_quit)
        root.configure(bg=COLOR_BG)
        # C-UI 窗口品牌图标（内嵌 base64 PNG，无外部资源依赖）
        try:
            self._app_icon = tk.PhotoImage(data=_APP_ICON_B64)
            root.iconphoto(True, self._app_icon)
        except Exception:
            self._app_icon = None

        self.stop_flag = threading.Event()
        self.pause_flag = threading.Event()   # 暂停/继续（worker 内轮询等待）
        self.worker = None
        self.last_dir = None
        self.msg_queue = queue.SimpleQueue()   # 后台线程 -> UI 单向队列

        self._build_style()
        self._build_ui()
        self._apply_settings()
        # Ctrl+Enter 直接开始下载（多行输入框内回车为换行）
        self.root.bind("<Control-Return>", lambda e: self.start_download())
        self._flush_loop()

    # ---------- 尺寸与缩放 ----------
    def _ui_scale(self):
        """系统 DPI / 96。只在算窗口像素尺寸时用；字体走 Tk 自己的 scaling。"""
        try:
            return max(1.0, min(2.0, float(self.root.winfo_fpixels("1i")) / 96.0))
        except Exception:
            return 1.0

    def _min_size(self):
        s = self.ui_scale
        return int(720 * s), int(560 * s)

    def _initial_geometry(self):
        """恢复上次尺寸；没有或已越界就按屏幕算一个居中的默认值。"""
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        s = self.ui_scale
        mw, mh = self._min_size()
        saved = _parse_geometry((load_settings() or {}).get("win_geometry"))
        if saved:
            gw, gh, gx, gy = saved
            # 只接受「不小于最小尺寸、也没超出当前屏幕」的尺寸，避免换了显示器
            # 之后窗口整个跑到屏幕外（这在多屏笔记本上很常见）。
            if mw <= gw <= sw and mh <= gh <= sh and -gw + 160 <= gx <= sw - 160 \
                    and -40 <= gy <= sh - 80:
                return "%dx%d+%d+%d" % (gw, gh, gx, gy)
        w = int(min(1180 * s, sw * 0.82))
        h = int(min(920 * s, sh * 0.88))
        w, h = max(w, mw), max(h, mh)
        x = max(16, (sw - w) // 2)
        y = max(16, (sh - h) // 2 - int(24 * s))
        return "%dx%d+%d+%d" % (w, h, x, y)

    def _geometry_str(self):
        try:
            if self.root.state() in ("zoomed", "iconic"):
                return ""
            self.root.update_idletasks()
            return "%dx%d+%d+%d" % (self.root.winfo_width(), self.root.winfo_height(),
                                    self.root.winfo_x(), self.root.winfo_y())
        except Exception:
            return ""

    def _on_quit(self):
        """关窗：先记窗口几何，再销毁（默认 destroy 行为不变）。"""
        try:
            g = self._geometry_str()
            if g:
                save_settings_patch(win_geometry=g)
        except Exception:
            pass
        self.stop_flag.set()
        try:
            self.root.destroy()
        except Exception:
            pass

    def _fit_dialog(self, win, w, h, min_w=0, min_h=0, center_on=None,
                    resizable=(True, True)):
        """对话框尺寸按 DPI 缩放 + 贴屏幕上限 + 相对父窗口居中。

        原来各处写死 "1000x580" 这类数字，在 1366x768 笔记本或 150% 缩放下
        会顶到屏幕外面去（管理窗口尤其明显）。
        """
        s = self.ui_scale
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        w, h = int(w * s), int(h * s)
        w = max(360, min(w, sw - 60))
        h = max(220, min(h, sh - 120))
        try:
            win.resizable(*resizable)
        except Exception:
            pass
        if min_w:
            try:
                win.minsize(int(min_w * s), int((min_h or 0) * s))
            except Exception:
                pass
        base = center_on or self.root
        try:
            bx, by = base.winfo_rootx(), base.winfo_rooty()
            bw, bh = base.winfo_width(), base.winfo_height()
            x, y = bx + max(0, (bw - w) // 2), by + max(0, (bh - h) // 2)
        except Exception:
            x, y = (sw - w) // 2, (sh - h) // 2
        x = max(10, min(x, sw - w - 10))
        y = max(10, min(y, sh - h - 44))
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))

    # ---------- 样式 ----------
    def _build_style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        # 进度条：细条 + 深槽，比默认的粗白条安静得多
        style.configure("TProgressbar", background=COLOR_PRIMARY, troughcolor=COLOR_TRACK,
                        bordercolor=COLOR_TRACK, lightcolor=COLOR_PRIMARY,
                        darkcolor=COLOR_PRIMARY)
        try:
            style.configure("TProgressbar", thickness=6)
        except Exception:
            pass
        # 深色滚动条（细）。两套样式名：主窗口用 Thin，旧对话框沿用 Vertical
        for name in ("Thin.Vertical.TScrollbar", "Vertical.TScrollbar"):
            style.configure(name, background=COLOR_BORDER, troughcolor=COLOR_TRACK,
                            bordercolor=COLOR_TRACK, arrowcolor=COLOR_MUTED,
                            relief="flat", width=9, arrowsize=9)
            style.map(name,
                      background=[("active", COLOR_HOVER_BG)],
                      arrowcolor=[("active", COLOR_TEXT)])
        # N2：深色下拉框。原来只有「翻译引擎」一个用了 Dark 样式，其余是 ttk 默认
        # 浅色，在深色面板上像补丁——现在全部统一走这套。
        style.configure("Dark.TCombobox", fieldbackground=COLOR_INPUT,
                        background=COLOR_INPUT, foreground=COLOR_TEXT,
                        arrowcolor=COLOR_SUBTLE, bordercolor=COLOR_BORDER,
                        lightcolor=COLOR_INPUT, darkcolor=COLOR_INPUT,
                        padding=(7, 3), relief="flat")
        style.map("Dark.TCombobox",
                  fieldbackground=[("readonly", COLOR_INPUT), ("disabled", COLOR_TRACK)],
                  foreground=[("disabled", COLOR_MUTED), ("readonly", COLOR_TEXT)],
                  arrowcolor=[("disabled", COLOR_MUTED)],
                  selectbackground=[("readonly", COLOR_INPUT)],
                  selectforeground=[("readonly", COLOR_TEXT)],
                  bordercolor=[("focus", COLOR_PRIMARY), ("active", COLOR_BORDER)])
        # 下拉列表本体只有 Listbox 一条路（ttk 不管），用 option 数据库统一压深
        for pat, val in (("*TCombobox*Listbox.background", COLOR_SURFACE),
                         ("*TCombobox*Listbox.foreground", COLOR_TEXT),
                         ("*TCombobox*Listbox.selectBackground", COLOR_PRIMARY_DARK),
                         ("*TCombobox*Listbox.selectForeground", "white"),
                         ("*TCombobox*Listbox.borderWidth", "0")):
            try:
                self.root.option_add(pat, val)
            except Exception:
                pass
        # N6：历史面板 Treeview（深色）
        style.configure("History.Treeview", background=COLOR_SURFACE,
                        fieldbackground=COLOR_SURFACE,
                        foreground=COLOR_TEXT, bordercolor=COLOR_BORDER, relief="flat",
                        rowheight=24)
        style.configure("History.Treeview.Heading", background=COLOR_PANEL,
                        foreground=COLOR_SUBTLE, relief="flat", padding=(8, 4))
        style.map("History.Treeview", background=[("selected", COLOR_PRIMARY_DARK)],
                  foreground=[("selected", "white")])

    # ---------- 界面 ----------
    def _build_ui(self):
        # 只有「设置区」参与滚动，底部操作条固定在窗口下沿：旧版按钮行也在滚动区里，
        # 900px 高度下要滚到底才看得见「开始下载」——主操作必须常驻。
        outer = tk.Frame(self.root, bg=COLOR_BG)
        outer.pack(fill="both", expand=True)
        outer.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(outer, bg=COLOR_BG, highlightthickness=0, bd=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vsb = ttk.Scrollbar(outer, orient="vertical", command=self.canvas.yview,
                                 style="Thin.Vertical.TScrollbar")
        self.vsb.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self.vsb.set)

        inner = tk.Frame(self.canvas, bg=COLOR_BG)
        self._inner = inner
        self._inner_id = self.canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.columnconfigure(0, weight=1)
        inner.rowconfigure(1, weight=1)   # 设置区独占剩余高度

        self._build_header(inner)

        panel = tk.Frame(inner, bg=COLOR_BG)
        panel.grid(row=1, column=0, sticky="nsew", padx=20, pady=(2, 10))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)   # 第三张卡（任务总览）吃掉剩余高度

        self._build_card_source(panel, 0)
        self._build_card_colorize(panel, 1)
        self._build_card_status(panel, 2)

        self._build_btn_row(outer)

        # 滚轮翻动 + 自适应 + 悬停美化
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self._inner.bind("<Configure>", lambda e: self._sync_inner_height())
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self._bind_hover()

    # ---------- 界面构件 ----------
    def _build_header(self, parent):
        header = tk.Frame(parent, bg=COLOR_BG)
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(14, 8))
        header.columnconfigure(1, weight=1)
        tk.Frame(header, bg=COLOR_PRIMARY, width=4, height=32).grid(
            row=0, column=0, sticky="ns", padx=(0, 10))
        title_box = tk.Frame(header, bg=COLOR_BG)
        title_box.grid(row=0, column=1, sticky="w")
        tk.Label(title_box, text="漫集 MangaKit", font=(FONT, 17, "bold"),
                 bg=COLOR_BG, fg=COLOR_TEXT).pack(side="left")
        tk.Label(title_box, text="v" + APP_VERSION, font=(FONT, 8),
                 bg=COLOR_INPUT, fg=COLOR_SUBTLE, padx=6, pady=1).pack(
                     side="left", padx=(8, 0), pady=(7, 0))
        tk.Label(title_box, text="漫画批量整备 · 补色 / 写实 / 超分 / 打包", font=(FONT, 8),
                 bg=COLOR_BG, fg=COLOR_MUTED).pack(side="left", padx=(12, 0), pady=(8, 0))
        tk.Frame(header, bg=COLOR_BORDER, height=1).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(12, 0))

    def _card(self, parent, row, title, hint="", expand=False):
        """一张卡片：1px 描边 + 标题行（左侧色条）+ 内容区。

        返回 (body, head)：内容区放控件，head 用来在标题行右侧挂按钮。
        """
        card = tk.Frame(parent, bg=COLOR_CARD, highlightbackground=COLOR_BORDER,
                        highlightthickness=1)
        card.grid(row=row, column=0, sticky=("nsew" if expand else "ew"), pady=(0, 10))
        card.columnconfigure(0, weight=1)
        head = tk.Frame(card, bg=COLOR_CARD)
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(11, 7))
        tk.Frame(head, bg=COLOR_ACCENT, width=3, height=13).pack(
            side="left", padx=(0, 8), pady=(1, 0))
        tk.Label(head, text=title, font=(FONT, 10, "bold"), bg=COLOR_CARD,
                 fg=COLOR_TEXT).pack(side="left")
        if hint:
            tk.Label(head, text=hint, font=(FONT, 8), bg=COLOR_CARD,
                     fg=COLOR_MUTED).pack(side="left", padx=(10, 0), pady=(2, 0))
        body = tk.Frame(card, bg=COLOR_CARD)
        body.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 12))
        body.columnconfigure(0, weight=1)
        if expand:
            card.rowconfigure(1, weight=1)
        return body, head

    def _flow_row(self, parent, row, gap=10, vgap=6, pady=(0, 0)):
        """建一个会自动折行的行容器并放进卡片网格（窗口拉窄时不挤爆控件）。"""
        fr = FlowRow(parent, bg=COLOR_CARD, gap=gap, vgap=vgap)
        fr.grid(row=row, column=0, sticky="ew", pady=pady)
        return fr

    def _tag(self, parent, text, fg=None, size=9):
        """行内小标签（并发 / seed / 打包格式…）"""
        return tk.Label(parent, text=text, font=(FONT, size), bg=COLOR_CARD,
                        fg=(fg or COLOR_SUBTLE))

    def _build_card_source(self, panel, row):
        body, head = self._card(panel, row, "素材与下载", "每行一条链接，可批量")
        self.intake_btn = tk.Button(head, text="导入本地素材…", font=(FONT, 9),
                                    bg=COLOR_INPUT, fg=COLOR_TEXT,
                                    activebackground=COLOR_HOVER_BG,
                                    activeforeground=COLOR_TEXT, relief="flat", cursor="hand2",
                                    command=self._open_intake, padx=12, pady=3,
                                    highlightthickness=1, highlightbackground=COLOR_BORDER, bd=0)
        self.intake_btn._base_bg = COLOR_INPUT
        self.intake_btn._base_fg = COLOR_TEXT
        self._attach_hover(self.intake_btn)
        self.intake_btn.pack(side="right")

        # URL 输入
        url_row = tk.Frame(body, bg=COLOR_CARD)
        url_row.grid(row=0, column=0, sticky="ew")
        url_row.columnconfigure(0, weight=1)
        self.url_text = tk.Text(url_row, height=3, font=(FONT, 10),
                                bg=COLOR_INPUT, fg=COLOR_TEXT, insertbackground=COLOR_TEXT,
                                relief="flat", highlightthickness=1,
                                highlightbackground=COLOR_BORDER, highlightcolor=COLOR_PRIMARY,
                                wrap="word", undo=True, padx=10, pady=7,
                                selectbackground=COLOR_PRIMARY_DARK, selectforeground="white")
        self.url_text.grid(row=0, column=0, sticky="ew")
        self._url_placeholder = "每行一个链接；多集可写「链接 | 章节名」，如 https://… | 海贼王 第1090话"
        self._url_has_placeholder = False
        self._ensure_url_placeholder()
        self.url_text.bind("<FocusIn>", self._url_focus_in)
        self.url_text.bind("<FocusOut>", self._url_focus_out)
        self._btn(url_row, "粘贴", self._paste_url).grid(row=0, column=1, padx=(8, 0), sticky="ne")
        self._btn(url_row, "导入TXT", self._import_txt).grid(row=0, column=2, padx=(6, 0), sticky="ne")
        if _DND_OK:
            self.url_text.drop_target_register(DND_FILES)
            self.url_text.dnd_bind("<<Drop>>", self._on_drop_files)

        # 保存位置
        dir_row = tk.Frame(body, bg=COLOR_CARD)
        dir_row.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        dir_row.columnconfigure(1, weight=1)
        self._tag(dir_row, "保存位置").grid(row=0, column=0, padx=(2, 10))
        self.dir_var = tk.StringVar(value=self._default_outdir())
        self.dir_entry = tk.Entry(dir_row, textvariable=self.dir_var, font=(FONT, 10),
                                  bg=COLOR_INPUT, fg=COLOR_TEXT, relief="flat",
                                  highlightthickness=1, highlightbackground=COLOR_BORDER,
                                  highlightcolor=COLOR_PRIMARY, insertbackground=COLOR_TEXT,
                                  selectbackground=COLOR_PRIMARY_DARK, selectforeground="white")
        self.dir_entry.grid(row=0, column=1, sticky="ew", ipady=5)
        self._btn(dir_row, "浏览…", self._choose_dir).grid(row=0, column=2, padx=(8, 0))
        self._btn(dir_row, "打开", self._open_out_root).grid(row=0, column=3, padx=(6, 0))

        # 选项行：自动折行，窄窗口下不会把「高级选项」挤出屏幕
        opt_row = self._flow_row(body, 2, gap=12, pady=(10, 0))
        self.translate_var = tk.BooleanVar(value=True)
        opt_row.add(self._chk(opt_row, "自动日译中漫画名", self.translate_var), 0)
        opt_row.add(self._tag(opt_row, "打包格式"), 6)
        self.pack_format_var = tk.StringVar(value="CBZ")
        # 打包格式只有一个控件：历史上并排放过「打包CBZ」复选框，值传进
        # _download_one 的 cbz 参数却从没被读过，勾不勾都不影响打包——假控件已删。
        self.expand_all_var = tk.BooleanVar(value=True)
        opt_row.add(self._chk(opt_row, "目录页多集全下", self.expand_all_var), 0)
        opt_row.add(ttk.Combobox(opt_row, textvariable=self.pack_format_var,
                                 values=["不打包", "CBZ", "PDF", "HTML"],
                                 state="readonly", width=8, font=(FONT, 9),
                                 style="Dark.TCombobox"), 0)
        self.adv_toggle_btn = tk.Button(opt_row, text="高级选项 ▾", font=(FONT, 9),
                                        bg=COLOR_CARD, fg=COLOR_MUTED,
                                        activebackground=COLOR_CARD, activeforeground=COLOR_TEXT,
                                        relief="flat", cursor="hand2", command=self._toggle_adv,
                                        padx=6, pady=2, bd=0, highlightthickness=0)
        opt_row.add(self.adv_toggle_btn, 2)
        self._adv_visible = False

        # 高级选项（默认收起）
        self.adv_row = self._flow_row(body, 3, gap=10, pady=(8, 0))
        self.adv_row.add(self._tag(self.adv_row, "并发"), 0)
        self.conc_var = tk.StringVar(value=str(DEFAULT_CONCURRENCY))
        self.conc_entry = tk.Spinbox(self.adv_row, from_=1, to=32, textvariable=self.conc_var,
                                     width=4, font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                                     relief="flat", buttonbackground=COLOR_INPUT,
                                     highlightthickness=1, highlightbackground=COLOR_BORDER,
                                     insertbackground=COLOR_TEXT, bd=0,
                                     selectbackground=COLOR_PRIMARY_DARK, selectforeground="white")
        self.adv_row.add(self.conc_entry, 0)
        self.adv_row.add(self._tag(self.adv_row, "限速 MB/s（0=不限）"), 10)
        self.speed_var = tk.StringVar(value=str(DEFAULT_SPEED_MBPS))
        self.speed_entry = tk.Entry(self.adv_row, textvariable=self.speed_var, width=7,
                                    font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT, relief="flat",
                                    highlightthickness=1, highlightbackground=COLOR_BORDER,
                                    highlightcolor=COLOR_PRIMARY, insertbackground=COLOR_TEXT,
                                    selectbackground=COLOR_PRIMARY_DARK, selectforeground="white")
        self.adv_row.add(self.speed_entry, 0)
        self.adv_row.add(self._tag(self.adv_row, "代理（可选）"), 10)
        self.proxy_var = tk.StringVar(value="")
        self.proxy_entry = tk.Entry(self.adv_row, textvariable=self.proxy_var, width=26,
                                    font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT, relief="flat",
                                    highlightthickness=1, highlightbackground=COLOR_BORDER,
                                    highlightcolor=COLOR_PRIMARY, insertbackground=COLOR_TEXT,
                                    selectbackground=COLOR_PRIMARY_DARK, selectforeground="white")
        self.adv_row.add(self.proxy_entry, 0)
        self.adv_row.grid_remove()   # 默认收起
        # P2-32：并发/限速输入即时校验（FocusOut 标红提示）
        self.conc_entry.bind("<FocusOut>", lambda e: self._validate_adv_input())
        self.speed_entry.bind("<FocusOut>", lambda e: self._validate_adv_input())

        # 翻译引擎（MyMemory / 自定义 LLM API）
        engine_row = self._flow_row(body, 4, gap=10, pady=(10, 0))
        engine_row.add(self._tag(engine_row, "翻译引擎"), 0)
        self.engine_var = tk.StringVar(value="mymemory")
        self.engine_combo = ttk.Combobox(engine_row, textvariable=self.engine_var,
                                         values=list(TRANSLATE_ENGINES.keys()), width=12,
                                         font=(FONT, 9), state="readonly",
                                         style="Dark.TCombobox")
        engine_row.add(self.engine_combo, 0)
        self.engine_combo.bind("<<ComboboxSelected>>", lambda e: self._sync_engine_ui())
        self._engine_desc = tk.Label(engine_row, text="MyMemory：免费接口，每日 5000 字符额度",
                                     font=(FONT, 8), bg=COLOR_CARD, fg=COLOR_MUTED)
        engine_row.add(self._engine_desc, 6)

        # 自定义 LLM 参数（选择 custom_llm 时展开）
        self.engine_row2 = self._flow_row(body, 5, gap=10, pady=(8, 0))
        self.engine_row2.add(self._tag(self.engine_row2, "Endpoint"), 0)
        self.llm_endpoint_var = tk.StringVar(value="")
        self.llm_endpoint_entry = tk.Entry(self.engine_row2, textvariable=self.llm_endpoint_var,
                                           width=34, font=(FONT, 9), bg=COLOR_INPUT,
                                           fg=COLOR_TEXT, relief="flat", highlightthickness=1,
                                           highlightbackground=COLOR_BORDER,
                                           highlightcolor=COLOR_PRIMARY,
                                           insertbackground=COLOR_TEXT,
                                           selectbackground=COLOR_PRIMARY_DARK,
                                           selectforeground="white")
        self.engine_row2.add(self.llm_endpoint_entry, 0)
        self.engine_row2.add(self._tag(self.engine_row2, "Key"), 10)
        self.llm_key_var = tk.StringVar(value="")
        self.llm_key_entry = tk.Entry(self.engine_row2, textvariable=self.llm_key_var, width=22,
                                      font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT, relief="flat",
                                      highlightthickness=1, highlightbackground=COLOR_BORDER,
                                      highlightcolor=COLOR_PRIMARY, insertbackground=COLOR_TEXT,
                                      selectbackground=COLOR_PRIMARY_DARK,
                                      selectforeground="white", show="*")
        self.engine_row2.add(self.llm_key_entry, 0)
        self.engine_row2.add(self._tag(self.engine_row2, "模型"), 10)
        self.llm_model_var = tk.StringVar(value="gpt-4o-mini")
        self.llm_model_entry = tk.Entry(self.engine_row2, textvariable=self.llm_model_var,
                                        width=16, font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                                        relief="flat", highlightthickness=1,
                                        highlightbackground=COLOR_BORDER,
                                        highlightcolor=COLOR_PRIMARY,
                                        insertbackground=COLOR_TEXT,
                                        selectbackground=COLOR_PRIMARY_DARK,
                                        selectforeground="white")
        self.engine_row2.add(self.llm_model_entry, 0)
        self.engine_row2.grid_remove()   # 默认收起

    def _build_card_colorize(self, panel, row):
        body, _head = self._card(panel, row, "自动补色", "上色 → 写实 → 超分，彩页自动跳过")

        def _sync_realistic_preset(*_a):
            """未勾写实就把强度下拉置灰：可选但不生效的控件等于假 UI。"""
            try:
                self.colorize_realistic_box.configure(
                    state=("readonly" if self.colorize_realistic_var.get() else "disabled"))
            except Exception:
                pass

        r1 = self._flow_row(body, 0, gap=12)
        self.colorize_var = tk.BooleanVar(value=False)
        r1.add(self._chk(r1, "下载完成后自动补色", self.colorize_var), 0)

        self.colorize_realistic_var = tk.BooleanVar(value=COLORIZE_REALISTIC)
        r1.add(self._chk(r1, "写实风格", self.colorize_realistic_var,
                         command=_sync_realistic_preset), 14)
        # 写实强度：denoise 越大越"照片感"，也越容易把文字与五官重画坏。
        # 数值来自 config.REALISTIC_PRESETS，这里只选档；引擎固定为一套，不做切换。
        self.colorize_realistic_preset_var = tk.StringVar(value=COLORIZE_REALISTIC_DEFAULT)
        self.colorize_realistic_box = ttk.Combobox(
            r1, textvariable=self.colorize_realistic_preset_var,
            values=list(COLORIZE_REALISTIC_PRESETS), state="readonly",
            width=9, font=(FONT, 9), style="Dark.TCombobox")
        # 这个下拉只对 Qwen 回退链路生效；默认引擎 Krea2 的工作流参数是固定的，
        # 放在界面上等于假控件。控件对象保留（_sync_realistic_preset 仍会 configure），
        # 只是不放进布局。

        r1.add(self._tag(r1, "超分"), 14)
        self.colorize_upscale_var = tk.StringVar(value=COLORIZE_UPSCALE_DEFAULT)
        self.colorize_upscale_box = ttk.Combobox(
            r1, textvariable=self.colorize_upscale_var,
            values=list(COLORIZE_UPSCALE_OPTIONS), state="readonly",
            width=10, font=(FONT, 9), style="Dark.TCombobox")
        r1.add(self.colorize_upscale_box, 0)

        self.colorize_auto_shutdown_var = tk.BooleanVar(value=True)
        r1.add(self._chk(r1, "完成后自动关 ComfyUI", self.colorize_auto_shutdown_var), 16)
        # 三版本留存的开关：默认开（HTML 阅读器的三版本全靠它落盘），但必须让用户
        # 能关——一本 200 页的书多占 0.8–1.2GB；管理窗口有「清理版本缓存」入口。
        self.keep_versions_var = tk.BooleanVar(value=True)
        r1.add(self._chk(r1, "留存三版本（约 +3×页大小）", self.keep_versions_var), 16)
        # v2 管线：文字区域涂绿补全后再写实，解决文字压画面/窄气泡的残字与白边。
        # 默认开；关掉就是旧路径（只上色+写实+超分，不补全）。
        # v2 是唯一管线：不再提供开关（保留变量供设置/命令接线，恒为 True）
        self.pipeline_v2_var = tk.BooleanVar(value=True)
        _sync_realistic_preset()

        r2 = self._flow_row(body, 1, gap=10, pady=(9, 0))
        r2.add(self._tag(r2, "步数"), 0)
        self.colorize_steps_var = tk.StringVar(value=str(MANGANINJA_DEFAULT_STEPS))
        self.colorize_steps_entry = tk.Entry(r2, textvariable=self.colorize_steps_var, width=5,
                                             font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                                             relief="flat", highlightthickness=1,
                                             highlightbackground=COLOR_BORDER,
                                             highlightcolor=COLOR_PRIMARY,
                                             insertbackground=COLOR_TEXT,
                                             selectbackground=COLOR_PRIMARY_DARK,
                                             selectforeground="white")
        r2.add(self.colorize_steps_entry, 0)
        r2.add(self._tag(r2, "seed"), 12)
        self.colorize_seed_var = tk.StringVar(value="")  # 空=随机
        self.colorize_seed_entry = tk.Entry(r2, textvariable=self.colorize_seed_var, width=7,
                                            font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                                            relief="flat", highlightthickness=1,
                                            highlightbackground=COLOR_BORDER,
                                            highlightcolor=COLOR_PRIMARY,
                                            insertbackground=COLOR_TEXT,
                                            selectbackground=COLOR_PRIMARY_DARK,
                                            selectforeground="white")
        r2.add(self.colorize_seed_entry, 0)
        # 分辨率控件已移除：工作网格固定，用户选别的尺寸只会多一次重采样。
        # var 保留（始终为「原生」），保存/加载/下发的接线不用动。
        self.colorize_res_var = tk.StringVar(value=COLORIZE_RES_DEFAULT)


    def _build_card_status(self, panel, row):
        body, _head = self._card(panel, row, "任务总览", "实时状态与运行日志", expand=True)
        body.rowconfigure(2, weight=1)   # 日志吃掉卡片剩余高度

        surface = tk.Frame(body, bg=COLOR_SURFACE, highlightbackground=COLOR_BORDER,
                           highlightthickness=1)
        surface.grid(row=0, column=0, sticky="ew")
        surface.columnconfigure(0, weight=1)
        self.overview_label = tk.Label(
            surface, text="当前第 -/- 部 · 总进度 - · 实时速率 - · 翻译额度 - · ETA -",
            font=(FONT, 9), bg=COLOR_SURFACE, fg=COLOR_ACCENT, anchor="w")
        self.overview_label.grid(row=0, column=0, sticky="ew", padx=12, pady=(9, 2))
        self.status_label = tk.Label(surface, text="就绪", font=(FONT, 11),
                                     bg=COLOR_SURFACE, fg=COLOR_TEXT, anchor="w")
        self.status_label.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 7))
        # 初始用 determinate/0：indeterminate 未 start 时 Tk 会画一小段色块，
        # 空闲状态看起来像「卡住的进度」。运行时再切回 indeterminate。
        self.progress = ttk.Progressbar(surface, mode="determinate",
                                        maximum=100, value=0)
        self.progress.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 8))
        # P2-16：翻译额度常驻显示（剩余字符/未知）
        meta = FlowRow(surface, bg=COLOR_SURFACE, gap=18, vgap=2)
        meta.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 9))
        self.count_label = tk.Label(meta, text="等待开始", font=(FONT, 9),
                                    bg=COLOR_SURFACE, fg=COLOR_SUBTLE, anchor="w")
        meta.add(self.count_label, 0)
        self.quota_label = tk.Label(meta, text="翻译额度：未知", font=(FONT, 9),
                                    bg=COLOR_SURFACE, fg=COLOR_SUBTLE, anchor="w")
        meta.add(self.quota_label, 0)

        log_toolbar = tk.Frame(body, bg=COLOR_CARD)
        log_toolbar.grid(row=1, column=0, sticky="ew", pady=(10, 6))
        tk.Label(log_toolbar, text="运行日志", font=(FONT, 9, "bold"),
                 bg=COLOR_CARD, fg=COLOR_SUBTLE).pack(side="left")
        self._btn(log_toolbar, "清空", self._clear_log).pack(side="right")
        self._btn(log_toolbar, "复制", self._copy_log).pack(side="right", padx=(0, 6))

        # 日志（有行数上限，防无限增长；滚动条统一深色）
        log_wrap = tk.Frame(body, bg=COLOR_CARD)
        log_wrap.grid(row=2, column=0, sticky="nsew")
        log_wrap.columnconfigure(0, weight=1)
        log_wrap.rowconfigure(0, weight=1)
        self.log = tk.Text(log_wrap, height=7, font=("Consolas", 9),
                           bg=COLOR_SURFACE, fg=COLOR_TEXT, relief="flat",
                           highlightthickness=1, highlightbackground=COLOR_BORDER,
                           insertbackground=COLOR_TEXT, state="disabled",
                           wrap="word", selectbackground=COLOR_PRIMARY_DARK,
                           selectforeground="white", padx=8, pady=6)
        self.log.grid(row=0, column=0, sticky="nsew")
        log_sb = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log.yview,
                               style="Thin.Vertical.TScrollbar")
        log_sb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=log_sb.set)
        self._log_limit = LOG_LIMIT   # P3.5.1-3：日志上限常量

    def _build_btn_row(self, outer):
        """底部固定操作条：不在滚动区内，主按钮永远可见。

        整条做成一个流式行：窗口窄时自动折成两行，而不是把「关于」挤出屏幕。
        """
        bar = tk.Frame(outer, bg=COLOR_BAR)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        tk.Frame(bar, bg=COLOR_BORDER, height=1).pack(fill="x")
        row = FlowRow(bar, bg=COLOR_BAR, gap=8, vgap=8)
        row.pack(fill="x", padx=20, pady=9)

        # 5.2：主按钮品牌色实心 + 按下反馈色提亮
        self.start_btn = tk.Button(row, text="开始下载", font=(FONT, 12, "bold"),
                                   bg=COLOR_PRIMARY, fg="white",
                                   activebackground=COLOR_PRIMARY_HOVER,
                                   activeforeground="white", relief="flat", cursor="hand2",
                                   command=self.start_download, padx=30, pady=8,
                                   highlightthickness=0, bd=0)
        self.start_btn._base_bg = COLOR_PRIMARY
        self.start_btn._base_fg = "white"
        self._attach_hover(self.start_btn)
        row.add(self.start_btn, 0)
        self.cancel_btn = self._ghost_btn(row, "取消", self.cancel_download,
                                          state="disabled", padx=18)
        row.add(self.cancel_btn, 0)
        self.pause_btn = self._ghost_btn(row, "暂停", self.toggle_pause,
                                         state="disabled", padx=18)
        row.add(self.pause_btn, 0)
        self.open_btn = self._ghost_btn(row, "打开文件夹", self.open_folder,
                                        state="disabled", padx=18)
        row.add(self.open_btn, 0)
        # 竖分隔：左边是主流程，右边是辅助功能
        row.add(tk.Frame(row, bg=COLOR_BORDER, width=1, height=18), 10)
        # P2-19：批量失败后「重试失败项」入口（仅存在失败链接时可用）
        self.retry_btn = self._ghost_btn(row, "重试失败", self._retry_download,
                                         state="disabled", padx=14)
        row.add(self.retry_btn, 0)
        # N4：追更检测入口（对已下载 .done 漫画增量补下新页）
        self.update_btn = self._ghost_btn(row, "追更", self.check_updates, padx=14)
        row.add(self.update_btn, 0)
        # N6：下载历史面板入口
        self.history_btn = self._ghost_btn(row, "历史", self._show_history, padx=12)
        row.add(self.history_btn, 0)
        # N7/N8：漫画管理入口（预览/坏页标记/批量管理）
        self.manager_btn = self._ghost_btn(row, "管理", self._show_manager, padx=12)
        row.add(self.manager_btn, 0)
        # P2-14：关于对话框入口
        self.about_btn = self._ghost_btn(row, "关于", self._show_about, padx=12)
        row.add(self.about_btn, 0)

    # ---------- 自适应与滚轮 ----------
    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._inner_id, width=event.width)
        self._sync_inner_height()

    def _sync_inner_height(self):
        try:
            need = max(self._inner.winfo_reqheight(), self.canvas.winfo_height())
            try:
                cur = int(float(self.canvas.itemcget(self._inner_id, "height")))
            except (TypeError, ValueError):
                cur = -1
            if cur == need:
                return
            self.canvas.itemconfigure(self._inner_id, height=need)
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except Exception:
            pass

    def _on_mousewheel(self, event):
        # 滚轮仅在悬停本窗口内容时翻动；悬停在自带滚动的控件上时交给控件自身
        try:
            w = self.canvas.winfo_containing(event.x_root, event.y_root)
        except Exception:
            return
        if w is None or not self._is_child_of(w, self._inner):
            return
        if isinstance(w, (tk.Text, scrolledtext.ScrolledText, tk.Listbox, tk.Spinbox,
                          ttk.Combobox, tk.Canvas)):
            return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def _is_child_of(self, w, parent):
        while w is not None:
            if w == parent:
                return True
            try:
                w = w.master
            except Exception:
                return False
        return False

    def _bind_hover(self):
        """给底部操作条上的按钮挂悬停反馈（工厂里已挂过的会跳过）"""
        for b in (self.start_btn, self.cancel_btn, self.pause_btn, self.open_btn,
                  self.retry_btn, self.update_btn, self.history_btn, self.manager_btn,
                  self.about_btn):
            self._attach_hover(b)

    def _attach_hover(self, btn):
        """统一的悬停反馈：底色在「原色 / 提亮色」之间切换，禁用态不响应。"""
        if getattr(btn, "_hover_bound", False):
            return btn
        btn._hover_bound = True
        btn.bind("<Enter>", lambda e, b=btn: self._btn_hover(b, True))
        btn.bind("<Leave>", lambda e, b=btn: self._btn_hover(b, False))
        return btn

    def _btn_hover(self, btn, hover):
        if str(btn["state"]) == "disabled":
            return
        base_bg = getattr(btn, "_base_bg", COLOR_INPUT)
        base_fg = getattr(btn, "_base_fg", COLOR_SUBTLE)
        if btn is self.start_btn:      # P2-12：提亮而非压暗
            btn.configure(bg=COLOR_PRIMARY_HOVER if hover else base_bg, fg=base_fg)
            return
        btn.configure(bg=COLOR_HOVER_BG if hover else base_bg,
                      fg=COLOR_TEXT if hover else base_fg)

    def _chk(self, parent, text, var, command=None):
        """深色复选框：tk 原生控件才吃得住面板底色（ttk 的会带一块浅色底）"""
        return tk.Checkbutton(parent, text=text, variable=var, command=command,
                              font=(FONT, 9), bg=COLOR_CARD, fg=COLOR_SUBTLE,
                              activebackground=COLOR_CARD, activeforeground=COLOR_TEXT,
                              selectcolor=COLOR_INPUT, relief="flat", cursor="hand2",
                              bd=0, highlightthickness=0)

    def _btn(self, parent, text, command):
        """次要按钮（粘贴 / 浏览 / 清空 / 复制）：描边 + 悬停提亮"""
        b = tk.Button(parent, text=text, font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_SUBTLE,
                      activebackground=COLOR_HOVER_BG, activeforeground=COLOR_TEXT,
                      disabledforeground=COLOR_MUTED, relief="flat", cursor="hand2",
                      command=command, padx=14, pady=5, highlightthickness=1,
                      highlightbackground=COLOR_BORDER, bd=0)
        b._base_bg = COLOR_INPUT
        b._base_fg = COLOR_SUBTLE
        return self._attach_hover(b)

    def _ghost_btn(self, parent, text, command, state="normal", padx=16):
        """文字按钮（底部操作条）：平时无底无框，悬停才浮现底色"""
        b = tk.Button(parent, text=text, font=(FONT, 10), bg=COLOR_BAR, fg=COLOR_SUBTLE,
                      activebackground=COLOR_HOVER_BG, activeforeground=COLOR_TEXT,
                      disabledforeground=COLOR_MUTED, relief="flat", cursor="hand2",
                      command=command, padx=padx, pady=6, state=state,
                      highlightthickness=0, bd=0)
        b._base_bg = COLOR_BAR
        b._base_fg = COLOR_SUBTLE
        return self._attach_hover(b)

    # ---------- 辅助 ----------
    def _default_outdir(self):
        return DEFAULT_OUT_DIR

    def _apply_settings(self):
        """启动时恢复上次的链接与保存目录"""
        s = load_settings()
        if s.get("url"):
            self._set_url_text(s["url"])
        if s.get("out_dir") and os.path.isdir(s["out_dir"]):
            self.dir_var.set(s["out_dir"])
            self.dir_entry.configure(fg=COLOR_TEXT)
        if s.get("translate") is not None:
            self.translate_var.set(bool(s["translate"]))
        # 打包格式（旧配置里叫 cbz，是布尔；现在只有一个下拉框）
        _pf = str(s.get("pack_format") or "").strip()
        if _pf in ("不打包", "CBZ", "PDF", "HTML"):
            self.pack_format_var.set(_pf)
        if s.get("concurrency"):
            try:
                self.conc_var.set(str(max(1, min(32, int(s["concurrency"])))))
            except Exception:
                pass
        if s.get("speed_limit") is not None:
            try:
                self.speed_var.set(str(float(s["speed_limit"])))
            except Exception:
                pass
        if s.get("proxy"):
            self.proxy_var.set(s["proxy"])
        # N2：恢复翻译引擎设置（mymemory / custom_llm + endpoint/key/model）
        eng0 = s.get("translate_engine") or "mymemory"
        if eng0 not in TRANSLATE_ENGINES:
            eng0 = "mymemory"
        self.engine_var.set(eng0)
        self.llm_endpoint_var.set(s.get("llm_endpoint", ""))
        # VULN-FIX-V3：settings.json 中 llm_key 已 DPAPI 加密存储，读取时解密（旧版明文自动兼容）
        self.llm_key_var.set(_dpapi_unprotect(s.get("llm_key", "")))
        self.llm_model_var.set(s.get("llm_model", "gpt-4o-mini"))
        set_translate_engine(eng0, self.llm_endpoint_var.get(),
                             self.llm_key_var.get(), self.llm_model_var.get())
        self._sync_engine_ui()
        # V3.6.0：恢复自动补色设置
        if s.get("colorize") is not None:
            self.colorize_var.set(bool(s["colorize"]))
        if s.get("keep_versions") is not None:
            self.keep_versions_var.set(bool(s["keep_versions"]))
        self.pipeline_v2_var.set(True)   # 唯一管线，忽略旧配置里的关闭状态
        if s.get("expand_all") is not None:
            self.expand_all_var.set(bool(s["expand_all"]))
        if s.get("colorize_steps") is not None:
            try:
                _st = int(s["colorize_steps"])
                # 旧默认 20 步 → 新默认 10 步的一次性迁移：只迁移「仍是旧默认值
                # 且从未标记过」的配置；用户后来主动设 20 会被标记保留，不再改。
                # 20 = 旧默认，10 = 曾经的提速默认（实测会让写实小脸崩），
                # 两者都迁回当前默认 12；用户之后主动改的值会被标记保留。
                if _st in (20, 10) and not s.get("steps_migrated_10"):
                    _st = MANGANINJA_DEFAULT_STEPS
                self.colorize_steps_var.set(str(_st))
            except Exception:
                pass
        if s.get("colorize_seed") is not None:
            try:
                self.colorize_seed_var.set(str(int(s["colorize_seed"])))
            except Exception:
                pass
        # v3.11：分辨率 / 写实风格（引擎已固定为 Qwen-Image-2.1，不再持久化）
        if s.get("colorize_res") in COLORIZE_RES_OPTIONS:
            self.colorize_res_var.set(str(s["colorize_res"]))
        if s.get("colorize_realistic") is not None:
            self.colorize_realistic_var.set(bool(s["colorize_realistic"]))
        _rpre = str(s.get("colorize_realistic_preset") or "").strip()
        if _rpre in COLORIZE_REALISTIC_PRESETS:
            self.colorize_realistic_preset_var.set(_rpre)
        try:
            self.colorize_realistic_box.configure(
                state=("readonly" if self.colorize_realistic_var.get() else "disabled"))
        except Exception:
            pass
        # v3.12：超分（旧配置里没有这项，按默认不超分）
        _up = str(s.get("colorize_upscale") or "").strip()
        if _up in COLORIZE_UPSCALE_LABELS:
            self.colorize_upscale_var.set(_up)
        try:
            self._sync_upscale_state()
        except Exception:
            pass
        if s.get("colorize_auto_shutdown") is not None:
            self.colorize_auto_shutdown_var.set(bool(s["colorize_auto_shutdown"]))
        if self._get_url_text():
            self.url_text.focus_set()

    def _import_txt(self):
        """选择 .txt，自动从内容里提取所有链接。"""
        path = filedialog.askopenfilename(
            title="选择含链接的文本文件",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if path:
            self._load_txt_into_url(path)

    def _on_drop_files(self, event):
        """拖入 .txt：读取并提取链接。"""
        try:
            paths = self.root.tk.splitlist(event.data)
        except Exception:
            paths = [str(event.data).strip("{}")]
        txts = [p for p in paths if str(p).lower().endswith(".txt")]
        if not txts:
            messagebox.showinfo("提示", "请拖入 .txt 文本文件（不是图片/文件夹）")
            return "break"
        for i, p in enumerate(txts):
            # 第一个文件替换输入框（拖入 = 开始新一批），后续文件追加
            self._load_txt_into_url(p, append=(i > 0))
        return "break"

    def _load_txt_into_url(self, path, append=False):
        raw = None
        for enc in ("utf-8-sig", "utf-8", "gbk", "utf-16"):
            try:
                with open(path, "r", encoding=enc) as f:
                    raw = f.read()
                break
            except Exception:
                continue
        if raw is None:
            messagebox.showwarning("读取失败", "无法识别文件编码：%s" % path)
            return
        urls, cands, invalid, dup = extract_urls_report(raw)
        if not urls:
            messagebox.showinfo(
                "提示", "文件里没有识别到有效链接：%s\n（候选 %d，无效 %d，重复 %d）"
                % (os.path.basename(path), cands, invalid, dup))
            return
        if not append or not self._get_url_text():
            self.url_text.delete("1.0", "end")
            self._url_has_placeholder = False
        existing = set(extract_urls(self._get_url_text()))
        new = [u for u in urls if u not in existing]
        if new:
            if self._get_url_text():
                self.url_text.insert("end", "\n")
            self.url_text.insert("end", "\n".join(new))
        self._emit("log", "[导入] %s：候选 %d，有效 %d，无效 %d，重复 %d，新增 %d"
                   % (os.path.basename(path), cands, len(urls), invalid, dup, len(new)), COLOR_PRIMARY)

    def _get_url_text(self):
        # P2-31：占位提示文本不视为真实输入
        if getattr(self, "_url_has_placeholder", False):
            return ""
        return self.url_text.get("1.0", "end").strip()

    def _ensure_url_placeholder(self):
        if not getattr(self, "_url_has_placeholder", False) and \
           not self.url_text.get("1.0", "end-1c").strip():
            self.url_text.insert("1.0", getattr(self, "_url_placeholder", ""))
            self.url_text.configure(fg=COLOR_SUBTLE)
            self._url_has_placeholder = True

    def _url_focus_in(self, e=None):
        if getattr(self, "_url_has_placeholder", False):
            self.url_text.delete("1.0", "end")
            self.url_text.configure(fg=COLOR_TEXT)
            self._url_has_placeholder = False

    def _url_focus_out(self, e=None):
        self._ensure_url_placeholder()

    def _set_url_text(self, text):
        self._url_has_placeholder = False
        self.url_text.configure(fg=COLOR_TEXT)
        self.url_text.delete("1.0", "end")
        self.url_text.insert("1.0", text)

    def _paste_url(self):
        try:
            clip = self.root.clipboard_get().strip()
        except Exception:
            return
        if not clip:
            return
        # P2-18：粘贴改为「光标处插入」，不再覆盖已有输入
        try:
            cur = self.url_text.index("insert")
            self.url_text.insert(cur, clip)
        except Exception:
            # 光标不可用时退化为追加
            self.url_text.insert("end", clip)
        # 有内容但未换行时自动补换行，保持「每行一个」语义
        if self.url_text.get("end-2c", "end-1c") != "\n":
            self.url_text.insert("end", "\n")

    def _choose_dir(self):
        d = filedialog.askdirectory(initialdir=self.dir_var.get() or ".")
        if d:
            self.dir_var.set(d)

    def _toggle_adv(self):
        """P2-15：高级选项折叠/展开"""
        self._adv_visible = not self._adv_visible
        if self._adv_visible:
            self.adv_row.grid()
            self.adv_toggle_btn.configure(text="高级选项 ▴")
        else:
            self.adv_row.grid_remove()
            self.adv_toggle_btn.configure(text="高级选项 ▾")

    def _validate_adv_input(self):
        """P2-32：并发/限速输入即时校验（FocusOut 触发，非法标红提示）"""
        bad = False
        try:
            c = int(self.conc_var.get().strip() or DEFAULT_CONCURRENCY)
            if not (1 <= c <= 32):
                bad = True
        except ValueError:
            bad = True
        try:
            s = float(self.speed_var.get().strip() or 0)
            if s < 0:
                bad = True
        except ValueError:
            bad = True
        hl = COLOR_ERROR if bad else COLOR_BORDER
        self.conc_entry.configure(highlightbackground=hl)
        self.speed_entry.configure(highlightbackground=hl)
        if bad:
            self._set_status("并发须为 1-32 的整数，限速须为非负数字", COLOR_ERROR)
        else:
            self._set_status("就绪")

    def _set_status(self, text, color=COLOR_SUBTLE):
        self.status_label.configure(text=text, fg=color)

    def _sync_engine_ui(self):
        """N2：翻译引擎切换时联动描述与自定义参数行显隐"""
        eng = self.engine_var.get()
        desc = TRANSLATE_ENGINES.get(eng, "")
        self._engine_desc.configure(text=desc)
        if eng == "custom_llm":
            self.engine_row2.grid()
        else:
            self.engine_row2.grid_remove()

    def _clear_log(self):
        """5.2：清空日志区"""
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _copy_log(self):
        """5.2：复制日志到剪贴板"""
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.log.get("1.0", "end"))
        except Exception:
            pass

    def _set_running(self, running):
        self.start_btn.configure(state="disabled" if running else "normal",
                                 bg=COLOR_PRIMARY_DARK if running else COLOR_PRIMARY)
        self.cancel_btn.configure(state="normal" if running else "disabled")
        self.pause_btn.configure(state="normal" if running else "disabled",
                                 text="继续" if self.pause_flag.is_set() else "暂停")
        self.open_btn.configure(state="disabled" if running else "normal")

    # ---------- 队列消息（后台 -> UI） ----------
    def _emit(self, kind, payload, *extra):
        """kind: status/log/done/progress/count
        兼容 `_emit("log", msg, color)` 与 `_emit("log", (msg, color))` 两种调用形式，
        worker 侧三参数自动折叠为 (msg, color) 二元组，_flush_loop 解包不越界。"""
        if extra:
            payload = (payload, extra[0])
        self.msg_queue.put((kind, payload))

    def _apply_progress(self, payload):
        """确定进度条：补色阶段用它替代走马灯（含百分比与剩余时间）。

        以前整条补色只有一个 indeterminate 动画，用户完全不知道第几页、还剩多久，
        只能翻日志。后端现在每页都发 progress 行（见 _parse_cz_progress）。
        """
        try:
            frac, txt = payload
        except Exception:
            return
        try:
            self.progress.stop()
            self.progress.configure(mode="determinate", maximum=100,
                                    value=max(0.0, min(100.0, float(frac) * 100.0)))
        except Exception:
            pass
        if txt:
            try:
                self.count_label.configure(text=txt)
            except Exception:
                pass

    def _flush_loop(self):
        """消费后台队列消息。单条消息异常只跳过该条，绝不中断整批刷新（P1-8）"""
        # 每批限 300 条：防批量下载日志过多时单次清空阻塞 UI 刷新
        processed = 0
        while processed < MSG_BATCH:   # P3.5.1-3：常量集中
            try:
                kind, payload = self.msg_queue.get_nowait()
            except queue.Empty:
                break
            processed += 1
            try:
                if kind == "status":
                    self._set_status(payload[0], payload[1])
                elif kind == "log":
                    self._log(payload[0], payload[1])
                elif kind == "count":
                    self.count_label.configure(text=payload)
                elif kind == "progress_start":
                    # 回到不确定模式：确定模式残留的 value 会让新任务从上次的位置起步
                    try:
                        self.progress.configure(mode="indeterminate", value=0)
                    except Exception:
                        pass
                    self.progress.start(12)
                elif kind == "progress_stop":
                    self.progress.stop()
                elif kind == "progress_value":
                    self._apply_progress(payload)
                elif kind == "running":
                    self._set_running(payload)
                elif kind == "enable_open":
                    self.open_btn.configure(state="normal")
                elif kind == "enable_retry":
                    self._retry_urls = payload or []
                    self.retry_btn.configure(
                        state="normal" if self._retry_urls else "disabled")
                elif kind == "quota":
                    self.quota_label.configure(text=payload)
                elif kind == "overview":
                    self.overview_label.configure(text=payload)
                elif kind == "notify":
                    # VULN-FIX-V1：完成通知统一在 UI 线程弹窗（worker 不再跨线程调 root.after）
                    try:
                        ok_all, fail_all, _ = payload
                        if self.stop_flag.is_set():
                            messagebox.showinfo("漫集 MangaKit", f"已取消：成功 {ok_all} 部")
                        elif fail_all:
                            messagebox.showwarning("漫集 MangaKit",
                                                   f"批量完成：成功 {ok_all} 部，失败 {fail_all} 部")
                        else:
                            messagebox.showinfo("漫集 MangaKit", f"批量完成：{ok_all} 部全部成功")
                    except Exception:
                        pass
            except Exception:
                # 单条消息渲染异常不影响后续消息与整批刷新
                pass
        self.root.after(100, self._flush_loop)

    def _log(self, msg, color=None):
        self.log.configure(state="normal")
        self.log.insert("end", msg + "\n")
        if color:
            self.log.tag_add(f"c{color}", f"end-{len(msg)+1}c", "end-1c")
            self.log.tag_config(f"c{color}", foreground=color)
        # 行数上限，超出删头部，防止内存/界面膨胀
        line_count = int(self.log.index("end-1c").split(".")[0])
        if line_count > self._log_limit:
            self.log.delete("1.0", f"{line_count - self._log_limit}.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    # ---------- 下载流程 ----------
    def start_download(self, update_mode=False):
        """启动批量下载；N4 追更入口传 update_mode=True 时对 .done 漫画增量补下"""
        self._update_mode = bool(update_mode)   # 供 worker 线程读取（N4）
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("提示", "已有下载任务正在进行，请先等待完成或取消")
            return
        raw = self._get_url_text()
        # 支持直接粘贴一整段聊天记录：自动抽出其中所有 http/https 链接
        urls, overrides = parse_url_items(raw)
        # 展开要发网络请求，必须放 worker 线程；这里只拍开关快照
        self._expand_all = bool(getattr(self, "expand_all_var", None) is not None
                                and self.expand_all_var.get())
        self._url_overrides = overrides
        if not urls:
            messagebox.showwarning("提示", "没有识别到链接。可以直接粘贴含链接的聊天文本，会自动提取。")
            return
        bad = [u for u in urls if not (u.startswith("http://") or u.startswith("https://"))]
        if bad:
            messagebox.showwarning("提示", "以下链接需以 http:// 或 https:// 开头：\n" + "\n".join(bad[:3]))
            return
        out_root = self.dir_var.get().strip() or self._default_outdir()
        # D 包防崩溃：目标盘剩余空间预检，避免写到一半磁盘写满中止
        try:
            _du = shutil.disk_usage(out_root)
            _free_mb = _du.free / 1048576.0
            if _free_mb < MIN_DISK_FREE_MB:
                messagebox.showwarning(
                    "磁盘空间不足",
                    "目标盘 %s 剩余空间仅 %.0f MB，低于安全阈值 %d MB。\n"
                    "建议清理磁盘后重试，否则可能下载到一半中断。" % (
                        out_root, _free_mb, MIN_DISK_FREE_MB))
                return
        except Exception:
            pass
        translate = self.translate_var.get()
        try:
            concurrency = max(1, min(32, int(self.conc_var.get().strip() or DEFAULT_CONCURRENCY)))
        except Exception:
            concurrency = DEFAULT_CONCURRENCY
        try:
            speed_limit = max(0.0, float(self.speed_var.get().strip() or 0))
        except Exception:
            speed_limit = 0.0
        proxy = self.proxy_var.get().strip() or ""

        # 补色/打包参数在这里一次性快照成普通值，worker 线程只读这份拷贝。
        # 两个原因：Tk 变量不是线程安全的（后台线程 get 属于「凑巧能跑」而不是
        # 「允许」）；更重要的是任务跑起来后用户改下拉框，会让同一批里前后两部的
        # 补色参数不同，缓存指纹（res/steps/denoise…）跟着乱，续跑判定直接失效。
        # 顺带把步数/种子的 int() 也包起来：这两个是 Spinbox，用户能手打出
        # 「15步」这种串，裸 int() 会在地点「开始」时抛 ValueError，界面只弹一个
        # 「发生错误」，连下载都起不来。
        try:
            _cz_steps = int(self.colorize_steps_var.get() or MANGANINJA_DEFAULT_STEPS)
        except Exception:
            _cz_steps = MANGANINJA_DEFAULT_STEPS
        try:
            _cz_seed = int(self.colorize_seed_var.get() or MANGANINJA_DEFAULT_SEED)
        except Exception:
            _cz_seed = MANGANINJA_DEFAULT_SEED
        _cz_up_mode, _cz_up_factor = _upscale_args(
            self.colorize_upscale_var.get().strip() or "不超分")
        cz_cfg = {
            "enabled": bool(self.colorize_var.get()),
            "style": "realistic" if self.colorize_realistic_var.get() else "manga",
            "steps": _cz_steps,
            "seed": _cz_seed,
            "up_mode": _cz_up_mode,
            "up_factor": _cz_up_factor,
            "preset": self.colorize_realistic_preset_var.get().strip(),
            "auto_close": bool(self.colorize_auto_shutdown_var.get()),
            "pack_fmt": self.pack_format_var.get(),
            # 三版本留存：主线程拍快照，worker 只读 cz，不碰 Tk 变量
            "keep_versions": bool(self.keep_versions_var.get()),
            "pipeline_v2": bool(self.pipeline_v2_var.get()),
            "expand_all": bool(self.expand_all_var.get()),
        }

        # 记住本次使用的链接/目录/各优化项（配置持久化）
        # N2：翻译引擎切换持久化（engine/endpoint/key/model）
        set_translate_engine(self.engine_var.get(),
                             self.llm_endpoint_var.get(),
                             self.llm_key_var.get(),
                             self.llm_model_var.get())
        _cfg = {
            "url": raw, "out_dir": out_root, "translate": translate,
            "pack_format": self.pack_format_var.get(), "concurrency": concurrency,
            "speed_limit": speed_limit, "proxy": proxy,
            "translate_engine": self.engine_var.get(),
            "llm_endpoint": self.llm_endpoint_var.get(),
            "llm_key": self.llm_key_var.get(),
            "llm_model": self.llm_model_var.get(),
            # V3.6.0：自动补色设置持久化
            "colorize": bool(self.colorize_var.get()),
            "colorize_steps": _cz_steps,
            "steps_migrated_10": True,
            "colorize_seed": _cz_seed,
            "colorize_res": self.colorize_res_var.get().strip() or COLORIZE_RES_DEFAULT,
            "colorize_realistic": bool(self.colorize_realistic_var.get()),
            "colorize_realistic_preset": self.colorize_realistic_preset_var.get().strip(),
            "colorize_upscale": self.colorize_upscale_var.get().strip(),
            "colorize_auto_shutdown": bool(self.colorize_auto_shutdown_var.get()),
            "keep_versions": bool(self.keep_versions_var.get()),
            "pipeline_v2": bool(self.pipeline_v2_var.get()),
        }
        # 窗口几何顺手带上：save_settings 是整文件覆盖，漏了它就会被抹掉；
        # 最大化/最小化时不记（记下来的尺寸没有意义）
        _geo = self._geometry_str()
        if _geo:
            _cfg["win_geometry"] = _geo
        save_settings(_cfg)

        self.stop_flag.clear()
        self.pause_flag.clear()
        self.pause_btn.configure(text="暂停")
        self.log.configure(state="normal")

        # 预热 ComfyUI 不能在 UI 线程做：冷启动 60~240s 会把整个界面冻住，
        # 而且下面紧接着 self.log.delete 会把预热日志一起清掉。挪到 _download_worker
        # 的开头，界面照常响应。
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.count_label.configure(text=f"共 {len(urls)} 部，准备中…")
        self._set_running(True)
        self._set_status(f"正在解析链接（{len(urls)} 部）…", COLOR_PRIMARY)
        for u in urls:
            self._emit("log", f"链接: {u}", COLOR_TEXT)

        self.worker = threading.Thread(target=self._download_worker,
                                       args=(urls, out_root, translate,
                                             concurrency, speed_limit, proxy, cz_cfg),
                                       daemon=True)
        self.worker.start()

    def _repack_after_colorize(self, out_dir, out_root, name, fmt=None):
        """补色成功后重打包彩色版，覆盖此前打包的黑白版。

        必须检查返回值：旧代码调完打包函数完全不看结果，CBZ 写失败也照样打
        「已重新打包」的成功日志，用户拿到的是黑白文件加一句假成功。

        fmt 由调用方传快照值；为 None 时才回读界面变量（主线程调用场景）。
        """
        if fmt is None:
            fmt_var = getattr(self, "pack_format_var", None)
            fmt = fmt_var.get() if fmt_var else "CBZ"
        if fmt in ("", "不打包"):
            return True
        ext, maker = _pack_maker(fmt)
        if not ext or not maker:
            self._emit("log", f"[补色] 未知打包格式 {fmt!r}，跳过重新打包", COLOR_WARN)
            return False
        target = os.path.join(out_root, f"{name or '未知漫画'}{ext}")
        try:
            res = maker(out_dir, target)
        except Exception as e:
            self._emit("log", f"[补色] 重新打包失败（{fmt}）：{e}", COLOR_ERROR)
            return False
        if not res:
            self._emit("log", f"[补色] 重新打包失败（{fmt}）：未生成文件", COLOR_ERROR)
            return False
        self._emit("log",
                   f"[补色] 已重新打包彩色版 {fmt} → {os.path.basename(target)}",
                   COLOR_SUCCESS)
        return True

    def _shutdown_comfyui_if_needed(self, cz_cfg=None):
        """整批任务结束后处理 ComfyUI 生命周期（含取消、异常路径）。

        旧实现把 --auto-shutdown 逐部传给 batch_colorize，而每个子进程退出时
        atexit 都会兑现关闭——等于每部漫画之间都把 ComfyUI 杀掉重拉一次
        （冷启动 60~90s，外加模型重新加载）。生命周期改由 GUI 这个长驻进程持有：
        子进程一律保持运行，整批结束后在这里统一决定。

        cz_cfg 同上：优先用启动时的快照，避免任务跑到一半用户改勾选导致
        「该关不关 / 不该关却关了」。
        """
        if cz_cfg:
            if not cz_cfg.get("enabled"):
                return
            auto_close = bool(cz_cfg.get("auto_close"))
        else:
            if not self.colorize_var.get():
                return
            auto_close = bool(self.colorize_auto_shutdown_var.get())
        rc = _finish_comfyui_lifecycle(auto_close)
        if rc is None:
            self._emit("log", "[补色] 启停处理失败，ComfyUI 保持当前状态", COLOR_WARN)
        elif rc:
            self._emit("log", "[补色] ComfyUI 将在空闲 5 分钟后自动关闭", COLOR_SUBTLE)
        elif auto_close:
            self._emit("log", "[补色] ComfyUI 非本工具启动，保持原样", COLOR_SUBTLE)
        else:
            self._emit("log", "[补色] 按设置保留 ComfyUI 运行", COLOR_SUBTLE)

    def cancel_download(self):
        self.stop_flag.set()
        self.pause_flag.clear()   # 取消时同时解除暂停，保证 worker 能退出
        self.pause_btn.configure(text="暂停", state="disabled")
        self._set_status("正在取消…", COLOR_WARN)

    def toggle_pause(self):
        """暂停/继续切换：worker 在每页处理前轮询 pause_flag"""
        if self.pause_flag.is_set():
            self.pause_flag.clear()
            self.pause_btn.configure(text="暂停")
            self._set_status("继续下载…", COLOR_PRIMARY)
        else:
            self.pause_flag.set()
            self.pause_btn.configure(text="继续")
            self._set_status("已暂停（点「继续」恢复）", COLOR_WARN)

    def _colorize_one_book(self, name, out_dir, out_root, cz, idx, total):
        """对单本执行补色/写实/超分并重打包（由补色消费线程调用）。"""
        # V3.6.0：下载成功且启用自动补色 → 调用 MangaNinja 本地上色闭环
        self._emit("log", f"[补色] {name or '未知漫画'}：开始自动补色…", COLOR_PRIMARY)
        # 与「管理窗口 → 补色」共用同一套构造与执行（_build_colorize_cmd /
        # _run_colorize_job）：参数口径只有一处，不会再出现两边漂移。
        cmd = _build_colorize_cmd(
            out_dir,
            style=cz.get("style", "manga"),
            steps=cz.get("steps", MANGANINJA_DEFAULT_STEPS),
            seed=cz.get("seed", MANGANINJA_DEFAULT_SEED),
            up_mode=cz.get("up_mode"),
            up_factor=cz.get("up_factor", 1),
            realistic_preset=cz.get("preset", ""),
            keep_versions=bool(cz.get("keep_versions", True)),
            pipeline_v2=bool(cz.get("pipeline_v2", True)))
        # 不传 --auto-shutdown：子进程退出就杀实例会导致每部漫画都冷启动
        # 一次（60~90s + 模型重载）。关闭时机统一交给 GUI 这个长驻进程。
        # 补色进度行不进日志：它每页一条，堆在日志里会把真正的报错
        # 冲掉；它的用途是驱动状态卡的确定进度条 + ETA。
        def _cz_line(s, _idx=idx, _name=name):
            pg = _parse_cz_progress(s)
            if pg:
                st, done, tot, eta = pg
                frac = ((_idx - 1) + (done / float(tot) if tot else 0.0)) / total
                prefix = {"color": "[上色]", "real": "[写实]", "up": "[超分]"}.get(st, "[补色]")
                self._emit("progress_value",
                           (frac, f"{prefix} %s %s" % (
                               _name or "当前", _cz_progress_text(st, done, tot, eta))))
                return
            # 根据内容判断阶段前缀
            prefix = "[补色]"
            if "color_" in s or "stage_color" in s:
                prefix = "[上色]"
            elif "real_" in s or "stage_real" in s:
                prefix = "[写实]"
            elif "up_" in s or "stage_up" in s:
                prefix = "[超分]"
            self._emit("log", f"{prefix} {s}", COLOR_SUBTLE)

        job = _run_colorize_job(
            cmd, on_line=_cz_line,
            should_stop=self.stop_flag.is_set,
            # 用户点了「取消」：这是我们自己刚提交的任务，必须打断，
            # 否则取消只是界面动作，显卡还在转（见 _run_colorize_job）
            purge=True)
        cz_rc = job["rc"]
        cz_n, cz_fail = job["ok_pages"], job["fail_pages"]
        cz_skip, cz_el = job["skip_pages"], job["elapsed"]
        if job["cancelled"]:
            self._emit("log", f"[补色] {name or '未知漫画'}：已按取消请求终止补色"
                              f"（已完成的页保留，重跑会跳过）", COLOR_WARN)
        elif job["timed_out"]:
            self._emit("log",
                       f"[补色] 超过 {COLORIZE_IDLE_TIMEOUT_SEC}s 无任何输出，"
                       f"判定卡死并已终止",
                       COLOR_ERROR)

        # 退出码语义：0 全成功 / 2 有失败页 / 其他 致命错误
        if cz_rc == 0 and cz_fail == 0:
            self._emit("log",
                       f"[补色] {name or '未知漫画'}：完成 {cz_n} 张"
                       + (f"，跳过已上色 {cz_skip} 张" if cz_skip else "")
                       + f"，耗时 {cz_el:.0f} 秒",
                       COLOR_SUCCESS)
            _repack_ok = self._repack_after_colorize(
                out_dir, out_root, name, fmt=cz.get("pack_fmt"))
        elif cz_rc == 2 or cz_fail > 0:
            self._emit("log",
                       f"[补色] {name or '未知漫画'}：部分完成 成功 {cz_n} 张 / 失败 {cz_fail} 张"
                       f"（失败页保持黑白，可重新点开始续补）",
                       COLOR_WARN)
            if cz_n > 0:
                self._repack_after_colorize(
                    out_dir, out_root, name, fmt=cz.get("pack_fmt"))
        else:
            # 失败时把后端最后几条报错带出来，否则只有一句退出码
            _tail = "；".join(job["errors"][-2:]) if job["errors"] else ""
            self._emit("log",
                       f"[补色] {name or '未知漫画'}：失败 - 退出码 {cz_rc}"
                       + (f"（{_tail}）" if _tail else ""),
                       COLOR_ERROR)

    def _download_worker(self, urls, out_root, translate, concurrency,
                         speed_limit, proxy, cz_cfg=None):
        # cz_cfg 是 start_download 在主线程拍下的补色参数快照。这里**不再读任何
        # Tk 变量**：Tk 不是线程安全的，而且任务中途改下拉框会污染同批参数。
        cz = dict(cz_cfg or {})
        session = requests.Session()
        session.headers.update({
            "User-Agent": UA,
            "Referer": urls[0] if urls else "",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "*/*",
        })
        if proxy:
            session.proxies = {"http": proxy, "https": proxy}
        orig_count = len(urls)
        # 目录页多集展开：网络请求放在 worker 线程，UI 不会假死
        if getattr(self, "_expand_all", False):
            self._emit("log", "[目录页] 正在解析章节列表…", COLOR_SUBTLE)
            new_urls, extra = self._expand_catalog_urls(urls, translate)
            if len(new_urls) > len(urls):
                urls = new_urls
                ov = dict(getattr(self, "_url_overrides", {}) or {})
                ov.update(extra)
                self._url_overrides = ov
                self._emit("log", "[目录页] 展开为 %d 集（原 %d 条链接）"
                           % (len(urls), orig_count), COLOR_PRIMARY)
                self._emit("count", "共 %d 集，准备中…" % len(urls))
            session.headers["Referer"] = urls[0] if urls else ""
        total = len(urls)
        ok_all, fail_all = 0, 0
        cancel_all = 0
        results = []
        failed_urls = []
        batch_start = time.time()
        # P2-16：启动时上报翻译额度状态（常驻状态卡）
        q = _translate_quota_left
        self._emit("quota", f"翻译额度：{q} 字符剩余" if q is not None else "翻译额度：未知")
        try:
            # 补色消费线程：下载完一本就入队，下载线程继续下一本，互不阻塞
            cz_queue = None
            cz_thread = None
            queued = set()
            if cz.get("enabled"):
                import queue as _queue
                cz_queue = _queue.Queue()

                def _cz_consumer():
                    self._emit("log", "[补色] 消费线程已启动", COLOR_SUBTLE)
                    try:
                        # 不在这里预热 ComfyUI：检测阶段先跑完，再由 batch 启动，
                        # 避免 8.8GB TE 加载和 ONNX 检测抢 CPU/内存导致检测卡死。
                        while True:
                            item = cz_queue.get()
                            if item is None:
                                break
                            if self.stop_flag.is_set():
                                continue
                            n, d, i = item
                            try:
                                self._colorize_one_book(n, d, out_root, cz, i, total)
                            except Exception as e:
                                self._emit("log", f"[补色] {n or '未知'} 处理异常：{e}", COLOR_ERROR)
                    except Exception as e:
                        self._emit("log", f"[补色] 消费线程退出：{e}", COLOR_ERROR)

                cz_thread = threading.Thread(target=_cz_consumer, daemon=True)
                cz_thread.start()
                # 先把已下载完、但还没有写实版的书入队：
                # 否则续跑时下载线程卡在第一本未完成的书上，补色会一直空等
                queued = set()
                try:
                    def _book_sig(b):
                        try:
                            imgs = sorted(f for f in os.listdir(b)
                                          if f.lower().endswith(IMAGE_EXTS))
                            if not imgs:
                                return None
                            return (len(imgs), os.path.getsize(os.path.join(b, imgs[0])))
                        except OSError:
                            return None

                    groups = {}
                    for d in sorted(os.listdir(out_root)):
                        b = os.path.join(out_root, d)
                        if not (os.path.isdir(b) and os.path.isfile(os.path.join(b, ".done"))
                                and not os.path.isdir(os.path.join(b, "_versions", "real"))):
                            continue
                        groups.setdefault(_book_sig(b), []).append(b)
                    skipped = 0
                    for sig, books in groups.items():
                        if not sig:
                            continue
                        # 同一本被译成两个目录名时，只处理页数最多/体积最大的一份
                        keep = max(books, key=lambda x: sum(
                            os.path.getsize(os.path.join(x, f))
                            for f in os.listdir(x) if f.lower().endswith(IMAGE_EXTS)))
                        skipped += len(books) - 1
                        cz_queue.put((os.path.basename(keep), keep, 1))
                        queued.add(keep)
                    if skipped:
                        self._emit("log", "[补色] 跳过 %d 本重复目录" % skipped, COLOR_WARN)
                    if queued:
                        self._emit("log", "[补色] 待处理 %d 本（已下载未写实），先入队"
                                   % len(queued), COLOR_PRIMARY)
                except Exception as e:
                    self._emit("log", f"[补色] 扫描待处理书目失败：{e}", COLOR_WARN)
            # N4：追更检测开关（由「追更」按钮经 start_download(update_mode=True) 置位）
            update_mode = bool(getattr(self, "_update_mode", False))
            for idx, page_url in enumerate(urls, 1):
                if self.stop_flag.is_set():
                    break
                ok, name, saved, failed, out_dir, err = self._download_one(
                    session, page_url, out_root, translate, idx, total,
                    concurrency, speed_limit, update_mode,
                    (getattr(self, "_url_overrides", {}) or {}).get(page_url, ""))
                if ok:
                    ok_all += 1
                    self.last_dir = out_dir
                elif err == "已取消":
                    cancel_all += 1
                else:
                    fail_all += 1
                    failed_urls.append(page_url)
                results.append((name, ok, saved, failed, err))
                if ok and saved > 0 and cz.get("enabled") and out_dir not in queued:
                    self._emit("log", f"[补色] {name or '未知漫画'}：已加入补色队列", COLOR_SUBTLE)
                    cz_queue.put((name, out_dir, idx))
                    queued.add(out_dir)
                # N6：追加下载历史（时间/链接/结果/耗时/失败页），失败项可重试
                self._append_history(idx, page_url, ok, err, saved, failed,
                                     batch_start, out_dir or out_root)
                # 5.2：任务总览条多信息（第X/Y部 · 总进度 · 速率 · 翻译额度 · ETA）
                self._emit_overview(idx, total, batch_start)
                # 批量 ETA：按已完成部数均速估算剩余时间
                if ok_all and not self.stop_flag.is_set():
                    elapsed = time.time() - batch_start
                    eta = elapsed / ok_all * (total - ok_all)
                    self._emit("count",
                               f"进度 {idx}/{total} 部 · 成功 {ok_all} 部"
                               f" · 预计剩余 {int(eta // 60)}分{int(eta % 60)}秒")
            # 自动重试失败链接：不再依赖用户手点「重试失败」。
            # 只重试一轮，仍失败的留在按钮里供人工处理。
            if failed_urls and not self.stop_flag.is_set():
                self._emit("log", f"[重试] 自动重试 {len(failed_urls)} 个失败链接…", COLOR_WARN)
                retry_list = list(failed_urls)
                failed_urls = []
                for ridx, page_url in enumerate(retry_list, 1):
                    if self.stop_flag.is_set():
                        break
                    ok, name, saved, failed, out_dir, err = self._download_one(
                        session, page_url, out_root, translate, ridx, len(retry_list),
                        min(concurrency, 4), speed_limit, update_mode,
                        (getattr(self, "_url_overrides", {}) or {}).get(page_url, ""))
                    if ok:
                        ok_all += 1
                        fail_all = max(0, fail_all - 1)
                        self.last_dir = out_dir
                        if saved > 0 and cz.get("enabled") and out_dir not in queued:
                            cz_queue.put((name, out_dir, ridx))
                            queued.add(out_dir)
                    elif err != "已取消":
                        fail_all += 1
                        failed_urls.append(page_url)
                    results.append((name, ok, saved, failed, err))
                    self._append_history(ridx, page_url, ok, err, saved, failed,
                                         batch_start, out_dir or out_root)
            if cz_queue is not None:
                cz_queue.put(None)
                cz_thread.join()
            self._emit("progress_stop", None)
            if self.stop_flag.is_set():
                self._emit("status", (f"已取消：成功 {ok_all} 部，取消 {cancel_all} 部", COLOR_WARN))
            elif fail_all:
                self._emit("status", (f"批量完成：成功 {ok_all} 部，失败 {fail_all} 部", COLOR_WARN))
            else:
                self._emit("status", (f"批量完成：{ok_all} 部全部成功", COLOR_SUCCESS))
            if results:
                self._emit("log", "=" * 44, COLOR_SUBTLE)
                for name, ok, saved, failed, err in results:
                    label = name or "未知漫画"
                    if ok:
                        if err == "无更新":
                            # VULN-FIX-V8：追更无新页的条目不再误显示「成功 0 页」
                            self._emit("log", f"[无更新] {label}：已是最新，无新页", COLOR_SUBTLE)
                            continue
                        line = f"[成功] {label}：{saved} 页"
                        if failed:
                            line += f"（失败 {failed} 页）"
                        self._emit("log", line, COLOR_SUCCESS)
                    elif err == "已取消":
                        self._emit("log", f"[已取消] {label}：成功 {saved} 页", COLOR_WARN)
                    else:
                        self._emit("log", f"[失败] {label}：{err}", COLOR_ERROR)
            self._emit("enable_open", None)
            if fail_all and not self.stop_flag.is_set():
                # P2-19：存在失败项时启用「重试失败」按钮
                self._emit("enable_retry", failed_urls)

            # P2-14：完成通知（主线程弹窗置顶；自检/后台自动场景可关闭）
            # VULN-FIX-V1：通知改经消息队列由 UI 线程（_flush_loop）弹窗，
            #             禁止 worker 线程直接调 root.after（Tk 非线程安全，跨线程调用可致解释器竞态崩溃）
            try:
                if not getattr(self, "_no_notify", False):
                    self._emit("notify", (ok_all, fail_all, cancel_all))
            except Exception:
                pass
        except Exception as e:
            self._emit("progress_stop", None)
            self._emit("log", f"批量下载失败: {e}", COLOR_ERROR)
            self._emit("status", ("下载失败", COLOR_ERROR))
        finally:
            session.close()
            save_translate_cache()   # P3.5.1-7：批尾统一落盘翻译缓存（脏标记控制）
            # 整批结束（含取消/异常）：统一兑现 ComfyUI 的关闭承诺
            self._shutdown_comfyui_if_needed(cz)
            # worker 必须**最后**置空：它是「有没有任务在跑」的唯一判据，
            # 先置空会让用户能在收尾（关 ComfyUI）还没做完时又点「开始」，
            # 新批刚预热的实例会被上一批的收尾逻辑关掉。
            self.worker = None
            self._emit("running", False)

    def _download_one(self, session, page_url, out_root, translate, idx, total,
                      concurrency=4, speed_limit=0.0, update_mode=False, name_override=""):
        """下载单部漫画，返回 (是否成功, 文件夹名, 成功页数, 失败页数, 目录, 错误)

        N4 追更：update_mode=True 时对已 .done 的漫画增量补下新页；
        无新页时 err="无更新"（ok=True，不算失败）。"""
        prefix = f"[{idx}/{total}]"
        run_log = []   # 本本执行报告（下载完成后导出到 下载日志.txt）
        meta_zh = ""   # N5：中文译名（翻译成功时记录，用于元数据）

        def rlog(msg):
            run_log.append(f"[{time.strftime('%H:%M:%S')}] {msg}")

        try:
            # 0. 同一 source 已存在：复用原目录，绝不因译名变化新建重复目录
            existing = _find_existing_source(out_root, page_url)
            if existing:
                ename = os.path.basename(existing)
                if not update_mode and os.path.isfile(os.path.join(existing, ".done")):
                    imgs = [f for f in os.listdir(existing)
                            if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
                    return (True, ename, len(imgs), 0, existing, "无更新")
                if not name_override:
                    name_override = ename
            # 0. 源连接器（多源架构）：未注册站点回退内置逻辑（P1-5）
            conn = get_connector(page_url)
            resolve_reader_fn = conn["resolve"] if conn else resolve_reader
            fetch_vars_fn = conn["vars"] if conn else fetch_page_vars
            fetch_image_fn = conn["image"] if conn else fetch_page_image
            # 1. 解析输入：目录页 -> 漫画名 + 阅读页
            self._emit("log", f"{prefix} 正在解析页面…", COLOR_SUBTLE)
            comic_name, reader_url, is_archive = resolve_reader_fn(page_url, session)
            if is_archive:
                self._emit("log", f"{prefix} 识别到漫画名: {comic_name}", COLOR_SUCCESS)
                self._emit("log", f"{prefix} 阅读页: {reader_url}", COLOR_SUBTLE)
            else:
                if comic_name is None:
                    comic_name = extract_comic_name_from_html(reader_url, session.get(reader_url, timeout=HTTP_TIMEOUT).text)
                self._emit("log", f"{prefix} 漫画名: {comic_name}", COLOR_SUCCESS)

            # 2. 日译中（失败自动降级用原名）；用户显式给了章节名则直接用它
            final_name = comic_name
            if name_override:
                final_name = name_override
                self._emit("log", f"{prefix} 使用指定名称: {final_name}", COLOR_SUCCESS)
            elif translate and re.search(r"[\u3040-\u30ff]", comic_name):
                self._emit("log", f"{prefix} 正在日译中…", COLOR_SUBTLE)
                zh = translate_ja_zh(comic_name)
                if zh:
                    meta_zh = zh   # N5：元数据记录译名
                    final_name = f"{sanitize_dirname(comic_name)}_{sanitize_dirname(zh)}"
                    self._emit("log", f"{prefix} 中文译名: {zh}", COLOR_SUCCESS)
                else:
                    self._emit("log", f"{prefix} 翻译失败，已使用原标题", COLOR_WARN)
            final_name = sanitize_dirname(final_name)

            # P2-21：长路径防护——目录名 120 截断之外，再校验总路径长度
            if len(os.path.join(out_root, final_name)) > 240:
                self._emit("log", f"{prefix} 保存路径过长（{len(os.path.join(out_root, final_name))} 字符），"
                                  f"请更换更短的下载目录", COLOR_ERROR)
                self._emit("status", (f"{prefix} 路径过长，请更换下载目录", COLOR_ERROR))
                return (False, final_name, 0, 0, "", "保存路径过长")

            # 3. 获取图片接口（阅读页 Referer 更接近浏览器行为，防接口风控）
            # P2-34：每本开始重置风控刷新状态，防止上一本的接口/路径串扰后续本
            # VULN-FIX-V7：重置与读取侧一致持锁，避免与窗口内 fetch 线程读写竞态
            with _fallback_lock:
                _refreshed_api["url"] = None
                _refreshed_api["prefix"] = None
            # 目录页和阅读页不能共用 session：站点会把同一会话的阅读页判成 404
            # （实测目录 200 → 阅读页 404；全新 session 直接 200）。
            if is_archive and ("smallcolor" in page_url or "xiaoxiaocomic" in page_url):
                _s2 = requests.Session()
                _s2.headers.update(session.headers)
                _s2.proxies = dict(session.proxies or {})
                session = _s2
            api_url, path_prefix = fetch_vars_fn(reader_url, session)
            session.headers["Referer"] = reader_url
            final_name, _renamed = _resolve_out_dir(out_root, final_name, page_url)
            if _renamed:
                self._emit("log",
                           f"{prefix} 目标目录已被另一部漫画占用，改名保存为 {final_name}",
                           COLOR_WARN)
            out_dir = os.path.join(out_root, final_name)
            os.makedirs(out_dir, exist_ok=True)

            # 已下载标记：完整下载过的本子直接跳过（.done 存在）；N4 追更模式增量补下
            done_mark = os.path.join(out_dir, ".done")
            if os.path.isfile(done_mark):
                existed = count_done_pages(out_dir)
                if not update_mode:
                    self._emit("log", f"{prefix} 已下载过（{existed} 页），跳过", COLOR_WARN)
                    self._emit("status", (f"{prefix} 已下载过，跳过", COLOR_WARN))
                    return (True, final_name, existed, 0, out_dir, "")
                self._emit("log", f"{prefix} 追更：已有 {existed} 页，检测源站新页…", COLOR_PRIMARY)
                self._emit("status", (f"{prefix} 追更检测（已有 {existed} 页）…", COLOR_PRIMARY))

            self._emit("status", (f"{prefix} 保存到: {final_name}", COLOR_SUCCESS))
            self._emit("log", f"{prefix} 保存目录: {out_dir}", COLOR_SUBTLE)
            self._emit("log", f"{prefix} 接口: {api_url}", COLOR_SUBTLE)
            self._emit("log", f"{prefix} 并发: {concurrency} 线程"
                       + (f" · 限速 {speed_limit:g} MB/s" if speed_limit else ""), COLOR_SUBTLE)
            self._emit("progress_start", None)
            rlog(f"开始下载：{final_name}（并发 {concurrency}）")

            # 4. 并发窗口下载（已存在且非空则跳过 -> 断点续爬）
            #    页尾判定：连续 EMPTY_LIMIT 页无内容才结束，规避接口风控误判
            EMPTY_LIMIT = 3
            WINDOW = max(concurrency * 2, 2)
            limiter = RateLimiter(speed_limit)
            page = 1
            if update_mode and os.path.isfile(done_mark):
                page = count_done_pages(out_dir) + 1   # N4：从已有页下一页探测新页
            saved = 0
            failed = 0
            saved_bytes = 0
            last_prog = [0.0]   # P3.5.1-5：进度消息节流（闭包内用列表引用）
            empty_streak = 0
            missing_pages = []   # 疑似风控的空页，页尾判定后回头补拉
            failed_pages = []    # 拉取/写入失败页，末尾统一终检补拉
            t0 = time.time()
            abort = False

            def do_save(raw, ext, page_no):
                """保存单页；成功返回 True 并重置连续失败计数（失败数=连续非累计）"""
                nonlocal saved, saved_bytes, failed, abort
                out_path = os.path.join(out_dir, f"{page_no:04d}.{ext}")
                try:
                    out_path = save_image_convert(raw, ext, out_path)
                    # 文件安全：写完后校验非空，异常则删除重试
                    if os.path.getsize(out_path) <= 0:
                        try:
                            os.remove(out_path)
                        except OSError:
                            pass
                        raise RuntimeError("写入文件为空")
                except Exception as e:
                    failed += 1
                    self._emit("log", f"{prefix} 第 {page_no} 页写入失败: {e}", COLOR_ERROR)
                    # P3.5.1-8：连续写失败达阈值（磁盘不足/损坏）立即中止，避免无限循环空拉
                    if failed >= FAIL_STREAK_LIMIT:
                        self._emit("log", f"{prefix} 连续写入失败过多（可能磁盘不足），停止下载", COLOR_ERROR)
                        self._emit("status", (f"{prefix} 写入失败过多，已停止", COLOR_ERROR))
                        abort = True
                    return False
                finally:
                    del raw
                saved += 1
                failed = 0   # 成功页重置连续失败计数
                saved_bytes += os.path.getsize(out_path)
                # P3.5.1-6：限速仅在拉取侧计费（fetch_one），保存侧不再重复计费
                # 封面标记：首页复制为 cover.png（不占补色页序，0001.png 序列不受影响）
                if page_no == 1:
                    try:
                        shutil.copy2(out_path, os.path.join(out_dir, "cover.png"))
                    except OSError:
                        pass
                mb = saved_bytes / (1024 * 1024)
                mbps = saved_bytes / (1024 * 1024) / max(time.time() - t0, 0.1)
                used = int(time.time() - t0)
                # P3.5.1-5：进度消息节流（0.15s 内合并，日志仍按页序保留）
                now = time.time()
                if now - last_prog[0] >= PROGRESS_THROTTLE or page_no % 50 == 0:
                    last_prog[0] = now
                    self._emit("count",
                               f"{prefix} 已下载 {saved} 页 · {mb:.1f} MB · {mbps:.2f} MB/s"
                               f" · 已用 {used // 60}分{used % 60}秒")
                    self._emit("status", (f"{prefix} 正在下载… 第 {page_no} 页", COLOR_PRIMARY))
                if page_no % 10 == 0 or page_no == 1:
                    self._emit("log", f"{prefix} 已下载第 {page_no} 页（累计 {mb:.1f} MB · {mbps:.2f} MB/s）", COLOR_TEXT)
                return True

            def fetch_one(pg):
                """单页拉取（线程池并发）：返回 (pg, raw, ext, is_empty, status)
                status: False=正常 / True=拉取异常 / "paused"=暂停跳过 / "cancelled"=取消跳过
                成功页在拉取侧按限速节流，避免窗口内瞬间积压大量 raw（P1-6）
                VULN-FIX-V2：暂停/取消页不再计为拉取失败（原实现会误报失败页并触发终检补拉）"""
                if self.stop_flag.is_set():
                    return pg, None, None, False, "cancelled"
                if self.pause_flag.is_set():
                    return pg, None, None, False, "paused"
                try:
                    raw, ext, is_empty = fetch_image_fn(
                        session, api_url, path_prefix, pg, reader_url=reader_url)
                    if is_empty:
                        return pg, None, None, True, False
                    limiter.wait(len(raw) if raw else 0)   # 拉取侧限速：控制内存积压
                    return pg, raw, ext, False, False
                except Exception:
                    return pg, None, None, False, True

            paused_retry = []   # VULN-FIX-V2：暂停期间未下载页，恢复后回退重新纳入窗口（避免漏页）
            while not self.stop_flag.is_set():
                # 暂停等待（窗口内已发出的请求不受影响，窗口小可接受）
                while self.pause_flag.is_set() and not self.stop_flag.is_set():
                    self._emit("status", (f"{prefix} 已暂停…", COLOR_WARN))
                    time.sleep(0.5)
                if self.stop_flag.is_set():
                    break
                # 暂停期间跳过的页回退探测：已落盘自然跳过，未落盘重新拉取
                if paused_retry:
                    page = min(paused_retry)
                    paused_retry.clear()
                    continue

                # 探测窗口内待下载页码（跳过已存在 -> 断点续爬；P3.5.1-14 抽模块函数）
                window_pages, probe = _probe_missing_pages(out_dir, page, WINDOW)

                if not window_pages:
                    # 窗口内全部已存在：快速跳过（断点续爬时大量已存在页）
                    page = probe
                    continue

                # 并发拉取本窗口（as_completed 边返回边落盘，窗口内不持有全部 raw；P1-6）
                pending_evals = []   # 空页/失败页先收集，拉取结束后按页序补判定（保持页尾语义）
                with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
                    futures = {ex.submit(fetch_one, pg): pg for pg in window_pages}
                    for fut in concurrent.futures.as_completed(futures):
                        if self.stop_flag.is_set():
                            break
                        pg = futures[fut]
                        try:
                            pg0, raw, ext, is_empty, fetch_failed = fut.result()
                        except Exception:
                            pg0, raw, ext, is_empty, fetch_failed = pg, None, None, False, True
                        if fetch_failed == "paused":
                            paused_retry.append(pg0)
                            continue
                        if fetch_failed == "cancelled":
                            continue
                        if fetch_failed:
                            pending_evals.append((pg0, "fail"))
                            continue
                        if is_empty:
                            pending_evals.append((pg0, "empty"))
                            continue
                        # 成功页立即落盘，raw 随即释放（内存关键优化）
                        empty_streak = 0
                        do_save(raw, ext, pg0)
                # 空页/失败页按页序补判定（乱序完成不影响页尾判定语义）
                pending_evals.sort(key=lambda x: x[0])
                for pg, kind in pending_evals:
                    if self.stop_flag.is_set():
                        break
                    if kind == "fail":
                        failed_pages.append(pg)
                        failed += 1
                        self._emit("log", f"{prefix} 第 {pg} 页拉取失败（末尾将终检补拉）", COLOR_ERROR)
                        self._emit("status", (f"{prefix} 第 {pg} 页下载失败", COLOR_ERROR))
                        if failed >= 3:
                            self._emit("log", f"{prefix} 连续失败过多，停止下载", COLOR_ERROR)
                            abort = True
                    else:
                        empty_streak += 1
                        missing_pages.append(pg)
                        self._emit("log", f"{prefix} 第 {pg} 页无内容（{empty_streak}/{EMPTY_LIMIT}）", COLOR_SUBTLE)
                page = probe
                if abort:
                    break

                if empty_streak >= EMPTY_LIMIT:
                    # 疑似页尾：先回头补拉此前空页，补到内容则继续往后下
                    if missing_pages:
                        self._emit("log", f"{prefix} 疑似到末尾，补拉 {len(missing_pages)} 个空页…", COLOR_WARN)
                        got = False
                        for mp in sorted(missing_pages):
                            if self.stop_flag.is_set():
                                break
                            try:
                                raw2, ext2, empty2 = fetch_image_fn(
                                    session, api_url, path_prefix, mp, reader_url=reader_url, retries=2)
                            except Exception:
                                continue
                            if not empty2 and raw2:
                                if do_save(raw2, ext2, mp):
                                    missing_pages.remove(mp)
                                    got = True
                        if got:
                            self._emit("log", f"{prefix} 空页补拉完成，继续下载…", COLOR_SUCCESS)
                            empty_streak = 0
                            continue
                    self._emit("log", f"{prefix} 已到漫画末尾，下载完成", COLOR_SUCCESS)
                    break

            # 失败页终检：末尾统一对拉取失败页再补拉一轮（更高重试）
            if failed_pages and not self.stop_flag.is_set():
                self._emit("log", f"{prefix} 终检：补拉 {len(failed_pages)} 个失败页…", COLOR_WARN)
                for fp in sorted(failed_pages):
                    if self.stop_flag.is_set():
                        break
                    try:
                        raw3, ext3, empty3 = fetch_image_fn(
                            session, api_url, path_prefix, fp, reader_url=reader_url, retries=4)
                    except Exception:
                        continue
                    if not empty3 and raw3:
                        if do_save(raw3, ext3, fp):
                            failed_pages.remove(fp)
                            self._emit("log", f"{prefix} 终检补拉成功: 第 {fp} 页", COLOR_SUCCESS)

            # P1-4：累计最终失败页数（终检后仍未补回的数量），用于日志与报告
            final_failed = len(failed_pages)
            if abort:
                # 中断不是完成：日志与状态必须说清，否则用户以为这本已经下全了，
                # 而 .done 又没写，下次重跑还要猜。
                self._emit("log", f"{prefix} 已中止（连续写入/拉取失败），"
                                  f"已保存 {saved} 张，未写完成标记，重跑可续传补齐", COLOR_ERROR)
                self._emit("status", (f"{prefix} 已中止，未完成（重跑可续传）", COLOR_ERROR))
            self._emit("progress_stop", None)
            if self.stop_flag.is_set():
                rlog(f"已取消：成功 {saved} 张，失败 {final_failed} 张（可重跑续传）")
                write_run_log(out_dir, run_log)
                self._emit("status", (f"{prefix} 已取消（成功 {saved} 张，可随时重跑续传）", COLOR_WARN))
                self._emit("log", f"{prefix} 已取消：成功 {saved} 张，失败 {final_failed} 张", COLOR_WARN)
                return (False, final_name, saved, final_failed, out_dir, "已取消")
            else:
                # 打包（根据用户选择的格式）
                pack_path = None
                pack_fmt = getattr(self, 'pack_format_var', None)
                fmt = pack_fmt.get() if pack_fmt else "CBZ"
                if fmt != "不打包" and saved > 0:
                    ext, maker = _pack_maker(fmt)
                    if not ext:
                        self._emit("log", f"{prefix} 未知打包格式 {fmt!r}，跳过打包（图片已正常保存）", COLOR_WARN)
                    else:
                        pack_path = os.path.join(out_root, f"{final_name}{ext}")
                        pack_path = maker(out_dir, pack_path)
                        if pack_path is None:
                            self._emit("log", f"{prefix} {fmt} 打包失败，图片已正常保存到目录", COLOR_WARN)
                        elif final_failed:
                            self._emit("log", f"{prefix} 注意：{final_failed} 页失败未补回，{fmt} 暂缺页"
                                              f"（重跑续传补全后自动重建）", COLOR_WARN)
                if saved > 0:
                    # N5：元数据始终写入（含缺页情况：pages=实际落盘数，续爬补齐后重写覆盖）
                    write_metadata(out_dir, {
                        "name": final_name,
                        "zh_name": meta_zh,
                        "cover": "cover.png" if os.path.isfile(os.path.join(out_dir, "cover.png")) else "",
                        "source": page_url,
                        "pages": count_done_pages(out_dir),
                        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "app": f"漫集 MangaKit v{APP_VERSION}",
                    })
                    # 已下载标记：完整下载成功后才写入（.done），供批量重跑跳过
                    # P2-24：0 页成功（接口风控/全空）绝不写标记，否则批量重跑会永久跳过该本
                    # P3.5.2-1：终检仍有失败页（final_failed>0）也不写标记——
                    #           否则下次批量重跑会「已下载过」直接跳过，失败页永久丢失；
                    #           不写标记时重跑走断点续爬只补缺失页
                    # 另外 abort（连续写入失败/磁盘不足中途停下）绝不能写标记：
                    #           那种情况下页序是中段断掉的，写 .done 等于把半成品
                    #           钉成「已完成」，重跑永远补不回来。
                    if final_failed == 0 and not abort:
                        try:
                            with open(done_mark, "w", encoding="utf-8") as f:
                                json.dump({"name": final_name, "url": page_url,
                                           "url_key": _url_key(page_url),
                                           "pages": count_done_pages(out_dir),
                                           "time": time.strftime("%Y-%m-%d %H:%M:%S")}, f, ensure_ascii=False)
                        except Exception:
                            pass
                elif update_mode:
                    self._emit("log", f"{prefix} 已是最新，无新页", COLOR_SUCCESS)
                    self._emit("status", (f"{prefix} 已是最新，无新页", COLOR_SUCCESS))
                    rlog("追更完成：无新页")
                    write_run_log(out_dir, run_log)
                    return (True, final_name, 0, 0, out_dir, "无更新")
                else:
                    self._emit("status", (f"{prefix} 未获取到任何图片，可能被风控，请稍后重试", COLOR_ERROR))
                    self._emit("log", f"{prefix} 未获取到任何图片（0 页），未写入完成标记，可稍后重试", COLOR_ERROR)
                    rlog("下载失败：0 页（接口未返回图片数据）")
                    write_run_log(out_dir, run_log)
                    return (False, final_name, 0, 0, out_dir, "0 页未获取到图片")
                mb = saved_bytes / (1024 * 1024)
                rlog(f"下载完成：成功 {saved} 张 · {mb:.1f} MB · 失败 {final_failed} 张")
                if pack_path:
                    rlog(f"打包完成：{os.path.basename(pack_path)}（{saved} 页）")
                if os.path.isfile(os.path.join(out_dir, "cover.png")):
                    rlog("封面标记：cover.png（0001.png 序号序列保持不变，补色管线不受影响）")
                write_run_log(out_dir, run_log)
                if update_mode and saved > 0:
                    self._emit("log", f"{prefix} 追更完成：本次新增 {saved} 页（共 {count_done_pages(out_dir)} 页）", COLOR_SUCCESS)
                self._emit("status", (f"{prefix} 完成：成功 {saved} 张 · {mb:.1f} MB", COLOR_SUCCESS))
                self._emit("log", f"{prefix} 完成：成功 {saved} 张 · {mb:.1f} MB，失败 {final_failed} 张", COLOR_SUCCESS)
                self._emit("log", f"{prefix} 目录: {out_dir}", COLOR_SUBTLE)
                if pack_path:
                    self._emit("log", f"{prefix} 打包: {pack_path}", COLOR_SUCCESS)
                if final_failed == 0:
                    self._emit("log", f"{prefix} 已写入完成标记，下次批量可跳过", COLOR_SUBTLE)
                else:
                    self._emit("log", f"{prefix} 有 {final_failed} 页失败未补回，未写完成标记（重跑可续传补齐）", COLOR_WARN)
            return (True, final_name, saved, final_failed, out_dir, "")
        except Exception as e:
            self._emit("progress_stop", None)
            self._emit("log", f"{prefix} 下载失败: {e}", COLOR_ERROR)
            self._emit("status", (f"{prefix} 下载失败", COLOR_ERROR))
            return (False, "", 0, 0, "", str(e))

    def _expand_catalog_urls(self, urls, translate=False):
        """把目录页展开成每一集的阅读链接，返回 (urls, {url: 章节名})。"""
        import requests
        sess = requests.Session()
        sess.headers.update({"User-Agent": UA})
        out, extra = [], {}
        for u in urls:
            title, chapters = resolve_reader_list(u, sess)
            if len(chapters) < 2:
                out.append(u)
                continue
            # 目录页标题是日文时先翻译一次，展开出来的章节名才会是中文
            if (translate and re.search(r"[\u3040-\u30ff]", title or "")):
                zh = translate_ja_zh(title)
                if zh:
                    title = zh
            for i, (text, href) in enumerate(chapters[:200], 1):
                out.append(href)
                # 链接文字不是章节号（如「上/下」）时按顺序编号，保证能排序和归类
                label = text if _looks_like_chapter_name(text) else ("第%d话" % i)
                name = label if (title and label.startswith(title)) else (title + " " + label).strip()
                extra[href] = name or label
        return out, extra

    def _open_out_root(self):
        """打开当前保存位置（每部漫画是它下面的一个子目录）。"""
        d = (self.dir_var.get().strip() or self._default_outdir())
        if os.path.isdir(d):
            try:
                os.startfile(d)
            except OSError as e:
                messagebox.showwarning("提示", f"无法打开目录：{e}")
        else:
            messagebox.showinfo("提示", "保存位置还不存在：\n%s" % d)

    def open_folder(self):
        d = getattr(self, "last_dir", None)
        if d and os.path.isdir(d):
            try:
                os.startfile(d)   # P2-23：异常防护，避免资源管理器异常时静默/裸崩
            except OSError as e:
                messagebox.showwarning("提示", f"无法打开目录：{e}")
        else:
            messagebox.showinfo("提示", "还没有可打开的下载目录")

    # ---------- N4 追更 / N6 下载历史 ----------
    def check_updates(self):
        """N4：追更检测入口——对输入框中已下载(.done)漫画增量补下新页"""
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("提示", "已有下载任务正在进行，请先等待完成或取消")
            return
        urls = [u.strip() for u in self._get_url_text().splitlines() if u.strip()]
        if not urls:
            messagebox.showwarning("提示", "请先输入已下载漫画的链接（每行一个）")
            return
        self._emit("log", "追更检测：对已下载漫画增量补下新页（无新页自动跳过）", COLOR_PRIMARY)
        self.start_download(update_mode=True)

    def _append_history(self, idx, page_url, ok, err, saved, failed,
                        batch_start, out_dir):
        """N6：追加一条下载历史（时间/链接/结果/耗时/失败页）"""
        try:
            save_history({
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "url": page_url,
                "ok": bool(ok),
                "err": err or "",
                "saved": int(saved or 0),
                "failed": int(failed or 0),
                "elapsed": round(time.time() - batch_start, 1),
                "out_dir": out_dir or "",
            })
        except Exception:
            pass

    def _emit_overview(self, idx, total, batch_start):
        """5.2：刷新任务总览条（第X/Y部 · 总进度 · 速率 · 翻译额度 · ETA）"""
        try:
            el = max(time.time() - batch_start, 0.1)
            speed = idx / el * 60   # 部/分钟
            eta = (total - idx) * (el / idx) if idx > 0 else 0
            q = _translate_quota_left
            quota = f"{q} 字符" if q is not None else "未知"
            eta_s = f"{int(eta // 60)}分{int(eta % 60)}秒" if eta > 0 else "-"
            # 原来这里写的是「总进度 {idx}/{total}」，和第 X/Y 部完全重复，
            # 等于白占一段位置。改成百分比，才算真的多给了一条信息。
            pct = (idx / total * 100.0) if total else 0.0
            self._emit("overview",
                       f"第 {idx}/{total} 部 · 总进度 {pct:.0f}% · "
                       f"速率 {speed:.1f} 部/分 · 翻译额度 {quota} · ETA {eta_s}")
        except Exception:
            pass

    def _show_history(self):
        """N6：下载历史面板（时间/链接/结果/耗时/失败页），可重试失败项"""
        hist = load_history()
        top = tk.Toplevel(self.root)
        top.title("漫集 MangaKit · 下载历史")
        top.configure(bg=COLOR_PANEL)
        self._fit_dialog(top, 880, 460, 700, 380)
        # 底部按钮条必须先 pack：frm 用了 expand=True，后 pack 的控件分不到空间，
        # 原来「重试失败」按钮和「暂无历史」提示都 pack 进 frm 里，实际被列表挤成
        # 0 高度——按钮存在但永远看不见、点不到。
        bar = tk.Frame(top, bg=COLOR_PANEL)
        bar.pack(side="bottom", fill="x", padx=12, pady=(0, 10))
        frm = tk.Frame(top, bg=COLOR_PANEL)
        frm.pack(fill="both", expand=True, padx=12, pady=12)
        cols = ("time", "ok", "saved", "failed", "elapsed", "url")
        tv = ttk.Treeview(frm, columns=cols, show="headings", height=16,
                          style="History.Treeview")
        for c, t, w in (("time", "时间", 130), ("ok", "结果", 55),
                        ("saved", "成功", 55), ("failed", "失败", 55),
                        ("elapsed", "耗时s", 60), ("url", "链接", 500)):
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="w")
        vsb = ttk.Scrollbar(frm, orient="vertical", command=tv.yview,
                            style="Thin.Vertical.TScrollbar")
        tv.configure(yscrollcommand=vsb.set)
        failed_urls = []
        for e in hist:
            ok = bool(e.get("ok"))
            tag = "fail" if not ok else ""
            tv.insert("", "end", values=(
                e.get("time", ""), "成功" if ok else "失败",
                e.get("saved", 0), e.get("failed", 0),
                e.get("elapsed", 0), e.get("url", "")), tags=(tag,))
            if not ok and e.get("url"):
                failed_urls.append(e["url"])
        tv.tag_configure("fail", foreground="#ff6b6b")
        # 空历史时**不要** pack 这个空的 Treeview：它 fill=both/expand=True 会占满
        # frm，后 pack 的「暂无下载历史」只能分到 0 高度——用户看到一片空白，
        # 分不清是没记录还是面板坏了。
        if hist:
            tv.pack(side="left", fill="both", expand=True)
            vsb.pack(side="right", fill="y")
        else:
            tk.Label(frm, text="暂无下载历史", font=(FONT, 10), bg=COLOR_PANEL,
                     fg=COLOR_SUBTLE).pack(pady=20)
        if failed_urls:
            tk.Button(bar, text=f"重试失败（{len(failed_urls)} 项）", font=(FONT, 10),
                      bg=COLOR_PRIMARY, fg="#ffffff", relief="flat", cursor="hand2",
                      command=lambda: self._retry_history_failed(failed_urls, top)
                      ).pack(side="right")

    def _retry_history_failed(self, failed_urls, top=None):
        """N6：把历史失败项回填到输入框并重新下载"""
        self.url_text.delete("1.0", "end")
        self.url_text.insert("1.0", "\n".join(dict.fromkeys(failed_urls)))
        if top is not None:
            try:
                top.destroy()
            except Exception:
                pass
        self.start_download()

    def _retry_download(self):
        """P2-19：仅重试上次批量下载中失败的链接"""
        urls = [u for u in (getattr(self, "_retry_urls", None) or []) if u.strip()]
        if not urls:
            return
        self._retry_urls = []
        self.retry_btn.configure(state="disabled")
        self._set_url_text("\n".join(urls) + "\n")
        self.start_download()

    def _show_about(self):
        """P2-14：深色「关于」对话框（顺带覆盖 P2-11 深色弹窗基调）"""
        win = tk.Toplevel(self.root)
        win.title("关于")
        win.configure(bg=COLOR_PANEL)
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        card = tk.Frame(win, bg=COLOR_PANEL, highlightbackground=COLOR_BORDER,
                        highlightthickness=1)
        card.pack(padx=20, pady=20)
        tk.Label(card, text="漫集 MangaKit", font=(FONT, 16, "bold"),
                 bg=COLOR_PANEL, fg=COLOR_PRIMARY).pack(padx=40, pady=(24, 2))
        tk.Label(card, text="漫画批量整备工具", font=(FONT, 10),
                 bg=COLOR_PANEL, fg=COLOR_SUBTLE).pack(pady=(0, 8))
        tk.Label(card, text=f"版本 v{APP_VERSION} · 构建日期 {BUILD_DATE}",
                 font=(FONT, 10), bg=COLOR_PANEL, fg=COLOR_SUBTLE).pack(pady=(0, 10))
        tk.Label(card, text="支持站点：xiaoxiaocomic / smallcolor（内置模板，可扩展 sites.json）",
                 font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE).pack()
        tk.Label(card, text="功能：批量下载 · 追更检测 · 日译中(多引擎) · PNG 无损 · CBZ 打包 · 元数据 · 下载历史 · 漫画管理(预览/坏页/批量)",
                 font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE).pack(pady=(4, 16))
        tk.Button(card, text="关闭", font=(FONT, 10), bg=COLOR_INPUT, fg=COLOR_TEXT,
                  activebackground=COLOR_BORDER, activeforeground=COLOR_TEXT,
                  relief="flat", cursor="hand2", command=win.destroy,
                  padx=24, pady=4).pack(pady=(0, 20))


    # ---------- 本地素材导入 / 补色前预检 ----------
    # 这两块逻辑都在 intake.py（纯逻辑、无 tkinter），GUI 只负责取路径和显示。
    # 分开的原因：预检口径必须和 batch_colorize._is_colored 一致，两边各写一份
    # 迟早会漂移成「预检说彩页、管线说黑白」。
    @staticmethod
    def _intake_mod():
        """延迟导入：intake.py 缺失时给提示，不让整个程序启动即崩。"""
        try:
            import intake as _m
            return _m
        except Exception as e:
            messagebox.showwarning("素材导入", "intake.py 不可用：%s" % e)
            return None

    def _open_intake(self):
        """导入本地素材（目录/多图/PDF/CBZ）→ 整理成补色批次目录。"""
        m = self._intake_mod()
        if m is None:
            return
        win = tk.Toplevel(self.root)
        win.title("导入本地素材 " + "· v" + APP_VERSION)
        win.configure(bg=COLOR_PANEL)
        self._fit_dialog(win, 760, 620, 620, 480)
        win.transient(self.root)

        src_var = tk.StringVar()
        out_var = tk.StringVar()
        mode_var = tk.StringVar(value="auto")
        start_var = tk.StringVar()
        end_var = tk.StringVar()

        def _lab(parent, text, r, c=0, span=1):
            tk.Label(parent, text=text, font=(FONT, 9), bg=COLOR_PANEL,
                     fg=COLOR_SUBTLE, anchor="w").grid(
                row=r, column=c, columnspan=span, sticky="w", padx=(16, 6), pady=3)

        # —— 来源 ——
        top = tk.Frame(win, bg=COLOR_PANEL)
        top.pack(fill="x", pady=(12, 0))
        _lab(top, "素材来源", 0)
        tk.Entry(top, textvariable=src_var, font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                 relief="flat", highlightthickness=1, highlightbackground=COLOR_BORDER,
                 selectbackground=COLOR_PRIMARY).grid(row=0, column=1, sticky="ew", padx=4)
        top.columnconfigure(1, weight=1)

        def _pick_dir():
            d = filedialog.askdirectory(parent=win, title="选择图片目录")
            if d:
                cur = src_var.get().strip()
                src_var.set((cur + ";" + d) if cur else d)

        def _pick_files():
            fs = filedialog.askopenfilenames(
                parent=win, title="选择素材（可多选）",
                filetypes=[("漫画素材", "*.pdf *.cbz *.zip *.png *.jpg *.jpeg *.webp *.bmp"),
                           ("PDF", "*.pdf"), ("压缩包", "*.cbz *.zip"), ("图片", "*.png *.jpg *.jpeg")])
            if fs:
                cur = src_var.get().strip()
                src_var.set(";".join([x for x in (cur, ";".join(fs)) if x]))

        tk.Button(top, text="选目录", font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                  activebackground=COLOR_BORDER, activeforeground=COLOR_TEXT, relief="flat",
                  cursor="hand2", command=_pick_dir, padx=10, pady=2
                  ).grid(row=0, column=2, padx=4)
        tk.Button(top, text="选文件", font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                  activebackground=COLOR_BORDER, activeforeground=COLOR_TEXT, relief="flat",
                  cursor="hand2", command=_pick_files, padx=10, pady=2
                  ).grid(row=0, column=3, padx=(0, 16))
        tk.Label(top, text="支持：目录 / 多选图片 / PDF（按内嵌原图拆页，跳过空白页）/ CBZ",
                 font=(FONT, 8), bg=COLOR_PANEL, fg=COLOR_SUBTLE, anchor="w"
                 ).grid(row=1, column=1, columnspan=3, sticky="w", padx=4)

        # —— 输出 ——
        mid = tk.Frame(win, bg=COLOR_PANEL)
        mid.pack(fill="x", pady=(6, 0))
        _lab(mid, "输出到", 0)
        tk.Entry(mid, textvariable=out_var, font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                 relief="flat", highlightthickness=1, highlightbackground=COLOR_BORDER,
                 selectbackground=COLOR_PRIMARY).grid(row=0, column=1, sticky="ew", padx=4)
        mid.columnconfigure(1, weight=1)

        def _pick_out():
            d = filedialog.askdirectory(parent=win, title="选择输出目录")
            if d:
                out_var.set(d)

        tk.Button(mid, text="浏览", font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                  activebackground=COLOR_BORDER, activeforeground=COLOR_TEXT, relief="flat",
                  cursor="hand2", command=_pick_out, padx=10, pady=2
                  ).grid(row=0, column=2, padx=(0, 16))
        tk.Label(mid, text="留空则放到「保存目录」下的同名子目录；导入后就地补色会覆盖这里的图",
                 font=(FONT, 8), bg=COLOR_PANEL, fg=COLOR_SUBTLE, anchor="w"
                 ).grid(row=1, column=1, columnspan=3, sticky="w", padx=4)

        # —— 选项 ——
        opt = tk.Frame(win, bg=COLOR_PANEL)
        opt.pack(fill="x", pady=(8, 0))
        tk.Label(opt, text="处理方式", font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE
                 ).grid(row=0, column=0, sticky="w", padx=(16, 4))
        ttk.Combobox(opt, textvariable=mode_var, state="readonly", width=22, font=(FONT, 9),
                     style="Dark.TCombobox",
                     values=["auto 彩页保彩/黑白转灰度", "gray 全部转灰度", "keep 全部保原彩"]
                     ).grid(row=0, column=1, sticky="w")
        mode_map = {"auto 彩页保彩/黑白转灰度": "auto",
                    "gray 全部转灰度": "gray", "keep 全部保原彩": "keep"}
        mode_var.set("auto 彩页保彩/黑白转灰度")
        tk.Label(opt, text="页范围", font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE
                 ).grid(row=0, column=2, sticky="w", padx=(20, 4))
        tk.Entry(opt, textvariable=start_var, width=6, font=(FONT, 9), bg=COLOR_INPUT,
                 fg=COLOR_TEXT, relief="flat", highlightthickness=1,
                 highlightbackground=COLOR_BORDER).grid(row=0, column=3)
        tk.Label(opt, text="–", font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE
                 ).grid(row=0, column=4, padx=2)
        tk.Entry(opt, textvariable=end_var, width=6, font=(FONT, 9), bg=COLOR_INPUT,
                 fg=COLOR_TEXT, relief="flat", highlightthickness=1,
                 highlightbackground=COLOR_BORDER).grid(row=0, column=5)
        tk.Label(opt, text="留空=全部（按逻辑页，PDF 已跳过空白页）",
                 font=(FONT, 8), bg=COLOR_PANEL, fg=COLOR_SUBTLE
                 ).grid(row=0, column=6, sticky="w", padx=(8, 0))

        # —— 按钮 ——
        bar = tk.Frame(win, bg=COLOR_PANEL)
        bar.pack(fill="x", pady=(10, 4))
        pb = ttk.Progressbar(bar, mode="determinate", maximum=100, value=0, length=220)
        pb.pack(side="right", padx=(8, 16))
        stat = tk.Label(bar, text="就绪", font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE)
        stat.pack(side="right")
        run_btn = tk.Button(bar, text="开始导入", font=(FONT, 10, "bold"),
                            bg=COLOR_PRIMARY, fg="white", activebackground=COLOR_PRIMARY_HOVER,
                            activeforeground="white", relief="flat", cursor="hand2",
                            padx=22, pady=6)
        run_btn.pack(side="left", padx=(16, 0))
        chk_btn = tk.Button(bar, text="只做预检", font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                            activebackground=COLOR_BORDER, activeforeground=COLOR_TEXT,
                            relief="flat", cursor="hand2", padx=14, pady=6)
        chk_btn.pack(side="left", padx=(8, 0))

        # —— 报告 + 缩略图 ——
        rep = tk.Text(win, height=9, font=("Consolas", 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                      relief="flat", highlightthickness=1, highlightbackground=COLOR_BORDER,
                      wrap="word", padx=8, pady=6)
        rep.pack(fill="both", expand=True, padx=16, pady=(6, 4))
        thumb = tk.Frame(win, bg=COLOR_PANEL, height=120)
        thumb.pack(fill="x", padx=16, pady=(0, 10))
        _thumbs = []

        # 线程只碰纯数据，所有 Tk 操作都回到主线程做。踩过一次：worker 里直接
        # src_var.get() 会抛 "main thread is not in main loop"——Tcl 解释器是
        # 单线程的，从别的线程读变量是未定义行为，不只是慢。
        q = queue.Queue()

        def _say(txt):
            q.put(("text", txt))

        def _show_thumbs(folder, limit=8):
            for w in thumb.winfo_children():
                w.destroy()
            _thumbs.clear()
            try:
                from PIL import Image as _I, ImageTk as _IT
                files = m.list_images(folder)[:limit]
                for p in files:
                    im = _I.open(p)
                    im.thumbnail((86, 116))
                    ph = _IT.PhotoImage(im)
                    _thumbs.append(ph)
                    # 图 + 文件名放进同一个竖排单元格：文件名用 place 叠在图上是
                    # 会被裁剪的（place 的坐标被限制在父容器内），看不到页序。
                    cell = tk.Frame(thumb, bg=COLOR_PANEL)
                    cell.pack(side="left", padx=3)
                    tk.Label(cell, image=ph, bg=COLOR_PANEL,
                             highlightbackground=COLOR_BORDER, highlightthickness=1
                             ).pack()
                    tk.Label(cell, text=os.path.basename(p)[:10], font=(FONT, 7),
                             bg=COLOR_PANEL, fg=COLOR_SUBTLE).pack()
            except Exception:
                pass

        def _resolve_out(srcs):
            out = out_var.get().strip()
            if out:
                return out
            name = os.path.splitext(os.path.basename(srcs[0].rstrip("/\\")))[0] if srcs else "素材"
            return os.path.join(self._default_outdir(), name)

        def _worker(do_import, srcs, out, md, s, e):
            """纯后台：只拿参数、只往队列塞消息，绝不碰任何一个 Tk 对象。"""
            try:
                q.put(("prog", 0))
                if do_import:
                    r = m.import_sources(srcs, out, mode=md, start=s, end=e,
                                         progress=lambda a, b: q.put(
                                             ("prog", a * 100.0 / b if b else 0)))
                    q.put(("imported", r, out))
                q.put(("checking", out))
                rep_ = m.inspect_dir(out, progress=lambda a, b: q.put(
                    ("prog", a * 100.0 / b if b else 0)))
                q.put(("checked", out, rep_))
            except Exception as ex:
                q.put(("fail", "%s" % ex))

        def _start(do_import):
            """主线程：取值 + 校验 + 起线程。"""
            srcs = [p for p in re.split(r"[;\n]", src_var.get()) if p.strip()]
            if not srcs:
                stat.configure(text="先选素材来源", fg=COLOR_WARN)
                return
            out = _resolve_out(srcs) if do_import else (out_var.get().strip() or srcs[0])
            if not do_import and os.path.isfile(out):
                stat.configure(text="预检只能针对目录：先导入，再对输出目录预检", fg=COLOR_WARN)
                return
            md = mode_map.get(mode_var.get(), "auto")
            s = e = None
            if do_import:
                try:
                    s = int(start_var.get()) if start_var.get().strip() else None
                    e = int(end_var.get()) if end_var.get().strip() else None
                except Exception:
                    stat.configure(text="页范围要填数字", fg=COLOR_WARN)
                    return
            run_btn.configure(state="disabled")
            chk_btn.configure(state="disabled")
            stat.configure(text="处理中…", fg=COLOR_TEXT)
            threading.Thread(target=_worker, args=(do_import, srcs, out, md, s, e),
                             daemon=True).start()

        def _poll():
            try:
                while True:
                    item = q.get_nowait()
                    kind = item[0]
                    if kind == "text":
                        rep.insert("end", item[1] + "\n")
                        rep.see("end")
                    elif kind == "prog":
                        pb.configure(value=max(0.0, min(100.0, float(item[1]))))
                    elif kind == "imported":
                        _say_imported(item[1], item[2])
                    elif kind == "checking":
                        stat.configure(text="预检中…", fg=COLOR_TEXT)
                    elif kind == "checked":
                        folder, rp = item[1], item[2]
                        _say("— 预检：" + folder)
                        _say(m.format_report(rp))
                        stat.configure(text=("预检通过" if rp["ok"] else "预检发现问题"),
                                       fg=(COLOR_SUCCESS if rp["ok"] else COLOR_WARN))
                        pb.configure(value=100)
                        run_btn.configure(state="normal")
                        chk_btn.configure(state="normal")
                        _show_thumbs(folder)
                    elif kind == "fail":
                        _say("✗ " + item[1])
                        stat.configure(text="出错了", fg=COLOR_WARN)
                        run_btn.configure(state="normal")
                        chk_btn.configure(state="normal")
            except queue.Empty:
                pass
            except Exception:
                return
            try:
                if not win.winfo_exists():
                    return
                win.after(120, _poll)
            except tk.TclError:
                return

        def _say_imported(r, folder):
            _say("导入完成：%d 页 → %s" % (r["pages"], folder))
            if r["colored"]:
                _say("其中 %d 页是彩色（补色会自动跳过，保留原彩）：第 %s 页"
                     % (len(r["colored"]), "、".join(str(x) for x in r["colored"][:10])))
            for er in r["errors"][:8]:
                _say("✗ " + er)
            stat.configure(text="已导入 %d 页" % r["pages"],
                           fg=(COLOR_SUCCESS if r["ok"] else COLOR_WARN))
            self._log("导入素材：%d 页 → %s" % (r["pages"], folder), COLOR_TEXT)

        run_btn.configure(command=lambda: _start(True))
        chk_btn.configure(command=lambda: _start(False))
        win.after(150, _poll)
        tk.Button(bar, text="关闭", font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                  activebackground=COLOR_BORDER, activeforeground=COLOR_TEXT, relief="flat",
                  cursor="hand2", command=win.destroy, padx=14, pady=6
                  ).pack(side="left", padx=(8, 0))

    def _preflight_paths(self, paths, parent=None):
        """补色前体检。返回 True=继续跑。

        error 级（读不出图 / 全是图标）默认拒绝继续，warn 级（低分辨率/跨页/
        重复页）只提示。这一步的存在理由：源图问题一旦进了 GPU 队列，两小时后
        才发现，返工成本比这 2 秒高得多。
        """
        m = self._intake_mod()
        if m is None:
            return True
        blocks, level = [], "ok"
        for p in paths[:8]:
            rep = m.inspect_dir(p)   # 默认只抽样 24 页算饱和度，173 页也只要 1.5 秒
            errs = [i for i in rep["issues"] if i["level"] == "error"]
            warns = [i for i in rep["issues"] if i["level"] == "warn"]
            if not errs and not warns:
                continue
            blocks.append("【%s】\n%s" % (os.path.basename(p.rstrip("/\\")), m.format_report(rep)))
            if errs:
                level = "error"
            elif level == "ok":
                level = "warn"
        if not blocks:
            return True
        if len(paths) > 8:
            blocks.append("……其余 %d 部未检查" % (len(paths) - 8))
        title = "补色前预检：发现需要确认的问题"
        text = ("\n\n".join(blocks) +
                "\n\n继续会用这些素材直接跑 GPU（每部可能要一小时以上）。\n"
                "确定继续？")
        if level == "error":
            # 读不出图这种硬问题，默认给「否」，避免一路回车把两小时喂给废素材
            return messagebox.askyesno(title, text + "\n\n（建议先修好再跑）",
                                       parent=parent or self.root, default="no")
        return messagebox.askyesno(title, text, parent=parent or self.root)

    def _show_manager(self):
        """N7/N8：漫画管理窗口——缩略预览 / 坏页标记 / 批量管理"""
        win = tk.Toplevel(self.root)
        win.title("漫集 MangaKit · 漫画管理 v" + APP_VERSION)
        win.configure(bg=COLOR_PANEL)
        self._fit_dialog(win, 1000, 600, 820, 460)
        win.transient(self.root)
        # P3.5.1-10：默认根目录优先取当前保存位置（原恒为空退化为用户主目录）
        base = (self.dir_var.get().strip() if hasattr(self, "dir_var") else "") or ""
        if not base or not os.path.isdir(base):
            base = getattr(self, "last_dir", "") or os.path.expanduser("~")
        self._mgr_base = base
        self._mgr_refreshing = False
        top = tk.Frame(win, bg=COLOR_PANEL)
        top.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(top, text="双击列表项预览大图 · 坏页标记保存在该目录内 · 删除优先走回收站",
                 font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE).pack(anchor="w")
        btns = tk.Frame(win, bg=COLOR_PANEL)
        btns.pack(fill="x", padx=10)
        # 第二行：文件整理 / 磁盘相关。第一行在 820px 最小宽度下已经贴边
        # （加「按漫画归类」+「留存三版本」+ 体积提示后约 990px > 820），
        # 与其挤掉「补色」这种高频按钮，不如另起一行。
        btns2 = tk.Frame(win, bg=COLOR_PANEL)
        btns2.pack(fill="x", padx=10, pady=(4, 0))

        def mk(text, cmd, parent=None):
            b = self._btn(parent or btns, text, cmd)
            b.configure(pady=4, padx=10, fg=COLOR_TEXT)
            b._base_fg = COLOR_TEXT
            return b

        mk("扫描", lambda: self._manager_scan(listbox, status)).pack(side="left", padx=(0, 4))
        mk("根目录", lambda: (self._manager_pick_base(),
                              self._manager_scan(listbox, status))).pack(side="left", padx=4)
        mk("刷新坏页", lambda: self._manager_refresh_badges(listbox, status)).pack(side="left", padx=4)
        mk("标记坏页", lambda: self._manager_mark_bad(win, listbox, status)).pack(side="left", padx=4)
        mk("取消标记", lambda: self._manager_unmark_bad(win, listbox, status)).pack(side="left", padx=4)
        mk("删除", lambda: self._manager_delete(win, listbox, status)).pack(side="left", padx=4)
        mk("移动", lambda: self._manager_move(win, listbox, status)).pack(side="left", padx=4)
        mk("重命名", lambda: self._manager_rename(win, listbox, status)).pack(side="left", padx=4)
        mk("查重", lambda: self._manager_dedup(win, listbox, status)).pack(side="left", padx=4)
        mk("封面整理", lambda: self._manager_cover(win, listbox, status)).pack(side="left", padx=4)
        # 按漫画归类：同一部漫画的多话各自是平级目录，这条入口把它们收进系列目录
        mk("按漫画归类", lambda: self._manager_organize(win, listbox, status),
           parent=btns2).pack(side="left", padx=(0, 4))
        mk("补色", lambda: self._manager_colorize(win, listbox, status)).pack(side="left", padx=4)
        # 「参考(自动)」按钮与其背后的整套实现（彩页检测 / 参考排序 / 参考池清单）
        # 已整体删除：参考图方案放弃（会把人物发色强行同化），后端不再接收参考图。
        # v3.6.1+（B1）：补色入口旁启停开关，未勾选时点击补色给出提示
        self._mgr_cz_enable_var = tk.BooleanVar(
            value=bool(self.colorize_var.get()) if hasattr(self, "colorize_var") else True)
        tk.Checkbutton(btns, text="补色启用", variable=self._mgr_cz_enable_var,
                       font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE,
                       activebackground=COLOR_PANEL, activeforeground=COLOR_TEXT,
                       selectcolor=COLOR_INPUT, relief="flat", cursor="hand2"
                       ).pack(side="left", padx=4)
        # 三版本留存开关 + 体积提示：一本 200 页的书多占 0.8–1.2GB，而回收入口还没做，
        # 用户必须能一眼看到这笔成本、并且能关掉。
        self._mgr_kv_var = tk.BooleanVar(
            value=bool(self.keep_versions_var.get()) if hasattr(self, "keep_versions_var") else True)
        tk.Checkbutton(btns2, text="留存三版本", variable=self._mgr_kv_var,
                       font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE,
                       activebackground=COLOR_PANEL, activeforeground=COLOR_TEXT,
                       selectcolor=COLOR_INPUT, relief="flat", cursor="hand2"
                       ).pack(side="left", padx=(16, 0))
        self._mgr_kv_hint = tk.Label(btns2, text="", font=(FONT, 9),
                                     bg=COLOR_PANEL, fg=COLOR_MUTED)
        self._mgr_kv_hint.pack(side="left", padx=(2, 4))
        mk("关闭", win.destroy).pack(side="right", padx=4)
        body = tk.Frame(win, bg=COLOR_PANEL)
        body.pack(fill="both", expand=True, padx=10, pady=8)
        left = tk.Frame(body, bg=COLOR_PANEL)
        left.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(left, orient="vertical",
                           style="Thin.Vertical.TScrollbar")
        sb.pack(side="right", fill="y")
        listbox = tk.Listbox(left, font=(FONT, 10), bg=COLOR_INPUT, fg=COLOR_TEXT,
                             selectbackground=COLOR_PRIMARY, selectforeground="#ffffff",
                             yscrollcommand=sb.set, activestyle="none", exportselection=False)
        listbox.pack(side="left", fill="both", expand=True)
        sb.config(command=listbox.yview)
        right = tk.Frame(body, bg=COLOR_PANEL, width=360)
        right.pack(side="right", fill="y", padx=(10, 0))
        right.pack_propagate(False)
        thumb_label = tk.Label(right, text="选择漫画目录预览", bg=COLOR_INPUT,
                               fg=COLOR_SUBTLE, width=40, height=20)
        thumb_label.pack(fill="both", expand=True)
        info_label = tk.Label(right, text="", font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE,
                              justify="left", anchor="w", wraplength=340)
        info_label.pack(fill="x", pady=(6, 0))
        # 版本缓存回收入口：_versions 默认开启、一本几百 MB，必须给"看得见成本、
        # 点得到回收"的路径。竖排在信息区下面，不去挤本来就满的按钮行。
        self._mgr_info_label = info_label
        self._mgr_prune_btn = self._btn(right, "清理版本缓存", self._manager_prune_versions)
        self._mgr_prune_btn.pack(fill="x", pady=(6, 0))
        status = tk.Label(win, text="", font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE, anchor="w")
        status.pack(fill="x", padx=10, pady=(0, 8))
        listbox.bind("<<ListboxSelect>>",
                     lambda e: self._manager_on_select(e, listbox, thumb_label, info_label))
        listbox.bind("<Double-Button-1>", lambda e: self._manager_dbl_click(listbox))
        self._manager_scan(listbox, status)

    def _manager_pick_base(self):
        d = filedialog.askdirectory(title="选择漫画根目录", parent=self.root)
        if d:
            self._mgr_base = d

    def _manager_scan(self, listbox, status):
        """N7：扫描根目录下列出漫画目录"""
        base = getattr(self, "_mgr_base", os.path.expanduser("~"))
        listbox.delete(0, "end")
        entries, err = _manager_scan_entries(base)   # P3.5.1-4：scandir 单次扫描
        if err:
            status.configure(text=err)
            return
        for p in entries:
            listbox.insert("end", "%s | %s" % (_manager_list_title(p), p))
        self._manager_refresh_badges(listbox, status)
        status.configure(text="根目录：%s　共 %d 部漫画（隐藏/系统目录自动跳过）" % (base, len(entries)))

    def _manager_refresh_badges(self, listbox, status=None):
        """N7：刷新列表标题中的坏页徽标"""
        items = listbox.get(0, "end")
        if not items:
            return
        self._mgr_refreshing = True
        try:
            for i, it in enumerate(items):
                p = it.split(" | ")[-1]
                if not os.path.isdir(p):
                    continue
                title = _manager_list_title(p)
                new = "%s | %s" % (title, p)
                if it != new:
                    listbox.delete(i)
                    listbox.insert(i, new)
        finally:
            self._mgr_refreshing = False

    def _manager_on_select(self, event, listbox, thumb_label, info_label):
        """N7：列表选择 → 详情 + 缩略图"""
        if getattr(self, "_mgr_refreshing", False):
            return
        sel = listbox.curselection()
        if not sel:
            return
        p = listbox.get(sel[0]).split(" | ")[-1]
        if not os.path.isdir(p):
            return
        self._mgr_sel_path = p
        info_label.configure(text=_manager_manga_info(p))
        # 选中哪本就在开关旁边报哪本的体积代价（按当前页数 × 3 × 平均页大小估）
        try:
            _hint = self._mgr_kv_hint
            if self._mgr_kv_var.get():
                _hint.configure(text="将额外占用约 %s" % fmt_bytes(estimate_versions_bytes(p)))
            else:
                _hint.configure(text="已关闭，不留存中间版本")
        except Exception:
            pass
        img = _manager_first_image(p)
        if img:
            _manager_load_thumb(thumb_label, img)
        else:
            thumb_label.configure(text="无图片", image="")

    def _manager_dbl_click(self, listbox):
        """N7：双击大图预览"""
        sel = listbox.curselection()
        if not sel:
            return
        p = listbox.get(sel[0]).split(" | ")[-1]
        if not os.path.isdir(p):
            return
        img = _manager_first_image(p)
        if img:
            _manager_show_big(listbox.winfo_toplevel(), img)

    def _manager_mark_bad(self, win, listbox, status):
        """N7：标记坏页（写入 .badpages.json）"""
        sel = listbox.curselection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表选择漫画目录", parent=win)
            return
        p = listbox.get(sel[0]).split(" | ")[-1]
        if not os.path.isdir(p):
            return
        cur = sorted(_load_badpages(p))
        txt = simpledialog.askstring("标记坏页",
                                     "输入坏页页码（可逗号分隔，如 3,7,12）：\n当前已标记：%s" % (",".join(map(str, cur)) or "无"),
                                     parent=win)
        if txt is None:
            return
        pages = set()
        for part in txt.replace("，", ",").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                pages.add(int(part))
            except ValueError:
                messagebox.showwarning("提示", "页码必须为数字：%s" % part, parent=win)
                return
        if not pages:
            return
        newset = set(cur) | pages
        if not _save_badpages(p, newset):
            messagebox.showerror("错误", "坏页标记写入失败（目录可能只读）", parent=win)
            return
        self._manager_refresh_badges(listbox, status)
        status.configure(text="已标记坏页 %d 个 → %s" % (len(newset) - len(set(cur)), p))

    def _manager_unmark_bad(self, win, listbox, status):
        """N7：取消坏页标记"""
        sel = listbox.curselection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表选择漫画目录", parent=win)
            return
        p = listbox.get(sel[0]).split(" | ")[-1]
        cur = sorted(_load_badpages(p))
        if not cur:
            messagebox.showinfo("提示", "该目录没有已标记的坏页", parent=win)
            return
        txt = simpledialog.askstring("取消标记",
                                     "输入要取消的页码（可逗号分隔）：\n当前已标记：%s" % ",".join(map(str, cur)),
                                     parent=win)
        if txt is None:
            return
        pages = set()
        for part in txt.replace("，", ",").split(","):
            part = part.strip()
            if part:
                try:
                    pages.add(int(part))
                except ValueError:
                    continue
        if not pages:
            return
        _save_badpages(p, set(cur) - pages)
        self._manager_refresh_badges(listbox, status)
        status.configure(text="已取消标记 %d 个坏页 → %s" % (len(set(cur) & pages), p))

    def _manager_delete(self, win, listbox, status):
        """N8：批量删除（二次确认 + 回收站优先）"""
        sel = listbox.curselection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表选择漫画目录（Ctrl/Shift 可多选）", parent=win)
            return
        paths = [listbox.get(i).split(" | ")[-1] for i in sel if os.path.isdir(listbox.get(i).split(" | ")[-1])]
        if not paths:
            return
        names = "\n".join(os.path.basename(p.rstrip("/\\")) for p in paths)
        if not messagebox.askyesno("确认删除",
                                   "将删除以下 %d 个漫画目录（优先移入回收站，可恢复）：\n\n%s\n\n是否继续？" % (len(paths), names),
                                   parent=win):
            return
        ok, fail = _safe_delete_paths(paths, win)
        for p in ok:
            try:
                i = listbox.get(0, "end").index("%s | %s" % (_manager_list_title(p), p))
                listbox.delete(i)
            except ValueError:
                pass
        self._manager_refresh_badges(listbox, status)
        status.configure(text="删除完成：成功 %d，失败 %d" % (len(ok), len(fail)))

    def _manager_move(self, win, listbox, status):
        """N8：批量移动（二次确认）"""
        sel = listbox.curselection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表选择漫画目录", parent=win)
            return
        paths = [listbox.get(i).split(" | ")[-1] for i in sel if os.path.isdir(listbox.get(i).split(" | ")[-1])]
        if not paths:
            return
        dest = simpledialog.askstring("移动", "目标目录（绝对路径，需已存在）：", parent=win)
        if not dest or not dest.strip():
            return
        dest = dest.strip().strip('"')
        if not os.path.isdir(dest):
            messagebox.showwarning("提示", "目标目录不存在：%s" % dest, parent=win)
            return
        names = "\n".join(os.path.basename(p.rstrip("/\\")) for p in paths)
        if not messagebox.askyesno("确认移动",
                                   "将移动 %d 个漫画目录到：\n%s\n\n%s\n\n是否继续？" % (len(paths), dest, names),
                                   parent=win):
            return
        ok, fail = _manager_move_paths(paths, dest)
        for p in ok:
            try:
                i = listbox.get(0, "end").index("%s | %s" % (_manager_list_title(p), p))
                listbox.delete(i)
            except ValueError:
                pass
        self._manager_refresh_badges(listbox, status)
        if fail:
            status.configure(text="移动完成：成功 %d，失败 %d（%s）" % (
                len(ok), len(fail),
                "; ".join("%s(%s)" % (os.path.basename(a[0].rstrip("/\\")), a[1]) for a in fail[:3])))
        else:
            status.configure(text="移动完成：成功 %d，失败 0" % len(ok))

    def _manager_rename(self, win, listbox, status):
        """N8：重命名（二次确认）"""
        sel = listbox.curselection()
        if not sel or len(sel) != 1:
            messagebox.showinfo("提示", "请只选择一个漫画目录", parent=win)
            return
        p = listbox.get(sel[0]).split(" | ")[-1]
        if not os.path.isdir(p):
            return
        new_name = simpledialog.askstring("重命名", "新名称（不含扩展名）：",
                                          initialvalue=os.path.basename(p.rstrip("/\\")), parent=win)
        if new_name is None:
            return
        target, err = _manager_rename_path(p, new_name)
        if err:
            messagebox.showwarning("提示", err, parent=win)
            return
        if not messagebox.askyesno("确认重命名",
                                   "将重命名：\n%s\n→\n%s\n\n是否继续？" % (p, target), parent=win):
            return
        try:
            os.rename(p, target)
        except Exception as e:
            messagebox.showerror("错误", "重命名失败：%s" % e, parent=win)
            return
        # 旁边同名的包跟着改名，否则旧包会脱离目录（见 _rename_sibling_archives）
        arch_ok, arch_fail = _rename_sibling_archives(p, target)
        self._manager_scan(listbox, status)
        msg = "已重命名 → %s" % os.path.basename(target)
        if arch_ok:
            msg += "；同步改名 %d 个包" % len(arch_ok)
        if arch_fail:
            msg += "；%d 个包未能同步改名（%s）" % (
                len(arch_fail), "; ".join(os.path.basename(a[0]) for a in arch_fail[:2]))
        status.configure(text=msg)

    def _manager_dedup(self, win, listbox, status):
        """N8：查重（仅限「同一部漫画的副本之间」，见 _find_duplicates_by_size）"""
        sel = listbox.curselection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表选择漫画目录（可多选）", parent=win)
            return
        paths = [listbox.get(i).split(" | ")[-1] for i in sel
                 if os.path.isdir(listbox.get(i).split(" | ")[-1])]
        if len(paths) < 2:
            messagebox.showinfo("提示", "查重需至少选择 2 个漫画目录", parent=win)
            return
        groups = _find_duplicates_by_size(paths)
        if not groups:
            messagebox.showinfo(
                "查重",
                "未发现重复页。\n\n"
                "注意：只在「同一部漫画的副本」之间查重（目录名去掉 (2)/副本/-1 等后缀"
                "后相同，且页文件名重合过半）。不同漫画之间的同名页不会被当成重复——"
                "那样会误删正常页。", parent=win)
            return
        # 按「删哪本」聚合，确认框里才能看清代价。
        # 同一页可能被多对目录各判一次（A/B、A/C、B/C 三副本时会重复），
        # 不去重的话确认框里的页数会虚高，删除时还会对同一路径尝试删两次、
        # 第二次必然报失败，看起来像「删除出错了」。
        dup_files = []
        for _key, plist in groups.items():
            dup_files.extend(plist[1:])
        dup_files = list(dict.fromkeys(dup_files))
        per_dir = {}
        for p in dup_files:
            per_dir.setdefault(os.path.dirname(p), []).append(os.path.basename(p))
        lines = []
        for d, files in sorted(per_dir.items(), key=lambda kv: -len(kv[1])):
            lines.append("%s：%d 页可删（已另有完全相同副本）" % (os.path.basename(d), len(files)))
        lines.append("")
        lines.append("共 %d 个重复页，保留在各自对应的原目录中，多余副本移入回收站。"
                     % len(dup_files))
        lines.append("是否执行？（移入回收站，可恢复）")
        if not messagebox.askyesno("查重结果", "\n".join(lines[:60]), parent=win):
            return
        ok, fail = _safe_delete_paths(dup_files, win)
        status.configure(text="查重删除：成功 %d，失败 %d" % (len(ok), len(fail)))

    def _manager_cover(self, win, listbox, status):
        """N8：封面整理（复制首图/cover 为 cover.ext，不删除原文件）"""
        sel = listbox.curselection()
        paths = [listbox.get(i).split(" | ")[-1] for i in sel if os.path.isdir(listbox.get(i).split(" | ")[-1])]
        if not paths:
            paths = [listbox.get(i).split(" | ")[-1] for i in range(listbox.size())
                     if os.path.isdir(listbox.get(i).split(" | ")[-1])]
        if not paths:
            messagebox.showinfo("提示", "列表为空，无法整理封面", parent=win)
            return
        made, skip = 0, 0
        detail = []
        for d in paths:
            cover = _manager_find_cover(d)
            if not cover:
                continue
            ext = os.path.splitext(cover)[1].lower()
            target = os.path.join(d, "cover" + ext)
            if os.path.exists(target):
                skip += 1
                continue
            try:
                shutil.copy2(cover, target)
                made += 1
                detail.append("%s → cover%s" % (os.path.basename(cover), ext))
            except Exception:
                pass
        messagebox.showinfo("封面整理", "完成：新建封面 %d 个，跳过 %d 个（已有 cover）\n\n%s" % (
            made, skip, "\n".join(detail[:30])), parent=win)
        status.configure(text="封面整理：新建 %d，跳过 %d" % (made, skip))
    def _manager_prune_versions(self):
        """清理选中目录的 _versions 中间版本缓存（先预演体积，再确认执行）。

        为什么放在管理窗口：_versions 是默认开启的，一本 200 页约 0.8–1.2GB，
        磁盘吃满时的表现是「下载莫名中止」，用户联想不到是版本缓存。
        清理只删 `_versions/`——主目录的成品页一个字节都不动（html_reader 里
        有专门的"主目录名单+字节不变"约束与测试）。
        """
        path = getattr(self, "_mgr_sel_path", "") or ""
        if not path or not os.path.isdir(path):
            messagebox.showinfo("清理版本缓存", "请先在列表里选择一本漫画", parent=self.root)
            return
        try:
            import html_reader as _hr
        except Exception as e:
            messagebox.showerror("清理版本缓存", "html_reader 模块缺失：%s" % e, parent=self.root)
            return
        try:
            dry = _hr.prune_versions(path, dry_run=True)
        except Exception as e:
            messagebox.showerror("清理版本缓存", "统计失败：%s" % e, parent=self.root)
            return
        if not (dry.get("removed_files") or dry.get("removed_other")):
            messagebox.showinfo(
                "清理版本缓存",
                "该目录没有可清理的版本缓存。\n（_versions 不存在或已经是空的）",
                parent=self.root)
            return
        if not messagebox.askyesno(
                "清理版本缓存",
                "目录：%s\n\n将删除：\n  %d 页中间版本副本\n  共 %s\n\n"
                "主目录里的成品页不会被改动；清理后 HTML 只会剩最终版（单版本）。\n继续？"
                % (os.path.basename(path.rstrip("/\\")),
                   int(dry.get("removed_files") or 0),
                   fmt_bytes(dry.get("removed_bytes") or 0)), parent=self.root):
            return
        rep = _hr.prune_versions(path)
        if not rep.get("ok"):
            messagebox.showerror("清理版本缓存", "清理失败：%s" % (rep.get("error") or "未知错误"),
                                 parent=self.root)
            return
        messagebox.showinfo(
            "清理版本缓存",
            "已释放 %s（%d 页）。\n主目录成品未改动。" % (
                fmt_bytes(rep.get("removed_bytes") or 0),
                int(rep.get("removed_files") or 0)), parent=self.root)
        # 重新算一遍信息区的体积提示，别让用户看到过期的数字
        try:
            self._mgr_info_label.configure(text=_manager_manga_info(path))
        except Exception:
            pass

    def _manager_organize(self, win, listbox, status):
        """按漫画系列归类：<根目录>/<章节> → <根目录>/<系列>/<章节>。

        必须「先预览、后执行」：这套规则是**从目录名猜结构**，猜错就是把整棵
        目录树挪走（虽然写了撤销清单，但用户第一反应是「我的文件呢」）。
        所以预览里逐条列出 源→目标，冲突标红，点了确认才动文件。

        实现见 library_organize.py（纯文件操作，可脱离界面单测）。
        撤销记录写在该根目录的 _organize_undo.json，按批次保存。
        """
        try:
            import library_organize as org
        except Exception as e:
            messagebox.showerror("按漫画归类", "归类模块缺失：%s" % e, parent=win)
            return
        base = getattr(self, "_mgr_base", "") or ""
        if not base or not os.path.isdir(base):
            messagebox.showinfo("提示", "请先用「根目录」选择漫画根目录", parent=win)
            return
        try:
            rows = org.plan(base)
        except Exception as e:
            messagebox.showerror("按漫画归类", "扫描失败：%s" % e, parent=win)
            return
        if not rows:
            messagebox.showinfo(
                "按漫画归类",
                "根目录下没有可归类的章节目录。\n\n"
                "规则：目录名里带「第12话 / 第3卷 / Ch.12 / Vol.3 / (12) / [12] / - 12」\n"
                "这类章节标记时，去掉标记后的名字当作系列名；\n"
                "剥不出名字的目录保持原位，不会被移动。", parent=win)
            return

        pw = tk.Toplevel(win)
        pw.title("按漫画归类 · 迁移预览")
        pw.configure(bg=COLOR_PANEL)
        self._fit_dialog(pw, 900, 560, 640, 400, center_on=win)
        pw.transient(win)
        tk.Label(pw, text="根目录：%s" % base, font=(FONT, 9), bg=COLOR_PANEL,
                 fg=COLOR_SUBTLE, anchor="w").pack(fill="x", padx=12, pady=(10, 2))
        tk.Label(pw, text="迁移预览（确认前不会改动任何文件）　红色=目标已存在，执行时自动加序号",
                 font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_TEXT, anchor="w"
                 ).pack(fill="x", padx=12, pady=(0, 6))
        body = tk.Frame(pw, bg=COLOR_PANEL)
        body.pack(fill="both", expand=True, padx=12)
        sb = ttk.Scrollbar(body, orient="vertical", style="Thin.Vertical.TScrollbar")
        sb.pack(side="right", fill="y")
        lst = tk.Listbox(body, font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                         selectbackground=COLOR_PRIMARY, selectforeground="#ffffff",
                         yscrollcommand=sb.set, activestyle="none")
        lst.pack(side="left", fill="both", expand=True)
        sb.config(command=lst.yview)
        for r in rows:
            lst.insert("end", org.format_row(r))
            if r.get("conflict") or r.get("blocked"):
                lst.itemconfig("end", foreground=COLOR_ERROR)
        n_bad = sum(1 for r in rows if r.get("conflict") or r.get("blocked"))
        # 撤销入口和预览同屏：用户看到「上次往哪挪了」时就在找撤销按钮，
        # 放到别处等于没有（点了找不到就会认为归档不可逆）。
        last = org.last_batch(base) or {}
        undo_hint = ""
        if last.get("moves"):
            undo_hint = "　上次整理：%s，%d 条（可撤销）" % (
                last.get("time") or "未知时间", len(last["moves"]))
        tk.Label(pw, text="%d 条待迁移，%d 条冲突。%s" % (len(rows), n_bad, undo_hint),
                 font=(FONT, 9), bg=COLOR_PANEL, fg=COLOR_SUBTLE, anchor="w"
                 ).pack(fill="x", padx=12, pady=(6, 0))
        bar = tk.Frame(pw, bg=COLOR_PANEL)
        bar.pack(fill="x", padx=12, pady=8)

        def do_undo():
            if not (org.last_batch(base) or {}).get("moves"):
                messagebox.showinfo("撤销整理", "没有可撤销的整理记录", parent=pw)
                return
            if not messagebox.askyesno("撤销整理",
                                       "把最近一次归类的目录搬回原位？（不覆盖已有目录）",
                                       parent=pw):
                return
            restored, failed = org.undo(base)
            lines = ["已恢复 %d 条" % len(restored)]
            if failed:
                lines.append("失败 %d 条（需手工搬回）：" % len(failed))
                lines.extend("  %s：%s" % (os.path.basename(str(p)), why)
                             for p, why in failed[:10])
            messagebox.showinfo("撤销整理", "\n".join(lines), parent=pw)
            pw.destroy()
            self._manager_scan(listbox, status)
            status.configure(text="撤销整理：恢复 %d 条，失败 %d 条"
                             % (len(restored), len(failed)))

        def do_apply():
            if not messagebox.askyesno(
                    "执行归类",
                    "按预览把 %d 个目录移动到对应系列目录下？\n\n"
                    "迁移记录会写入根目录的 _organize_undo.json，"
                    "之后可用「撤销上次整理」还原。" % len(rows), parent=pw):
                return
            moves, failed, skipped = org.apply_plan(rows, base)
            lines = ["已迁移 %d 条" % len(moves)]
            if skipped:
                lines.append("跳过 %d 条" % len(skipped))
            if failed:
                lines.append("失败 %d 条：" % len(failed))
                lines.extend("  %s：%s" % (os.path.basename(str(p)), why)
                             for p, why in failed[:10])
            lines.append("")
            lines.append("要还原：重新打开本窗口 →「撤销上次整理」")
            messagebox.showinfo("按漫画归类", "\n".join(lines), parent=pw)
            pw.destroy()
            self._manager_scan(listbox, status)
            status.configure(text="按漫画归类：迁移 %d，失败 %d，跳过 %d"
                             % (len(moves), len(failed), len(skipped)))

        self._btn(bar, "关闭", pw.destroy).pack(side="right", padx=4)
        self._btn(bar, "撤销上次整理", do_undo).pack(side="right", padx=4)
        self._btn(bar, "执行迁移", do_apply).pack(side="right", padx=4)

    def _manager_colorize(self, win, listbox, status):
        """对选中（无选中则全部）漫画目录批量补色。

        与主界面「开始」走完全同一条链路：_build_colorize_cmd + _run_colorize_job
        + 统一启停。历史上这里是另一套 ps1 实现，而它依赖的
        pipeline/colorize_batch.ps1 在本机从未存在——点进来只会弹「补色脚本不存在」。
        """
        sel = listbox.curselection()
        paths = [listbox.get(i).split(" | ")[-1] for i in sel if os.path.isdir(listbox.get(i).split(" | ")[-1])]
        if not paths:
            # 没选中就默认「全部」在这里代价极高：点一下就是几百页 GPU 推理，
            # 而且中途取消很麻烦。必须显式确认。
            total_dirs = [listbox.get(i).split(" | ")[-1] for i in range(listbox.size())
                          if os.path.isdir(listbox.get(i).split(" | ")[-1])]
            if not total_dirs:
                messagebox.showinfo("提示", "列表为空，无法补色", parent=win)
                return
            if not messagebox.askyesno(
                    "未选择目录",
                    "你没有选中任何漫画，是否对列表中全部 %d 部补色？\n\n"
                    "这会启动一次很长的 GPU 任务，建议先选中要处理的那几部。" % len(total_dirs),
                    parent=win):
                return
            paths = total_dirs
        if getattr(self, "_mgr_cz_alive", False):
            messagebox.showinfo("提示", "已有补色任务进行中，请等待完成", parent=win)
            return
        # B1：管理窗口补色启停开关拦截
        if not getattr(self, "_mgr_cz_enable_var", None) or not self._mgr_cz_enable_var.get():
            messagebox.showinfo("提示", "补色功能已停用（管理窗口「补色启用」未勾选）", parent=win)
            return
        # 只校验这条链路真正需要的东西，不再要求 ps1 / conda python
        if not os.path.isfile(COLORIZE_BATCH_PY):
            messagebox.showwarning("补色设置", "批量补色脚本不存在：%s" % COLORIZE_BATCH_PY, parent=win)
            return
        if not os.path.isfile(COMFY_PYTHON_EXE):
            messagebox.showwarning("补色设置", "ComfyUI Python 不存在：%s" % COMFY_PYTHON_EXE, parent=win)
            return
        # 先体检再上 GPU：源图问题（低分辨率/跨页/读不出）在两小时后才发现，
        # 返工成本远高于这几秒。用户可以选择继续。
        try:
            if not self._preflight_paths(paths, parent=win):
                return
        except Exception:
            pass
        try:
            steps = int(self.colorize_steps_var.get() or MANGANINJA_DEFAULT_STEPS)
        except Exception:
            steps = 20
        try:
            seed = int(self.colorize_seed_var.get() or 0)
        except Exception:
            seed = 0
        style = "realistic" if self.colorize_realistic_var.get() else "manga"
        r_preset = self.colorize_realistic_preset_var.get()
        resolution = self.colorize_res_var.get().strip() or COLORIZE_RES_DEFAULT
        up_mode, up_factor = _upscale_args(self.colorize_upscale_var.get())
        auto_close = bool(self.colorize_auto_shutdown_var.get())
        pipeline_v2 = bool(self.pipeline_v2_var.get())

        name = os.path.basename(paths[0].rstrip("/\\")) if len(paths) == 1 else "%d 部" % len(paths)
        czwin = tk.Toplevel(win)
        czwin.title("一键补色 - " + name)
        czwin.configure(bg=COLOR_PANEL)
        self._fit_dialog(czwin, 580, 300, center_on=win, resizable=(False, False))
        czwin.transient(win)
        # 进度窗版式：标题行（第几部/阶段+计数+百分比）→ 进度条 → 最近日志。
        # 旧版只有一个 label，把所有输出堆在一行里反复覆盖，既没有进度条也没有
        # ETA，200 页的任务跑起来完全是一个黑盒。
        _head = tk.Label(czwin, text="准备中…", font=(FONT, 10, "bold"),
                         bg=COLOR_PANEL, fg=COLOR_TEXT, anchor="w")
        _head.pack(fill="x", padx=16, pady=(14, 4))
        try:
            _pb = ttk.Progressbar(czwin, mode="determinate", maximum=100, value=0)
        except Exception:
            _pb = None
        if _pb is not None:
            _pb.pack(fill="x", padx=16, pady=(0, 6))
        _sub = tk.Label(czwin, text="", font=(FONT, 9), bg=COLOR_PANEL,
                        fg=COLOR_SUBTLE, anchor="w")
        _sub.pack(fill="x", padx=16, pady=(0, 6))
        lab = tk.Label(czwin, text="准备中…", font=(FONT, 9), bg=COLOR_PANEL,
                       fg=COLOR_TEXT, justify="left", anchor="nw", wraplength=540)
        lab.pack(fill="both", expand=True, padx=16, pady=(0, 4))
        _btn_bar = tk.Frame(czwin, bg=COLOR_PANEL)
        _btn_bar.pack(anchor="e", padx=16, pady=(0, 10))
        self._mgr_cz_stop = threading.Event()
        _cancel_btn = tk.Button(_btn_bar, text="取消补色", font=(FONT, 9), bg=COLOR_INPUT,
                                fg=COLOR_WARN, activebackground=COLOR_BORDER,
                                activeforeground=COLOR_TEXT, relief="flat",
                                cursor="hand2", padx=10, pady=2)
        _cancel_btn.pack(side="left", padx=(0, 8))
        # 补色运行中也能打开输出目录
        def _open_out():
            d = getattr(self, "_mgr_last_outdir", "") or paths[0]
            print(f"[DEBUG] 打开目录: {d}")
            if d and os.path.isdir(d):
                try:
                    import subprocess
                    subprocess.Popen(["explorer.exe", d])
                except Exception as e:
                    messagebox.showwarning("提示", f"无法打开目录：{e}", parent=czwin)
            else:
                messagebox.showinfo("提示", f"输出目录不存在: {d}", parent=czwin)
        tk.Button(_btn_bar, text="打开输出目录", font=(FONT, 9), bg=COLOR_INPUT,
                  fg=COLOR_TEXT, activebackground=COLOR_BORDER, activeforeground=COLOR_TEXT,
                  relief="flat", cursor="hand2", command=_open_out, padx=10, pady=2
                  ).pack(side="left", padx=(0, 8))
        tk.Button(_btn_bar, text="关闭", font=(FONT, 9), bg=COLOR_INPUT, fg=COLOR_TEXT,
                  activebackground=COLOR_BORDER, activeforeground=COLOR_TEXT,
                  relief="flat", cursor="hand2", command=czwin.destroy, padx=10, pady=2
                  ).pack(side="left")
        q = queue.Queue()
        self._mgr_cz_alive = True

        def _request_cancel():
            self._mgr_cz_stop.set()
            _cancel_btn.configure(state="disabled", text="正在取消…")
            lab.configure(text="正在取消，等待当前页结束…", fg=COLOR_WARN)

        _cancel_btn.configure(command=_request_cancel)

        def _on_close():
            # 关窗不等于任务结束：保持 alive 标记直到 worker 真正退出（否则又变成
            # 「一边在跑 GPU，一边允许再点一次补色」），但必须把停止信号发出去，
            # 并且在 worker 退出时清标记——旧实现只在 done 消息里清，窗口一关就
            # 永远收不到，补色按钮从此失效。
            self._mgr_cz_stop.set()
            czwin.destroy()

        czwin.protocol("WM_DELETE_WINDOW", _on_close)

        # 最近 6 行日志：只留一个 label 又不停覆盖的话，用户看不到任何历史，
        # 一行报错闪过去就再没机会看见。
        _recent = []

        def _poll():
            try:
                while True:
                    item = q.get_nowait()
                    if item[0] == "done":
                        _, ok_cnt, fail_cnt, el = item
                        if _pb is not None:
                            _pb.configure(value=100)
                        if fail_cnt == 0:
                            _head.configure(text="补色完成：成功 %d 张，耗时 %.1f 秒" % (ok_cnt, el),
                                            fg=COLOR_SUCCESS)
                        else:
                            _head.configure(text="补色完成：成功 %d 张，失败 %d 部，耗时 %.1f 秒（失败项见日志）" % (
                                ok_cnt, fail_cnt, el), fg=COLOR_WARN)
                        self._mgr_cz_alive = False
                        return
                    if item[0] == "head":
                        _head.configure(text=item[1], fg=COLOR_TEXT)
                    elif item[0] == "sub":
                        _sub.configure(text=item[1])
                    elif item[0] == "progress":
                        if _pb is not None:
                            try:
                                _pb.configure(value=max(0.0, min(100.0, float(item[1]))))
                            except Exception:
                                pass
                    elif item[0] == "text":
                        _recent.append(item[1])
                        del _recent[:-6]
                        lab.configure(text="\n".join(_recent), fg=COLOR_TEXT)
            except queue.Empty:
                pass
            except Exception:
                # 窗口已销毁时 lab.configure 会抛 TclError；继续排下一轮没有意义
                return
            # 必须确认窗口还活着再排下一轮：用户中点「关闭」后 czwin 已销毁，
            # after() 会抛 TclError（invalid command name），一路冒到全局错误钩子，
            # 弹一个「发生错误」——任务其实正常在跑，用户只会以为程序崩了。
            try:
                if not czwin.winfo_exists():
                    return
                czwin.after(200, _poll)
            except tk.TclError:
                return

        # 留存开关在**主线程**读一次：worker 里读 Tk 变量既非线程安全，也会让
        # 「任务跑到一半用户改勾选」污染同批参数（与 cz_cfg 快照同一套规矩）
        try:
            _keep_v = bool(self._mgr_kv_var.get())
        except Exception:
            _keep_v = True
        threading.Thread(target=self._manager_colorize_worker,
                         args=(paths, q, steps, seed, style, resolution,
                               up_mode, up_factor, auto_close, r_preset,
                               self._mgr_cz_stop, _keep_v),
                         daemon=True).start()
        czwin.after(200, _poll)

    def _manager_colorize_worker(self, paths, q, steps, seed, style, resolution,
                                 up_mode, up_factor, auto_close, r_preset="",
                                 stop_evt=None, keep_versions=True):
        """后台线程：逐个目录跑 batch_colorize.py，进度推到进度窗。

        这里不再自行做彩页检测/参考池选择：跳过已上色页由后端 --skip-color 负责
        （按文件指纹判断，比"看起来是彩色的"更可靠）。
        """
        t0 = time.time()
        try:
            return self._manager_colorize_run(paths, q, steps, seed, style, resolution,
                                              up_mode, up_factor, auto_close, r_preset,
                                              stop_evt, t0, keep_versions)
        finally:
            self._mgr_cz_alive = False

    def _manager_colorize_run(self, paths, q, steps, seed, style, resolution,
                              up_mode, up_factor, auto_close, r_preset,
                              stop_evt, t0, keep_versions=True):
        try:
            import core
            q.put(("text", "启动 ComfyUI…"))
            core.ensure_comfyui()
        except Exception as e:
            q.put(("text", "ComfyUI 启动失败：%s" % e))
            q.put(("done", 0, len(paths), time.time() - t0))
            return
        # 这两个计数器必须在这里初始化：函数体里有 `ok_pages +=` / `fail_dirs +=`，
        # 少了初始化会在**第一个目录跑完**时抛 UnboundLocalError，worker 线程直接
        # 死掉且永远发不出 done 消息——进度窗停在「[1/N]」不动，GPU 其实白跑，
        # 用户只会以为卡死。
        ok_pages = 0
        fail_dirs = 0
        # 总进度 = 目录进度 + 目录内阶段进度。后端每个阶段各自发 done/total
        # （上色→转写实→超分），不折算的话进度条会在每个阶段开头跳回 0。
        _n_dirs = max(1, len(paths))
        _n_stages = 1 + (1 if style == "realistic" else 0) + (1 if up_mode else 0)
        _stage_pos = {"color": 0, "real": 1, "up": 2}

        def _mk_cb(i_dir):
            def _cb(s):
                pg = _parse_cz_progress(s)
                if pg:
                    st, done, tot, eta = pg
                    within = (_stage_pos.get(st, 0) +
                              (done / float(tot) if tot else 0.0)) / _n_stages
                    frac = ((i_dir - 1) + within) / float(_n_dirs)
                    q.put(("progress", frac * 100.0))
                    q.put(("sub", _cz_progress_text(st, done, tot, eta)))
                    return
                q.put(("text", "  " + s))
            return _cb

        for i, p in enumerate(paths, 1):
            base = os.path.basename(p.rstrip("/\\"))
            q.put(("head", "[%d/%d] %s" % (i, len(paths), base)))
            q.put(("progress", (i - 1) * 100.0 / _n_dirs))
            cmd = _build_colorize_cmd(p, style=style, steps=steps, seed=seed,
                                      up_mode=up_mode, up_factor=up_factor,
                                      resolution=resolution,
                                      realistic_preset=r_preset,
                                      keep_versions=keep_versions,
                                      pipeline_v2=pipeline_v2)
            r = _run_colorize_job(
                cmd, on_line=_mk_cb(i),
                should_stop=(stop_evt.is_set if stop_evt is not None else None),
                # 管理窗口的取消同样是用户对自己刚提交的任务点的，必须真停
                purge=True)
            if r.get("cancelled"):
                q.put(("text", "已取消：本目录剩余页未处理（已完成页保留，重跑会跳过）"))
                break
            # 已完成页数无论本目录最终算成功还是失败都要累加：部分成功的目录
            # 被记成「失败」时，那些真正跑完的页不能一起从统计里消失。
            ok_pages += int(r.get("ok_pages") or 0)
            if r["rc"] == 0 and not r["fail_pages"]:
                q.put(("text", "→ %s：成功 %d 张，%.0f 秒" % (base, r["ok_pages"], r["elapsed"])))
                # 图片是就地覆盖的，旁边的 .cbz/.pdf/.html 不会自己更新。
                # 主界面流程知道用户选的格式会主动重打；这里面对的是历史目录，
                # 只能「已存在哪个就刷新哪个」，否则补完色打开 CBZ 还是黑白页。
                for tp, tok, twhy in _rebuild_existing_archives(p):
                    q.put(("text", "   打包已刷新：%s%s" % (
                        os.path.basename(tp), "" if tok else "（失败：%s）" % twhy)))
            else:
                fail_dirs += 1
                why = ("超时" if r["timed_out"]
                       else (r["errors"][-1] if r["errors"] else "退出码 %s" % r["rc"]))
                q.put(("text", "→ %s：失败（%s）" % (base, why)))
        # 整批结束才决定 ComfyUI 去留（与主界面同一套决策）
        _finish_comfyui_lifecycle(auto_close)
        q.put(("progress", 100.0))
        q.put(("sub", "已完成"))
        q.put(("done", ok_pages, fail_dirs, time.time() - t0))


def _install_error_hook():
    """全局异常兜底：未捕获异常写 error.log（exe/源码同目录），弹友好提示。
    tkinter 回调异常默认会弹裸 traceback 对话框，这里改为可追溯的日志。"""
    import traceback

    log_path = os.path.join(config_dir(), "error.log")   # P1-7：日志迁到 %APPDATA%
    # v3.6.1+（C5-2）：写前按大小轮转，避免 error.log 无限膨胀
    rotate_log_file(log_path)

    def _hook(exc_type, exc_value, tb):
        lines = traceback.format_exception(exc_type, exc_value, tb)
        try:
            rotate_log_file(log_path)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] " + "".join(lines))
        except Exception:
            pass
        try:
            messagebox.showerror(
                "发生错误",
                "程序遇到未处理的错误，详细信息已记录到：\n" + log_path)
        except Exception:
            pass

    sys.excepthook = _hook
    try:
        tk.Tk.report_callback_exception = _hook
    except Exception:
        pass
    return log_path


def _raises(fn):
    """P3.5.1-15：自检辅助——fn 抛异常返回 True"""
    try:
        fn()
        return False
    except Exception:
        return True


def _self_test(purge_comfy=False):
    """无 GUI 核心逻辑自检（--self-test）：纯函数断言，不联网不开窗（P2-28）。

    purge_comfy：默认 False——自检**不得**有任何破坏性副作用。唯一的破坏性动作
    是清 ComfyUI 队列（`/interrupt` 会打断机器上此刻正在跑的任务，不论提交者），
    要清理必须显式给 --purge-comfy 且队列空闲，见 _selftest_purge_allowed()。
    """
    import tempfile
    import shutil as _sh
    import inspect
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    def _core_has_clear_queue():
        """取消时必须**能**清 ComfyUI 队列（core.clear_comfy_queue），见 _purge_comfy。

        只验证「能力在」：真正要不要清由 _run_colorize_job(purge=...) 决定，默认不做。
        只 import 不调用：自检不联网、不碰正在跑的任务。
        """
        try:
            import core as _c
            return callable(getattr(_c, "clear_comfy_queue", None))
        except Exception:
            return False

    # sanitize_dirname：非法字符全部替换、超长截断
    check("sanitize_dirname", sanitize_dirname('a/b\\c:d*e?f"g<h>i|') == "a_b_c_d_e_f_g_h_i_")
    check("sanitize_dirname(截断)", len(sanitize_dirname("x" * 300)) == 120)
    check("sanitize_dirname(保留名)",
          sanitize_dirname("con") == "_con" and sanitize_dirname("AUX.txt") == "_AUX.txt"
          and sanitize_dirname("com1") == "_com1" and sanitize_dirname("console") == "console")

    # clean_title：实体解码 + 去站点后缀
    check("clean_title", clean_title("测试漫画 &amp; 番外 - Small color") == "测试漫画 & 番外")

    # extract_comic_name_from_html：og:title / <title> 提取
    html_og = '<meta property="og:title" content="测试漫画123" />'
    check("extract(og:title)", extract_comic_name_from_html("http://x/1.html", html_og) == "测试漫画123")
    html_t = "<html><head><title>  标题A - Small color</title></head></html>"
    check("extract(title)", extract_comic_name_from_html("http://x/2.html", html_t) == "标题A")

    # RateLimiter：不限速立即放行；限速不抛异常
    t0 = time.time()
    RateLimiter(0).wait(1024 * 1024)
    check("RateLimiter(0)", time.time() - t0 < 0.5)
    RateLimiter(100).wait(1024)   # 只验证不抛，不验证实际等待
    check("RateLimiter(限速)", True)

    # 配置读写回环：save_settings 是带 BOM 写的，load_settings 必须用 utf-8-sig 读。
    # 这一条曾经是致命的——用 utf-8 读会让每次启动都读不回配置（异常被吞掉），
    # 用户会以为「软件不记设置」，而且每次启动还多一个 .corrupt 备份文件。
    _tmp_dir = tempfile.mkdtemp(prefix="comic_cfg_")
    _real_sp = settings_path
    try:
        _cfg_p = os.path.join(_tmp_dir, "settings.json")
        globals()["settings_path"] = lambda: _cfg_p
        save_settings({"url": "https://example.com/x", "pack_format": "PDF",
                       "llm_key": "sk-test-123"})
        _back = load_settings()
        check("settings_bom_roundtrip",
              _back.get("url") == "https://example.com/x"
              and _back.get("pack_format") == "PDF",
              str(_back.get("url"))[:30])
        # 落盘必须是密文，且读回来能还原明文
        with open(_cfg_p, "r", encoding="utf-8-sig") as _f:
            _raw = _f.read()
        check("settings_key_encrypted",
              "sk-test-123" not in _raw
              and _dpapi_unprotect(_back.get("llm_key", "")) == "sk-test-123")
        # 坏配置只备份一次，且最多留 3 份（旧实现每次启动都堆一份）
        with open(_cfg_p, "w", encoding="utf-8") as _f:
            _f.write("{broken")
        for _ in range(5):
            check_load = load_settings()
        _corrupt = [f for f in os.listdir(_tmp_dir) if ".corrupt-" in f]
        check("corrupt_backup_capped", len(_corrupt) <= 3, "%d 份" % len(_corrupt))

        # 翻译缓存超上限时仍必须写盘。cache 由 json.load 得来是普通 dict，
        # 旧实现用 popitem(last=False) 淘汰最旧（dict.popitem 不收关键字参数）→
        # TypeError 被 except 吞掉 → 一旦超过上限缓存**永远存不下来**，且 dirty
        # 标志不复位，每次收尾都重试重失败，日译中等于没有缓存（白烧额度）。
        _real_tcp = translate_cache_path
        try:
            _tcp = os.path.join(_tmp_dir, "translate_cache.json")
            globals()["translate_cache_path"] = lambda: _tcp
            globals()["_translate_cache"] = {
                ("漫画%d" % i): ("译名%d" % i) for i in range(TRANSLATE_CACHE_MAX + 5)}
            globals()["_translate_cache_dirty"] = True
            save_translate_cache()
            _saved = {}
            if os.path.isfile(_tcp):
                with open(_tcp, "r", encoding="utf-8") as _f:
                    _saved = json.load(_f)
            check("translate_cache 超上限仍落盘",
                  len(_saved) == TRANSLATE_CACHE_MAX
                  and globals()["_translate_cache_dirty"] is False,
                  "saved=%d dirty=%s" % (len(_saved),
                                         globals()["_translate_cache_dirty"]))
        finally:
            globals()["translate_cache_path"] = _real_tcp
            globals()["_translate_cache"] = None
            globals()["_translate_cache_dirty"] = False
    finally:
        globals()["settings_path"] = _real_sp
        _sh.rmtree(_tmp_dir, ignore_errors=True)

    # 空页 vs 拉取失败：必须区分。旧实现把「重试全失败」也报成空页，断网时会
    # 连续 3 页判成漫画完结并照写 .done，缺失页永久丢。
    class _FakeResp:
        def __init__(self, content):
            self.content = content
            self.text = content.decode("utf-8", "replace")   # cfg 分支读 .text
        def raise_for_status(self):
            pass

    class _EmptySess:
        def post(self, *a, **k):
            return _FakeResp(b"0")

    class _DownSess:
        def post(self, *a, **k):
            raise RuntimeError("network down")

    _e = fetch_page_image(_EmptySess(), "http://x/api", "p", 1, retries=1)
    check("fetch_empty_is_empty", _e == (None, None, True), str(_e))
    try:
        fetch_page_image(_DownSess(), "http://x/api", "p", 1, retries=1)
        _raised = False
    except RuntimeError:
        _raised = True
    check("fetch_fail_raises", _raised, "请求全失败必须抛，不能当空页")

    # 备选接口轮换必须真的推进：`_fallback_idx += 1` 漏写 global 时会抛
    # UnboundLocalError（且有一处在 except 分支里不被捕获），轮换等于从未生效，
    # 主接口静默返回 0 时整本会被误判成空/页尾。
    _real_fb = list(_FALLBACK_APIS)
    _real_idx = globals().get("_fallback_idx", 0)
    try:
        _FALLBACK_APIS[:] = ["http://fb1/x.php", "http://fb2/x.php"]
        globals()["_fallback_idx"] = 0
        _fb_out = fetch_page_image(_EmptySess(), "http://fb1/x.php", "p", 1, retries=2)
        check("fetch_fallback_rotates",
              globals()["_fallback_idx"] > 0 and _fb_out == (None, None, True),
              "idx=%s out=%s" % (globals()["_fallback_idx"], _fb_out))
        globals()["_fallback_idx"] = 0
        _fb_cfg = {"post_body_format": "{prefix}{page}",
                   "fallback_apis": ["http://fb1/x.php", "http://fb2/x.php"],
                   "need_content_type": True, "refresh_strategy": "none",
                   "domain": ["fb.example"]}
        _fb_out2 = fetch_page_image_cfg(_fb_cfg, _EmptySess(), "http://fb1/x.php", "p",
                                        1, retries=2)
        check("fetch_cfg_fallback_rotates",
              globals()["_fallback_idx"] > 0 and _fb_out2 == (None, None, True),
              "idx=%s out=%s" % (globals()["_fallback_idx"], _fb_out2))
    finally:
        _FALLBACK_APIS[:] = _real_fb
        globals()["_fallback_idx"] = _real_idx

    # 补色子进程的取消：should_stop 置位后必须在秒级终止，而不是等整本跑完。
    # 这里绝不顺手清 ComfyUI 队列：自检没有向 ComfyUI 提交任何任务，而 /interrupt
    # 打断的是机器上此刻正在跑的那个任务（实测把同时在跑的出图实验整页打掉过）。
    # 需要清理得显式给 --purge-comfy，且队列必须空闲（_selftest_purge_allowed）。
    _t_stop = {"t": time.time()}
    _selftest_purge = _selftest_purge_allowed(bool(purge_comfy))
    _jr = _run_colorize_job(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        should_stop=lambda: time.time() - _t_stop["t"] > 1.2,
        purge=_selftest_purge)
    check("colorize_job_cancel", bool(_jr.get("cancelled")) and _jr["elapsed"] < 8,
          "elapsed=%.1fs" % _jr["elapsed"])

    # 自检不许有破坏性副作用：purge 默认必须是 False，且自检这条调用必须走
    # _selftest_purge（= 只有 --purge-comfy 且队列空闲才为 True）。这条用签名 +
    # 源码静态锁死，因为它出事时的表现是「别人的 GPU 任务被静默打断」，
    # 在本机自检里根本看不出来。
    try:
        _sig_purge = inspect.signature(_run_colorize_job).parameters.get("purge")
        _src_self = inspect.getsource(_self_test)
        check("自检默认不清 ComfyUI 队列",
              _sig_purge is not None and _sig_purge.default is False
              and "purge=_selftest_purge" in _src_self,
              "default=%r wired=%s" % (
                  None if _sig_purge is None else _sig_purge.default,
                  "purge=_selftest_purge" in _src_self))
    except Exception as _e_pg:
        check("自检默认不清 ComfyUI 队列", False, str(_e_pg))

    # make_cbz + count_done_pages：临时目录造最小图片
    tmp = tempfile.mkdtemp(prefix="comic_selftest_")
    try:
        for n in ("0001.png", "0002.png", "0003.jpg", "cover.png", "bad.txt"):
            data = b"\x89PNG\r\n\x1a\n" + b"0" * 8 if n.endswith(".png") else b"xxxx"
            with open(os.path.join(tmp, n), "wb") as f:
                f.write(data)
        n_pages = count_done_pages(tmp)
        cbz = make_cbz(tmp, os.path.join(tmp, "t.cbz"))
        check("count_done_pages", n_pages == 3, f"got {n_pages}")
        check("make_cbz", bool(cbz) and os.path.isfile(cbz))
    finally:
        _sh.rmtree(tmp, ignore_errors=True)

    # 打包格式：HTML 的图片路径必须相对 html 所在目录（曾经写成裸文件名 → 满屏破图）
    #            PDF 必须能成功写出且不夹带未关闭的句柄
    root = tempfile.mkdtemp(prefix="comic_pack_")
    try:
        sub = os.path.join(root, "某漫画")
        os.makedirs(sub)
        for i in (1, 2):
            Image.new("RGB", (40, 60), (200, 30, 30)).save(
                os.path.join(sub, "%04d.png" % i))
        hp = make_html(sub, os.path.join(root, "某漫画.html"))
        body = ""
        if hp and os.path.isfile(hp):
            with open(hp, encoding="utf-8") as f:
                body = f.read()
        # make_html 现为「三版本阅读器」（html_reader.py）：整页 base64 内嵌在
        # BOOK.versions[].files 里，页面里另有缩略图条（JPEG data URI）。所以断言
        # 口径改成「两个版本的整页 data URI 都在、阅读器骨架在」，不再数 <img> 个数
        # ——缩略图条渲染几张是实现细节，不该钉死。
        check("make_html 内嵌全部页",
              body.count("data:image/png;base64,") == 2
              and "var BOOK = " in body
              and 'id="flow"' in body,
              "png_data=%d html=%r" % (body.count("data:image/png;base64,"), body[:80]))
        pp = make_pdf(sub, os.path.join(root, "某漫画.pdf"))
        ok_pdf = bool(pp) and os.path.isfile(pp) and os.path.getsize(pp) > 500
        check("make_pdf", ok_pdf)
        # 素材导入/预检：模块在、阈值与后端同口径。两边各写一份阈值迟早漂移成
        # 「预检说彩页、补色说黑白」，这条断言就是钉住那个契约。
        try:
            import intake as _ik
            _sat_ok = abs(_ik.SAT_THRESHOLD - 0.10) < 1e-9
            _pages = _ik.list_images(sub)
            check("intake 阈值与补色同口径", _sat_ok, "SAT_THRESHOLD=%r" % _ik.SAT_THRESHOLD)
            check("intake 能列出页", len(_pages) == 2, "pages=%d" % len(_pages))
            _rep = _ik.inspect_dir(sub)
            check("intake 预检可用", _rep["pages"] == 2 and isinstance(_rep["issues"], list),
                  "pages=%d issues=%d" % (_rep["pages"], len(_rep["issues"])))
        except Exception as _e:
            check("intake 导入", False, str(_e))
        # 打包映射表必须覆盖界面下拉能选出的每个格式：漏一个就是
        # 「全部页已下完、只差打包」那一刻的 KeyError，页在盘上却没有 .done
        labels = ["CBZ", "PDF", "HTML", "不打包"]
        check("pack_map 覆盖全部格式",
              all(_pack_maker(x)[0] for x in labels if x != "不打包")
              and _pack_maker("不打包")[0] is None,
              str(sorted(_PACK_MAP)))
        # 补色后刷新已有打包：刷新集合必须等于「磁盘上真实存在的包」，
        # 既不能漏（补完色打开 CBZ 还是黑白页），也不能凭空造用户没要过的格式
        make_cbz(sub, os.path.join(root, "某漫画.cbz"))
        _exist = sorted(n for n in os.listdir(root)
                        if n.lower().endswith((".cbz", ".pdf", ".html")))
        redo = _rebuild_existing_archives(sub)
        names = sorted(os.path.basename(p) for p, _ok, _w in redo)
        check("rebuild 只刷新已有打包",
              names == _exist and bool(_exist) and all(t for _p, t, _w in redo),
              "%s vs %s" % (names, _exist))
        # 目录改名后同名包要跟着改，否则旧包脱离目录、之后永远不再被刷新
        renamed_dir = os.path.join(root, "某漫画-完")
        os.rename(sub, renamed_dir)
        _r_ok, _r_fail = _rename_sibling_archives(sub, renamed_dir)
        _after = sorted(n for n in os.listdir(root) if n.endswith((".cbz", ".pdf", ".html")))
        check("重命名同步包名",
              len(_r_ok) == len(_exist) and not _r_fail
              and all(n.startswith("某漫画-完") for n in _after),
              "%s" % _after)
    finally:
        _sh.rmtree(root, ignore_errors=True)

    # 查重：不同漫画的同名同尺寸页绝不能被判成重复（会删掉正常页）；
    #       同一部漫画的副本之间才允许去重
    droot = tempfile.mkdtemp(prefix="comic_dedup_")
    try:
        def _mk(d, names, color):
            os.makedirs(d, exist_ok=True)
            for n in names:
                Image.new("RGB", (24, 32), color).save(os.path.join(d, n))

        a = os.path.join(droot, "拳愿阿修罗")
        b = os.path.join(droot, "电锯人")            # 不同漫画，同名同尺寸但内容不同
        c = os.path.join(droot, "拳愿阿修罗 (2)")     # 同一部漫画的副本，内容完全相同
        _mk(a, ["0001.png", "0002.png", "0003.png"], (255, 0, 0))
        _mk(b, ["0001.png", "0002.png", "0003.png"], (0, 0, 255))
        _mk(c, ["0001.png", "0002.png", "0003.png"], (255, 0, 0))
        g = _find_duplicates_by_size([a, b, c])
        flat = [p for plist in g.values() for p in plist]
        bad = [p for p in flat if "电锯人" in p]
        check("dedup 不跨不同漫画", not bad, "误判 %d 个" % len(bad))
        check("dedup 同部副本可去重",
              len(g) == 3 and all(os.path.dirname(pl[0]) == a for pl in g.values()),
              "groups=%d" % len(g))
    finally:
        _sh.rmtree(droot, ignore_errors=True)

    # N1：站点配置模板加载
    cfg = get_site_config("https://img.xiaoxiaocomic.top/read/1.html")
    check("site_cfg(xiaoxiaocomic)", bool(cfg) and cfg.get("name") == "xiaoxiaocomic")

    # N2：翻译引擎注册表与设置回环
    check("translate_engines", "mymemory" in TRANSLATE_ENGINES and "custom_llm" in TRANSLATE_ENGINES)
    set_translate_engine("mymemory", "", "", "")
    check("translate_engine_roundtrip", get_translate_engine().get("engine") == "mymemory")

    # 翻译失败绝不能落盘负面缓存：旧实现把失败存成空串写进 translate_cache.json，
    # 于是「断网/API key 填错」这种一次性失败会永久钉死标题——修好 key 再跑
    # 依旧命中空串直接返回 None，只能手工删缓存文件才能恢复。
    _tc_dir = tempfile.mkdtemp(prefix="comic_tc_")
    _real_tcp2 = translate_cache_path
    _real_mm = _translate_mymemory
    try:
        _tcp2 = os.path.join(_tc_dir, "translate_cache.json")
        globals()["translate_cache_path"] = lambda: _tcp2
        set_translate_engine("mymemory", "", "", "")

        # 1) 旧版本遗留的空串条目必须在加载时被清掉
        with open(_tcp2, "w", encoding="utf-8") as _f:
            json.dump({"旧标题": ""}, _f, ensure_ascii=False)
        globals()["_translate_cache"] = None
        check("translate 清理历史负面缓存", "旧标题" not in load_translate_cache())

        # 2) 失败只在本次运行内记忆，不写盘
        globals()["_translate_cache"] = {}
        globals()["_translate_failed"] = set()
        globals()["_translate_cache_dirty"] = False
        globals()["_translate_mymemory"] = lambda t: None
        _r1 = translate_ja_zh("某漫画标题")
        save_translate_cache()
        _on_disk = {}
        if os.path.isfile(_tcp2):
            with open(_tcp2, "r", encoding="utf-8") as _f:
                _on_disk = json.load(_f)
        check("translate 失败不落盘",
              _r1 is None and "某漫画标题" not in _on_disk,
              "disk=%s" % list(_on_disk))

        # 3) 模拟「修好配置后重启」：必须真的重新请求并拿到译文
        globals()["_translate_cache"] = None
        globals()["_translate_failed"] = set()
        globals()["_translate_mymemory"] = lambda t: "某漫画译名"
        _r2 = translate_ja_zh("某漫画标题")
        check("translate 恢复后可重新翻译", _r2 == "某漫画译名", repr(_r2))
    finally:
        globals()["translate_cache_path"] = _real_tcp2
        globals()["_translate_mymemory"] = _real_mm
        globals()["_translate_cache"] = None
        globals()["_translate_failed"] = set()
        globals()["_translate_cache_dirty"] = False
        _sh.rmtree(_tc_dir, ignore_errors=True)

    # N5：元数据输出（目录内 JSON）
    tmp2 = tempfile.mkdtemp(prefix="comic_meta_")
    try:
        with open(os.path.join(tmp2, "0001.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 8)
        mp = write_metadata(tmp2, {"name": "测试漫画", "zh_name": "测试译名",
                                   "cover": "", "source": "http://x/",
                                   "time": "2026-09-24 00:00:00", "pages": 1})
        ok_meta = bool(mp) and os.path.isfile(mp)
        if ok_meta:
            with open(mp, encoding="utf-8") as f:
                ok_meta = json.load(f).get("name") == "测试漫画"
        check("write_metadata", ok_meta)
    finally:
        _sh.rmtree(tmp2, ignore_errors=True)

    # N7：坏页标记读写 + 漫画目录识别/首图/封面候选
    tmp3 = tempfile.mkdtemp(prefix="comic_badpg_")
    empty_dir = tempfile.mkdtemp(prefix="comic_empty_")
    try:
        with open(os.path.join(tmp3, "0001.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 8)
        with open(os.path.join(tmp3, "0002.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 8)
        check("badpages_roundtrip", _save_badpages(tmp3, {3, 7}) and _load_badpages(tmp3) == {3, 7})
        check("manager_is_manga", _manager_is_manga(tmp3) and not _manager_is_manga(empty_dir))
        check("manager_first_image", os.path.basename(_manager_first_image(tmp3) or "") == "0001.png")
        check("manager_find_cover", os.path.basename(_manager_find_cover(tmp3) or "") == "0001.png")
    finally:
        _sh.rmtree(tmp3, ignore_errors=True)
        _sh.rmtree(empty_dir, ignore_errors=True)

    # N8：查重 / 移动 / 重命名校验
    tmp4 = tempfile.mkdtemp(prefix="comic_dedup_")
    tmp5 = tempfile.mkdtemp(prefix="comic_dedup2_")
    try:
        blob = b"\x89PNG\r\n\x1a\n" + b"1" * 16
        # 查重前提已收紧：必须是同一部漫画的副本（目录名带 (2) 之类后缀），
        # 且共享 ≥3 个页文件名，内容哈希一致。这里按新语义造样本。
        d1 = os.path.join(tmp4, "测试漫画")
        d2 = os.path.join(tmp4, "测试漫画 (2)")
        for d in (d1, d2):
            os.makedirs(d, exist_ok=True)
            for n in ("0001.png", "0002.png", "0003.png"):
                with open(os.path.join(d, n), "wb") as f:
                    f.write(blob)
        dups = _find_duplicates_by_size([d1, d2])
        kept_first = all(pl[0].startswith(d1) for pl in dups.values())
        check("dedup_find", len(dups) == 3 and kept_first, "groups=%d" % len(dups))
        _sh.rmtree(d1, ignore_errors=True)
        _sh.rmtree(d2, ignore_errors=True)
        # 移动：目标不存在应成功
        with open(os.path.join(tmp4, "c.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"2" * 16)
        okm, failm = _manager_move_paths([os.path.join(tmp4, "c.png")], tmp5)
        check("move_paths", len(okm) == 1 and os.path.isfile(os.path.join(tmp5, "c.png")))
        # 移动：目标同名已存在应失败
        with open(os.path.join(tmp4, "x.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"3" * 16)
        with open(os.path.join(tmp5, "x.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"4" * 16)
        okm2, failm2 = _manager_move_paths([os.path.join(tmp4, "x.png")], tmp5)
        check("move_paths_exists", len(okm2) == 0 and len(failm2) == 1)
        target, err = _manager_rename_path(tmp5, "b")
        check("rename_path", target == os.path.join(os.path.dirname(tmp5), "b") and err is None)
        # 重命名：同名应报错
        target2, err2 = _manager_rename_path(tmp5, os.path.basename(tmp5))
        check("rename_path_same", target2 is None and err2 is not None)
        # 重命名：目标已存在应报错
        os.makedirs(os.path.join(tmp5, "srcd"))
        os.makedirs(os.path.join(tmp5, "exd"))
        t3, e3 = _manager_rename_path(os.path.join(tmp5, "srcd"), "exd")
        check("rename_path_exists", t3 is None and e3 is not None)
    finally:
        _sh.rmtree(tmp4, ignore_errors=True)
        _sh.rmtree(tmp5, ignore_errors=True)

    # N9：smallcolor 站点模板接入自检
    cfg2 = get_site_config("https://web.smallcolor.cfd/read/1.html")
    check("site_cfg(smallcolor)", bool(cfg2) and cfg2.get("name") == "smallcolor")
    check("site_configs>=2", len(load_site_configs()) >= 2)

    # v3.5.1：优化改造断言（P3.5.1-1/14/4/8）
    check("p351_base64", _parse_base64_payload(b"data:image/webp;base64,AAAA") == (b"\x00\x00\x00", "webp"))
    check("p351_base64_reject", _raises(lambda: _parse_base64_payload(b"data:image/webp;base64," + b"A" * (MAX_IMAGE_B64_LEN + 10))))
    check("p351_page_vars", _parse_page_vars('<script>var url="http://a/api"; var url2="http://a/path";</script>') == ("http://a/api", "http://a/path"))
    tmp6 = tempfile.mkdtemp(prefix="comic_probe_")
    try:
        with open(os.path.join(tmp6, "0001.webp"), "wb") as f:
            f.write(b"WEBP" * 4)
        missing, probe = _probe_missing_pages(tmp6, 1, 3)
        check("probe_missing", missing == [2, 3, 4] and probe == 5, f"got {missing} {probe}")
        manga_dir = os.path.join(tmp6, "manga1")
        os.makedirs(manga_dir)
        with open(os.path.join(manga_dir, "0001.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 8)
        with open(os.path.join(manga_dir, "0002.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 8)
        os.makedirs(os.path.join(tmp6, ".hidden"))
        os.makedirs(os.path.join(tmp6, "empty"))
        scan, err = _manager_scan_entries(tmp6)
        check("manager_scan_entries", err is None and scan == [manga_dir], f"got {scan} err={err}")
    finally:
        _sh.rmtree(tmp6, ignore_errors=True)

    # V3.6.0 / v3.6.1 的 ps1 补色链路自检已随整条分支删除（v360_* / v361_*）。

    # 补色参考图链路已整体移除，参考池/彩页检测/广告识别相关断言一并删除；
    # 仅保留与日志清理有关的断言（它们与参考图无关，仍在生产链路上）。
    check("v361p_log_const", LOG_ROTATE_MAX_BYTES >= 1 and LOG_ROTATE_KEEP >= 1
          and LOG_CLEANUP_MAX_AGE >= 1)
    # 日志轮转：写超限文件后 rotate 生成 .1 且原文件消失
    _lg_tmp = tempfile.mkdtemp(prefix="comic_log_rot_")
    try:
        _p = os.path.join(_lg_tmp, "error.log")
        with open(_p, "w", encoding="utf-8") as f:
            f.write("x" * 100)
        rotate_log_file(_p, max_bytes=50, keep=2)
        check("v361p_rotate", os.path.isfile(_p + ".1") and not os.path.isfile(_p),
              str(os.listdir(_lg_tmp)))
    finally:
        _sh.rmtree(_lg_tmp, ignore_errors=True)

    # ---- v3.12：超分选项（界面文案 -> 命令行参数）----
    check("v312_upscale_map",
          _upscale_args("不超分") == (None, 1)
          and _upscale_args("VOSR2 ×2") == ("vosr2", 2)
          and _upscale_args("VOSR2 ×3") == ("vosr2", 3),
          str([_upscale_args(x) for x in COLORIZE_UPSCALE_OPTIONS]))
    # 脏配置不能炸：认不出来一律按不超分
    check("v312_upscale_dirty",
          _upscale_args("VOSR2×9") == (None, 1)
          and _upscale_args("") == (None, 1)
          and _upscale_args(None) == (None, 1),
          str(_upscale_args("VOSR2×9")))
    # 默认必须是不超分：VOSR2 首跑要拉约 7GB，不能替用户悄悄打开
    check("v312_upscale_default_off",
          COLORIZE_UPSCALE_DEFAULT in COLORIZE_UPSCALE_LABELS
          and _upscale_args(COLORIZE_UPSCALE_DEFAULT)[0] is None,
          COLORIZE_UPSCALE_DEFAULT)
    # 倍数校验必须**按后端分开**：整数倍约束只对 VOSR2 成立（它的 upscale 是 Int 输入，
    # 收到 1.5 或 0/负数会直接崩）；lanczos 是普通缩放，本来就是为了提供非整数倍，
    # 只要 >1 即可。之前写成「所有条目都必须是 int 且 >=2」，把刻意保留的 ×1.5 判成
    # 非法——这种一刀切的断言会让正确的新功能被当成 bug 回滚。
    def _factor_ok(mode, f):
        if not mode:
            return True
        if mode == "vosr2":
            return isinstance(f, int) and f >= 2
        return isinstance(f, (int, float)) and f > 1
    check("v312_upscale_factors",
          all(_factor_ok(m, f) for m, f in COLORIZE_UPSCALE_LABELS.values()),
          str(COLORIZE_UPSCALE_LABELS))

    # ---- v3.12.1 引擎矩阵：整块删除 ----
    # 这段断言依赖 pipeline/comfy_colorize.py，而该模块在本机从未存在，所以
    # 它长期只贡献 4 条恒红（v3121_engine_import/moss_field/manga_lora/manga_params）。
    # 更关键的是它描述的引擎矩阵本身已废弃：断言的 cfg>=2 / denoise<1 与现在
    # 实跑验证过的 cfg=1.0 / denoise=1.0（Qwen2.1 编辑模式）正好相反。

    # ---- v3.13：写实强度预设真的接进了命令行（此前 config.REALISTIC_PRESETS 是死配置）----
    check("v313_preset_table",
          len(COLORIZE_REALISTIC_PRESETS) >= 2
          and COLORIZE_REALISTIC_DEFAULT in COLORIZE_REALISTIC_PRESETS
          and all({"denoise", "strength", "steps"} <= set(v)
                  for v in COLORIZE_REALISTIC_PRESETS.values()),
          str(list(COLORIZE_REALISTIC_PRESETS)))
    # 生效表来自 config；兜底表若与它不一致，打包环境会静默跑另一套参数
    _cfg_presets = dict(getattr(_app_cfg, "REALISTIC_PRESETS", {}) or {})
    check("v313_preset_sync_config",
          not _cfg_presets or all(
              COLORIZE_REALISTIC_PRESETS.get(k) == dict(v) for k, v in _cfg_presets.items()),
          "config=%s gui=%s" % (sorted(_cfg_presets), sorted(COLORIZE_REALISTIC_PRESETS)))
    _rname = COLORIZE_REALISTIC_DEFAULT
    _rc = _build_colorize_cmd("X", style="realistic", realistic_preset=_rname)
    # v2 唯一管线：写实参数由后端固定，命令行不再携带档位数值
    check("v313_preset_wired",
          "--v2" in _rc and "--realistic-denoise" not in _rc,
          str(_rc))
    # v2 唯一管线：写实参数由后端固定，命令行不再携带档位名
    check("v313_preset_name_wired", "--real-preset" not in _rc, str(_rc))
    # Krea2 引擎跑的是 config 里社区实测的固定参数，不吃这套档位（后端 batch_colorize
    # 里 real_engine=="krea2" 分支直接忽略 --realistic-*）。这里的断言是反向契约：
    # 预设表**不得**再混进 k2_* 键——那是旧设计（按引擎查不同数值），会让「档位只管
    # Qwen」这条边界变得含糊；Krea2 的参数只应从 config.KREA2_* 单一来源读。
    check("v313_preset_k2_values",
          all(not any(str(kk).startswith("k2_") for kk in dict(v))
              for v in COLORIZE_REALISTIC_PRESETS.values()),
          str({k: sorted(dict(v)) for k, v in COLORIZE_REALISTIC_PRESETS.items()}))
    # 模型文件存在性预检：四件套齐全时必须返回空；人为指向不存在的文件名时必须
    # 报出缺失项（而不是返回空、让 ComfyUI 在执行期才吐 'Value not in list'）。
    # 这条是「模型被误删过一次」换来的：缺文件的报错原本出现在整批跑到中途。
    try:
        import core as _c
        _ok_empty = (_c.check_krea2_assets(force=True) == [])
        _bak_te = _c.KREA2_TE
        _c.KREA2_TE = "__selftest_missing__.safetensors"
        _miss = _c.check_krea2_assets(force=True)
        _c.KREA2_TE = _bak_te
        _c.check_krea2_assets(force=True)          # 恢复缓存，别把假缺失留给后续
        check("v313_krea2_assets_check",
              _ok_empty and len(_miss) == 1 and _miss[0][0] == "text_encoders",
              "ok=%s miss=%s" % (_ok_empty, [m[1] for m in _miss]))
    except Exception as _e:                      # core 不可导入时不阻断其余自检
        check("v313_krea2_assets_check", False, "%s: %s" % (type(_e).__name__, _e))
    # 纯补色模式绝不能带写实参数：后端只在 style=realistic 分支读它们
    check("v313_preset_manga_clean",
          "--realistic-denoise" not in _build_colorize_cmd(
              "X", style="manga", realistic_preset=_rname))
    # 脏预设名（旧配置/手改 JSON）不能炸，回落为不传、由 config 默认值兜底
    check("v313_preset_dirty",
          "--realistic-denoise" not in _build_colorize_cmd(
              "X", style="realistic", realistic_preset="不存在的档位")
          and "--realistic-denoise" not in _build_colorize_cmd(
              "X", style="realistic", realistic_preset=None))

    # ---- v3.13.2 补色进度：后端每页发 progress 行，界面才有确定进度条 ----
    # 以前整条补色只有一个 indeterminate 走马灯，看不出第几页/还剩多久。协议一旦
    # 两边漂移（后端改名、界面正则对不上），进度条会静默变回黑盒，所以必须断言。
    check("v3132_cz_progress_parse",
          _parse_cz_progress("progress stage=color done=4 total=12 eta=312")
          == ("color", 4, 12, 312),
          str(_parse_cz_progress("progress stage=color done=4 total=12 eta=312")))
    _pt = _cz_progress_text("color", 4, 12, 312)
    check("v3132_cz_progress_text", "上色 4/12" in _pt and "05:12" in _pt, _pt)
    # 普通日志行不能被误判成进度行，否则界面会把 every log 当成一次进度跳变
    check("v3132_cz_progress_no_false_positive",
          _parse_cz_progress("done_color 0004.png 45.2s (排队150s)") is None
          and _parse_cz_progress("summary ok=3 fail=0 skip=0") is None)
    check("v3132_progress_ui_wired",
          callable(getattr(ComicDownloaderApp, "_apply_progress", None))
          and "progress_value" in inspect.getsource(ComicDownloaderApp._flush_loop))
    check("v3132_clear_queue_api", _core_has_clear_queue())

    # ---- v3.13 文字贴回 bubble 模式：功能已整体废弃，自检一并移除 ----
    # 原逻辑是给「上色后把黑白文字线稿贴回去」定位文字用（rapidocr 漏检 -> bubble
    # 先验）。该功能已放弃：Qwen2.1 自身对文字的保护够用，贴回反而会把 AI 上好的
    # 脸糊回黑白线稿。既然不再贴回，bubble 检测和 text_pasteback 都不该留在链路里，
    # 这四条自检（v313_paste_import/default、v313_bubble_blocks/edge_excluded）
    # 长期红着只会掩盖真实问题，故删除。文字是否被冲淡改由 experiments/metrics.py
    # 的 ink_dark 指标客观衡量。

    # ---- 同名不同书 / Windows 保留名 ----
    # 前者不修会静默下错书（.done 撞名 → 判成已下载跳过），后者让重命名只报
    # 一句「文件名无效」。两条都属于「不主动测就永远不知道」的路径。
    _td_rd = tempfile.mkdtemp()
    try:
        import json as _json_rd
        os.makedirs(os.path.join(_td_rd, "同名书"))
        with open(os.path.join(_td_rd, "同名书", ".done"), "w", encoding="utf-8") as _f:
            _json_rd.dump({"name": "另一部"}, _f, ensure_ascii=False)
        _rd_nm, _rd_ren = _resolve_out_dir(_td_rd, "同名书")
        _rd_nm2, _rd_ren2 = _resolve_out_dir(_td_rd, "没这个目录")
        os.makedirs(os.path.join(_td_rd, "旧书"))
        with open(os.path.join(_td_rd, "旧书", ".done"), "w", encoding="utf-8") as _f:
            _json_rd.dump({"name": "旧书"}, _f, ensure_ascii=False)
        _rd_nm3, _rd_ren3 = _resolve_out_dir(_td_rd, "旧书")
        check("resolve_out_dir_conflict",
              _rd_ren and _rd_nm == "同名书 (2)"
              and not _rd_ren2 and _rd_nm2 == "没这个目录"
              and not _rd_ren3 and _rd_nm3 == "旧书",
              "%s/%s | %s/%s" % (_rd_nm, _rd_ren, _rd_nm3, _rd_ren3))
        _rsv_con = _manager_rename_path(os.path.join(_td_rd, "x"), "CON")[1]
        _rsv_com = _manager_rename_path(os.path.join(_td_rd, "x"), "COM1.png")[1]
        _rsv_ok = _manager_rename_path(os.path.join(_td_rd, "x"), "正常名")[1]
        check("manager_rename_reserved",
              bool(_rsv_con) and bool(_rsv_com) and _rsv_ok is None,
              "%s | %s" % (_rsv_con, _rsv_ok))
    except Exception as _e_rd:
        check("resolve_out_dir_conflict", False, str(_e_rd))
    finally:
        _sh.rmtree(_td_rd, ignore_errors=True)

    # ---- 补色参数快照契约 ----
    # worker 线程只许读 start_download 在主线程拍下的 cz_cfg，不许直接读 Tk 变量：
    # 一是 Tk 非线程安全（实测能跑，但属「凑巧」），二是任务中途改下拉框会让同批
    # 前后两部参数不同、缓存指纹错乱。这条用 AST 静态锁死，防止以后有人图省事
    # 在 worker 里再写一句 self.colorize_var.get()。
    try:
        import ast as _ast
        import inspect as _inspect
        _mtree = _ast.parse(_inspect.getsource(ComicDownloaderApp))
        _wk = [n for n in _ast.walk(_mtree)
               if isinstance(n, _ast.FunctionDef) and n.name == "_download_worker"]
        _tk_hits = []
        for _fn in _wk:
            for _x in _ast.walk(_fn):
                if (isinstance(_x, _ast.Call) and isinstance(_x.func, _ast.Attribute)
                        and _x.func.attr == "get"
                        and isinstance(_x.func.value, _ast.Attribute)
                        and _x.func.value.attr.endswith("_var")):
                    _tk_hits.append(_x.func.value.attr)
        _arg_names = [a.arg for f in _wk for a in f.args.args]
        check("worker_cz_snapshot",
              bool(_wk) and "cz_cfg" in _arg_names and not _tk_hits,
              "args=%s tk_reads=%s" % (_arg_names, _tk_hits))
    except Exception as _e:
        check("worker_cz_snapshot", False, str(_e))

    # ---- 三版本阅读器 + 按漫画归类 ----
    # 这两块的跨文件契约最容易悄悄漂移：_versions/<stage> 子目录名同时被
    # batch_colorize.py（写）、html_reader.py（读）使用，改一处不改另一处，
    # HTML 就只剩一份可看，而且全程不报错。所以这里既验行为，也验约定本身。
    try:
        import html_reader as _hr
        _vroot = tempfile.mkdtemp(prefix="comic_ver_")
        try:
            _vd = os.path.join(_vroot, "某漫画")
            _pages = (("", (200, 20, 20)), ("original", (8, 8, 8)),
                      ("color", (30, 120, 240)), ("real", (250, 200, 40)))
            for _i in (1, 2):
                for _sub, _color in _pages:
                    _p = os.path.join(_vd, "_versions", _sub, "%04d.png" % _i)
                    os.makedirs(os.path.dirname(_p), exist_ok=True)
                    Image.new("RGB", (40, 60), _color).save(_p)
            _book = _hr.build_book(_vd)
            _keys = [v["key"] for v in _book["versions"]]
            _labels = [v["label"] for v in _book["versions"]]
            check("html_reader 三版本", _keys == ["original", "color", "real"]
                  and _labels == ["原版", "上色版", "写实版"], "%s %s" % (_keys, _labels))
            # 快照存的是「覆盖前」的内容，主目录比最深快照深一格。这三条用例专门钉
            # 那个错位：三阶段全在时错位后结果依然正确，光测它等于没测（评审 R2）。
            _no = (220, 20, 20)
            _v2 = os.path.join(_vroot, "只补色")
            os.makedirs(os.path.join(_v2, "_versions", "original"), exist_ok=True)
            for _i in (1, 2):
                Image.new("RGB", (40, 60), _no).save(os.path.join(_v2, "%04d.png" % _i))
                Image.new("RGB", (40, 60), (8, 8, 8)).save(
                    os.path.join(_v2, "_versions", "original", "%04d.png" % _i))
            _b2 = _hr.build_book(_v2)
            _k2 = [v["key"] for v in _b2["versions"]]
            _main2 = os.path.basename(os.path.dirname(
                [v for v in _b2["versions"] if v["key"] == "color"][0]["files"][0]))
            check("html_reader 只补色不把彩色标成原版",
                  _k2 == ["original", "color"] and _main2 == "只补色",
                  "%s main=%s" % (_k2, _main2))
            _v3 = os.path.join(_vroot, "补色写实")
            os.makedirs(os.path.join(_v3, "_versions", "original"), exist_ok=True)
            os.makedirs(os.path.join(_v3, "_versions", "color"), exist_ok=True)
            for _i in (1, 2):
                Image.new("RGB", (40, 60), (20, 160, 20)).save(
                    os.path.join(_v3, "%04d.png" % _i))
                Image.new("RGB", (40, 60), (8, 8, 8)).save(
                    os.path.join(_v3, "_versions", "original", "%04d.png" % _i))
                Image.new("RGB", (40, 60), (30, 120, 240)).save(
                    os.path.join(_v3, "_versions", "color", "%04d.png" % _i))
            _b3 = _hr.build_book(_v3)
            _k3 = [v["key"] for v in _b3["versions"]]
            _main3 = os.path.basename(os.path.dirname(
                [v for v in _b3["versions"] if v["key"] == "real"][0]["files"][0]))
            check("html_reader 补色+写实仍有写实版",
                  _k3 == ["original", "color", "real"] and _main3 == "补色写实",
                  "%s main=%s" % (_k3, _main3))
            # 只补色时 _versions/color 是「收尾登记的副本」（内容 == 主目录）。
            # 不区分它和「覆盖前的快照」，+1 推断会凭空多造一个写实版——封面上
            # 两个按钮点开同一张图（QA 按五种产物形态枚举发现的回归）。
            _v4 = os.path.join(_vroot, "收尾登记")
            os.makedirs(os.path.join(_v4, "_versions", "original"), exist_ok=True)
            os.makedirs(os.path.join(_v4, "_versions", "color"), exist_ok=True)
            for _i in (1, 2):
                Image.new("RGB", (40, 60), (200, 40, 40)).save(
                    os.path.join(_v4, "%04d.png" % _i))
                Image.new("RGB", (40, 60), (200, 40, 40)).save(
                    os.path.join(_v4, "_versions", "color", "%04d.png" % _i))
                Image.new("RGB", (40, 60), (8, 8, 8)).save(
                    os.path.join(_v4, "_versions", "original", "%04d.png" % _i))
            _k4 = [v["key"] for v in _hr.build_book(_v4)["versions"]]
            check("html_reader 收尾登记不额外造版本", _k4 == ["original", "color"],
                  str(_k4))
            # R7：80% 是**闭区间**可用线，且 complete 与 note/missing 不互斥
            _v5 = os.path.join(_vroot, "覆盖率")
            os.makedirs(os.path.join(_v5, "_versions", "original"), exist_ok=True)
            for _i in range(1, 6):          # 主目录 5 页
                Image.new("RGB", (40, 60), (30, 120, 240)).save(
                    os.path.join(_v5, "%04d.png" % _i))
            for _i in range(1, 5):          # 快照 4 页 = 正好 80%
                Image.new("RGB", (40, 60), (8, 8, 8)).save(
                    os.path.join(_v5, "_versions", "original", "%04d.png" % _i))
            _ov = {v["key"]: v for v in _hr.build_book(_v5)["versions"]}["original"]
            check("R7 正好 80% 算可用但缺页提示保留",
                  _ov.get("complete") is True and _ov.get("missing") == 1
                  and bool(_ov.get("note")),
                  "complete=%s missing=%s" % (_ov.get("complete"), _ov.get("missing")))
            # V3：与上一阶段几乎相同 -> 只加灰字提示，不隐藏版本、不影响 complete。
            # 必须用条纹而不是纯色：均匀图的 SSIM 方差为 0，全靠亮度项，两张纯色
            # 差一点点就掉到 0.6（QA 实测），会误判成"实现坏了"。
            _v6 = os.path.join(_vroot, "几乎相同")
            os.makedirs(os.path.join(_v6, "_versions", "original"), exist_ok=True)
            _stripe = Image.new("RGB", (64, 96), (255, 255, 255))
            for _x in range(0, 64, 16):
                _stripe.paste((0, 0, 0), (_x, 0, _x + 8, 96))
            _stripe2 = _stripe.copy()
            # 这一笔必须落在**白条**上（x=8..15）：落在黑条里像素不变，两张图会
            # 逐字节相同，反而被「副本识别」判成同一阶段，测不到相似度逻辑
            _stripe2.paste((0, 0, 0), (10, 6, 12, 24))   # 只多一笔：相似但非同一张
            for _i in (1, 2, 3):
                _stripe2.save(os.path.join(_v6, "_versions", "original",
                                           "%04d.png" % _i))
                _stripe.save(os.path.join(_v6, "%04d.png" % _i))
            _b6 = _hr.build_book(_v6)
            _c6 = [v for v in _b6["versions"] if v["key"] == "color"]
            check("V3 相似只提示不裁版本",
                  len(_b6["versions"]) == 2 and bool(_c6)
                  and bool(_c6[0].get("advisory")) and _c6[0].get("complete") is True,
                  "keys=%s advisory=%r" % ([v["key"] for v in _b6["versions"]],
                                           _c6[0].get("advisory") if _c6 else None))
            # R8：清理 _versions 不动主目录，且清理后仍能出单版本 HTML
            _v7 = os.path.join(_vroot, "清理")
            os.makedirs(os.path.join(_v7, "_versions", "original"), exist_ok=True)
            for _i in (1, 2):
                Image.new("RGB", (40, 60), (30, 120, 240)).save(
                    os.path.join(_v7, "%04d.png" % _i))
                Image.new("RGB", (40, 60), (8, 8, 8)).save(
                    os.path.join(_v7, "_versions", "original", "%04d.png" % _i))
            _before = {n: os.path.getsize(os.path.join(_v7, n))
                       for n in os.listdir(_v7) if n.lower().endswith(".png")}
            _dry = _hr.prune_versions(_v7, dry_run=True)
            _pr = _hr.prune_versions(_v7)
            _after = {n: os.path.getsize(os.path.join(_v7, n))
                      for n in os.listdir(_v7) if n.lower().endswith(".png")}
            check("R8 清理版本缓存不动主目录",
                  _dry["removed_files"] == 2 and _pr["removed_files"] == 2
                  and _before == _after
                  and not os.path.exists(os.path.join(_v7, "_versions")),
                  "dry=%s real=%s" % (_dry["removed_files"], _pr["removed_files"]))
            check("最终阶段标记约定一致",
                  getattr(_hr, "FINAL_MARKER", None) == ".final_stage",
                  str(getattr(_hr, "FINAL_MARKER", None)))
            _hp = _hr.write_reader(_vd, os.path.join(_vroot, "某漫画.html"))
            _hb = ""
            if _hp and os.path.isfile(_hp):
                with open(_hp, encoding="utf-8") as _f:
                    _hb = _f.read()
            check("html_reader 内嵌三份整页",
                  _hb.count("data:image/png;base64,") == 6 and "var BOOK = {" in _hb,
                  "png=%d" % _hb.count("data:image/png;base64,"))
            # 历史目录（没有 _versions）必须降级成单版本，而不是报错/空页面
            _old = os.path.join(_vroot, "老漫画")
            os.makedirs(_old, exist_ok=True)
            Image.new("RGB", (40, 60), (1, 2, 3)).save(os.path.join(_old, "0001.png"))
            _ob = _hr.build_book(_old)
            check("html_reader 历史目录降级",
                  len(_ob["versions"]) == 1
                  and bool(_hr.write_reader(_old, os.path.join(_vroot, "老.html"))),
                  _ob["versions"][0]["label"] if _ob else "None")
        finally:
            _sh.rmtree(_vroot, ignore_errors=True)
        _bc_src = ""
        try:
            with open(COLORIZE_BATCH_PY, "r", encoding="utf-8") as _f:
                _bc_src = _f.read()
        except Exception:
            _bc_src = ""
        check("版本留存约定一致",
              "--keep-versions" in _bc_src and "_keep_version(" in _bc_src
              and '_FINAL_MARKER = ".final_stage"' in _bc_src
              and "_mark_final_stage(" in _bc_src
              and '_SOURCE_COLORED = ".source_colored.json"' in _bc_src
              and "_write_source_colored(" in _bc_src
              and _hr.VERSIONS_DIR == "_versions"
              and _hr.FINAL_MARKER == ".final_stage"
              and _hr.SOURCE_COLORED == ".source_colored.json"
              and tuple(_hr.STAGES) == ("original", "color", "real"),
              "reader=%s marker=%s colored=%s"
              % (_hr.VERSIONS_DIR, _hr.FINAL_MARKER, _hr.SOURCE_COLORED))
        # 彩色原稿护栏：标记能写能读，且不会被当成"版本缺失"
        _v8 = os.path.join(_vroot, "彩稿护栏")
        os.makedirs(os.path.join(_v8, "_versions"), exist_ok=True)
        for _i in (1, 2):
            Image.new("RGB", (40, 60), (200, 40, 40)).save(
                os.path.join(_v8, "%04d.png" % _i))
        with open(os.path.join(_v8, "_versions", _hr.SOURCE_COLORED), "w",
                  encoding="utf-8") as _f:
            _f.write('{"pages":["0001.png","0002.png"],"threshold":0.1}')
        _b8 = _hr.build_book(_v8)
        check("彩色原稿标记可读且不虚报缺失",
              len(_b8.get("source_colored") or []) == 2
              and not any(v.get("note") for v in _b8["versions"]),
              str(_b8.get("source_colored")))
    except Exception as _e_v:
        check("html_reader 三版本", False, str(_e_v))

    try:
        import library_organize as _lo
        _cases = [("拳愿阿修罗 第12话", "拳愿阿修罗"), ("One Piece Ch.12", "One Piece"),
                  ("进击的巨人 第3巻", "进击的巨人"), ("剑风传奇 (12)", "剑风传奇"),
                  ("电锯人_12", "电锯人"), ("电锯人", "")]
        _bad = [(a, _lo.chapter_series(a), b) for a, b in _cases
                if _lo.chapter_series(a) != b]
        check("organize 系列名剥离", not _bad, _bad)
        _oroot = tempfile.mkdtemp(prefix="comic_org_")
        try:
            for _n in ("拳愿阿修罗 第12话", "拳愿阿修罗 第13话"):
                _d = os.path.join(_oroot, _n)
                os.makedirs(_d, exist_ok=True)
                Image.new("RGB", (20, 30), (5, 5, 5)).save(os.path.join(_d, "0001.png"))
            # 同级打包文件必须跟着目录一起搬：_rebuild_existing_archives 是按
            # 「目录名 + 扩展名」找包的，包留在根目录就永远不再被刷新（评审 R1）
            with open(os.path.join(_oroot, "拳愿阿修罗 第12话.cbz"), "wb") as _f:
                _f.write(b"PK\x03\x04dummy")
            _rows = _lo.plan(_oroot)
            _kinds = [r.get("kind") for r in _rows]
            _mv, _fl, _sk = _lo.apply_plan(_rows, _oroot)
            _series = os.path.join(_oroot, "拳愿阿修罗")
            _organized = (len(_mv) == 3 and not _fl
                          and _kinds.count("archive") == 1
                          and os.path.isfile(os.path.join(
                              _series, "拳愿阿修罗 第12话", "0001.png"))
                          and os.path.isfile(os.path.join(
                              _series, "拳愿阿修罗 第12话.cbz"))
                          and os.path.isfile(_lo.undo_path(_oroot)))
            _rb, _rf = _lo.undo(_oroot)
            check("organize 归类+撤销（含打包文件跟随）",
                  _organized and len(_rb) == 3 and not _rf
                  and os.path.isdir(os.path.join(_oroot, "拳愿阿修罗 第12话"))
                  and os.path.isfile(os.path.join(_oroot, "拳愿阿修罗 第12话.cbz")),
                  "rows=%s moved=%d restored=%d" % (_kinds, len(_mv), len(_rb)))
        finally:
            _sh.rmtree(_oroot, ignore_errors=True)
    except Exception as _e_o:
        check("organize 系列名剥离", False, str(_e_o))

    failed = [name for name, ok, _ in results if not ok]
    for name, ok, detail in results:
        # detail 一律 str()：自检自己不该因为「详情写成了元组」就崩掉——
        # 那样整轮结果全打不出来，看起来像程序挂了，反而掩盖真实问题
        print(("PASS " if ok else "FAIL ") + name
              + (("  " + str(detail)) if detail else ""))
    print("self-test: %d/%d passed" % (len(results) - len(failed), len(results)))
    return 0 if not failed else 1


def _smoke_check():
    """核心逻辑自检（--smoke-test）：验证函数注册、常量、队列契约，不联网（P2-15）"""
    checks = [
        ("resolve_reader", callable(resolve_reader)),
        ("fetch_page_vars", callable(fetch_page_vars)),
        ("fetch_page_image", callable(fetch_page_image)),
        ("save_image_convert", callable(save_image_convert)),
        ("make_cbz", callable(make_cbz)),
        ("get_connector", callable(get_connector)),
        ("_http_status_hint", callable(_http_status_hint)),
        ("站点配置模板", len(load_site_configs()) >= 2),
        ("翻译引擎注册表", "mymemory" in TRANSLATE_ENGINES),
        ("追更检测", callable(read_done_mark)),   # P3.5.1-11：模块级 check_updates 改名 read_done_mark
        ("元数据输出", callable(write_metadata)),
        ("坏页标记", callable(_load_badpages) and callable(_save_badpages)),
        ("批量管理", callable(_manager_move_paths) and callable(_find_duplicates_by_size)),
        ("版本号", bool(APP_VERSION) and APP_VERSION.count(".") == 2),   # v3.7.0：不再写死版本字符串，避免每次发版必改
        ("UA 池", len(UA_POOL) >= 3),
        ("翻译缓存上限", TRANSLATE_CACHE_MAX > 0),
        ("追更检测(改名)", callable(read_done_mark)),
        ("P3.5.1-1", callable(_parse_base64_payload)),
        ("P3.5.1-14", callable(_parse_page_vars) and callable(_probe_missing_pages)),
        ("P3.5.1-4", callable(_manager_scan_entries)),
        ("P3.5.1-3", PNG_COMPRESS_LEVEL > 0 and HTTP_TIMEOUT > 0 and IMAGE_EXTS and CBZ_EXTS),
        ("P3.5.1-8", FAIL_STREAK_LIMIT > 0),
        ("P3.5.1-5", PROGRESS_THROTTLE > 0),
        ("V3.6.0-补色脚本", os.path.isfile(COLORIZE_BATCH_PY) and os.path.isfile(COMFY_PYTHON_EXE)),
        ("V3.6.0-补色命令", _build_colorize_cmd("X", steps=20, seed=0,
                                                resolution="原生")[0] == COMFY_PYTHON_EXE),
        ("V3.13-v2管线", "--v2" in _build_colorize_cmd("X", style="realistic")),
        ("V3.6.1+-日志清理", callable(rotate_log_file) and callable(cleanup_old_logs)),
    ]
    failed = [name for name, ok in checks if not ok]
    if failed:
        raise RuntimeError("自检失败: " + ", ".join(failed))
    return True


def _acquire_singleton():
    """单实例保护（P2-13）：多开时返回 None，由调用方提示并退出。
    用本机回环端口锁，避免 .lock 文件残留问题；smoke-test 场景跳过。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", SINGLETON_PORT))
        sock.listen(1)
    except OSError:
        try:
            sock.close()
        except Exception:
            pass
        return None
    return sock


_GUI_LOCK_SOCK = None


def _gui_single_instance():
    """同一时间只允许一个 GUI 实例：占一个本地端口，第二个实例 bind 失败即退出。

    命名互斥量在「WMI/快捷方式/不同会话」混合启动时并不可靠，端口是机器级的，
    而且进程退出会自动释放，不会留下需要手工清理的锁文件。
    """
    global _GUI_LOCK_SOCK
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 47653))   # 不设 SO_REUSEADDR：Windows 上它会允许重复绑定
        s.listen(1)
        _GUI_LOCK_SOCK = s
        return True
    except OSError:
        return False


def _env_check():
    """运行环境兼容性预检（P1-7）：缺 requests/PIL 时给出明确指引，而非裸报错"""
    missing = []
    try:
        import requests  # noqa: F401
    except Exception:
        missing.append("requests")
    if not HAS_PIL:
        missing.append("Pillow(PIL)")
    if missing:
        return missing
    return []


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    # 破坏性开关默认关：自检唯一会碰外部状态的动作是清 ComfyUI 队列，
    # 而 /interrupt 打断的是机器上正在跑的任务（不管是谁提交的）。
    parser.add_argument("--autostart", action="store_true",
                        help="启动后自动开始下载输入框里恢复的链接（续跑用）")
    parser.add_argument("--purge-comfy", action="store_true",
                        help="允许 --self-test 在队列空闲时清理 ComfyUI 队列（默认不做）")
    args, _ = parser.parse_known_args()

    # P2-28：无 GUI 核心逻辑自检（不联网、不开窗、立即退出）
    # 必须排在 _install_error_hook() 之前：那个钩子会把未捕获异常只写进
    # error.log 并让进程以 0 退出，于是自检崩溃会表现为「没有任何输出、退出码 0」，
    # 在 CI 或肉眼看来都是「通过」——本项目已被这个假通过坑过一次。
    if args.self_test:
        import traceback
        try:
            return _self_test(purge_comfy=bool(args.purge_comfy))
        except Exception:
            traceback.print_exc()
            print("self-test: 崩溃（不算通过）")
            return 1

    _install_error_hook()
    # 单实例：两个窗口同时跑同一目录时，补色锁互抢，会表现为「每本都补色失败」
    if not args.smoke_test and not _gui_single_instance():
        # 静默退出：再弹一个模态框会留下一个看不见的进程，反而更像卡死
        print("漫集 MangaKit 已在运行，本实例退出", file=sys.stderr)
        return 0
    # v3.6.1+（C5-2）：启动时清理 config_dir 下过期日志（默认保留 30 天）
    cleanup_old_logs()

    # P1-7：旧版配置（程序目录）迁移到 %APPDATA%
    migrate_legacy_config()

    # 环境预检：缺失依赖时先提示（GUI 场景弹窗，smoke 场景直接抛）
    missing = _env_check()
    if missing:
        tip = "缺少依赖: " + ", ".join(missing) + "\n\n请安装后重启：\npip install requests pillow"
        if args.smoke_test:
            raise RuntimeError(tip)
        root0 = tk.Tk()
        root0.withdraw()
        messagebox.showerror("环境缺失", tip)
        root0.destroy()
        return 1

    # DPI 感知必须在建窗口之前设置，否则高分屏上整套界面被系统位图放大变糊
    _enable_dpi_awareness()
    root = TkinterDnD.Tk() if _DND_OK else tk.Tk()
    app = ComicDownloaderApp(root)
    if getattr(args, "autostart", False):
        root.after(2500, app.start_download)
    # 窗口/任务栏图标与桌面快捷方式保持一致
    try:
        _ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comictool.ico")
        if os.path.isfile(_ico):
            root.iconbitmap(_ico)
    except Exception:
        pass
    if args.smoke_test:
        # 自检 + 2500ms 后自动销毁（打包后由 CI 调用，验证启动与核心逻辑）
        _smoke_check()
        root.after(2500, root.destroy)
    else:
        # 非自检模式才启用单实例锁，避免测试多次启动互相阻塞
        lock_sock = _acquire_singleton()
        if lock_sock is None:
            root.withdraw()
            messagebox.showwarning("漫集 MangaKit", "程序已在运行，请勿重复打开")
            root.destroy()
            return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
