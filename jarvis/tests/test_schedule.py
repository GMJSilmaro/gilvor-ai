"""Scheduled briefings stay off until enable(), and reports use the run date."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from agent.schedule import check, disable, enable, load_state
from agent.tz import MANILA

NOW = datetime(2026, 12, 11, 9, 0, tzinfo=MANILA)


class ScheduleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.path = self.root / "schedule.json"
        self.reports = self.root / "reports"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_disabled_by_default_and_on_import(self) -> None:
        state = load_state(self.path)
        self.assertFalse(state["enabled"])
        self.assertFalse(self.path.exists())
        self.assertIsNone(check(self.path, root=self.reports, now=NOW))
        self.assertFalse(self.path.exists())
        self.assertFalse(self.reports.exists())

    def test_one_due_job_is_dated_with_the_run_date(self) -> None:
        enable(self.path)
        first = check(self.path, root=self.reports, now=NOW)
        assert first is not None
        self.assertEqual(first["run_date"], "2026-12-11")
        self.assertEqual(first["job"], "daily_technology")
        body = Path(first["path"]).read_text(encoding="utf-8")
        self.assertIn("run_date: 2026-12-11", body)
        self.assertIn("2026-12-11", Path(first["path"]).name)
        self.assertNotIn("breaking", body.lower())
        files = list((self.reports / "briefings").glob("*.md"))
        self.assertEqual(len(files), 1)
        saved = load_state(self.path)
        self.assertEqual(saved["jobs"]["daily_technology"]["last_run"], "2026-12-11")
        self.assertIsNone(saved["jobs"]["daily_ai"]["last_run"])

        second = check(self.path, root=self.reports, now=NOW)
        assert second is not None
        self.assertEqual(second["job"], "daily_ai")
        self.assertEqual(second["run_date"], "2026-12-11")
        self.assertEqual(len(list((self.reports / "briefings").glob("*.md"))), 2)

    def test_disable_stops_later_checks(self) -> None:
        enable(self.path)
        check(self.path, root=self.reports, now=NOW)
        disable(self.path)
        before = list((self.reports / "briefings").glob("*.md"))
        self.assertIsNone(check(self.path, root=self.reports, now=NOW))
        self.assertEqual(list((self.reports / "briefings").glob("*.md")), before)
        self.assertFalse(load_state(self.path)["enabled"])


if __name__ == "__main__":
    unittest.main()
