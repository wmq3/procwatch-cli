# Design notes

`procwatch` uses the PID file as the only source of truth. It does not inspect process names or command lines.

## Watch loop

1. Read the PID file.
2. Treat a positive PID as alive when `os.kill(pid, 0)` does not raise `ProcessLookupError`.
3. If the PID is missing or dead, record the first missing timestamp.
4. Spawn the restart command after the cooldown has elapsed.
5. Persist counters in an optional JSON state file.

## Restart policy

The cooldown prevents a tight loop when the restart command exits immediately. `--max-restarts 0` means unlimited restarts. Any positive value stops the watcher with exit code 3 after that many spawns.

## PID file edge cases

- Empty files and non-integer files are treated as missing.
- A missing file is not fatal; it can appear later.
- Permission errors from `os.kill` are treated as alive because the process exists but is owned by another user.

## Limits

The watcher cannot detect PID reuse. If the PID file points at a new process that reused the old PID, the watcher treats it as alive. Use a supervised process that writes a fresh PID file on every start.
