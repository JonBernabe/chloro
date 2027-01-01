import unittest
from unittest.mock import patch

import shell

DF_OUTPUT = (
    "Filesystem      Size  Used Avail Use% Mounted on\n"
    "C:\\             953G  660G  294G  70% /mnt/c\n"
)

class ShellAnswerTest(unittest.TestCase):
    def test_storage_question(self):
        with patch("shell.run_command", return_value=DF_OUTPUT):
            self.assertIn("294G", shell.shell_answer("How much storage is left?"))

    def test_command_failed(self):
        with patch("shell.run_command", return_value=None):
            self.assertIn("I couldn't check the storage", shell.shell_answer("How much storage is left?"))

    def test_other_question(self):
        self.assertIsNone(shell.shell_answer("What is the capital of France?"))

if __name__ == "__main__":
    unittest.main() 