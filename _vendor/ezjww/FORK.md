# ezjww 简体中文 fork

本目录是 [ezjww](https://github.com/monozukuri-ai/ezjww) 的本地 fork，供 JwwExchange 使用。

**不修改** GitHub 上的原项目。原仓库按日本 Jw_cad 习惯，把 ANSI `CString` 按 **CP932（Shift-JIS）** 解码。大陆图纸里这些字段实际是 **GBK / GB18030（代码页 936）**。用日文代码页读出来会变成半角片假名，再写成 AutoCAD 2000 就变成问号。

本 fork 约定：

- JWW ANSI `CString`：一律按 **GB18030**（含 GBK）解码
- JWC 定长名字 / 文本：同样按 **GB18030**
- JWW Unicode 标记（MFC `FF FE FF`）仍按 UTF-16LE

诊断码名仍为 `CP932_DECODE_REPLACED`（与上游 API 兼容），`details.encoding` 为 `gb18030`。

从本目录构建并安装：

```bat
pip install maturin
cd _vendor\ezjww
maturin build --release
pip install --force-reinstall dist\ezjww-*.whl
```
