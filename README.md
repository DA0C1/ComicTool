# ComicTool 漫画上色工具

Qwen-Image-2.1 补色 + 可选写实化 / VOSR2 超分，输出可直接打包 CBZ / PDF / HTML。

## 三个入口

| 入口 | 用途 | 是否就地覆盖原图 |
|---|---|---|
| `comic_downloader_gui.py` | 主界面：下载、补色、打包一条龙 | 是 |
| `batch_colorize.py` | 只做补色，可续跑，适合批处理 | 是 |
| `main.py` | 最简单的命令行，结果另存到 `_color.png` | 否 |

三条路径的画质处理完全一致（都经过 `postproc.py`），只是输出位置与功能范围不同。

## 前置

ComfyUI 需要能访问（默认 `127.0.0.1:8188`）。GUI 与 `batch_colorize.py` 会自动拉起
实例并在任务结束后关闭；`main.py` 不负责启动，需先手动开好。

## 常用命令

```bash
# 图形界面（推荐）
python comic_downloader_gui.py

# 批量补色：就地覆盖，可中断续跑
python batch_colorize.py --line-dir <黑白漫画目录> --out-dir <同目录>

# 补色 + 写实，指定写实强度档
python batch_colorize.py --line-dir <目录> --out-dir <同目录> --style realistic

# 命令行最简用法：结果另存，不改原图
python main.py <黑白漫画目录> -o <输出目录> [-r]
```

## 画质相关的两个概念

**白点归一化**（默认开）：补色会完全重绘画面，白底会泛米黄。写回前按原图纯白区
把白底拉回纯白，实测白底染色 0.0315 → 0.0069（−78%），而需上色区饱和度只掉 2.7%，
结构分 0.715 → 0.728。幂等，重跑无副作用。

**线条增强**（默认关）：重绘会吃掉网点和线条锐度，加步数无效（实测 15/20/28 步
高频比 0.175/0.180/0.173）。开启后按原图把墨迹高频回注回去：中度档结构分
0.728 → 0.779、强力档到 0.795，代价是需上色区饱和度降 17%~19%（颜色略浑）。
纯线稿、厚网点页建议开，彩页建议关。

```bash
# 命令行开线条增强（0=关，0.6 轻，1.0 中，1.4 强）
python batch_colorize.py --line-dir <目录> --out-dir <目录> --post-inject 1.0
```

## 配置

`config.py`：步数、分辨率上限、写实预设、后处理强度、路径等。
步数默认 20，**不建议为了画质加步数**（实测无收益，详见
`docs/漫画下载与AI补色-统一设计方案.md` 4.10 节）。

## 验证

```bash
python comic_downloader_gui.py --self-test    # 逻辑自检 44 项
python comic_downloader_gui.py --smoke-test   # 冒烟测试
python tools/wiring_audit.py                  # 前后端参数接线审计
python tools/test_lifecycle.py                # ComfyUI 生命周期
python tools/test_resume.py                   # 断点续跑
```
