# EVA 第一章跑批 — 问题交接清单（给接手的 AI）

生成时间：2026-10-30 20:25 (GMT+8)
代码根目录：`E:\ComicTool`
本章数据目录：`E:\ComicTool\work\EVA01_in`（38 页，就地覆盖式处理）

---

## 0. 一句话现状

上色阶段 38/38 早已完成；写实（Krea2）阶段此前把漫画文字糊成涂鸦，已做"降 denoise(0.60)"修复并重启跑批。
**跑批已于 20:22 异常中断（无报错、同时拉起 ComfyUI 的 python 进程一起消失，疑似会话/进程组被回收），已确认 001–004 写实完成、005–038 仍为彩色原图、无损坏文件，陈旧锁已清理。**
**但这次修复的验证是无效的——用来验证的 002 页根本没有对白文字，所以"文字已修复"这个结论目前没有证据支撑。** 下面按优先级列出问题。

---

## 1. 跑批已停止（磁盘状态如下）

**当前没有任何 python 进程在跑（batch 与 ComfyUI 均已退出）。** 原批次于 20:22 在 `real_submit 6/38 006.png` 处无报错中断——日志 `batch_rerun2.log` 停在此处，无 traceback，ComfyUI 的 python 一并消失。判断是后台任务所在进程组随上一会话结束被回收（历史上 `nohup &` 也有同样症状）。
已清理的陈旧文件：`work/EVA01_in/.colorize.lock`、`.comfy_spawn.lock`、`.comfy_owner.json`（指向的 pid 已不死，留着会误判掉线/阻塞 spawn）。

原命令行（供复现，**不要直接再跑**，先看问题 2 的结论）：
```
D:\AI\ComfyUI_Original_New\ComfyUI\.venv\Scripts\python.exe -u E:/ComicTool/batch_colorize.py \
  --line-dir E:/ComicTool/work/EVA01_in --out-dir E:/ComicTool/work/EVA01_in \
  --style realistic --steps 20 --skip-color --seed 12345 \
  --upscale vosr2 --upscale-factor 2 --real-preset 质感更强 \
  --realistic-denoise 0.60 --realistic-strength 0.45 --realistic-steps 15 --post-inject 0.7
```
- 实时日志：`E:\ComicTool\work\batch_rerun2.log`
- 状态文件：`E:\ComicTool\work\EVA01_in\.colorized.json`（当前 001–004 有 real 记录，005–038 只有 color）
- ⚠ 切勿再用 `nohup ... &`：Bash 工具返回后会把整个进程组（含 ComfyUI）杀掉。要用真正的后台任务机制起。

**磁盘现状（已逐页 verify，全部可解码、无半截文件）**：
| 页 | 状态 | mtime |
|---|---|---|
| 001 | real 完成（den0.6+inj0.7），但**疑似双重处理**（见问题 5），且 001 彩色快照损坏（问题 6） | 20:16 |
| 002–004 | real 完成（den0.6+inj0.7） | 20:17–20:22 |
| 005–038 | 仍是上色版（本轮未写实；005/006 虽已提交但被中断，未写回） | 20:08–20:11 |

续跑前（若决定换 denoise 重跑 real）：002–004 的彩色快照完好，可直接从 `EVA01_color_snapshot/` 还原成彩色版；**001 快照损坏，必须从原始黑白线稿重上色**（见问题 6）；005–038 本就是彩色版，无需还原。这样可避免问题 5 的双重处理。

---

## 2. 最高优先级：修复验证无效（P0，必须先处理）

### 现象
- 修复方案 = Krea2 `denoise` 1.0 → 0.60，外加 `post-inject=0.7`。
- 之前的"客观验证"取 002 页"左侧 35% 区域"的拉普拉斯方差，报 1497→1932（+29%）。
- **但 002 页是纯水景/打斗大图，没有任何对话气泡或文字**（见 `work/EVA01_contact_sheet.png`，002 全页只有天使入水 + 城市远景）。
- 也就是说，这个"锐度提升"测的是水花/碎屑的清晰度，**与文字保真无关**。

### 证据文件
- `work/EVA01_contact_sheet.png` —— 38 页缩略图。**明确有对白的页**：004–016、025–037（尤其 026、027、036、037 是对话/人物近景）。
- `work/EVA01_fix_compare_002.png` —— 002 页 旧(den1.0) vs 新(den0.6) 对比；下排 2× 放大可见新版水面出现大量**白色细点噪声**。
- `.colorized.json` 里 001–003 的 real 指纹写作 `real:krea2:1.0:1.0:8:...`（见问题 3，与实际 0.6 不符）。

### 结论
- "文字被修复" = **未证实**。
- 而且新版在 002 水面出现的白点，**疑似 config 自己警告过的"半调色+塑料感"伪影**（见问题 2），可能是拿清晰度换了噪点。

### 建议修法
1. 选 1–2 张**有对白**的页（推荐 `026.png`、`036.png`），从彩色底图 `work/EVA01_color_snapshot/NNN.png` 出发，用 `denoise=1.0` 与 `denoise=0.60` 各跑一遍**真实 Krea2**，同 seed。
2. 用**人眼/OCR**判读对白文字是否"逐字正确"，不要再用拉普拉斯方差（它对文字和外景无法区分）。
3. 只有确认 0.60 在文字页确实更可读、且没有引入伪影，才把 0.60 定为正式参数；否则回退 1.0，改用别的保字手段（如 kv_cache 已开、vl_size=1024 已开，可再试 refine 阶段的文字回注）。

---

## 3. 写实阶段"参数指纹"记录错误（P0，缓存/续跑被坑）

### 位置
`batch_colorize.py:519`
```python
p_real = (f"real:krea2:{config.KREA2_DENOISE}:{config.KREA2_LORA_STRENGTH}:"
```
### 根因
- 提交处（`batch_colorize.py:782-787`）实际传的是 `denoise=args.realistic_denoise`（=0.60）。
- 但指纹仍取 `config.KREA2_DENOISE`（=1.0，`core.py:1301` 的兜底值）。
- 于是 `.colorized.json` 把真实用到的 0.60 记成 1.0。

### 影响
1. 状态文件**说谎**，事后无法从状态判断这页到底用了几号 denoise。
2. **改 `--realistic-denoise` 不会让缓存失效**：`p_real` 永远等于 `config.KREA2_DENOISE`，所以你调 0.60→0.50→0.75，`done.get("real") == p_real` 恒成立 → 直接 skip，调参静默无效，除非手动清 `.colorized.json` 的 real 记录。

### 建议修法
把 519 行改成用**真正下发的值**：
```python
p_real = (f"real:krea2:{args.realistic_denoise}:{config.KREA2_LORA_STRENGTH}:"
          f"{config.KREA2_STEPS}:cfg={config.KREA2_CFG}:lora={config.KREA2_LORA}:"
          f"enc={enc_k}:ref={ref_on}:res=0:rs={config.KREA2_REFINE_SCALE}:"
          f"vl={config.KREA2_VL_SIZE}")
```
（注意 `resolution=0` 是提交处写死的，指纹里也应是 0，别用 `config.KREA2_RESOLUTION`。）

### 附带：args 里有些参数对 krea2 根本没生效
- `submit_realistic_krea2`（`core.py:1263`）只从 args 接了 `denoise`；`steps/cfg/lora/strength` 为 None 时全部回落到 `KREA2_*`。
- 所以命令行上的 `--realistic-strength 0.45 --realistic-steps 15`（以及 GUI 的"写实强度"档位）**对 krea2 分支完全无效**，只对 Qwen 回退分支生效。这容易让人误以为调了强度。要么在提交处显式透传，要么在文档/GUI 上标明"仅 Qwen 生效"。

---

## 4. seed 不在指纹里；随机 seed 不落盘（P1，可复现性）

- `--seed` 默认 0=随机（`batch_colorize.py:350`）；`seed = args.seed if args.seed>0 else None`（`:767`）。
- 指纹 `p_color`/`p_real`/`p_up` **都不含 seed**（`:481/:519/:529`）。
- 后果：
  1. 换 `--seed` 不会触发重跑（缓存命中），调种子静默无效。
  2. `seed=0` 时每页 seed 由 `random.randint` 在 `core.py:1278` 现场生成，**没有写进状态文件**，事后无法复现某一页。
- 建议：把"实际使用的 seed"写进 `.colorized.json`，并让指纹包含 seed（或至少提供 `--seed 0` 时自动记录随机种子）。

---

## 5. 就地覆盖 + skip-color 续跑 → 可能二次处理（P1，设计缺陷）

- `_write_back`（`batch_colorize.py:215`）把 real/up 结果**写回同一个 `EVA01_in/NNN.png`**，覆盖掉彩色底图。
- 续跑用 `--skip-color`，靠**状态文件**判断 color 已完成（`:580/:608`），**不校验磁盘文件是否仍是彩色版**。
- 隐患：若上次在 real 中途被杀，某些页的磁盘文件已是"real 结果"，续跑再跑一次 real = 对写实结果再写实一遍（双重处理，画质崩）。
- 本次之所以没中招，是**手工**用 `EVA01_color_snapshot/` 把 001–016 还原成彩色版后才续跑的——属于运气+人工，代码没有护栏。
- 建议：把 color 阶段输出到**独立目录**（如 `EVA01_color/NNN.png`），real 读 color 目录、写 real 目录，彻底避免覆盖；或至少在状态里存 color 阶段产物的文件 hash，续跑时校验。

---

## 6. 彩色底图快照 001.png 损坏（P1，需要从原始线稿重做）

- `work/EVA01_color_snapshot/001.png` 无法解码（PIL 报 "cannot identify image file" / contact sheet 里显示 ERR）。原因是第一版跑批时 real 直接覆盖了 `EVA01_in/001.png`，抓快照时撞上写入中的半截文件。
- 后果：001 的**彩色底图已丢失**，无法再作为"上色完成"来续跑；只能从原始黑白线稿重新上色。
- 其余 37 页快照完好。
- 建议：从原始线稿目录重新上色 001 一页（`--skip-color` 去掉，只处理 001），再继续。

---

## 7. ComfyUI 归属/锁文件陈旧（P2，可能误判掉线与阻塞 spawn）

- `E:\ComicTool\.comfy_owner.json` 内容：`{"pid": 10560, "cwd": "D:\AI\ComfyUI_Original_New\ComfyUI"}`，但 **pid 10560 当前并未运行**（实际在跑的是 31548/27940）。
- `.comfy_spawn.lock` 在**仓库根目录**（`core.py:43`），而 `.colorize.lock` 在哪工作目录，两套锁分散。
- 风险：掉线判定 / spawn 互斥若依赖 owner pid，陈旧记录会误判（"假掉线"）或阻塞新实例拉起——这正是此前"多实例假掉线卡死"的根因方向。
- 建议：spawn 前校验 owner pid 是否存活（`os.kill(pid,0)` 或查进程），不存活则清理 owner/lock 再继续；掉线判据不要只看端口，加 `/queue` 不可达或进程不存在双条件（`core.py:704-754` 已有 `/queue` 逻辑可复用）。

---

## 8. 其它（信息/待确认）

- **双进程同名**：31548（父）与 27940（子）命令行完全相同，是父进程自己 spawn 的子（PPID=31548）。请确认这是"看护/重入"设计，而不是重复跑两份（重复跑会抢同一批文件）。若无法解释，建议排查 spawn 逻辑。
- **死代码项已不存在**：早前 audit 提到的 `_apply_settings` / `_sync_upscale_state` 死调用，全仓库 grep 已找不到，无需处理。
- **3 个 ORPHAN config 参数**：早前 audit 记录有 3 个未使用的 config 常量，本次未重新定位，接手时可用 `grep` 交叉核对 `config.py` 常量的引用情况后删除。
- **超分阶段不做 inject**：`_write_back` 在 up 阶段（`keep_size=None` 且 png）走 `shutil.copy`，后处理被跳过（尺寸不一致本就无法回注）。属预期行为，不是 bug。

---

## 9. 关键文件索引

| 文件 | 作用 |
|---|---|
| `E:\ComicTool\batch_colorize.py` | 三阶段跑批主程序（color→real→up）。重点看 215/481/519/580/608/767/782/841 |
| `E:\ComicTool\core.py` | ComfyUI 交互、`submit_realistic_krea2`(1263)、spawn/owner/queue(23/43/704-754) |
| `E:\ComicTool\config.py` | 参数；**109-114 行注释与当前 0.60 修复直接矛盾**，需核对（见问题 2） |
| `E:\ComicTool\postproc.py` | `reinject_ink_detail`(87)/`apply`(126) 墨迹回注 |
| `work\EVA01_in\` | 44 页工作目录（就地覆盖），`.colorized.json` 状态 |
| `work\EVA01_color_snapshot\` | 38 页彩色底图快照（001 损坏） |
| `work\EVA01_contact_sheet.png` | 38 页缩略图，标注了哪些页有对白 |
| `work\EVA01_fix_compare_002.png` | 002 页 旧 vs 新 对比（注意：002 无文字） |
| `work\batch_rerun2.log` | 当前批次日志 |

---

## 10. 建议的接手顺序

1. **先停当前批次**（避免白烧 GPU，见第 1 节命令）。
2. 在 `026.png` / `036.png` 上做 denoise 1.0 vs 0.60 的文字保真 A/B（问题 2）。
3. 修指纹 bug（问题 3）与 seed 落盘（问题 4）——否则之后的调参/续跑都不可信。
4. 决定正式 denoise 后，修就地覆盖设计（问题 5）、补 001 上色（问题 6）、清陈旧锁（问题 7）。
5. 全章重跑一次，最后逐页抽查对白文字。
