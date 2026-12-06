import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jww_to_dwg.file_io import copy2_with_retry


class Copy2WithRetryTests(unittest.TestCase):
    def test_copies_file_successfully(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.txt"
            target = root / "nested" / "target.txt"
            source.write_text("hello", encoding="utf-8")
            copy2_with_retry(source, target)
            self.assertEqual(target.read_text(encoding="utf-8"), "hello")

    def test_retries_transient_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.txt"
            target = root / "target.txt"
            source.write_text("retry", encoding="utf-8")
            original_copy2 = None

            import jww_to_dwg.file_io as file_io

            original_copy2 = file_io.shutil.copy2
            attempts = {"count": 0}

            def flaky_copy2(src, dst):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    raise OSError(32, "The process cannot access the file because it is being used by another process")
                return original_copy2(src, dst)

            with mock.patch.object(file_io.shutil, "copy2", side_effect=flaky_copy2):
                with mock.patch.object(file_io.time, "sleep", return_value=None):
                    copy2_with_retry(source, target, retries=3, delay_seconds=0.01)

            self.assertEqual(target.read_text(encoding="utf-8"), "retry")
            self.assertEqual(attempts["count"], 2)


if __name__ == "__main__":
    unittest.main()
