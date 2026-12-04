import asyncio
from contextlib import closing
import json
from pathlib import Path
import re
import socket
import sqlite3
import tempfile
import unittest

import httpx
from sse_starlette import EventSourceResponse
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
import uvicorn


class ExportHistory:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), seq INTEGER, stage TEXT);
                CREATE TABLE event (seq INTEGER PRIMARY KEY, stage TEXT);
                INSERT INTO state VALUES (1, 41, 'queued');
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=3, isolation_level=None)

    def publish(self, stage):
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            seq = db.execute("SELECT seq FROM state").fetchone()[0] + 1
            db.execute("UPDATE state SET seq=?, stage=? WHERE id=1", (seq, stage))
            db.execute("INSERT INTO event VALUES (?,?)", (seq, stage))
            db.execute("DELETE FROM event WHERE seq < ?", (seq - 1,))
            db.commit()

    def plan(self, cursor):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            latest, stage = db.execute("SELECT seq,stage FROM state WHERE id=1").fetchone()
            available = db.execute("SELECT seq,stage FROM event ORDER BY seq").fetchall()
        if cursor is not None and cursor > latest:
            raise ValueError("cursor ahead of current export")
        oldest = available[0][0] if available else latest + 1
        if cursor is None or cursor < oldest - 1:
            return [event("snapshot", latest, stage)]
        return [event("progress", seq, entry) for seq, entry in available if seq > cursor]


def event(kind, seq, stage):
    return {"event": kind, "id": str(seq), "data": json.dumps({"stage": stage})}


def app_for(history):
    async def events(request):
        raw = request.headers.get("Last-Event-ID")
        if raw is not None and not re.fullmatch(r"[0-9]{1,18}", raw):
            return JSONResponse({"error": "invalid cursor"}, status_code=400)
        try:
            planned = await asyncio.to_thread(history.plan, None if raw is None else int(raw))
        except ValueError:
            return JSONResponse({"error": "cursor ahead of current export"}, status_code=400)

        async def emit():
            for item in planned:
                yield item

        return EventSourceResponse(emit())

    return Starlette(routes=[Route("/exports/one/events", events)])


def decode_sse(body):
    items = []
    for frame in body.replace("\r\n", "\n").strip().split("\n\n"):
        if not frame:
            continue
        fields = dict(line.split(": ", 1) for line in frame.splitlines())
        items.append((fields["event"], int(fields["id"]), json.loads(fields["data"])["stage"]))
    return items


class ExportReconnectTest(unittest.IsolatedAsyncioTestCase):
    async def test_outside_retention_replaces_state_then_resumes(self):
        with tempfile.TemporaryDirectory() as root, socket.socket() as listener:
            history = ExportHistory(Path(root) / "export.sqlite")
            for stage in ("reading", "writing", "uploading"):
                history.publish(stage)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            server = uvicorn.Server(uvicorn.Config(app_for(history), log_level="warning",
                                                    lifespan="off", timeout_graceful_shutdown=2))
            running = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        if running.done():
                            await running
                            self.fail("Uvicorn exited during startup")
                        await asyncio.sleep(.01)
                base = f"http://127.0.0.1:{listener.getsockname()[1]}"
                async with httpx.AsyncClient(base_url=base, timeout=4, trust_env=False) as client:
                    async def receive(cursor=None):
                        headers = {} if cursor is None else {"Last-Event-ID": str(cursor)}
                        result = await client.get("/exports/one/events", headers=headers)
                        self.assertEqual(result.status_code, 200)
                        self.assertTrue(result.headers["content-type"].startswith("text/event-stream"))
                        return decode_sse(result.text)

                    self.assertEqual(await receive(42), [
                        ("progress", 43, "writing"), ("progress", 44, "uploading"),
                    ])
                    self.assertEqual(await receive(41), [("snapshot", 44, "uploading")])
                    self.assertEqual(await receive(), [("snapshot", 44, "uploading")])
                    history.publish("completed")
                    self.assertEqual(await receive(44), [("progress", 45, "completed")])
                    too_new = await client.get("/exports/one/events", headers={"Last-Event-ID": "99"})
                    self.assertEqual(too_new.status_code, 400)
            finally:
                server.should_exit = True
                await asyncio.wait_for(running, timeout=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
