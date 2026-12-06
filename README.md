# JwwExchange

A Windows desktop tool that converts Jw_cad (JWW) drawings to AutoCAD DXF/DWG, with title-block fitting, sheet splitting, merging, and PDF printing.

JwwExchange is a Python GUI for batch conversion: JWW files are read locally, written as DXF, then (optionally) converted to DWG with [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter). You can map colors, lineweights, text, and dimensions; match CAD title-block frames and fill attributes; split multi-sheet drawings; merge sheets; print PDFs; and save parameter schemes. Simplified Chinese JWW text is decoded through the bundled ezjww fork (GB18030/GBK). The interface supports drag-and-drop of files and folders.

## Screenshots

**Files and output.** Add JWW files or folders, choose the result directory, and point to ODA File Converter for DWG output. Parameter schemes can be saved and reloaded.

![Files and output tab](docs/screenshots/files-and-output.png)

**Processing modes.** Convert JWW → DXF → DWG, split sheets, merge DWGs, or print PDF. Split / merge / print can run through the program path (ODA / DXF) or a running CAD session.

![Processing modes tab](docs/screenshots/processing-modes.png)

**Title-block settings.** Enable frame fitting, set temporary JWW frame-line filters, and list CAD title-block drawings (A0–A3 and similar) with measured width and height.

![Title-block / 套图框 settings](docs/screenshots/titleblock-settings.png)

**Color and lineweight mapping.** Map JWW line colors (including auxiliary lines) to AutoCAD colors and polyline / auxiliary lineweights.

![JWW-to-CAD color and lineweight mapping](docs/screenshots/color-mapping.png)

## Features

- Batch JWW → DXF → DWG via ODA File Converter
- Color, lineweight, text, and dimension mapping
- Title-block matching and attribute fill
- Split multi-sheet DWG and merge sheets
- PDF printing
- Saved parameter schemes
- Simplified Chinese JWW text via the local ezjww fork (GB18030/GBK)
- Windows GUI with drag-and-drop

## Requirements

- Windows
- Python 3.9 or later (must match the local ezjww wheel; this repo ships `cp39-abi3-win_amd64`)
- [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter) for DWG output — **not** bundled in this repository

## Install

From the project root:

```bat
pip install -r requirements.txt
```

`requirements.txt` pins `ezjww` to the local fork wheel under `_vendor/ezjww/dist/`. That fork decodes ANSI text on mainland drawings as GB18030 / GBK; see `_vendor/ezjww/FORK.md`.

Drag-and-drop in the UI uses `_vendor/tkinterdnd2`.

## Run

Either:

```bat
run.bat
```

or:

```bat
python main.py
```

---

# 中文说明

将 Jw_cad（JWW）图纸转换为 DXF / DWG 的 Python 程序，并提供图框处理、分图、合并、PDF 打印等相关功能。英文介绍与界面截图见上文。

## 运行环境

- Windows
- Python 3.9 或更高版本（需与本地 ezjww wheel 兼容；本仓库提供的 wheel 标签为 `cp39-abi3-win_amd64`）
- 若需输出 DWG，请自行安装 [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter)。本仓库**不包含**该安装包或任何 ODA 安装文件。

## 安装依赖

在项目根目录执行：

```bat
pip install -r requirements.txt
```

`requirements.txt` 中的 `ezjww` 指向本地 fork 的 wheel（`_vendor/ezjww/dist/`）。该 fork 按 GB18030 / GBK 解码大陆图纸中的 ANSI 文本，说明见 `_vendor/ezjww/FORK.md`。

界面拖放使用 `_vendor/tkinterdnd2`。

## 启动

任选其一：

```bat
run.bat
```

或：

```bat
python main.py
```

## 目录说明

- `main.py`：程序入口
- `jww_to_dwg/`：转换与界面核心代码
- `tools/`：维护用脚本
- `tests/`：单元测试
- `docs/screenshots/`：README 界面截图
- `rules_template.json`：图层 / 文字替换等规则模板
- `_vendor/ezjww/`：ezjww 简体中文 fork 的说明、源码与预编译 wheel
- `_vendor/tkinterdnd2/`：Tk 拖放支持库

重新从源码构建 ezjww 时，请参阅 `_vendor/ezjww/FORK.md`（需要 Rust 工具链与 maturin）。

## 许可

应用程序源码随本仓库提供。`_vendor/ezjww` 遵循其目录内的 LICENSE（MIT）。ODA File Converter 为第三方专有软件，须由用户自行获取与安装。
