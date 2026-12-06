# ComicTool 漫画下载 + AI 上色 / 写实 / 超分

Windows 桌面工具：下载漫画 → 文字检测 → Qwen 上色/补全 → Krea2 写实 → 贴回原文 → VOSR2 超分 → 打包 CBZ / PDF / HTML。

## 当前管线

```
原图
  → 缩到工作分辨率（1.5MP 网格）
  → PyTorch comictextdetector（CUDA）文字检测
  → Qwen 上色（12 步）
  → 文字区域涂绿 + Qwen 补全（12 步）
  → Krea2 写实（双采）
  → 原文字贴回
  → VOSR2 2x 超分
  → 输出
```

检测已从 ONNX Runtime 换成 **PyTorch + CUDA**，不再有 ORT 长进程死锁；模型只加载一次，约 0.1–0.2 秒/页。

## 安装

```bash
pip install -r requirements.txt
python tools/setup_detector.py
```

`setup_detector.py` 会下载：

- `work/ctd_pytorch/comictextdetector.pt`（约 77MB，PyTorch 权重）
- `work/ctd_pytorch/repo/`（dmMaze/comic-text-detector 推理代码）

`work/` 已在 `.gitignore`，模型和中间产物不会进仓库。

还需要一个可用的 ComfyUI（默认 `127.0.0.1:8188`），以及 `workflows/` 里的三个 API 工作流。

## 入口

| 入口 | 用途 |
|---|---|
| `comic_downloader_gui.py` | 主界面：下载、补色、写实、超分、打包一条龙 |
| `batch_colorize.py` | 只跑补色/写实/超分，可续跑 |

```bash
# GUI
python comic_downloader_gui.py

# 批量：就地覆盖，可中断续跑
python batch_colorize.py --line-dir <漫画目录> --out-dir <同目录> --style realistic

# 指定页
python batch_colorize.py --line-dir <目录> --out-dir <同目录> --v2 --only-files 0001.png
```

## 版本产物

漫画目录下会保留：

```
_versions/original/   原稿
_versions/color/      上色版
_versions/real/       写实版（贴字前）
主目录                最终 2x 成品
```

HTML 打包会按实际存在的版本生成阅读器（原版 / 上色 / 写实）。

## 已知限制

- 单卡串行：上色+补全约 150 秒/页，写实约 100 秒/页，超分约 20 秒/页，合计约 4.5–5 分钟/页。
- 纯黑/纯白/纯色页会跳过上色、补全、写实，只做原样复制 + 超分。
- 空文字掩膜不会提交补全，避免整页重绘。
- 文字检测模型为 GPL-3.0，仅用于个人合法内容。

## 目录

```
comic_downloader_gui.py   GUI / 下载 / 队列
batch_colorize.py         批量入口
pipeline_v2.py            检测→上色→补全→写实→贴字→超分
detect_worker.py          PyTorch CUDA 文字检测子进程
html_reader.py            HTML 三版本阅读器
library_organize.py       系列归类
workflows/                ComfyUI API 工作流
tools/setup_detector.py   下载检测模型与代码
```
