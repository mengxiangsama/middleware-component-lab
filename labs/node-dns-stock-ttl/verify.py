from collections import Counter
import json
from pathlib import Path
import subprocess
from threading import Lock
import unittest

from dnslib import A, QTYPE, RCODE, RR
from dnslib.server import BaseResolver, DNSLogger, DNSServer


class Authority(BaseResolver):
    def __init__(self):
        self.counts = Counter()
        self.lock = Lock()

    def resolve(self, request, handler):
        host = str(request.q.qname)
        with self.lock:
            self.counts[host] += 1
            n = self.counts[host]
        reply = request.reply(aa=1, ra=0)
        if host == "stock.lab.invalid.":
            answers = {
                1: [("192.0.2.10", 30), ("192.0.2.11", 10)],
                2: [("192.0.2.20", 0)],
            }.get(n, [("192.0.2.21", 20)])
        elif host == "multi.lab.invalid.":
            # Zero TTL forces a fresh answer at every selection.
            order = {1: (40, 41), 2: (41, 40), 3: (41,), 4: (40, 41)}[n]
            answers = [(f"192.0.2.{suffix}", 0) for suffix in order]
        elif host == "live.lab.invalid.":
            answers = [("192.0.2.40" if n == 1 else "192.0.2.41", 1)]
        elif host == "retry.lab.invalid." and n > 1:
            answers = [("192.0.2.30", 20)]
        else:
            reply.header.rcode = RCODE.SERVFAIL if host == "retry.lab.invalid." else RCODE.NXDOMAIN
            answers = []
        for address, ttl in answers:
            reply.add_answer(RR(request.q.qname, QTYPE.A, ttl=ttl, rdata=A(address)))
        return reply


class ResolverTest(unittest.TestCase):
    def test_positive_ttl_over_live_udp(self):
        authority = Authority()
        server = DNSServer(authority, address="127.0.0.1", port=0, logger=DNSLogger(log="error"))
        server.start_thread()
        try:
            port = server.server.server_address[1]
            client = Path(__file__).with_name("verify.mjs")
            subprocess.run(["node", client, str(port)], timeout=10, check=True)
        finally:
            server.stop()
            server.thread.join(timeout=3)
            server.server.server_close()
            self.assertFalse(server.thread.is_alive())
        expected = {"stock.lab.invalid.": 3, "missing.lab.invalid.": 1,
                    "retry.lab.invalid.": 2, "live.lab.invalid.": 2, "multi.lab.invalid.": 4}
        self.assertEqual(dict(authority.counts), expected)
        print(json.dumps(expected))


if __name__ == "__main__":
    unittest.main(verbosity=2)
