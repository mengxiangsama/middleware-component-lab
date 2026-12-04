import asyncio
import unittest

from aiohttp import ClientSession, ClientTimeout, ConnectionTimeoutError, TCPConnector, TraceConfig, web


class ShipmentTraceTest(unittest.IsolatedAsyncioTestCase):
    async def test_pool_wait_and_body_completion_are_different_phases(self):
        events = []
        release_body = asyncio.Event()
        queued = asyncio.Event()
        quote_requests = 0

        async def export(request):
            response = web.StreamResponse(headers={"Content-Type": "text/plain"})
            await response.prepare(request)
            await response.write(b"tracking\n")
            await release_body.wait()
            await response.write_eof(b"S-101\n")
            return response

        async def quote(_):
            nonlocal quote_requests
            quote_requests += 1
            events.append(("origin_quote", "origin"))
            return web.json_response({"shipmentId": "S-102", "status": "READY"})

        app = web.Application()
        app.router.add_get("/export", export)
        app.router.add_get("/quote", quote)
        runner = web.AppRunner(app)
        await runner.setup()

        def traced(name):
            async def record(_, context, __):
                label = context.trace_request_ctx["name"]
                events.append((name, label))
                if (name, label) == ("queued_start", "waiting"):
                    queued.set()
            return record

        trace = TraceConfig()
        trace.on_connection_queued_start.append(traced("queued_start"))
        trace.on_connection_queued_end.append(traced("queued_end"))
        trace.on_request_end.append(traced("headers_available"))
        trace.on_request_exception.append(traced("request_error"))

        try:
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            base = f"http://127.0.0.1:{runner.addresses[0][1]}"
            async with ClientSession(
                connector=TCPConnector(limit=1), trace_configs=[trace],
                timeout=ClientTimeout(total=6), trust_env=False,
            ) as client:
                async with client.get(base + "/export", trace_request_ctx={"name": "report"}) as held:
                    self.assertEqual(await held.content.readexactly(9), b"tracking\n")
                    self.assertIn(("headers_available", "report"), events)
                    self.assertFalse(held.content.at_eof())

                    with self.assertRaises(ConnectionTimeoutError):
                        await client.get(base + "/quote",
                                         timeout=ClientTimeout(connect=0.15, total=4),
                                         trace_request_ctx={"name": "timed_out"})
                    self.assertIn(("queued_start", "timed_out"), events)
                    self.assertIn(("request_error", "timed_out"), events)
                    self.assertNotIn(("queued_end", "timed_out"), events)
                    self.assertEqual(quote_requests, 0)

                    async def read_quote():
                        async with client.get(base + "/quote",
                                              trace_request_ctx={"name": "waiting"}) as response:
                            return await response.json()

                    follower = asyncio.create_task(read_quote())
                    try:
                        await asyncio.wait_for(queued.wait(), timeout=3)
                        self.assertEqual(quote_requests, 0)
                        release_body.set()
                        self.assertEqual(await held.read(), b"S-101\n")
                        self.assertEqual(await follower, {"shipmentId": "S-102", "status": "READY"})
                    finally:
                        release_body.set()
                        if not follower.done():
                            follower.cancel()
                        await asyncio.gather(follower, return_exceptions=True)
        finally:
            release_body.set()
            await runner.cleanup()
        self.assertEqual(quote_requests, 1)
        self.assertLess(events.index(("queued_end", "waiting")), events.index(("origin_quote", "origin")))
        self.assertLess(events.index(("origin_quote", "origin")), events.index(("headers_available", "waiting")))
        print("report headers arrived before EOF; one quote timed out in queue without reaching origin;"
              " next quote finished after pool slot released")


if __name__ == "__main__":
    unittest.main(verbosity=2)
