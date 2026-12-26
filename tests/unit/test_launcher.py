from __future__ import annotations

import subprocess

from reelbrain import launcher


class FakeProcess:
    def __init__(self, *, alive=True):
        self.alive = alive
        self.terminated = False

    def poll(self):
        return None if self.alive else 1

    def send_signal(self, _signal):
        self.alive = False

    def terminate(self):
        self.terminated = True
        self.alive = False

    def kill(self):
        self.alive = False

    def wait(self, timeout=None):
        del timeout
        self.alive = False
        return 0


def test_supervisor_restarts_exited_child_with_backoff(monkeypatch):
    now = [0.0]
    processes = []

    def popen(command, **_kwargs):
        process = FakeProcess(alive=False if not processes else True)
        processes.append((command, process))
        return process

    def sleep(seconds):
        now[0] += seconds
        if len(processes) >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(launcher.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(launcher, "_stop", lambda _process: None)
    launcher.supervise([["bot"]], popen=popen, sleep=sleep, poll_interval=0.5)
    assert len(processes) == 2
    assert processes[1][0] == ["bot"]


def test_keyboard_interrupt_stops_running_children(monkeypatch):
    process = FakeProcess()
    monkeypatch.setattr(launcher, "_creation_options", lambda: {})
    launcher.supervise(
        [["worker"]],
        popen=lambda *_args, **_kwargs: process,
        sleep=lambda _seconds: (_ for _ in ()).throw(KeyboardInterrupt),
    )
    assert process.alive is False


def test_stop_terminates_when_ctrl_break_fails(monkeypatch):
    process = FakeProcess()
    monkeypatch.setattr(launcher.os, "name", "nt")
    monkeypatch.setattr(
        launcher.subprocess, "CREATE_NEW_PROCESS_GROUP", 0, raising=False
    )
    process.send_signal = lambda _signal: (_ for _ in ()).throw(OSError())
    launcher._stop(process)
    assert process.terminated


def test_windows_children_use_new_process_group(monkeypatch):
    monkeypatch.setattr(launcher.os, "name", "nt")
    monkeypatch.setattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 512, raising=False)
    assert launcher._creation_options() == {"creationflags": 512}
