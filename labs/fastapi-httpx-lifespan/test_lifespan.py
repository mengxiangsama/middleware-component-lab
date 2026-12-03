import json
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from threading import Thread

import httpx
from asgi_lifespan import LifespanManager

from app import create_app


class WarehouseServer(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), WarehouseHandler)
        self.observations = Queue()
        self.closed_connections = Queue()


class WarehouseHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self.server.observations.put((self.path, self.client_address))
        fixtures = {
            "/parcels?parcel_id=parcel-101": (200, {"status": "packed"}),
            "/parcels?parcel_id=parcel-102": (200, {"status": "dispatched"}),
            "/parcels?parcel_id=parcel-103": (503, {"detail": "maintenance"}),
        }
        status, document = fixtures.get(self.path, (404, {"detail": "lookup not found"}))
        payload = json.dumps(document).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass

    def finish(self):
        try:
            super().finish()
        finally:
            self.server.closed_connections.put(self.client_address)


class LifespanTest(unittest.IsolatedAsyncioTestCase):
    async def test_pool_reuse_failure_and_shutdown(self):
        with WarehouseServer() as warehouse:
            server_thread = Thread(target=warehouse.serve_forever, args=(0.05,), daemon=True)
            server_thread.start()
            try:
                await self.verify_lifespan(warehouse)
            finally:
                warehouse.shutdown()
                server_thread.join()

    async def verify_lifespan(self, warehouse):
        app = create_app(f"http://127.0.0.1:{warehouse.server_port}")
        self.assertFalse(hasattr(app.state, "warehouse"))
        async with LifespanManager(app) as lifespan, httpx.AsyncClient(
            transport=httpx.ASGITransport(app=lifespan.app),
            base_url="http://asgi.test",
        ) as caller:
            outbound = app.state.warehouse
            self.assertFalse(outbound.is_closed)

            first = await caller.get("/parcels/parcel-101")
            second = await caller.get("/parcels/parcel-102")
            self.assertEqual((first.status_code, first.json()), (200, {"status": "packed"}))
            self.assertEqual((second.status_code, second.json()), (200, {"status": "dispatched"}))
            self.assertIs(app.state.warehouse, outbound)

            failure = await caller.get("/parcels/parcel-103")
            self.assertEqual(failure.status_code, 502)
            self.assertEqual(failure.json(), {"detail": "Warehouse lookup failed"})

            observations = [warehouse.observations.get_nowait() for _ in range(3)]
            self.assertEqual([path for path, _ in observations], [
                "/parcels?parcel_id=parcel-101",
                "/parcels?parcel_id=parcel-102",
                "/parcels?parcel_id=parcel-103",
            ])
            peer = observations[0][1]
            self.assertEqual([address for _, address in observations], [peer, peer, peer])
            self.assertTrue(warehouse.observations.empty())

        self.assertTrue(outbound.is_closed)
        self.assertEqual(warehouse.closed_connections.get(timeout=2), peer)
        print("HTTP 200 packed/dispatched; warehouse HTTP 503 -> API HTTP 502")
        print("3 warehouse requests, 1 TCP connection; shutdown closed client and socket")


if __name__ == "__main__":
    unittest.main()
