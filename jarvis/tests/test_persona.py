"""Persona lines, Serious Mode, and ask-router fields."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from agent.conversation import get_session, handle_ask
from agent.persona import (
    SERIOUS_ACTIVATED,
    bored_line,
    dry_humor,
    expects_reply,
    good_night_line,
    idle_lines,
    match_command,
    status_line,
)


_NORMAL_FIRST = [
    "Sir, are you still there?",
    "Sir? I'm beginning to think you've abandoned me.",
    "I could always start reorganizing your computer while you're away, sir. "
    "Just kidding... unless authorized.",
    "Very well, sir. I'll remain here. Try not to miss me too much.",
]


class PersonaLineTests(unittest.TestCase):
    def test_idle_lines_keep_order_and_do_not_repeat(self) -> None:
        lines = idle_lines("normal")
        self.assertEqual(lines[:4], _NORMAL_FIRST)
        self.assertGreater(len(lines), 4)
        self.assertEqual(len(lines), len(set(lines)))

    def test_serious_idle_is_two_professional_lines(self) -> None:
        lines = idle_lines("serious")
        self.assertEqual(len(lines), 2)
        blob = " ".join(lines).lower()
        self.assertNotIn("kidding", blob)
        self.assertNotIn("abandoned", blob)
        self.assertNotIn("miss me", blob)

    def test_humor_is_blocked_in_serious_mode(self) -> None:
        self.assertIsNone(dry_humor("serious", "Someone has to keep things running around here."))
        self.assertEqual(dry_humor("normal", "Still here, sir."), "Still here, sir.")
        self.assertEqual(bored_line("serious"), "No, sir.")
        self.assertNotIn("computer", bored_line("serious").lower())
        self.assertEqual(good_night_line("serious"), "Good night, sir.")
        self.assertNotIn("assuming", good_night_line("serious").lower())

    def test_expects_reply_for_questions_and_authorize(self) -> None:
        self.assertTrue(expects_reply("Are you there?", False))
        self.assertTrue(expects_reply("Done.", True))
        self.assertFalse(expects_reply("Done.", False))
        self.assertFalse(expects_reply("Stopped, sir.", False))

    def test_status_uses_the_real_activity(self) -> None:
        self.assertEqual(status_line("normal", "Opening Notepad"), "Opening Notepad.")
        self.assertEqual(status_line("serious", "Searching"), "Searching.")
        self.assertIn("someone has to", status_line("normal", None).lower())
        self.assertNotIn("someone has to", status_line("serious", None).lower())

    def test_commands_are_case_insensitive(self) -> None:
        self.assertEqual(match_command("gilvor, SERIOUS MODE."), "serious_mode")
        self.assertEqual(match_command("I'm back"), "im_back")
        self.assertEqual(match_command("stealth mode"), "stealth")
        self.assertIsNone(match_command("research stealth aircraft"))


class PersonaRouteTests(unittest.TestCase):
    def test_serious_and_normal_mode_lines(self) -> None:
        with patch("agent.conversation.chat_complete") as chat:
            serious = handle_ask("GILVOR, serious mode.", session_id="persona-mode")
            normal = handle_ask("GILVOR, normal mode.", session_id="persona-mode")
        chat.assert_not_called()
        self.assertEqual(serious["spoken"], SERIOUS_ACTIVATED)
        self.assertEqual(serious["mode"], "serious")
        self.assertTrue(serious["expects_reply"])
        self.assertFalse(serious["ended"])
        self.assertIsNone(serious["pending_confirm"])
        self.assertIsNone(serious["operation"])
        self.assertIsNone(serious["research"])
        self.assertEqual(normal["mode"], "normal")
        self.assertIn("normal mode restored", normal["spoken"].lower())
        self.assertNotIn("kidding", normal["spoken"].lower())
        self.assertFalse(normal["expects_reply"])

    def test_scripted_lines_do_not_call_the_model(self) -> None:
        with patch("agent.conversation.chat_complete") as chat:
            back = handle_ask("I'm back", session_id="persona-back")
            bored = handle_ask("Are you bored?", session_id="persona-bored")
            night = handle_ask("Good night", session_id="persona-night")
            stealth = handle_ask("I disappeared", session_id="persona-stealth")
        chat.assert_not_called()
        self.assertEqual(
            back["spoken"],
            "Welcome back, sir. I was beginning to enjoy the peace and quiet.",
        )
        self.assertIn("computer could certainly use", bored["spoken"])
        self.assertIn("Assuming you remember", night["spoken"])
        self.assertEqual(stealth["spoken"], "Sir, should I assume you've entered stealth mode?")
        self.assertTrue(stealth["expects_reply"])

    def test_serious_lines_drop_the_joke(self) -> None:
        handle_ask("GILVOR, serious mode.", session_id="persona-serious-lines")
        back = handle_ask("I'm back", session_id="persona-serious-lines")
        bored = handle_ask("Are you bored?", session_id="persona-serious-lines")
        night = handle_ask("Good night", session_id="persona-serious-lines")
        self.assertEqual(back["spoken"], "Welcome back, sir.")
        self.assertEqual(bored["spoken"], "No, sir.")
        self.assertEqual(night["spoken"], "Good night, sir.")
        self.assertEqual(night["mode"], "serious")

    def test_what_are_you_doing_speaks_the_running_label(self) -> None:
        session = get_session("persona-doing")
        session.mode = "normal"
        session.operation = {"status": "running", "label": "Opening Notepad"}
        result = handle_ask("GILVOR, what are you doing?", session_id="persona-doing")
        self.assertIn("Opening Notepad", result["spoken"])
        self.assertNotIn("someone has to", result["spoken"].lower())

    def test_stop_ends_the_conversation(self) -> None:
        result = handle_ask("GILVOR, stop.", session_id="persona-stop")
        self.assertTrue(result["ended"])
        self.assertFalse(result["expects_reply"])
        self.assertEqual(result["spoken"], "Stopped, sir.")

    def test_computer_intent_requires_serious_mode(self) -> None:
        with patch("agent.computer.subprocess.Popen") as popen:
            result = handle_ask("open notepad", session_id="persona-locked")
        popen.assert_not_called()
        self.assertIn("Serious Mode is required", result["spoken"])
        self.assertEqual(result["mode"], "normal")
        self.assertEqual(result["operation"]["status"], "refused")

    def test_greeting_keeps_the_new_fields(self) -> None:
        result = handle_ask("hi", session_id="persona-hi")
        for key in (
            "spoken",
            "card",
            "tool",
            "mode",
            "expects_reply",
            "operation",
            "research",
            "pending_confirm",
            "ended",
        ):
            self.assertIn(key, result)
        self.assertEqual(result["mode"], "normal")
        self.assertIsInstance(result["expects_reply"], bool)
        self.assertIsInstance(result["ended"], bool)


if __name__ == "__main__":
    unittest.main()
