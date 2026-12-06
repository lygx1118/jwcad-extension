"""Patch 图号 attribute height in title-block DWG files."""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import ezdxf

from jww_to_dwg.oda_converter import convert_cad_folder, find_oda_executable
from jww_to_dwg.titleblock import _attrib_tag

TAG = "图号"
TARGET_HEIGHT = 4.0
FRAME_DIR = Path(r"D:\Soft\Code\Ai_Test\TakeTK\图框文件-国内")


def _save_doc(doc: ezdxf.document.Drawing, path: Path) -> None:
    # Keep GBK for mainland title blocks. Saving AC1032 as UTF-8 turns Chinese
    # ATTDEF tags into literal "\\U+XXXX" strings and breaks JwwExchange reads.
    doc.encoding = "gbk"
    doc.header["$DWGCODEPAGE"] = "ANSI_936"
    doc.saveas(str(path), encoding="gbk")


def patch_tuhao_height(dxf_path: Path) -> tuple[int, int]:
    doc = ezdxf.readfile(str(dxf_path), encoding="gbk")
    attdef_count = 0
    attrib_count = 0

    for block in doc.blocks:
        for attdef in block.query("ATTDEF"):
            if _attrib_tag(attdef) != TAG:
                continue
            attdef.dxf.height = TARGET_HEIGHT
            attdef_count += 1

    for layout in doc.layouts:
        for insert in layout.query("INSERT"):
            for attrib in insert.attribs:
                if _attrib_tag(attrib) != TAG:
                    continue
                attrib.dxf.height = TARGET_HEIGHT
                attrib_count += 1

    _save_doc(doc, dxf_path)
    return attdef_count, attrib_count


def convert_folder(
    input_dir: Path,
    output_dir: Path,
    *,
    oda_exe: Path,
    output_type: str,
) -> None:
    completed = convert_cad_folder(
        input_dir,
        output_dir,
        oda_exe=oda_exe,
        output_version="ACAD2018",
        output_type=output_type,
        audit=True,
        hide_ui=True,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(f"ODA 转换失败（{output_type}）：{detail or completed.returncode}")


def process_frame_dir(frame_dir: Path, *, oda_exe: Path) -> None:
    dwg_files = sorted(frame_dir.glob("*.dwg"))
    if not dwg_files:
        raise FileNotFoundError(f"目录中没有 DWG 图框文件：{frame_dir}")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = frame_dir / f"Bak_图号字高4前_{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=False)
    for dwg in dwg_files:
        shutil.copy2(dwg, backup_dir / dwg.name)

    dxf_cache_dir = frame_dir / "dxf"
    dxf_cache_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="patch_tuhao_") as temp_root:
        root = Path(temp_root)
        for dwg in dwg_files:
            print(f"\n=== {dwg.name} ===")
            dwg_in = root / "dwg_in"
            dxf_out = root / "dxf_out"
            dxf_in = root / "dxf_in"
            dwg_out = root / "dwg_out"
            for folder in (dwg_in, dxf_out, dxf_in, dwg_out):
                if folder.exists():
                    shutil.rmtree(folder)
                folder.mkdir(parents=True)

            shutil.copy2(dwg, dwg_in / dwg.name)
            convert_folder(dwg_in, dxf_out, oda_exe=oda_exe, output_type="DXF")

            dxf_path = dxf_out / f"{dwg.stem}.dxf"
            if not dxf_path.is_file():
                raise FileNotFoundError(f"ODA 未生成 DXF：{dxf_path}")

            attdef_count, attrib_count = patch_tuhao_height(dxf_path)
            print(f"  已修改 ATTDEF {attdef_count} 个、ATTRIB {attrib_count} 个 -> {TARGET_HEIGHT:g} mm")

            shutil.copy2(dxf_path, dxf_in / dxf_path.name)
            convert_folder(dxf_in, dwg_out, oda_exe=oda_exe, output_type="DWG")

            patched_dwg = dwg_out / dwg.name
            if not patched_dwg.is_file():
                raise FileNotFoundError(f"ODA 未生成 DWG：{patched_dwg}")

            shutil.copy2(patched_dwg, dwg)
            # Regenerate DXF cache from the final DWG via ODA to avoid ezdxf tag encoding issues.
            cache_in = root / "cache_in"
            cache_out = root / "cache_out"
            if cache_in.exists():
                shutil.rmtree(cache_in)
            if cache_out.exists():
                shutil.rmtree(cache_out)
            cache_in.mkdir()
            cache_out.mkdir()
            shutil.copy2(patched_dwg, cache_in / dwg.name)
            convert_folder(cache_in, cache_out, oda_exe=oda_exe, output_type="DXF")
            cache_dxf = cache_out / f"{dwg.stem}.dxf"
            if not cache_dxf.is_file():
                raise FileNotFoundError(f"ODA 未生成图框缓存 DXF：{cache_dxf.name}")
            shutil.copy2(cache_dxf, dxf_cache_dir / cache_dxf.name)
            print(f"  已写回 {dwg.name}，并更新缓存 {dxf_cache_dir / cache_dxf.name}")

    print(f"\n原始 DWG 已备份到：{backup_dir}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="批量把图框 DWG 中「图号」属性字高改为 4 mm。")
    parser.add_argument(
        "--frame-dir",
        type=Path,
        default=FRAME_DIR,
        help="图框 DWG 所在目录",
    )
    args = parser.parse_args(argv)

    oda_exe = find_oda_executable()
    if oda_exe is None:
        print("找不到 ODA File Converter，无法读写 DWG。", file=sys.stderr)
        return 1

    process_frame_dir(args.frame_dir.resolve(), oda_exe=oda_exe)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
