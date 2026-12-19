"""Offline unit tests for the NAS sync runner; no real NAS is accessed."""

import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock


spec = importlib.util.spec_from_file_location("nas_sync", Path(__file__).with_name("nas-sync.py"))
assert spec is not None and spec.loader is not None
nas_sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nas_sync)


class NasSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.local = self.home / "folder"
        self.local.mkdir()
        self.settings = {
            "rclone": "rclone",
            "notify": "notify-send",
            "bandwidthLimit": "5M",
            "locations": [{"local": str(self.local), "remote": "NAS:folder"}],
        }
        state = self.home / ".local/state/nas-sync"
        state.mkdir(parents=True)
        self.manifest = state / "initialized-no-empty-dirs.json"
        self.manifest.write_text(json.dumps([[str(self.local), "NAS:folder"]]))
        self.home_patch = mock.patch.object(nas_sync.Path, "home", return_value=self.home)
        self.home_patch.start()
        self.addCleanup(self.home_patch.stop)
        self.notifications = mock.patch.object(nas_sync, "notify")
        self.notify = self.notifications.start()
        self.addCleanup(self.notifications.stop)
        self.remote_patch = mock.patch.object(nas_sync, "check_remotes", return_value=True)
        self.remote_patch.start()
        self.addCleanup(self.remote_patch.stop)
        self.file_check_patch = mock.patch.object(nas_sync, "has_files", return_value=(1, ""))
        self.file_check_patch.start()
        self.addCleanup(self.file_check_patch.stop)
        nas_sync.stopping = False

    def test_missing_remote_notifies_and_stops_before_sync(self):
        self.remote_patch.stop()
        result = subprocess.CompletedProcess([], 0, stdout="Other:\n", stderr="")
        with mock.patch.dict(nas_sync.os.environ, {}, clear=True):
            with mock.patch.object(nas_sync.subprocess, "run", return_value=result) as process:
                self.assertEqual(nas_sync.run(self.settings, "sync"), 1)
        process.assert_called_once()
        self.assertIn("listremotes", process.call_args.args[0])
        self.assertEqual(self.notify.call_count, 1)
        message = self.notify.call_args.args[2]
        self.assertIn("NAS: is not configured", message)
        self.assertIn("rclone config", message)
        self.assertIn("name it NAS", message)

    def test_configured_remote_continues_to_sync(self):
        self.remote_patch.stop()
        result = subprocess.CompletedProcess([], 0, stdout="NAS:\n", stderr="")
        with mock.patch.object(nas_sync.subprocess, "run", return_value=result) as process, mock.patch.object(nas_sync, "run_bisync", return_value=0) as bisync:
            self.assertEqual(nas_sync.run(self.settings, "sync"), 0)
        process.assert_called_once()
        self.assertIn("bisync", bisync.call_args.args[0])
        self.notify.assert_not_called()

    def test_unreadable_config_does_not_claim_remote_is_missing(self):
        self.remote_patch.stop()
        result = subprocess.CompletedProcess([], 1, stdout="", stderr="config error")
        with mock.patch.object(nas_sync.subprocess, "run", return_value=result) as process:
            self.assertEqual(nas_sync.run(self.settings, "sync"), 1)
        process.assert_called_once()
        message = self.notify.call_args.args[2]
        self.assertIn("Cannot read rclone configuration", message)
        self.assertIn("rclone config", message)
        self.assertNotIn("not configured", message)

    def test_environment_remote_is_case_insensitive(self):
        self.remote_patch.stop()
        result = subprocess.CompletedProcess([], 0, stdout="nas:\n", stderr="")
        with mock.patch.dict(nas_sync.os.environ, {"RCLONE_CONFIG_NAS_TYPE": "sftp"}, clear=True):
            with mock.patch.object(nas_sync.subprocess, "run", return_value=result):
                self.assertTrue(nas_sync.check_remotes(self.settings, self.settings["locations"]))
        self.notify.assert_not_called()

    def test_normal_sync_never_resyncs(self):
        args = nas_sync.command(self.settings, self.settings["locations"][0], self.home, "sync")
        self.assertNotIn("--resync", args)
        self.assertNotIn("--resync-mode", args)
        self.assertNotIn("--check-access", args)
        self.assertNotIn("--create-empty-src-dirs", args)
        self.assertIn("--recover", args)
        self.assertEqual(args[args.index("--transfers") + 1], "1")

    def test_preview_is_read_only_resync(self):
        args = nas_sync.command(self.settings, self.settings["locations"][0], self.home, "preview")
        self.assertIn("--dry-run", args)
        self.assertIn("--resync", args)
        self.assertEqual(args[args.index("--resync-mode") + 1], "newer")

    def test_missing_local_root_never_starts_rclone(self):
        self.local.rmdir()
        with mock.patch.object(nas_sync.subprocess, "run") as process:
            self.assertEqual(nas_sync.run(self.settings, "sync"), 1)
        process.assert_not_called()
        self.assertFalse(self.local.exists())
        self.assertEqual(self.notify.call_args_list[0].args[1], "NAS sync problem")

    def test_failure_does_not_retry_with_resync(self):
        with mock.patch.object(nas_sync, "run_bisync", return_value=7) as process:
            self.assertEqual(nas_sync.run(self.settings, "sync"), 1)
        process.assert_called_once()
        self.assertNotIn("--resync", process.call_args.args[0])
        self.assertEqual(self.notify.call_args_list[0].args[1], "NAS sync problem")

    def test_interruption_is_not_reported_as_success(self):
        def interrupted(*args, **kwargs):
            nas_sync.stopping = True
            return 0

        with mock.patch.object(nas_sync, "run_bisync", side_effect=interrupted):
            self.assertEqual(nas_sync.run(self.settings, "sync"), 1)
        self.assertEqual(self.notify.call_args_list[0].args[1], "NAS sync problem")

    def test_resync_requires_interactive_confirmation(self):
        with mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=False):
            with mock.patch.object(nas_sync.subprocess, "run") as process:
                self.assertEqual(nas_sync.run(self.settings, "resync", 1), 1)
        process.assert_not_called()

    def test_existing_state_requires_new_resync(self):
        self.manifest.unlink()
        with mock.patch.object(nas_sync.subprocess, "run") as process:
            self.assertEqual(nas_sync.run(self.settings, "sync"), 1)
        process.assert_not_called()
        self.assertIn("needs initialization", self.notify.call_args_list[0].args[2])

    def test_change_sends_only_one_start_and_end_notification(self):
        def changed(_args, on_change):
            on_change()
            on_change()
            return 0

        with mock.patch.object(nas_sync, "run_bisync", side_effect=changed):
            self.assertEqual(nas_sync.run(self.settings, "sync"), 0)
        self.assertEqual([call.args[1] for call in self.notify.call_args_list],
                         ["NAS sync started", "NAS sync finished"])

    def test_wifi_mismatch_skips_sync_without_notifications(self):
        self.settings.update(networkSSID="Home", nmcli="nmcli")
        result = subprocess.CompletedProcess([], 0, stdout="no:Home\nyes:Other\n", stderr="")
        with mock.patch.object(nas_sync.subprocess, "run", return_value=result) as process:
            self.assertEqual(nas_sync.run(self.settings, "sync"), 0)
        process.assert_called_once()
        self.notify.assert_not_called()

    def test_wifi_match_and_error(self):
        self.settings.update(networkSSID="Home:5G", nmcli="nmcli")
        result = subprocess.CompletedProcess([], 0, stdout="yes:Home:5G\n", stderr="")
        with mock.patch.object(nas_sync.subprocess, "run", return_value=result):
            self.assertTrue(nas_sync.check_network(self.settings))
        failure = subprocess.CompletedProcess([], 1, stdout="", stderr="error")
        with mock.patch.object(nas_sync.subprocess, "run", return_value=failure):
            self.assertIsNone(nas_sync.check_network(self.settings))
        self.assertEqual(self.notify.call_args.args[1], "NAS sync problem")

    def test_change_stream_reports_queued_copy_delete_and_conflict(self):
        messages = [
            "No changes found",
            "- Path1    Queue copy to Path2       - example",
            "- Path2    Queue delete              - example",
            "- Path1    Renaming Path1 copy       - example",
            "- Path1    File is new               - Queue delete",
        ]
        process = mock.MagicMock()
        process.stderr = [json.dumps({"msg": message}) + "\n" for message in messages]
        process.wait.return_value = 0
        popen = mock.MagicMock()
        popen.__enter__.return_value = process
        with mock.patch.object(nas_sync.subprocess, "Popen", return_value=popen), mock.patch.object(nas_sync.sys, "stderr"):
            changed = mock.Mock()
            self.assertEqual(nas_sync.run_bisync(["rclone", "bisync"], changed), 0)
        self.assertEqual(changed.call_count, 3)

    def test_changed_run_still_reports_failure(self):
        def changed_then_failed(_args, on_change):
            on_change()
            return 7

        with mock.patch.object(nas_sync, "run_bisync", side_effect=changed_then_failed):
            self.assertEqual(nas_sync.run(self.settings, "sync"), 1)
        self.assertEqual([call.args[1] for call in self.notify.call_args_list],
                         ["NAS sync started", "NAS sync problem", "NAS sync finished"])

    def test_one_empty_side_is_allowed_for_preview_and_resync(self):
        self.file_check_patch.stop()
        for mode in ("preview", "resync"):
            for counts in ((0, 1), (1, 0)):
                responses = [
                    subprocess.CompletedProcess([], 0, stdout=json.dumps({"count": count, "bytes": 1}), stderr="")
                    for count in counts
                ] + [subprocess.CompletedProcess([], 0)]
                with self.subTest(mode=mode, counts=counts), \
                     mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), \
                     mock.patch("builtins.input", return_value="RESYNC"), \
                     mock.patch.object(nas_sync.subprocess, "run", side_effect=responses) as process:
                    self.assertEqual(nas_sync.run(self.settings, mode, 1), 0)
                self.assertEqual(process.call_count, 3)
                self.assertIn("bisync", process.call_args.args[0])

    def test_both_empty_sides_block_preview_and_resync(self):
        self.file_check_patch.stop()
        for mode in ("preview", "resync"):
            empty = subprocess.CompletedProcess([], 0, stdout='{"count": 0, "bytes": 0}', stderr="")
            with self.subTest(mode=mode), \
                 mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), \
                 mock.patch("builtins.input", return_value="RESYNC"), \
                 mock.patch.object(nas_sync.subprocess, "run", side_effect=[empty, empty]) as process:
                self.assertEqual(nas_sync.run(self.settings, mode, 1), 1)
            self.assertEqual(process.call_count, 2)

    def test_successful_resync_authorizes_pair(self):
        self.manifest.unlink()
        with mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), mock.patch("builtins.input", return_value="RESYNC"):
            with mock.patch.object(nas_sync.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
                self.assertEqual(nas_sync.run(self.settings, "resync", 1), 0)
        self.assertEqual(json.loads(self.manifest.read_text()), [[str(self.local), "NAS:folder"]])

    def test_unreadable_remote_blocks_preview(self):
        self.file_check_patch.stop()
        local = subprocess.CompletedProcess([], 0, stdout='{"count": 1, "bytes": 1}', stderr="")
        remote = subprocess.CompletedProcess([], 1, stdout="", stderr="connection failed")
        with mock.patch.object(nas_sync.subprocess, "run", side_effect=[local, remote]) as process:
            self.assertEqual(nas_sync.run(self.settings, "preview", 1), 1)
        self.assertEqual(process.call_count, 2)
        self.assertTrue(all("size" in call.args[0] for call in process.call_args_list))

    def test_failed_resync_revokes_old_authorization(self):
        with mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), mock.patch("builtins.input", return_value="RESYNC"):
            with mock.patch.object(nas_sync.subprocess, "run", return_value=subprocess.CompletedProcess([], 7)):
                self.assertEqual(nas_sync.run(self.settings, "resync", 1), 1)
        self.assertEqual(json.loads(self.manifest.read_text()), [])

    def test_needs_resync_classifies_missing_and_other_errors(self):
        location = self.settings["locations"][0]
        initialized = [[str(self.local), "NAS:folder"]]
        with mock.patch.object(nas_sync.subprocess, "run") as process:
            self.assertEqual(nas_sync.needs_resync(self.settings, location, self.home, []), (True, "not initialized"))
        process.assert_not_called()
        for returncode, output, expected in (
            (0, "", False),
            (7, "cannot read prior listing of Path1: no such file or directory", True),
            (7, "cannot find prior Path1 or Path2 listings", True),
            (7, "Bisync aborted. Must run --resync to recover", True),
            (7, "cannot read prior listing of Path1: permission denied", None),
            (1, "connection timed out", None),
        ):
            result = subprocess.CompletedProcess([], returncode, stdout="", stderr=output)
            with self.subTest(output=output), mock.patch.object(nas_sync.subprocess, "run", return_value=result):
                self.assertIs(nas_sync.needs_resync(self.settings, location, self.home, initialized)[0], expected)

    def test_resync_all_previews_and_confirms_only_needed_pairs(self):
        other = self.home / "other"
        other.mkdir()
        self.settings["locations"].append({"local": str(other), "remote": "NAS:other"})
        decisions = [(False, ""), (True, "not initialized")]
        with mock.patch.object(nas_sync, "needs_resync", side_effect=decisions), \
             mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), \
             mock.patch("builtins.input", return_value="RESYNC") as confirm, \
             mock.patch.object(nas_sync.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as process:
            self.assertEqual(nas_sync.run(self.settings, "resync-all"), 0)
        self.assertEqual(process.call_count, 2)
        self.assertIn("--dry-run", process.call_args_list[0].args[0])
        self.assertNotIn("--dry-run", process.call_args_list[1].args[0])
        self.assertEqual(process.call_args_list[1].args[0][2], str(other))
        confirm.assert_called_once()
        self.assertIn([str(other), "NAS:other"], json.loads(self.manifest.read_text()))

    def test_resync_all_decline_and_preview_failure_do_not_resync(self):
        for preview_code, answer in ((0, ""), (1, "RESYNC")):
            with self.subTest(preview_code=preview_code), \
                 mock.patch.object(nas_sync, "needs_resync", return_value=(True, "not initialized")), \
                 mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), \
                 mock.patch("builtins.input", return_value=answer), \
                 mock.patch.object(nas_sync.subprocess, "run", return_value=subprocess.CompletedProcess([], preview_code)) as process:
                self.assertEqual(nas_sync.run(self.settings, "resync-all"), 1)
            process.assert_called_once()
            self.assertIn("--dry-run", process.call_args.args[0])
            self.assertEqual(json.loads(self.manifest.read_text()), [[str(self.local), "NAS:folder"]])

    def test_resync_all_displays_and_previews_all_before_one_confirmation(self):
        other = self.home / "other"
        other.mkdir()
        self.settings["locations"].append({"local": str(other), "remote": "NAS:other"})
        calls = []
        output = io.StringIO()

        def execute(args, **kwargs):
            calls.append(("preview" if "--dry-run" in args else "resync", args[2]))
            return subprocess.CompletedProcess(args, 0)

        def confirm(_prompt):
            self.assertIn(str(self.local), output.getvalue())
            self.assertIn(str(other), output.getvalue())
            self.assertEqual(calls, [("preview", str(self.local)), ("preview", str(other))])
            return "RESYNC"

        with mock.patch.object(nas_sync, "needs_resync", return_value=(True, "not initialized")), \
             mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(nas_sync.sys, "stdout", output), \
             mock.patch("builtins.input", side_effect=confirm) as prompt, \
             mock.patch.object(nas_sync.subprocess, "run", side_effect=execute):
            self.assertEqual(nas_sync.run(self.settings, "resync-all"), 0)
        prompt.assert_called_once()
        self.assertEqual(calls, [("preview", str(self.local)), ("preview", str(other)),
                                 ("resync", str(self.local)), ("resync", str(other))])

    def test_resync_all_preview_failure_prevents_all_changes(self):
        other = self.home / "other"
        other.mkdir()
        self.settings["locations"].append({"local": str(other), "remote": "NAS:other"})
        results = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)]
        with mock.patch.object(nas_sync, "needs_resync", return_value=(True, "not initialized")), \
             mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), \
             mock.patch("builtins.input") as prompt, \
             mock.patch.object(nas_sync.subprocess, "run", side_effect=results) as process:
            self.assertEqual(nas_sync.run(self.settings, "resync-all"), 1)
        prompt.assert_not_called()
        self.assertEqual(process.call_count, 2)
        self.assertTrue(all("--dry-run" in call.args[0] for call in process.call_args_list))
        self.assertEqual(json.loads(self.manifest.read_text()), [[str(self.local), "NAS:folder"]])

    def test_resync_all_unknown_state_and_noninteractive_are_safe(self):
        with mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=False), \
             mock.patch.object(nas_sync.subprocess, "run") as process:
            self.assertEqual(nas_sync.run(self.settings, "resync-all"), 1)
        process.assert_not_called()
        with mock.patch.object(nas_sync, "needs_resync", return_value=(None, "cannot inspect")), \
             mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(nas_sync.subprocess, "run") as process:
            self.assertEqual(nas_sync.run(self.settings, "resync-all"), 1)
        process.assert_not_called()

    def test_resync_all_no_pairs_needed(self):
        with mock.patch.object(nas_sync, "needs_resync", return_value=(False, "")), \
             mock.patch.object(nas_sync.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(nas_sync.subprocess, "run") as process:
            self.assertEqual(nas_sync.run(self.settings, "resync-all"), 0)
        process.assert_not_called()


if __name__ == "__main__":
    unittest.main()