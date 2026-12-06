"""Regenerate dxf/ cache from frame DWG files using ODA only."""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from jww_to_dwg.oda_converter import convert_cad_folder, find_oda_executable

FRAME_DIR = Path(r"D:\Soft\Code\Ai_Test\TakeTK\图框文件-国内")


def regenerate(frame_dir: Path, *, oda_exe: Path) -> None:
    dwg_files = sorted(frame_dir.glob("*.dwg"))
    if not dwg_files:
        raise FileNotFoundError(f"目录中没有 DWG：{frame_dir}")

    cache_dir = frame_dir / "dxf"
    cache_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="regen_frame_dxf_") as temp_root:
        root = Path(temp_root)
        for dwg in dwg_files:
            dwg_in = root / "dwg_in"
            dxf_out = root / "dxf_out"
            if dwg_in.exists():
                shutil.rmtree(dwg_in)
            if dxf_out.exists():
                shutil.rmtree(dxf_out)
            dwg_in.mkdir()
            dxf_out.mkdir()
            shutil.copy2(dwg, dwg_in / dwg.name)
            completed = convert_cad_folder(
                dwg_in,
                dxf_out,
                oda_exe=oda_exe,
                output_version="ACAD2018",
                output_type="DXF",
                audit=True,
                hide_ui=True,
            )
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "").strip()
                raise RuntimeError(f"ODA 转换失败：{dwg.name} / {detail or completed.returncode}")
            produced = dxf_out / f"{dwg.stem}.dxf"
            if not produced.is_file():
                raise FileNotFoundError(f"ODA 未生成 DXF：{dwg.name}")
            target = cache_dir / produced.name
            shutil.copy2(produced, target)
            print(f"已更新缓存：{target.name}")


def main() -> int:
    oda_exe = find_oda_executable()
    if oda_exe is None:
        print("找不到 ODA File Converter。", file=sys.stderr)
        return 1
    regenerate(FRAME_DIR, oda_exe=oda_exe)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
