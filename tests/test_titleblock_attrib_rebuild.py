import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.dxf_writer import finalize_and_save_dxf
from jww_to_dwg.titleblock import _rebuild_insert_attribs_from_attdef


class TitleblockAttribRebuildTests(unittest.TestCase):
    def test_rebuild_attribs_allows_zoom_extents_on_save(self) -> None:
        doc = ezdxf.new("AC1015")
        block = doc.blocks.new("A1")
        block.add_attdef("图号", insert=(700, 20), height=3)
        block.add_attdef("图名", insert=(700, 10), height=3)
        insert = doc.modelspace().add_blockref("A1", (0, 0))
        insert.add_attrib("图号", "OLD", (700, 20))
        insert.add_attrib("图名", "OLD", (700, 10))
        if insert.seqend is None:
            insert.new_seqend()

        rebuilt = _rebuild_insert_attribs_from_attdef(
            insert,
            {"图号": "199M11-H2-15-1", "图名": "图纸目录"},
        )
        self.assertTrue(rebuilt)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frame.dxf"
            finalize_and_save_dxf(doc, path)
            saved = ezdxf.readfile(str(path))
            self.assertEqual(len(list(saved.modelspace().query("INSERT"))), 1)


if __name__ == "__main__":
    unittest.main()
