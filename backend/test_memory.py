"""
test_memory.py — Tests for Chloro's long-term memory.
Uses a temporary folder, so your real chats are never read or changed.
Run with: python -m unittest test_memory
"""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import memory


class MemoryCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        for name, path in (("MEMORY_DIR", folder), ("CHATS", os.path.join(folder, "chats.jsonl")),
                           ("FACTS", os.path.join(folder, "facts.txt")),
                           ("ANNOUNCED", os.path.join(folder, "announced_emails.txt"))):
            patcher = patch.object(memory, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)

    def chat(self, *turns):
        for question, answer in turns:
            memory.save_turn(question, answer)


class TestChatLog(MemoryCase):
    def test_nothing_saved_yet(self):
        self.assertEqual(memory.recent_turns(10), [])
        self.assertEqual(memory.recall("anything at all"), [])
        self.assertEqual(memory.memory_context("hello"), "")

    def test_picks_up_the_last_turns_after_a_restart(self):
        self.chat(("one", "1"), ("two", "2"), ("three", "3"))
        self.assertEqual(memory.recent_turns(2), [
            {"role": "user", "content": "two"}, {"role": "assistant", "content": "2"},
            {"role": "user", "content": "three"}, {"role": "assistant", "content": "3"},
        ])

    def test_a_line_cut_short_by_a_crash_is_skipped(self):
        self.chat(("one", "1"))
        with open(memory.CHATS, "a", encoding="utf-8") as f:
            f.write('\n{"time": "2026-11-21 10:00", "user": "cut sh')  # a record cut off mid-write
        self.chat(("two", "2"))
        self.assertEqual([m["content"] for m in memory.recent_turns(5)], ["one", "1", "two", "2"])

    def test_unicode_survives(self):
        self.chat(("play The Marías", "Opening a search for The Marías, Sir."))
        self.assertEqual(memory.recent_turns(1)[0]["content"], "play The Marías")


class TestRecall(MemoryCase):
    def setUp(self):
        super().setUp()
        self.chat(("my dog's name is Max", "What a great name, Sir."),
                  ("what is the capital of Japan", "Tokyo, Sir."),
                  ("open spotify", "Opening Spotify, Sir."),
                  ("tell me a joke", "Why did the robot cross the road, Sir?"))

    def test_finds_the_related_old_chat(self):
        self.assertEqual([t["user"] for t in memory.recall("what's my dog's name?")], ["my dog's name is Max"])

    def test_unrelated_questions_recall_nothing(self):
        self.assertEqual(memory.recall("how hot is the sun?"), [])

    def test_skips_turns_already_in_the_live_conversation(self):
        self.assertEqual(memory.recall("capital of japan", skip_last=3), [])
        self.assertEqual(len(memory.recall("capital of japan", skip_last=1)), 1)

    def test_context_block_lists_the_recalled_chat(self):
        block = memory.memory_context("what's my dog's name?")
        self.assertTrue(block.startswith("[MEMORY]\nEarlier chats that may help:\n"))
        self.assertIn("Sir: my dog's name is Max | Chloro: What a great name, Sir.", block)


class TestFacts(MemoryCase):
    def test_remember_list_and_forget(self):
        self.assertEqual(memory.memory_answer("Remember that my favorite band is Kings of Leon"), "I'll remember that, Sir.")
        self.assertEqual(memory.memory_answer("please remember I start work at 9"), "I'll remember that, Sir.")
        self.assertEqual(memory.memory_answer("what do you remember about me?"),
                         "Here's what you asked me to remember, Sir. my favorite band is Kings of Leon. I start work at 9.")
        self.assertIn('- Sir said: "my favorite band is Kings of Leon"', memory.memory_context("hello"))

        self.assertEqual(memory.memory_answer("forget my favorite band"), "Forgotten, Sir.")
        self.assertEqual(memory._facts(), ["I start work at 9"])
        self.assertEqual(memory.memory_answer("forget my birthday"), "I don't have anything like that to forget, Sir.")

    def test_questions_about_the_past_are_not_stored_as_facts(self):
        for question in ("remember when we talked about spotify?", "do you remember my dog?",
                         "what is the capital of Japan?", "open spotify"):
            with self.subTest(question=question):
                self.assertIsNone(memory.memory_answer(question))
        self.assertEqual(memory._facts(), [])

    def test_nothing_remembered_yet(self):
        self.assertEqual(memory.memory_answer("what do you know about me"),
                         "You haven't asked me to remember anything yet, Sir.")


class TestAnnouncedEmails(MemoryCase):
    def test_saved_ids_come_back(self):
        self.assertEqual(memory.announced_emails(), set())
        memory.save_announced_email("a")
        memory.save_announced_email("b")
        self.assertEqual(memory.announced_emails(), {"a", "b"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
