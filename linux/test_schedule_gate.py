"""Exercise the schedule gate without touching local T3 state."""
# ruff: noqa: UP017 -- macOS system Python 3.9 uses timezone.utc.
import fcntl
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
from unittest.mock import patch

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
        self.state = self.root / "state"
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
        return GATE.gate(name, self.state, self.db, self.now + timedelta(seconds=elapsed))

    def test_daily_starts_at_cron_time_and_reserves_dispatch(self):
        self.assertEqual(self.gate(elapsed=-9001), (1, "not_due"))
        self.assertEqual(self.gate(elapsed=-9000), (0, "due"))
        self.assertEqual(self.gate(elapsed=-8701), (1, "dispatch_cooldown"))
        self.assertEqual(self.gate(elapsed=-8700), (0, "due"))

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

    def test_missing_database_is_read_only_and_errors_cool_down(self):
        self.db.unlink()
        self.assertEqual(self.gate(), (0, "error_allow"))
        self.assertFalse(self.db.exists())
        self.assertEqual(self.gate(elapsed=300), (1, "error_cooldown"))
        self.assertEqual(self.gate(elapsed=3600), (0, "error_allow"))

    def test_future_stamps_do_not_delay_recovery_after_clock_reset(self):
        self.db.unlink()
        self.assertEqual(self.gate(), (0, "error_allow"))
        self.assertEqual(self.gate(elapsed=-1), (0, "error_allow"))
        self.assertEqual(self.gate(elapsed=-1), (1, "dispatch_cooldown"))

    def test_dispatch_and_error_stamps_are_private(self):
        self.db.unlink()
        old_umask = os.umask(0)
        try:
            self.assertEqual(self.gate(), (0, "error_allow"))
        finally:
            os.umask(old_umask)
        for suffix in ("dispatch-ts", "error-ts"):
            self.assertEqual((self.state / f"{DAILY}.{suffix}").stat().st_mode & 0o777, 0o600)

    def test_cli_writes_dedicated_log_unless_disabled(self):
        t3_home = self.root / "t3"
        logs = t3_home / "userdata" / "logs"
        env = dict(os.environ, T3CODE_HOME=str(t3_home), T3_STATE_DB=str(self.db),
                   BENCH_SCHEDULE_STATE_DIR=str(self.state))
        env.pop("BENCH_SCHEDULE_LOG_FILE", None)
        env.pop("GATE_NO_LOG", None)
        command = [sys.executable, str(SCRIPT.resolve()), WEEKLY]
        self.assertEqual(subprocess.run(command, check=False, env=dict(env, GATE_NO_LOG="1")).returncode, 0)
        self.assertFalse(logs.exists())
        self.assertEqual(subprocess.run(command, check=False, env=env).returncode, 1)
        self.assertTrue((logs / "bench-gate.ndjson").exists())
        self.assertFalse((logs / "gate.ndjson").exists())

    def test_duplicate_tasks_are_a_history_error(self):
        self.sql("INSERT INTO scheduled_tasks SELECT * FROM scheduled_tasks WHERE task_id='daily';")
        self.assertEqual(self.gate(), (0, "error_allow"))
        self.assertEqual(self.gate(elapsed=300), (1, "error_cooldown"))

    def test_nonblocking_lock_prevents_concurrent_gate(self):
        self.state.mkdir()
        with (self.state / f"{DAILY}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.gate(), (1, "locked"))
        self.assertEqual(self.gate(), (0, "due"))

    def test_log_rotates_with_compact_records(self):
        log = self.root / "logs" / "gate.ndjson"
        with patch.object(GATE, "LOG_LIMIT", 1):
            GATE.log_decision(log, DAILY, self.now, "due")
            GATE.log_decision(log, WEEKLY, self.now, "active")
        self.assertEqual(json.loads(log.read_text())["reason"], "active")
        self.assertEqual(json.loads(log.with_suffix(".ndjson.1").read_text())["name"], DAILY)

    def test_invalid_cli_usage_from_other_working_directory(self):
        result = subprocess.run([sys.executable, str(SCRIPT.resolve()), "../unknown"],
                                cwd=self.root, capture_output=True, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"usage:", result.stderr)

    def test_cli_uses_repo_definitions_and_overrides_from_other_directory(self):
        log = self.root / "gate.ndjson"
        env = dict(os.environ, T3_STATE_DB=str(self.db), BENCH_SCHEDULE_LOG_FILE=str(log),
                   BENCH_SCHEDULE_STATE_DIR=str(self.state))
        result = subprocess.run([sys.executable, str(SCRIPT.resolve()), WEEKLY],
                                cwd=self.root, env=env, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(log.read_text())["reason"], "due")


if __name__ == "__main__":
    unittest.main()
