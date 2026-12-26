"""Bounded background jobs; lifetime independent of the HTTP connection."""
import codecs
from collections import deque
from dataclasses import dataclass, field
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid


@dataclass
class Job:
    process: subprocess.Popen
    timeout: int
    cleanup: object = None
    deadline_exit_124: bool = False
    requested_timeout: int | None = None
    output_incomplete: bool = False
    started: float = field(default_factory=time.monotonic)
    lock: threading.RLock = field(default_factory=threading.RLock)
    entries: deque = field(default_factory=lambda: deque(maxlen=256))
    seq: int = 0
    status: str = "running"
    exit_code: int | None = None
    stop_reason: str | None = None
    finished: float | None = None
    done: threading.Event = field(default_factory=threading.Event)

    def append(self, stream, chunk):
        if chunk:
            with self.lock:
                if self.finished is not None:
                    return  # terminal snapshots stay stable
                self.seq += 1
                self.entries.append({"cursor": self.seq, "stream": stream, "text": chunk})

    def snapshot(self, cursor=0, limit=16):
        with self.lock:
            if cursor > self.seq:
                raise ValueError("cursor exceeds current output")
            earliest = self.entries[0]["cursor"] if self.entries else self.seq + 1
            entries = [e for e in self.entries if e["cursor"] > cursor][:limit]
            nxt = entries[-1]["cursor"] if entries else cursor
            return dict(
                status=self.status, exit_code=self.exit_code, entries=entries,
                next_cursor=nxt, output_gap=cursor < earliest - 1, has_more=nxt < self.seq,
                timeout_s=self.requested_timeout or self.timeout,
                output_incomplete=self.output_incomplete,
                cancel_requested=self.stop_reason == "cancelled",
                elapsed_s=round((self.finished or time.monotonic()) - self.started, 2),
            )

    def terminate(self, why):
        with self.lock:
            if self.status != "running" or self.process.poll() is not None:
                return
            if self.stop_reason is not None:
                return
            if os.name == "nt":
                # This kills the Windows helper; its kernel Job Object handle
                # closes and the kernel kills the assigned process tree.
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass
            else:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            self.stop_reason = why

    def manage(self):
        def pump(pipe, stream):
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            with pipe:
                while data := pipe.read(2048):
                    self.append(stream, decoder.decode(data))
                self.append(stream, decoder.decode(b"", final=True))

        readers = [threading.Thread(target=pump, args=(p, n), daemon=True)
                   for p, n in ((self.process.stdout, "stdout"), (self.process.stderr, "stderr"))]
        for reader in readers:
            reader.start()
        try:
            rc = self.process.wait(max(0, self.timeout - (time.monotonic() - self.started)))
        except subprocess.TimeoutExpired:
            self.terminate("timed_out")
            rc = self.process.wait()
        if os.name != "nt":
            # A completed foreground command must not leave background children
            # holding the output pipes. Commands intended to stay up should run
            # in the foreground as their own job.
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if self.cleanup is not None:
            try:
                self.cleanup()
            except Exception:
                # Cleanup callbacks should not strand a completed job as running.
                pass
        for reader in readers:
            reader.join(timeout=1)
        with self.lock:
            self.output_incomplete = any(reader.is_alive() for reader in readers)
            self.exit_code = rc
            self.status = self.stop_reason or ("timed_out" if self.deadline_exit_124 and rc == 124 else "succeeded" if rc == 0 else "failed")
            self.finished = time.monotonic()
        self.done.set()


class Jobs:
    def __init__(self, env, max_running=4):
        self.env, self.max_running = env, max_running
        self.lock = threading.RLock()
        self.jobs = {}
        self.requests = {}

    def start(self, argv, cwd, key, timeout, identity=None, cleanup=None, deadline_exit_124=False, requested_timeout=None, child_env=None):
        digest = hashlib.sha256(json.dumps([identity if identity is not None else argv, str(cwd), timeout]).encode()).hexdigest()
        with self.lock:
            for jid, job in list(self.jobs.items()):
                if job.finished is not None and time.monotonic() - job.finished > 1800:
                    del self.jobs[jid]
            self.requests = {k: pair for k, pair in self.requests.items() if pair[1] in self.jobs}
            if key in self.requests:
                old, jid = self.requests[key]
                if old != digest:
                    raise ValueError("request_id is already used for a different command")
                return jid
            if len(self.jobs) >= 64 or sum(j.status == "running" for j in self.jobs.values()) >= self.max_running:
                raise ValueError("job capacity reached")
            if os.name == "nt":
                from pathlib import Path
                helper = str(Path(__file__).with_name("win_job.py").resolve())
                # Run the stdlib-only helper via the actual interpreter, not
                # a Windows venv redirector whose PID is not the Job owner.
                command = [getattr(sys, "_base_executable", sys.executable), "-I", helper, *argv]
            else:
                command = argv
            proc = subprocess.Popen(
                command, cwd=cwd, env=self.env if child_env is None else child_env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
                start_new_session=os.name != "nt",
            )
            jid = uuid.uuid4().hex
            job = self.jobs[jid] = Job(proc, timeout, cleanup, deadline_exit_124, requested_timeout)
            self.requests[key] = (digest, jid)
            threading.Thread(target=job.manage, daemon=True).start()
            return jid

    def get(self, jid):
        with self.lock:
            job = self.jobs.get(jid)
        if job is None:
            raise ValueError("unknown or expired job")
        return job

    def close(self):
        with self.lock:
            for job in self.jobs.values():
                job.terminate("cancelled")
            closing = tuple(self.jobs.values())
        # Allow the manager to drain output and run Docker cleanup before the
        # process exits. Bound the aggregate wait; abrupt termination is not
        # guaranteed to clean up every child.
        deadline = time.monotonic() + 8
        for job in closing:
            job.done.wait(max(0, deadline - time.monotonic()))
