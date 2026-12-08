"""Mapping and webhook checks. No network. No real tokens."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from agent.live_clickup import map_task
from agent.live_whatsapp import (
    append_messages,
    extract_messages,
    handle_webhook_get,
    handle_webhook_post,
    signature_ok,
)
from agent.tools import _items_for_query, live_plan_suggestions
from agent.tz import MANILA

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=MANILA)
APP_SECRET = "unit-test-app-secret"
VERIFY_TOKEN = "unit-test-verify"


def _due_ms(day: int, hour: int = 9) -> str:
    moment = datetime(2026, 12, day, hour, 0, tzinfo=MANILA)
    return str(int(moment.timestamp() * 1000))


def _sign(body: bytes, secret: str = APP_SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return "sha256=" + digest


class EnvCase(unittest.TestCase):
    def setUp(self) -> None:
        self._saved: dict[str, str | None] = {}

    def tearDown(self) -> None:
        for key, previous in self._saved.items():
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous

    def set_env(self, key: str, value: str | None) -> None:
        if key not in self._saved:
            self._saved[key] = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


class ClickUpMappingTests(unittest.TestCase):
    def test_due_or_overdue_task_maps_onto_inbox_item(self) -> None:
        task = {
            "id": "abc",
            "name": "ISMS Finden review",
            "due_date": _due_ms(7),
            "priority": {"priority": "urgent", "id": "1"},
            "status": {"status": "in progress"},
            "list": {"name": "Delivery"},
            "text_content": "Long note that should stay out of the preview.",
        }
        item = map_task(task, now=NOW)
        self.assertIsNotNone(item)
        assert item is not None
        self.assertEqual(item["source"], "ClickUp")
        self.assertEqual(item["subject"], "ISMS Finden review")
        self.assertEqual(item["priority"], "high")
        self.assertEqual(item["client"], "ISMS Finden")
        self.assertEqual(item["from"], "Delivery")
        self.assertNotIn("Long note", item["preview"])

    def test_due_today_keeps_low_priority(self) -> None:
        item = map_task(
            {
                "id": "today",
                "name": "Ship notes",
                "due_date": _due_ms(8, 18),
                "priority": {"priority": "low"},
                "text_content": "For BIR EIS Projects",
            },
            now=NOW,
        )
        self.assertIsNotNone(item)
        assert item is not None
        self.assertEqual(item["priority"], "low")
        self.assertEqual(item["client"], "BIR EIS Projects")
        self.assertNotIn("BIR EIS Projects", item["preview"])

    def test_future_and_undated_tasks_are_dropped(self) -> None:
        self.assertIsNone(
            map_task({"id": "later", "name": "Later", "due_date": _due_ms(9)}, now=NOW)
        )
        self.assertIsNone(
            map_task({"id": "none", "name": "No date", "due_date": None}, now=NOW)
        )


class WebhookTests(EnvCase):
    def setUp(self) -> None:
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.spool = Path(self.tmp.name) / "whatsapp-inbox.json"
        self.set_env("GILVOR_WHATSAPP_SPOOL_PATH", str(self.spool))
        self.set_env("GILVOR_WHATSAPP_APP_SECRET", APP_SECRET)
        self.set_env("GILVOR_WHATSAPP_VERIFY_TOKEN", VERIFY_TOKEN)

    def tearDown(self) -> None:
        self.tmp.cleanup()
        super().tearDown()

    def test_bad_signature_is_rejected_and_does_not_write(self) -> None:
        body = b'{"entry":[]}'
        status, payload = handle_webhook_post(body, "sha256=" + ("ab" * 32))
        self.assertEqual(status, 403)
        self.assertEqual(payload.get("error"), "invalid signature")
        self.assertFalse(signature_ok(body, "sha256=" + ("ab" * 32), APP_SECRET))
        self.assertFalse(self.spool.exists())

        signed = _sign(body)
        tampered = body + b" "
        status, payload = handle_webhook_post(tampered, signed)
        self.assertEqual(status, 403)
        self.assertFalse(self.spool.exists())

        status, _payload = handle_webhook_post(body, "")
        self.assertEqual(status, 403)
        self.assertFalse(self.spool.exists())

    def test_verify_challenge_requires_the_token(self) -> None:
        ok, challenge, _content = handle_webhook_get(
            {
                "hub.mode": ["subscribe"],
                "hub.verify_token": [VERIFY_TOKEN],
                "hub.challenge": ["12345"],
            }
        )
        self.assertEqual(ok, 200)
        self.assertEqual(challenge, "12345")
        blocked, echoed, _content = handle_webhook_get(
            {
                "hub.mode": ["subscribe"],
                "hub.verify_token": ["wrong-token"],
                "hub.challenge": ["12345"],
            }
        )
        self.assertEqual(blocked, 403)
        self.assertNotEqual(echoed, "12345")

    def test_spool_rejects_a_path_inside_the_repo(self) -> None:
        inside = Path(__file__).resolve().parent / "do-not-write-whatsapp.json"
        self.set_env("GILVOR_WHATSAPP_SPOOL_PATH", str(inside))
        body = json.dumps(_text_payload("wamid.inside", "hello")).encode("utf-8")
        status, payload = handle_webhook_post(body, _sign(body))
        self.assertEqual(status, 500)
        self.assertIn("inside the git repo", str(payload.get("error")))
        self.assertFalse(inside.exists())


class WhatsAppMappingTests(EnvCase):
    def setUp(self) -> None:
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.spool = Path(self.tmp.name) / "whatsapp-inbox.json"
        self.set_env("GILVOR_WHATSAPP_SPOOL_PATH", str(self.spool))
        self.set_env("GILVOR_WHATSAPP_APP_SECRET", APP_SECRET)

    def tearDown(self) -> None:
        self.tmp.cleanup()
        super().tearDown()

    def test_text_and_image_map_without_media(self) -> None:
        payload = {
            "entry": [
                {
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "contacts": [
                                    {
                                        "wa_id": "15550001111",
                                        "profile": {"name": "Mira"},
                                    }
                                ],
                                "messages": [
                                    {
                                        "from": "15550001111",
                                        "id": "wamid.text",
                                        "timestamp": "1733640000",
                                        "type": "text",
                                        "text": {"body": "Need the BIR EIS Projects checklist"},
                                    },
                                    {
                                        "from": "15550001111",
                                        "id": "wamid.image",
                                        "timestamp": "1733640060",
                                        "type": "image",
                                        "image": {"id": "media-999"},
                                    },
                                ],
                            },
                        }
                    ]
                }
            ]
        }
        rows = extract_messages(payload)
        self.assertEqual(rows[0]["from"], "Mira")
        self.assertIn("BIR EIS Projects", rows[0]["body"])
        self.assertEqual(rows[1]["body"], "[image]")
        self.assertNotIn("media-999", rows[1]["body"])

        raw = json.dumps(payload).encode("utf-8")
        status, result = handle_webhook_post(raw, _sign(raw))
        self.assertEqual(status, 200)
        self.assertEqual(result.get("stored"), 2)
        stored = self.spool.read_text(encoding="utf-8")
        self.assertNotIn("media-999", stored)
        self.assertIn("[image]", stored)
        self.assertNotIn(APP_SECRET, stored)

    def test_history_thread_maps_as_text(self) -> None:
        rows = extract_messages(
            {
                "entry": [
                    {
                        "changes": [
                            {
                                "field": "history",
                                "value": {
                                    "history": [
                                        {
                                            "threads": [
                                                {
                                                    "id": "15550002222",
                                                    "messages": [
                                                        {
                                                            "from": "15550002222",
                                                            "id": "wamid.history",
                                                            "timestamp": "1733640100",
                                                            "type": "text",
                                                            "text": {"body": "Earlier note"},
                                                        }
                                                    ]
                                                }
                                            ]
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                ]
            }
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "wamid.history")
        self.assertEqual(rows[0]["body"], "Earlier note")
        self.assertEqual(rows[0]["from"], "15550002222")

    def test_spool_dedupes_and_keeps_latest_200(self) -> None:
        first = json.dumps(_text_payload("wamid.same", "first")).encode("utf-8")
        second = json.dumps(_text_payload("wamid.same", "second")).encode("utf-8")
        self.assertEqual(handle_webhook_post(first, _sign(first))[0], 200)
        self.assertEqual(handle_webhook_post(second, _sign(second))[0], 200)
        saved = json.loads(self.spool.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["messages"]), 1)
        self.assertEqual(saved["messages"][0]["body"], "second")

        extra = [
            {
                "id": f"wamid.{index}",
                "from": "Ada",
                "body": "note",
                "time": f"2026-12-08T00:00:{index:02d}+08:00"
                if index < 60
                else f"2026-12-08T01:{index // 60:02d}:{index % 60:02d}+08:00",
            }
            for index in range(205)
        ]
        append_messages(extra)
        saved = json.loads(self.spool.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["messages"]), 200)
        ids = {row["id"] for row in saved["messages"]}
        self.assertNotIn("wamid.0", ids)
        self.assertIn("wamid.204", ids)


class InboxMergeTests(unittest.TestCase):
    def test_named_source_does_not_blank_the_others_on_a_broad_ask(self) -> None:
        data = {
            "items": [
                {"source": "Outlook", "subject": "Mail"},
                {"source": "ClickUp", "subject": "Task"},
            ],
            "sources": {
                "outlook": {"items": [{"source": "Outlook", "subject": "Mail"}]},
                "clickup": {"items": [{"source": "ClickUp", "subject": "Task"}]},
                "whatsapp": {
                    "items": [],
                    "error": "Waiting for the first WhatsApp webhook. Nothing was sent.",
                },
            },
        }
        clickup_items, clickup_notes = _items_for_query(data, "show clickup")
        self.assertEqual([item["subject"] for item in clickup_items], ["Task"])
        self.assertEqual(clickup_notes, [])
        everything, notes = _items_for_query(data, "inbox")
        self.assertEqual(
            [item["subject"] for item in everything],
            ["Mail", "Task"],
        )
        self.assertTrue(any(note.startswith("Waiting") for note in notes))

    def test_plan_lines_restate_loaded_work(self) -> None:
        lines = live_plan_suggestions(
            [
                {
                    "title": "Standup",
                    "start": "2026-12-08T09:00:00+08:00",
                    "end": "2026-12-08T09:30:00+08:00",
                }
            ],
            [
                {
                    "source": "Outlook",
                    "priority": "high",
                    "subject": "Contract",
                    "from": "Mira",
                },
                {
                    "source": "Outlook",
                    "priority": "low",
                    "subject": "Newsletter",
                    "from": "News",
                },
                {
                    "source": "ClickUp",
                    "priority": "normal",
                    "subject": "File the notes",
                    "from": "Delivery",
                },
                {
                    "source": "WhatsApp",
                    "priority": "normal",
                    "subject": "See you at 3",
                    "from": "Anton",
                    "received": "2026-12-08T08:00:00+08:00",
                },
            ],
        )
        blob = " ".join(lines).lower()
        self.assertNotIn("reply", blob)
        self.assertNotIn("send", blob)
        self.assertTrue(any("Contract" in line for line in lines))
        self.assertTrue(any("File the notes" in line for line in lines))
        self.assertTrue(any("Anton" in line for line in lines))
        self.assertFalse(any("Newsletter" in line for line in lines))


def _text_payload(message_id: str, body: str) -> dict:
    return {
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "contacts": [
                                {"wa_id": "15550001111", "profile": {"name": "Mira"}}
                            ],
                            "messages": [
                                {
                                    "from": "15550001111",
                                    "id": message_id,
                                    "timestamp": "1733640000",
                                    "type": "text",
                                    "text": {"body": body},
                                }
                            ],
                        },
                    }
                ]
            }
        ]
    }


if __name__ == "__main__":
    unittest.main()
