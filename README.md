# procwatch-cli

`procwatch` watches a PID file and restarts a command when the tracked process disappears. It is a single-file Python CLI with no third-party dependencies.

## Quick start

Write a PID file for the process you want to supervise:

```sh
python app.py &
echo $! > /tmp/app.pid
```

Start the watcher:

```sh
python procwatch.py run /tmp/app.pid --restart 'python app.py' --interval 2
```

Sample output:

```text
procwatch: watching /tmp/app.pid (interval 2.0s)
procwatch: pid 4812 alive
procwatch: pid 4812 alive
procwatch: pid 4812 missing; spawned pid 5021
```

The restart command is split with shell-like quoting rules, but it is executed without a shell. Use `--cooldown` to avoid rapid restart loops.

## How it works

The watcher reads one integer from the PID file and checks it with `os.kill(pid, 0)`. A missing file, an empty file, or a dead PID all count as a missing process.

When the process is missing, the watcher waits for the cooldown window and then starts the restart command. The new process is expected to write its own PID file. The watcher does not rewrite the PID file itself.

## Options

| Flag | Default | Meaning |
| --- | --- | --- |
| `--restart` | none | Command to start after the tracked process disappears. |
| `--interval` | `2.0` | Seconds between PID checks. |
| `--cooldown` | `5.0` | Minimum seconds between restart attempts. |
| `--state` | none | Optional JSON file for restart counters. |
| `--max-restarts` | `0` | Stop after this many restarts; `0` means unlimited. |
| `--once` | off | Run one check and exit. |

## Exit codes

- `0`: the watcher ran with `--once`, or it was interrupted cleanly.
- `2`: a PID file, command, state file, or option value was invalid.
- `3`: the configured restart limit was reached.

A missing PID file is not fatal during a normal watch. It is reported as a missing process.

## Development and tests

Run the standard-library test suite:

```sh
python -m unittest discover -s tests -v
```

The project uses only the Python standard library. The CLI entry point is `procwatch.py`; the package metadata is in `pyproject.toml`.

## Limitations and license

The watcher cannot detect PID reuse. If the PID file points at a new process that reused the old PID, the watcher treats it as alive. Use a supervised process that writes a fresh PID file on every start.

Released under the MIT license. See `LICENSE` for details.
