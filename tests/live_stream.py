"""Open and read a real ASGI live stream during tests."""

import asyncio
import json


class Stream:
    """``/api/stream`` held open by a browser's cookie, through the real app (its guard and the stream handler)."""

    def __init__(self, A, sid: str, *, query: bytes = b"", host: str = "t"):
        from orrery import access

        self.A, self.chunks, self.gone = A, [], asyncio.Event()
        cookie = A.S.cookies.name(access.COOKIE)
        self.scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
                      "scheme": "http", "path": "/api/stream", "raw_path": b"/api/stream", "root_path": "",
                      "query_string": query, "headers": [(b"host", host.encode()),
                                                            (b"cookie", f"{cookie}={sid}".encode())],
                      "client": ("127.0.0.1", 5555), "server": (host, 80)}
        self.first = True

    async def receive(self):
        if self.first:
            self.first = False
            return {"type": "http.request", "body": b"", "more_body": False}
        await self.gone.wait()
        return {"type": "http.disconnect"}

    async def send(self, msg):
        if msg["type"] == "http.response.body" and msg.get("body"):
            self.chunks.append(msg["body"].decode())

    async def open(self):
        self.task = asyncio.create_task(self.A.app(self.scope, self.receive, self.send))
        await self.until(lambda: any("hello" in x for x in self.chunks))

    async def until(self, ok, seconds: float = 2.0) -> bool:
        for _ in range(int(seconds * 100)):
            if ok():
                return True
            await asyncio.sleep(0.01)
        return ok()

    def got(self, text: str) -> bool:
        return any(text in x for x in self.chunks)

    def frames(self) -> list[tuple[str, dict]]:
        """The named event and JSON data from each SSE frame."""
        events = []
        for frame in "".join(self.chunks).split("\n\n"):
            name, _, data = frame.partition("\ndata: ")
            if name.startswith("event: "):
                events.append((name.removeprefix("event: "), json.loads(data)))
        return events

    async def ended(self) -> bool:
        """Whether the stream ended by itself (the browser is still there)."""
        await self.until(self.task.done)
        done = self.task.done()
        await self.close()
        return done

    async def close(self):
        self.gone.set()
        try:
            await asyncio.wait_for(self.task, 5)
        except Exception:  # noqa: BLE001 - not ended: cancelled here
            self.task.cancel()


def _live(A, test):
    S = A.S

    async def go():
        S.loop = asyncio.get_running_loop()
        return await test()

    try:
        return asyncio.run(go())
    finally:
        S.loop = None
