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


class CodeAnswerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        places = {name: self.root / name for name in ("workspace", "desktop")}
        patch.dict(coder.PLACES, places, clear=True).start()
        self.ask = patch.object(coder, "ask_coder", return_value="x = 1").start()
        self.addCleanup(patch.stopall)

    def test_leetcode_problem_is_saved_to_the_workspace(self):
        self.assertEqual(coder.code_answer("solve the two sum problem in leetcode"),
                         "I've saved two_sum.py to your workspace, Sir. I haven't tested it.")
        self.assertTrue((self.root / "workspace" / "two_sum.py").exists())

    def test_place_and_language(self):
        answer = coder.code_answer("Can you write a JavaScript function that adds numbers, and save it to my Desktop?")
        self.assertIn("adds_numbers.js to your desktop", answer)
        self.assertNotIn("esktop", self.ask.call_args.args[0])

    def test_c_is_not_mistaken_for_python(self):
        for question in ("write a C program that reverses a string", "write a program in C that reverses a string"):
            with self.subTest(question=question):
                self.assertIn(".c to your workspace", coder.code_answer(question))

    def test_second_copy_gets_a_number(self):
        coder.code_answer("solve two sum")
        self.assertIn("two_sum_2.py", coder.code_answer("solve two sum"))

    def test_unknown_place_writes_nothing(self):
        self.assertIn("can't save to school", coder.code_answer("write a python script to sort photos and save it to my school folder"))
        self.ask.assert_not_called()

    def test_other_requests_are_left_alone(self):
        for question in ("write an email to my boss", "solve 2x + 3 = 7", "make me laugh", "can you code?",
                         "can you code in python?", "what is a python function?", "how much storage is left?"):
            with self.subTest(question=question):
                self.assertIsNone(coder.code_answer(question))
        self.ask.assert_not_called()

    def test_groq_errors_are_spoken(self):
        self.ask.side_effect = coder.GroqError("no key")
        self.assertIn("Groq key", coder.code_answer("solve two sum"))


if __name__ == "__main__":
    unittest.main()
