# NAS sync setup

1. Configure an rclone remote named `NAS` with `rclone config`. On goldfish,
   connect to the `TP-Link_96CC` Wi-Fi network before syncing.
2. Run `nas-sync --list` and verify each local and remote directory exists.
   During preview/resync, one side may contain no files, but both sides cannot
   be empty. Empty directories are not synchronized.
3. Back up both sides. For each numbered pair, inspect
   `nas-sync --preview NUMBER`, then run `nas-sync --resync NUMBER` and enter
   `RESYNC` if the preview is acceptable. Previously initialized pairs also need
   this step if the empty-directory setting changed.

Alternatively, run `nas-sync --resync-all` to find uninitialized pairs and
pairs marked as needing resync, then type `RESYNC` once to proceed. It does not
preview file changes; back up both sides first. If a pair cannot pass the basic
directory checks, the command aborts without resyncing any pair.

`nas-sync --list` and `--resync-all` use a local state index for fast status
checks instead of contacting the NAS for every pair. A critical bisync failure
marks that pair as needing resync; manually changing or deleting rclone's state
files outside this command is not detected by the index.

**Resync can overwrite files and restore deleted files.** Once initialized,
normal synchronization also propagates deletions.

The service runs automatically. To request a sync now, run `nas-sync-now`.
If a sync fails, inspect `journalctl -u nas-sync -n 100`; if a resync is
required, back up and preview the affected pair before resyncing it again.