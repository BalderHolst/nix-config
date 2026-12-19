#!/usr/bin/env python3
"""Run one conservative rclone bisync pass, or review/rebuild its state."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile


stopping = False


def request_stop(_signum, _frame):
    # systemd also sends SIGINT to rclone, which then saves its state gracefully.
    global stopping
    stopping = True


def notify(settings, title, message, urgency="normal"):
    print(f"{title}: {message}", flush=True)
    env = os.environ.copy()
    runtime = f"/run/user/{os.getuid()}"
    env.setdefault("XDG_RUNTIME_DIR", runtime)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    try:
        subprocess.run(
            [settings["notify"], "--app-name=NAS sync", "--urgency", urgency, title, message],
            env=env, check=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Desktop notification unavailable: {error}", file=sys.stderr, flush=True)


def command(settings, location, state_dir, mode):
    args = [
        settings["rclone"], "bisync", location["local"], location["remote"],
        "--workdir", str(state_dir / "bisync"),
        "--resilient", "--recover", "--max-lock", "2m",
        "--links", "--transfers", "1",
        "--checkers", "2", "--multi-thread-streams", "1",
        "--bwlimit", settings["bandwidthLimit"], "--contimeout", "15s",
        "--timeout", "2m", "--retries", "2",
    ]
    if mode in ("preview", "resync"):
        args += ["--resync", "--resync-mode", "newer", "--verbose"]
    if mode == "preview":
        args.append("--dry-run")
    return args


def check_network(settings):
    ssid = settings.get("networkSSID")
    if ssid is None:
        return True
    try:
        result = subprocess.run(
            [settings["nmcli"], "--terse", "--escape", "no", "--fields", "ACTIVE,SSID",
             "device", "wifi", "list", "--rescan", "no"],
            capture_output=True, text=True, timeout=15, check=False,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        notify(settings, "NAS sync problem", f"Cannot check Wi-Fi: {error}. Check NetworkManager.", "critical")
        return None
    if result.returncode:
        notify(settings, "NAS sync problem", "Cannot check Wi-Fi. Check NetworkManager and the system journal.", "critical")
        return None
    return any(line == f"yes:{ssid}" for line in result.stdout.splitlines())


def check_remotes(settings, locations):
    # Local paths and on-the-fly backends do not require a named remote.
    names = set()
    for location in locations:
        prefix, separator, _ = location["remote"].partition(":")
        if separator and prefix and "/" not in prefix:
            names.add(prefix.split(",", 1)[0])
    if not names:
        return True

    try:
        result = subprocess.run(
            [settings["rclone"], "listremotes", "--ask-password=false"],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        result = None
    if result is None or result.returncode != 0:
        notify(settings, "NAS sync problem",
               "Cannot read rclone configuration. Run 'rclone config' as your user; "
               "check its permissions and unlock any encrypted configuration for the service.",
               "critical")
        return False

    available = set(result.stdout.splitlines())
    for name in sorted(names):
        # Environment-defined rclone remote names are case-insensitive.
        if f"{name}:" not in available and not os.environ.get(f"RCLONE_CONFIG_{name.upper()}_TYPE"):
            notify(settings, "NAS sync problem",
                   f"Rclone remote {name}: is not configured. Run 'rclone config', "
                   f"choose 'n' for a new remote, name it {name}, and enter your NAS connection details.",
                   "critical")
            return False
    return True


def has_files(settings, path):
    """Return the recursive file count, or None when the path can't be checked."""
    try:
        result = subprocess.run(
            [settings["rclone"], "size", path, "--json", "--links",
             "--ask-password=false", "--contimeout", "15s", "--timeout", "2m"],
            capture_output=True, text=True, timeout=300, check=False,
        )
        if result.returncode:
            return None, f"Cannot inspect {path}: {result.stderr.strip()}"
        count = json.loads(result.stdout)["count"]
        if not isinstance(count, int) or count < 0:
            raise ValueError("invalid file count")
        return count, ""
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as error:
        return None, f"Cannot inspect {path}: {error}"


def save_initialized(path, pairs):
    # Replace atomically, so an interruption cannot authorize a partial update.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as file:
        temporary = file.name
        try:
            json.dump(pairs, file)
            file.flush()
            os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def run_bisync(args, on_change):
    """Stream rclone's logs without buffering an entire sync in memory."""
    with subprocess.Popen(
        args + ["--verbose", "--use-json-log", "--color", "NEVER"],
        stderr=subprocess.PIPE, text=True, errors="replace",
    ) as process:
        assert process.stderr is not None
        for line in process.stderr:
            print(line, end="", file=sys.stderr, flush=True)
            try:
                entry = json.loads(line)
                message = entry.get("msg", "")
                if isinstance(message, str) and re.match(
                    r"^-\s*Path[12]\s+(?:Queue copy to|Queue delete|Renaming Path[12] copy)\b",
                    message,
                ):
                    on_change()
            except (ValueError, AttributeError):
                continue
        return process.wait()


def needs_resync(settings, location, state_dir, initialized):
    """Identify missing baselines without treating connection failures as resyncs."""
    if [location["local"], location["remote"]] not in initialized:
        return True, "not initialized"
    try:
        result = subprocess.run(
            command(settings, location, state_dir, "sync")
            + ["--check-sync=only", "--ask-password=false", "--color", "NEVER"],
            capture_output=True, text=True, timeout=300, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, f"Unable to inspect bisync state: {error}"
    if result.returncode == 0:
        return False, ""
    text = result.stderr.lower()
    if (
        ("cannot read prior listing" in text and "no such file or directory" in text)
        or "cannot find prior path1 or path2 listings" in text
        or "must run --resync" in text
    ):
        return True, "rclone reports missing or invalid bisync state"
    return None, f"Unable to inspect bisync state for {location['local']}: {result.stderr.strip()}"


def check_pair(settings, local, remote):
    if not Path(local).is_dir():
        return f"Local folder {local} is missing; restore or create it after checking the NAS."
    counts = []
    for path in (local, remote):
        count, error = has_files(settings, path)
        if count is None:
            return error
        counts.append(count)
    if not any(counts):
        return f"Both {local} and {remote} contain no files; skipping this pair. Add files to one side before previewing or resyncing."
    return None


def run(settings, mode, selection=None):
    locations = settings["locations"]
    if selection is not None:
        if selection < 1 or selection > len(locations):
            print("Invalid pair number; run nas-sync --list.", file=sys.stderr)
            return 2
        locations = [locations[selection - 1]]

    network = check_network(settings)
    if network is None:
        return 1
    if not network:
        print(f"NAS sync skipped: connect to Wi-Fi {settings['networkSSID']} first.", flush=True)
        return 0 if mode == "sync" else 1

    if not check_remotes(settings, locations):
        return 1

    state_dir = Path.home() / ".local/state/nas-sync"
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state_dir / "runner.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another nas-sync run is active; try again after it finishes.", file=sys.stderr)
            return 0 if mode == "sync" else 1

        (state_dir / "bisync").mkdir(exist_ok=True, mode=0o700)
        # A separate manifest makes upgrading from --create-empty-src-dirs fail
        # closed until each pair has been deliberately resynced with new flags.
        manifest = state_dir / "initialized-no-empty-dirs.json"
        if manifest.exists():
            try:
                initialized = json.loads(manifest.read_text(encoding="utf-8"))
                if not isinstance(initialized, list):
                    raise ValueError("expected a list")
            except (OSError, ValueError) as error:
                message = f"Cannot read sync initialization state: {error}. Inspect {manifest} and restore it from backup."
                notify(settings, "NAS sync problem", message, "critical")
                return 1
        else:
            initialized = []

        errors = []
        if mode == "resync-all":
            if not sys.stdin.isatty():
                print("Bulk resync requires an interactive terminal.", file=sys.stderr)
                return 1
            needed = []
            for number, location in enumerate(locations, 1):
                if stopping:
                    return 1
                required, reason = needs_resync(settings, location, state_dir, initialized)
                if required is None:
                    errors.append(reason)
                elif required:
                    print(f"Pair {number}: {location['local']} <-> {location['remote']}: {reason}", flush=True)
                    needed.append(location)
            locations = needed
            if errors:
                for error in errors:
                    print(error, file=sys.stderr, flush=True)
                print("Unable to check every pair; no pairs were resynced.", file=sys.stderr)
                return 1
            if not locations and not errors:
                print("No pairs require resync.")
                return 0
            print("WARNING: resync can overwrite files and restore deleted files. "
                  "Back up both sides and review all previews.", flush=True)
            for location in locations:
                if stopping:
                    print("Bulk resync interrupted; no pairs were resynced.", file=sys.stderr)
                    return 1
                local, remote = location["local"], location["remote"]
                error = check_pair(settings, local, remote)
                if error:
                    errors.append(error)
                    continue
                print(f"Previewing {local} <-> {remote}", flush=True)
                try:
                    preview = subprocess.run(command(settings, location, state_dir, "preview"), check=False)
                    if preview.returncode:
                        errors.append(f"{local}: preview failed with exit code {preview.returncode}.")
                except OSError as error:
                    errors.append(f"{local}: could not start preview: {error}")
            if errors or stopping:
                for error in errors:
                    print(error, file=sys.stderr, flush=True)
                print("Bulk preview incomplete; no pairs were resynced.", file=sys.stderr)
                return 1
            if input("Type RESYNC to confirm all listed pairs: ") != "RESYNC":
                print("Bulk resync cancelled; no pairs were resynced.")
                return 1

        if mode == "resync":
            print("WARNING: resync can overwrite files and restore deleted files. "
                  "Back up both sides and inspect --preview first.", flush=True)
            if not sys.stdin.isatty() or input("Type RESYNC to continue: ") != "RESYNC":
                print("Resync cancelled.")
                return 1

        changed = False

        def on_change():
            nonlocal changed
            if not changed:
                changed = True
                notify(settings, "NAS sync started", "Changes detected; synchronizing folders.")

        for location in locations:
            if stopping:
                errors.append("Sync was interrupted; it will retry on the next timer run.")
                break
            local = location["local"]
            remote = location["remote"]
            pair = [local, remote]
            if mode == "sync" and pair not in initialized:
                errors.append(f"{local} needs initialization after the empty-directory setting changed. "
                              "Back up both sides, then use nas-sync --list, --preview and --resync for this pair.")
                continue
            if mode in ("preview", "resync", "resync-all"):
                error = check_pair(settings, local, remote)
                if error:
                    errors.append(error)
                    continue
            elif not Path(local).is_dir():
                errors.append(f"Local folder {local} is missing; restore or create it after checking the NAS.")
                continue
            print(f"Syncing {local} <-> {remote}", flush=True)
            try:
                if mode in ("resync", "resync-all") and pair in initialized:
                    initialized.remove(pair)
                    save_initialized(manifest, initialized)
                args = command(settings, location, state_dir, "resync" if mode == "resync-all" else mode)
                if mode == "sync":
                    returncode = run_bisync(args, on_change)
                else:
                    returncode = subprocess.run(args, check=False).returncode
                if returncode:
                    errors.append(f"{local}: rclone exited {returncode}.")
                elif mode in ("resync", "resync-all") and not stopping:
                    if pair not in initialized:
                        initialized.append(pair)
                    save_initialized(manifest, initialized)
            except OSError as error:
                errors.append(f"{local}: could not start rclone: {error}")

        if stopping and not any("interrupted" in error for error in errors):
            errors.append("Sync was interrupted; it will retry on the next timer run.")
        if errors:
            for error in errors:
                print(error, file=sys.stderr, flush=True)
            advice = ("Check NAS access and 'journalctl -u nas-sync -n 100'. "
                      "For initial setup or a required resync, see nas-sync --help.")
            if mode == "sync":
                notify(settings, "NAS sync problem", f"{errors[0]} {advice}", "critical")
                if changed:
                    notify(settings, "NAS sync finished", f"Failed for {len(errors)} folder(s); see the problem notification.")
            else:
                print(advice, file=sys.stderr)
            return 1
        if mode == "sync" and changed:
            notify(settings, "NAS sync finished", "All configured folders are up to date.")
        return 0


def main():
    parser = argparse.ArgumentParser(
        description="Periodically sync configured NAS pairs, without automatic resync.",
        epilog="Configure the NAS: remote and ensure both folders exist and at least one contains files. "
               "Back up both sides. Use --list, --preview NUMBER, then --resync NUMBER to "
               "initialize or recover one pair. Resync may overwrite files and resurrect deletions. "
               "Check 'journalctl -u nas-sync -n 100' for service errors.",
    )
    parser.add_argument("--config", required=True, help=argparse.SUPPRESS)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--list", action="store_true", help="list numbered sync pairs")
    actions.add_argument("--preview", type=int, metavar="NUMBER", help="dry-run a resync of one pair")
    actions.add_argument("--resync", type=int, metavar="NUMBER", help="interactively initialize or recover one pair")
    actions.add_argument("--resync-all", action="store_true", help="preview all pairs needing resync and confirm once")
    args = parser.parse_args()
    with open(args.config, encoding="utf-8") as file:
        settings = json.load(file)
    if args.list:
        for index, location in enumerate(settings["locations"], 1):
            print(f"{index}: {location['local']} <-> {location['remote']}")
        return 0
    signal.signal(signal.SIGINT, request_stop)
    try:
        if args.preview is not None:
            return run(settings, "preview", args.preview)
        if args.resync is not None:
            return run(settings, "resync", args.resync)
        if args.resync_all:
            return run(settings, "resync-all")
        return run(settings, "sync")
    except OSError as error:
        message = f"Cannot run NAS sync: {error}. Check permissions and free space in ~/.local/state/nas-sync."
        if args.preview is None and args.resync is None and not args.resync_all:
            notify(settings, "NAS sync problem", message, "critical")
        else:
            print(message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())