import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("GROQ_API_KEY", "test")  # these tests never call Groq

import coder


class CleanCodeTest(unittest.TestCase):
    def test_removes_fences(self):
        self.assertEqual(coder.clean_code("```python\nx = 1\n```"), "x = 1")

    def test_leaves_plain_code_alone(self):
        self.assertEqual(coder.clean_code("x = 1"), "x = 1")


class SaveCodeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "desktop"
        patcher = patch.dict(coder.PLACES, {"desktop": self.folder}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_saves_where_asked(self):
        path = coder.save_code("Desktop", "add.py", "x = 1")
        self.assertEqual(path, self.folder / "add.py")
        self.assertEqual(path.read_text(encoding="utf-8"), "x = 1\n")

    def test_never_overwrites(self):
        coder.save_code("desktop", "add.py", "first")
        with self.assertRaises(FileExistsError):
            coder.save_code("desktop", "add.py", "second")
        self.assertEqual((self.folder / "add.py").read_text(encoding="utf-8"), "first\n")

    def test_unknown_place(self):
        with self.assertRaises(ValueError):
            coder.save_code("windows", "add.py", "x = 1")

    def test_name_cannot_leave_the_folder(self):
        for name in ("../add.py", "..\\add.py", "C:\\add.py", "/add.py", "..", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                coder.save_code("desktop", name, "x = 1")


if __name__ == "__main__":
    unittest.main()
