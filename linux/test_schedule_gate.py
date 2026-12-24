"""Exercise the schedule gate without touching local T3 state."""
# ruff: noqa: UP017 -- macOS system Python 3.9 uses timezone.utc.
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).parent / "bin" / "bench-schedule-gate"
LOADER = SourceFileLoader("bench_schedule_gate", str(SCRIPT))
GATE = module_from_spec(spec_from_loader(LOADER.name, LOADER))
LOADER.exec_module(GATE)
DAILY, WEEKLY = GATE.NAMES


class ScheduleGateTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "T3 state #1.sqlite"
        self.now = datetime(2026, 12, 21, 7, tzinfo=timezone.utc)  # Monday
        self.sql("""
            CREATE TABLE scheduled_tasks(task_id TEXT, prompt TEXT);
            CREATE TABLE orchestration_v2_projection_messages(
                message_id TEXT, role TEXT, payload_json TEXT, created_at TEXT, thread_id TEXT);
            CREATE TABLE orchestration_v2_projection_runs(
                thread_id TEXT, payload_json TEXT, requested_at TEXT, status TEXT);
            INSERT INTO scheduled_tasks VALUES
                ('daily','Scheduled run update-bench-daily: Read the file.'),
                ('weekly','Scheduled run cleanup-bench-weekly: Read the file.');
        """)

    def sql(self, script):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(script)

    def occurrence(self, task, status, start, message="message", *, linked=True):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?, 'user', ?, ?, 'thread')",
                       (message, json.dumps({"scheduledTaskId": task}), start.isoformat()))
            db.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('thread', ?, ?, ?)",
                       (json.dumps({"userMessageId": message} if linked else {}),
                        (start + timedelta(seconds=1)).isoformat(), status))

    def gate(self, name=DAILY, elapsed=0):
        return GATE.gate(name, self.db, self.now + timedelta(seconds=elapsed))

    def test_daily_starts_at_cron_time(self):
        self.assertEqual(self.gate(elapsed=-9001), (1, "not_due"))
        self.assertEqual(self.gate(elapsed=-9000), (0, "due"))

    def test_weekly_catches_up_a_missed_sunday(self):
        self.occurrence("weekly", "completed", self.now - timedelta(days=7))
        self.assertEqual(self.gate(WEEKLY), (0, "due"))

    def test_weekly_skips_when_sunday_completed(self):
        self.occurrence("weekly", "completed", self.now - timedelta(days=1), linked=False)
        self.assertEqual(self.gate(WEEKLY), (1, "not_due"))

    def test_daily_skips_when_current_slot_completed(self):
        self.occurrence("daily", "completed", self.now - timedelta(hours=2, minutes=30))
        self.assertEqual(self.gate(), (1, "not_due"))

    def test_each_active_status_blocks_dispatch(self):
        for status in GATE.ACTIVE:
            with self.subTest(status=status):
                self.sql("DELETE FROM orchestration_v2_projection_runs;"
                         "DELETE FROM orchestration_v2_projection_messages;")
                self.occurrence("daily", status, self.now - timedelta(days=1))
                self.assertEqual(self.gate(), (1, "active"))

    def test_message_id_prevents_another_task_run_being_counted(self):
        self.occurrence("weekly", "running", self.now - timedelta(hours=2), "weekly")
        self.occurrence("daily", "rolled_back", self.now - timedelta(hours=1), "daily")
        self.assertEqual(self.gate(), (0, "due"))

    def test_missing_database_is_read_only_and_allows_the_run(self):
        self.db.unlink()
        self.assertEqual(self.gate(), (0, "error_allow"))
        self.assertFalse(self.db.exists())

    def test_duplicate_tasks_are_a_history_error(self):
        self.sql("INSERT INTO scheduled_tasks SELECT * FROM scheduled_tasks WHERE task_id='daily';")
        self.assertEqual(self.gate(), (0, "error_allow"))

    def test_invalid_cli_usage_from_other_working_directory(self):
        result = subprocess.run([sys.executable, str(SCRIPT.resolve()), "../unknown"],
                                cwd=self.root, capture_output=True, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"usage:", result.stderr)

    def test_cli_uses_repo_definitions_from_another_directory_and_writes_nothing(self):
        env = dict(os.environ, HOME=str(self.root), T3CODE_HOME=str(self.root / "t3"),
                   T3_STATE_DB=str(self.db))
        before = sorted(self.root.rglob("*"))
        result = subprocess.run([sys.executable, "-B", str(SCRIPT.resolve()), WEEKLY],
                                cwd=self.root, env=env, capture_output=True, check=False)
        self.assertEqual((result.returncode, result.stdout), (0, b"due\n"))
        self.assertEqual(sorted(self.root.rglob("*")), before)


if __name__ == "__main__":
    unittest.main()
