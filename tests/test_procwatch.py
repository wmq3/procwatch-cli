import json
import tempfile
import unittest
from pathlib import Path

import procwatch


class ParsePidTest(unittest.TestCase):
    def test_accepts_whitespace(self):
        self.assertEqual(procwatch.parse_pid(' 4812\n'), 4812)

    def test_rejects_empty(self):
        with self.assertRaises(procwatch.WatchError):
            procwatch.parse_pid('  ')

    def test_rejects_text(self):
        with self.assertRaises(procwatch.WatchError):
            procwatch.parse_pid('not-a-pid')

    def test_rejects_zero(self):
        with self.assertRaises(procwatch.WatchError):
            procwatch.parse_pid('0')


class PidAliveTest(unittest.TestCase):
    def test_missing_process(self):
        def kill(pid, signal):
            raise ProcessLookupError
        self.assertFalse(procwatch.pid_is_alive(10, kill=kill))

    def test_permission_means_alive(self):
        def kill(pid, signal):
            raise PermissionError
        self.assertTrue(procwatch.pid_is_alive(10, kill=kill))

    def test_zero_pid_is_dead(self):
        self.assertFalse(procwatch.pid_is_alive(0))


class CommandTest(unittest.TestCase):
    def test_splits_quoted_command(self):
        self.assertEqual(procwatch.parse_command('python app.py --mode "safe mode"'), ('python', 'app.py', '--mode', 'safe mode'))

    def test_rejects_empty_command(self):
        with self.assertRaises(procwatch.WatchError):
            procwatch.parse_command('   ')


class StateTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.json'
            state = procwatch.WatchState(restarts=2, last_pid=10, last_spawned_pid=11, missing_since=3.5, last_restart_at=4.0)
            procwatch.save_state(path, state)
            loaded = procwatch.load_state(path)
            self.assertEqual(loaded, state)
            self.assertEqual(json.loads(path.read_text()), state.as_dict())


class TickTest(unittest.TestCase):
    def config(self, **kwargs):
        values = dict(pid_file=Path('/tmp/app.pid'), restart_command=('python', 'app.py'), interval=2.0, cooldown=5.0)
        values.update(kwargs)
        return procwatch.WatchConfig(**values)

    def test_alive_resets_missing(self):
        state = procwatch.WatchState(missing_since=3.0)
        result = procwatch.tick(self.config(), state, pid_reader=lambda path: 42, alive=lambda pid: True, now=10.0)
        self.assertEqual(result, 'alive')
        self.assertEqual(state.last_pid, 42)
        self.assertIsNone(state.missing_since)

    def test_restarts_missing_process(self):
        state = procwatch.WatchState(last_restart_at=0.0)
        result = procwatch.tick(self.config(), state, pid_reader=lambda path: 42, alive=lambda pid: False, spawner=lambda command: 99, now=10.0)
        self.assertEqual(result, 'restarted')
        self.assertEqual(state.restarts, 1)
        self.assertEqual(state.last_spawned_pid, 99)
        self.assertEqual(state.last_restart_at, 10.0)

    def test_cooldown_blocks_restart(self):
        state = procwatch.WatchState(last_restart_at=8.0)
        result = procwatch.tick(self.config(), state, pid_reader=lambda path: 42, alive=lambda pid: False, spawner=lambda command: 99, now=10.0)
        self.assertEqual(result, 'missing')
        self.assertEqual(state.restarts, 0)

    def test_restart_limit(self):
        state = procwatch.WatchState(restarts=2, last_restart_at=0.0)
        result = procwatch.tick(self.config(max_restarts=2), state, pid_reader=lambda path: 42, alive=lambda pid: False, spawner=lambda command: 99, now=10.0)
        self.assertEqual(result, 'missing')
        self.assertEqual(state.restarts, 2)

    def test_missing_pid_file_is_not_fatal(self):
        def missing_reader(path):
            raise procwatch.WatchError('missing')
        state = procwatch.WatchState()
        result = procwatch.tick(self.config(restart_command=()), state, pid_reader=missing_reader, alive=lambda pid: False, now=1.0)
        self.assertEqual(result, 'missing')
        self.assertEqual(state.missing_since, 1.0)


if __name__ == '__main__':
    unittest.main()
