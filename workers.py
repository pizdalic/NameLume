"""Single-host FIFO job queue with cancellable, isolated CPU subprocesses.

Workers receive only search filters over stdin, never Telegram tokens or the DB.
Long jobs publish checkpoints. Restart is explicit (resume from history), not a
second implicit delivery of an earlier request.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import signal
import sys
import time
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path


def _child():
    interrupted = False

    def stop(*_):
        nonlocal interrupted
        interrupted = True

    def emit(event):
        print(json.dumps(event, separators=(",", ":"), allow_nan=False), flush=True)

    signal.signal(signal.SIGTERM, stop)
    try:
        from engine import search
        request = json.loads(sys.stdin.buffer.readline(65536))
        emit(search(request["filters"], cursor=request["cursor"], timeout=request["timeout"],
                    cancel=lambda: interrupted, progress=emit))
    except ValueError as exc:
        emit({"error": str(exc)[:350]})
    except Exception as exc:
        emit({"fault": type(exc).__name__})


@dataclass
class _Ticket:
    gate: asyncio.Task
    done: asyncio.Event = field(default_factory=asyncio.Event)
    process: asyncio.subprocess.Process | None = None
    stopped: float = 0


def _signal(proc, hard=False):
    if proc is not None and proc.returncode is None:
        with suppress(ProcessLookupError):
            if hard:
                proc.kill()
            else:
                proc.terminate()


class Jobs:
    def __init__(self, store, workers=2, capacity=32):
        self.store = store
        self.workers = max(1, min(int(workers), 16))
        self.capacity = max(self.workers, min(int(capacity), 128))
        self._sem = asyncio.Semaphore(self.workers)
        self._tickets = {}
        self._cache = OrderedDict()
        self._closing = False
        self._background = {}

    def active(self):
        return list(self._tickets)

    def running(self):
        return [uid for uid, t in self._tickets.items() if t.process is not None]

    def cancel(self, uid):
        ticket = self._tickets.get(uid)
        if ticket is None or ticket.stopped:
            return False
        ticket.stopped = time.monotonic()
        if not ticket.gate.done():
            ticket.gate.cancel()
        _signal(ticket.process)
        return True

    def background(self, key, fn):
        """One broadcast at a time; pass a factory to avoid orphan coroutines."""
        if self._closing or key in self._background:
            return False

        async def run():
            try:
                await fn()
            except Exception as exc:
                self.store.log_error(exc)
            finally:
                self._background.pop(key, None)

        self._background[key] = asyncio.create_task(run())
        return True

    async def close(self):
        self._closing = True
        tasks = list(self._background.values())
        for task in tasks:
            task.cancel()
        waiting = []
        for uid, ticket in list(self._tickets.items()):
            self.cancel(uid)
            waiting.append(ticket.done.wait())
        await asyncio.gather(*tasks, *waiting, return_exceptions=True)

    async def run(self, uid, filters, progress=None, cursor=None):
        state = self.store.touch(uid)
        ru = state["lang"] == "ru"
        if state["blocked"] or (self.store.setting("maintenance", False) and uid not in self.store.admin_ids):
            raise ValueError("Поиск недоступен." if ru else "Search is unavailable.")
        if self._closing or len(self._tickets) >= self.capacity:
            raise ValueError("Очередь заполнена. Попробуй позже." if ru else "Queue full. Try again later.")
        if uid in self._tickets:
            raise ValueError("Сначала останови текущий поиск." if ru else "Stop the current search first.")
        cap = min(self.store.setting("max_results", 500), 500)
        if not 1 <= int(filters.get("limit", 50)) <= cap:
            raise ValueError(f"Допустимо 1–{cap} результатов." if ru else f"Result limit: 1–{cap}.")
        if not self.store.allowed(uid, "search", 10, 30):
            raise ValueError("До 10 поисков за 30 секунд." if ru else "Up to 10 searches per 30 seconds.")
        cursor = int(cursor or 0)
        if cursor < 0 or cursor.bit_length() > 512:
            raise ValueError("cursor")
        timeout = max(1, min(int(self.store.setting("timeout", 8)), 60))
        filters = copy.deepcopy(filters)
        record = self.store.start_search(uid, filters, cursor)
        key = uid, cursor, hashlib.sha256(json.dumps(filters, sort_keys=True).encode()).digest()
        now = time.monotonic()
        hit = self._cache.pop(key, None)
        if hit and now - hit[0] < 180:
            self._cache[key] = hit
            result = dict(copy.deepcopy(hit[1]), cached=True, checked=0, elapsed=0.0)
            self.store.checkpoint(record, result, final=True)
            return result
        ticket = self._tickets[uid] = _Ticket(asyncio.create_task(self._sem.acquire()))
        result = dict(names=[], checked=0, total=None, elapsed=0.0, status="cancelled",
                      cursor=cursor, cached=False)
        try:
            try:
                await ticket.gate
            except asyncio.CancelledError:
                if ticket.stopped and not asyncio.current_task().cancelling():
                    return result
                raise
            if not ticket.stopped:
                args = {"filters": filters, "cursor": cursor, "timeout": timeout}
                await self._execute(ticket, args, result, record, progress)
            if ticket.stopped:
                result["status"] = "cancelled"
            if result["status"] in ("done", "limit"):
                self._cache[key] = (time.monotonic(), copy.deepcopy(result))
                if len(self._cache) > 128:
                    self._cache.popitem(last=False)
            return result
        except asyncio.CancelledError:
            result["status"] = "cancelled"
            raise
        except Exception as exc:
            result["status"] = "error"
            if not isinstance(exc, ValueError):
                self.store.log_error(exc)
            raise
        finally:
            # Even cancellation at the exact moment acquire() completes must release its slot.
            if ticket.gate.done() and not ticket.gate.cancelled() and ticket.gate.result():
                self._sem.release()
            self._tickets.pop(uid, None)
            ticket.done.set()
            self.store.checkpoint(record, result, final=True)

    async def _execute(self, ticket, request, result, record, progress):
        # Absolute interpreter and script; no inherited API keys or DB credentials.
        proc = ticket.process = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-u", str(Path(__file__).resolve()), "--child",
            env={"PYTHONUTF8": "1", **{k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LANG")
                                      if k in os.environ}},
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=1024 * 1024,
        )
        report = None

        async def notify(event):
            try:
                await progress(event)
            except Exception as exc:
                self.store.log_error(exc)

        try:
            if ticket.stopped:
                return
            proc.stdin.write((json.dumps(request, ensure_ascii=False) + "\n").encode())
            await proc.stdin.drain()
            proc.stdin.close()
            deadline = time.monotonic() + request["timeout"] + 4
            while True:
                now = time.monotonic()
                if ticket.stopped and now - ticket.stopped > 1:
                    result["status"] = "cancelled"
                    return
                if now >= deadline:
                    result["status"] = "timeout"
                    return
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), .25)
                except TimeoutError:
                    continue
                if not line:
                    if ticket.stopped:
                        result["status"] = "cancelled"
                        return
                    raise RuntimeError("SearchWorkerExited")
                event = json.loads(line)
                if "error" in event:
                    raise ValueError(event["error"])
                if "fault" in event:
                    self.store.log_error(event["fault"])
                    raise RuntimeError("SearchWorkerFailed")
                result.update(event)
                if event.get("status", "running") != "running":
                    return
                self.store.checkpoint(record, result)
                if progress and (report is None or report.done()):
                    report = asyncio.create_task(notify(event))
        except (BrokenPipeError, ConnectionResetError):
            if not ticket.stopped:
                raise
            result["status"] = "cancelled"
        finally:
            _signal(proc, hard=True)
            await proc.communicate()
            if report is not None and not report.done():
                report.cancel()
                await asyncio.gather(report, return_exceptions=True)


if __name__ == "__main__" and sys.argv[1:] == ["--child"]:
    _child()
