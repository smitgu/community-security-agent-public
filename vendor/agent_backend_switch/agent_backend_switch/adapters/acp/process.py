"""Own reusable ACP children on one persistent subprocess-capable event loop."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time

from ...outcomes import NotCompleted
from . import _failure


@dataclass
class Harness:
    key: object
    process: object
    connection: object
    cwd: Path
    token: str = field(repr=False)
    touched: float
    session_id: str | None = None
    config_options: list = field(default_factory=list)
    current: object | None = None
    stderr: str = ""
    stderr_task: object | None = None
    initialized: object | None = None
    rpc_methods: list = field(default_factory=list)
    close_task: object | None = None


class HarnessProcesses:
    def __init__(self, profile, data_dir, *, idle=600, clock=time.monotonic):
        self.profile, self.idle, self.clock = profile, idle, clock
        self.root = (Path(data_dir) / "trial/harness").resolve()
        self.sessions, self.lost = {}, set()
        self.runners, self.preflights = set(), set()
        self._spawns, self._closers = set(), set()
        self.handles = None
        self._verified = None
        self._closed = self._closing = False
        self._close_lock = threading.Lock()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        self._ready.wait()

    def _serve(self):
        self.loop = asyncio.ProactorEventLoop() if hasattr(asyncio, "ProactorEventLoop") else asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.semaphore = asyncio.Semaphore(1)
        self._sweeper = self.loop.create_task(self._sweep())
        self._ready.set()
        self.loop.run_forever()
        self.loop.run_until_complete(self.loop.shutdown_asyncgens())
        self.loop.close()

    def submit(self, coroutine):
        if self._closed or self._closing:
            coroutine.close()
            raise _failure(self.profile, "harness_unavailable", "The harness connection has closed.")
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop)

    async def _wait_owned(self, task):
        # Cleanup and process creation must finish even if their caller is cancelled.
        while True:
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                if task.done():
                    return task.result()

    async def _reap(self, process):
        if process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), 2)
            except asyncio.TimeoutError:
                process.kill()
        await process.wait()

    async def _spawn(self, *args, **kwargs):
        if os.name == "nt":
            command, *options = args
            env = kwargs.get("env") or os.environ
            resolved = shutil.which(command, path=env.get("PATH"))
            if resolved is None:
                raise FileNotFoundError(command)
            resolved = os.path.abspath(resolved)
            args = (resolved, *options)
            if Path(resolved).suffix.lower() in {".cmd", ".bat"}:
                from .windows_batch import launch_arguments

                try:
                    args = launch_arguments(resolved, tuple(options))
                except ValueError as exc:
                    raise _failure(self.profile, "harness_unavailable", f"{self.profile.label} was not started: {exc}.") from exc
                kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        creation = asyncio.create_task(asyncio.create_subprocess_exec(*args, **kwargs))
        self._spawns.add(creation)
        try:
            try:
                process = await asyncio.shield(creation)
            except asyncio.CancelledError:
                process = await self._wait_owned(creation)
                await self._wait_owned(asyncio.create_task(self._reap(process)))
                raise
            if self._closing:
                await self._wait_owned(asyncio.create_task(self._reap(process)))
                raise NotCompleted("stopped")
            return process
        finally:
            self._spawns.discard(creation)

    async def _sweep(self):
        while not self._closing:
            await asyncio.sleep(max(0.05, min(self.idle, 5)))
            await self.expire_idle()

    async def expire_idle(self):
        for entry in tuple(self.sessions.values()):
            if entry.current is None and self.clock() - entry.touched >= self.idle:
                await self.remove(entry)

    async def version(self):
        if self._verified is not None:
            return self._verified
        command = self.profile.version["command"]
        process = None
        try:
            process = await self._spawn(*command, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env={**os.environ, **self.profile.env})
            self.preflights.add(process)
            output, _ = await asyncio.wait_for(process.communicate(), 10)
        except FileNotFoundError:
            raise self._missing(command[0]) from None
        except asyncio.TimeoutError:
            raise _failure(self.profile, "harness_unavailable", f"{self.profile.label}'s version check timed out.") from None
        finally:
            if process is not None:
                async def finish():
                    await self._reap(process)
                    await process.communicate()
                try:
                    await self._wait_owned(asyncio.create_task(finish()))
                finally:
                    self.preflights.discard(process)
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version
        match = re.search(r"\d+\.\d+(?:\.\d+)?(?:[-+][\w.]+)?", output.decode(errors="replace"))
        found = match[0] if match else output.decode(errors="replace").strip()
        try:
            supported = process.returncode == 0 and Version(found) in SpecifierSet(self.profile.version["range"])
        except ValueError:
            supported = False
        if not supported:
            version = re.match(r"\d+\.\d+(?:\.\d+)?", found)
            label = self.profile.label
            if process.returncode:
                notice = f"{label}'s version check failed."
            elif version:
                notice = f"{label} {version[0]} is outside the versions this trial supports."
            else:
                notice = f"{label} did not report a version."
            raise _failure(self.profile, "harness_unavailable", notice, action="install",
                detail=f"{label} {found} is outside the versions "
                f"this trial supports ({self.profile.version['range']}), so it was not started. "
                f"Install {label} {self.profile.version['range']}.")
        self._verified = found
        return found

    def _missing(self, command):
        label, name = self.profile.label, Path(command).name
        return _failure(self.profile, "harness_unavailable", f"{label} was not found (looked for `{name}` on PATH).",
            action="install", detail=f"{label} was not found "
            f"(looked for `{command}` on PATH); install {label} {self.profile.version['range']} "
            "and set up a model in it")

    async def start(self, key, *, env, client, token):
        try:
            from acp import connect_to_agent
        except ModuleNotFoundError as exc:
            raise _failure(self.profile, "harness_unavailable", "The Python ACP transport is missing.",
                           detail="The ACP transport requires the acp extra.", action="repair_transport") from exc
        await self.version()
        prior = self.sessions.get(key)
        if prior is not None:
            if prior.process.returncode is None and prior.token == token:
                return prior
            await self.remove(prior, lost=True)
        raw = json.dumps([key.person, key.organization, key.agent, key.context_id], separators=(",", ":"))
        cwd = self.root / hashlib.sha256(raw.encode()).hexdigest()[:16]
        cwd.parent.mkdir(parents=True, exist_ok=True)
        if not cwd.resolve().is_relative_to(self.root) or cwd.exists() and any(cwd.iterdir()):
            raise _failure(self.profile, "harness_unavailable", "The harness working folder is not empty.")
        cwd.mkdir(exist_ok=True)
        try:
            process = await self._spawn(self.profile.command, *self.profile.args,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                cwd=cwd, env=env)
        except FileNotFoundError:
            cwd.rmdir()
            raise self._missing(self.profile.command) from None
        except BaseException:
            cwd.rmdir()
            raise
        methods = []
        def observe(event):
            method = event.message.get("method")
            if isinstance(method, str):
                methods.append((event.direction.value, method))
                del methods[:-128]
        connection = connect_to_agent(client, process.stdin, process.stdout,
                                      use_unstable_protocol=False, observers=[observe])
        entry = Harness(key, process, connection, cwd, token, self.clock())
        entry.rpc_methods = methods
        self.sessions[key] = entry
        entry.stderr_task = asyncio.create_task(self._stderr(entry))
        return entry

    async def _stderr(self, entry):
        while block := await entry.process.stderr.read(4096):
            entry.stderr = (entry.stderr + block.decode(errors="replace"))[-500:]

    async def remove(self, entry, *, lost=False):
        if lost:
            self.lost.add(entry.key)
        if entry.close_task is None:
            entry.close_task = asyncio.create_task(self._remove(entry))
            self._closers.add(entry.close_task)
            entry.close_task.add_done_callback(self._closers.discard)
        await self._wait_owned(entry.close_task)

    async def _remove(self, entry):
        if self.sessions.get(entry.key) is entry:
            self.sessions.pop(entry.key)
        if self.handles is not None:
            self.handles.discard(entry.token)
        try:
            await asyncio.wait_for(entry.connection.close(), 2)
        except Exception:
            pass
        await self._reap(entry.process)
        if entry.stderr_task is not None:
            await entry.stderr_task
        target = entry.cwd.resolve()
        if target != self.root and target.is_relative_to(self.root) and target.name == entry.cwd.name:
            shutil.rmtree(target, ignore_errors=True)

    async def _shutdown(self):
        self._closing = True
        self._sweeper.cancel()
        await asyncio.gather(self._sweeper, return_exceptions=True)
        runners = tuple(task for task in self.runners if task is not asyncio.current_task())
        for task in runners:
            task.cancel()
        await asyncio.gather(*runners, return_exceptions=True)
        for creation in tuple(self._spawns):
            try:
                await self._reap(await self._wait_owned(creation))
            except OSError:
                pass
        for process in tuple(self.preflights):
            await self._reap(process)
        for entry in tuple(self.sessions.values()):
            await self.remove(entry)
        while self._closers:
            await asyncio.gather(*tuple(self._closers), return_exceptions=True)
        await asyncio.sleep(0)

    def close(self):
        with self._close_lock:
            if self._closed:
                return
            self.submit(self._shutdown()).result(15)
            self._closed = True
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(10)
