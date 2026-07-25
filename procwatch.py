#!/usr/bin/env python3
'''Watch a PID file and restart a command when the process disappears.'''
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence, TextIO

DEFAULT_INTERVAL = 2.0
DEFAULT_COOLDOWN = 5.0


class WatchError(Exception):
    '''Raised when watch input or process control fails.'''


@dataclass(frozen=True)
class WatchConfig:
    pid_file: Path
    restart_command: tuple[str, ...] = ()
    interval: float = DEFAULT_INTERVAL
    cooldown: float = DEFAULT_COOLDOWN
    state_file: Path | None = None
    once: bool = False
    max_restarts: int = 0

    def validate(self) -> None:
        if self.interval <= 0:
            raise WatchError('interval must be positive')
        if self.cooldown < 0:
            raise WatchError('cooldown must not be negative')
        if self.max_restarts < 0:
            raise WatchError('max-restarts must not be negative')


@dataclass
class WatchState:
    restarts: int = 0
    last_pid: int | None = None
    last_spawned_pid: int | None = None
    missing_since: float | None = None
    last_restart_at: float = 0.0

    def as_dict(self) -> dict[str, object]:
        return {
            'restarts': self.restarts,
            'last_pid': self.last_pid,
            'last_spawned_pid': self.last_spawned_pid,
            'missing_since': self.missing_since,
            'last_restart_at': self.last_restart_at,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> 'WatchState':
        return cls(
            restarts=int(payload.get('restarts', 0)),
            last_pid=_optional_int(payload.get('last_pid')),
            last_spawned_pid=_optional_int(payload.get('last_spawned_pid')),
            missing_since=_optional_float(payload.get('missing_since')),
            last_restart_at=float(payload.get('last_restart_at', 0.0)),
        )


def _optional_int(value: object) -> int | None:
    return None if value is None else int(value)


def _optional_float(value: object) -> float | None:
    return None if value is None else float(value)


def parse_pid(raw: str) -> int:
    text = raw.strip()
    if not text:
        raise WatchError('pid file is empty')
    if not text.isdigit():
        raise WatchError('pid file must contain one integer')
    pid = int(text)
    if pid <= 0:
        raise WatchError('pid must be positive')
    return pid


def read_pid(path: Path) -> int:
    try:
        raw = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise WatchError(f'pid file not found: {path}') from None
    return parse_pid(raw)


def pid_is_alive(pid: int, kill: Callable[[int, int], None] = os.kill) -> bool:
    if pid <= 0:
        return False
    try:
        kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def parse_command(raw: str) -> tuple[str, ...]:
    parts = shlex.split(raw)
    if not parts:
        raise WatchError('restart command is empty')
    return tuple(parts)


def spawn(command: Sequence[str], popen: Callable[..., object] = subprocess.Popen) -> int:
    if not command:
        raise WatchError('restart command is empty')
    try:
        process = popen(list(command), start_new_session=True)
    except OSError as exc:
        raise WatchError(f'could not start restart command: {exc}') from exc
    return int(process.pid)


def load_state(path: Path | None) -> WatchState:
    if path is None or not path.exists():
        return WatchState()
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise WatchError(f'could not read state file: {exc}') from exc
    if not isinstance(payload, dict):
        raise WatchError('state file must contain an object')
    return WatchState.from_dict(payload)


def save_state(path: Path | None, state: WatchState) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state.as_dict(), sort_keys=True) + '\n', encoding='utf-8')


def tick(
    config: WatchConfig,
    state: WatchState,
    *,
    pid_reader: Callable[[Path], int] = read_pid,
    alive: Callable[[int], bool] = pid_is_alive,
    spawner: Callable[[Sequence[str]], int] = spawn,
    now: float | None = None,
) -> str:
    moment = time.monotonic() if now is None else now
    try:
        pid = pid_reader(config.pid_file)
    except WatchError:
        pid = None
    if pid is not None and alive(pid):
        state.last_pid = pid
        state.missing_since = None
        return 'alive'
    if state.missing_since is None:
        state.missing_since = moment
    can_restart = bool(config.restart_command)
    under_limit = config.max_restarts == 0 or state.restarts < config.max_restarts
    cooled_down = moment - state.last_restart_at >= config.cooldown
    if can_restart and under_limit and cooled_down:
        state.last_spawned_pid = spawner(config.restart_command)
        state.restarts += 1
        state.last_restart_at = moment
        return 'restarted'
    return 'missing'


def watch(
    config: WatchConfig,
    state: WatchState | None = None,
    *,
    pid_reader: Callable[[Path], int] = read_pid,
    alive: Callable[[int], bool] = pid_is_alive,
    spawner: Callable[[Sequence[str]], int] = spawn,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    out: TextIO = sys.stdout,
) -> int:
    current = state or load_state(config.state_file)
    print(f'procwatch: watching {config.pid_file} (interval {config.interval}s)', file=out)
    while True:
        result = tick(config, current, pid_reader=pid_reader, alive=alive, spawner=spawner, now=clock())
        if result == 'alive':
            print(f'procwatch: pid {current.last_pid} alive', file=out)
        elif result == 'restarted':
            print(f'procwatch: pid {current.last_pid} missing; spawned pid {current.last_spawned_pid}', file=out)
        else:
            print('procwatch: process missing', file=out)
        save_state(config.state_file, current)
        if config.once:
            return 0
        if config.max_restarts and current.restarts >= config.max_restarts:
            print('procwatch: restart limit reached', file=out)
            return 3
        sleep(config.interval)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='procwatch',
        description='Watch a PID file and restart a command when the process exits.',
    )
    sub = parser.add_subparsers(dest='command', required=True)
    run = sub.add_parser('run', help='watch one PID file')
    run.add_argument('pid_file', type=Path)
    run.add_argument('--restart', default='', help='command to start when the process disappears')
    run.add_argument('--interval', type=float, default=DEFAULT_INTERVAL, help='seconds between checks')
    run.add_argument('--cooldown', type=float, default=DEFAULT_COOLDOWN, help='minimum seconds between restarts')
    run.add_argument('--state', type=Path, default=None, help='optional JSON state file')
    run.add_argument('--max-restarts', type=int, default=0, help='stop after this many restarts; 0 means unlimited')
    run.add_argument('--once', action='store_true', help='check once and exit')
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != 'run':
        parser.error('expected the run command')
    try:
        config = WatchConfig(
            pid_file=args.pid_file,
            restart_command=parse_command(args.restart) if args.restart else (),
            interval=args.interval,
            cooldown=args.cooldown,
            state_file=args.state,
            once=args.once,
            max_restarts=args.max_restarts,
        )
        config.validate()
        return watch(config)
    except WatchError as exc:
        print(f'procwatch: {exc}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
