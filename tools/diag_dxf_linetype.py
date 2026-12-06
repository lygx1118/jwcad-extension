#!/usr/bin/env python3
"""诊断：打印 DXF 头部与线型定义信息。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import ezdxf


def dump(path: Path) -> int:
    if not path.is_file():
        print(f"文件不存在：{path}")
        return 2
    try:
        doc = ezdxf.readfile(str(path))
    except Exception as exc:
        print(f"读取 DXF 失败：{exc}")
        return 3

    def hdr(key: str):
        try:
            return doc.header.get(key)
        except Exception:
            return None

    keys = ["$LTSCALE", "$CELTSCALE", "$PSLTSCALE", "$MSLTSCALE"]
    print("DXF header:")
    for k in keys:
        print(f"  {k}: {hdr(k)}")

    print("\nLinetypes in table:")
    try:
        for lt in doc.linetypes:
            name = str(lt.dxf.name)
            pattern = getattr(lt.dxf, "pattern", None)
            print(f"  - {name}: pattern={pattern}")
    except Exception as exc:
        print(f"读取线型表失败：{exc}")

    # Try to inspect a named DASHED linetype if present
    try:
        dashed = doc.linetypes.get("DASHED")
        if dashed is not None:
            print("\nDASHED linetype details:")
            print(f"  name: {dashed.dxf.name}")
            print(f"  pattern: {getattr(dashed.dxf,'pattern',None)}")
    except Exception:
        pass

    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Dump DXF linetype header and table info")
    p.add_argument("dxf", help="DXF file to inspect")
    args = p.parse_args(argv)
    return dump(Path(args.dxf))


if __name__ == "__main__":
    raise SystemExit(main())
