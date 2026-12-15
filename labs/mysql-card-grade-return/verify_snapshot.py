"""Real loopback HTTP and MySQL; synthetic stable-snapshot provider contract."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import signal
import sys
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import pymysql

from verify import interrupt, main

SCORES = dict(A=0, B=0, C=500, D=100, E=0, F=0, X=0)  # integer basis points
FROZEN = "BCDEFX"


class Feed(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        parts = urlsplit(self.path)
        params = parse_qs(parts.query)
        page = int(params["page"][0])
        if parts.path != "/live" and params.get("snapshot") != ["frozen-v2"]:
            self.send_error(400)
            return
        pos = (page - 1) * 2
        data = ("ABCDEF" if page == 1 else FROZEN) if parts.path == "/live" else FROZEN
        token = None if parts.path == "/live" else "frozen-v2"
        if page == 2 and parts.path == "/expired":
            self.send_error(410)
            return
        if page == 2 and parts.path == "/changed":
            token = "another-snapshot"
        body = json.dumps({"page": page, "total": len(data), "snapshot": token,
                           "items": [(k, SCORES[k]) for k in data[pos:pos+2]]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def fetch(url, endpoint, page, snapshot=None):
    params = {"page": page}
    if snapshot is not None:
        params["snapshot"] = snapshot
    with urlopen(f"{url}/{endpoint}?{urlencode(params)}", timeout=3) as r:
        return json.load(r)


def stage(c, url, endpoint, *, expected_snapshot, baseline=1):
    with c.cursor() as cur:
        # Capture and carry the publication generation from when this job was accepted.
        cur.execute("INSERT INTO snapshot_batch(base_id, source_snapshot, state) VALUES(%s,%s,'STAGING')", (baseline, expected_snapshot))
        batch = cur.lastrowid

        try:
            total = None
            for page in range(1, 4):  # fixture: exactly three fixed-size pages
                data = fetch(url, endpoint, page, expected_snapshot)
                observed = data["snapshot"]
                if not expected_snapshot or observed != expected_snapshot:
                    raise ValueError("unproven snapshot identity")
                if total is None:
                    total = data["total"]
                if (data["page"] != page or data["total"] != total
                        or total != 6 or len(data["items"]) != 2):
                    raise ValueError("unexpected coverage")
                c.begin()
                cur.executemany("INSERT INTO snapshot_row VALUES(%s,%s,%s)",
                                [(batch, key, score) for key, score in data["items"]])
                c.commit()
            c.begin()
            cur.execute("SELECT COUNT(*) FROM snapshot_row WHERE batch_id=%s", (batch,))
            if cur.fetchone() != (total,):
                raise ValueError("incomplete coverage")
            cur.execute("UPDATE public_snapshot SET batch_id=%s WHERE id=1 AND batch_id=%s",
                        (batch, baseline))
            if cur.rowcount != 1:
                raise ValueError("publication advanced")
            cur.execute("UPDATE snapshot_batch SET state='PUBLISHED' WHERE id=%s", (batch,))
            c.commit()
            return batch, "published"
        except (HTTPError, ValueError):
            c.rollback()
            cur.execute("UPDATE snapshot_batch SET state='REJECTED' WHERE id=%s", (batch,))
            return batch, "rejected"
        except BaseException:
            c.rollback()
            raise


def exercise(cfg, _):
    with ThreadingHTTPServer(("127.0.0.1", 0), Feed) as server, closing(pymysql.connect(**cfg)) as root, root.cursor() as ddl:
        serve = Thread(target=server.serve_forever, daemon=True)
        serve.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            ddl.execute("SELECT VERSION()")
            version, = ddl.fetchone()
            assert version.startswith("8.0.46")
            ddl.execute("CREATE DATABASE card_snapshot")
            ddl.execute("USE card_snapshot")
            for sql in (Path(__file__).with_name("snapshot.sql")).read_text().split(";"):
                if sql.strip():
                    ddl.execute(sql)
            ddl.execute("INSERT INTO snapshot_batch VALUES(1,NULL,'baseline','PUBLISHED')")
            ddl.execute("INSERT INTO snapshot_row VALUES(1,'D',100)")
            ddl.execute("INSERT INTO public_snapshot VALUES(1,1)")

            def visible():
                ddl.execute("""SELECT p.batch_id, r.listing_id, r.score_bp
                               FROM public_snapshot p JOIN snapshot_row r ON r.batch_id=p.batch_id
                               WHERE p.id=1 ORDER BY r.score_bp DESC,r.listing_id LIMIT 1""")
                return ddl.fetchone()

            live = [fetch(url, "live", page) for page in range(1,4)]
            seen = [x for p in live for x in p["items"]]
            assert {p["total"] for p in live} == {6}
            assert len(set(key for key, _ in seen)) == 6
            assert "".join(k for k, _ in seen) == "ABDEFX"
            assert max(seen, key=lambda x: x[1]) == ["D", 100]
            assert visible() == (1, "D", 100)

            with closing(pymysql.connect(**(cfg | {"database":"card_snapshot"}))) as writer:
                for endpoint, token, staged in (
                        ("live", None, 0), ("expired", "frozen-v2", 2), ("changed", "frozen-v2", 2)):
                    failed_id, status = stage(writer, url, endpoint, expected_snapshot=token)
                    assert status == "rejected" and visible() == (1, "D", 100)
                    ddl.execute("SELECT COUNT(*) FROM snapshot_row WHERE batch_id=%s", (failed_id,))
                    assert ddl.fetchone() == (staged,)
                published, status = stage(writer, url, "ok", expected_snapshot="frozen-v2")
                assert status == "published" and visible() == (published, "C", 500)
                ddl.execute("SELECT listing_id FROM snapshot_row WHERE batch_id=%s ORDER BY listing_id", (published,))
                assert "".join(row[0] for row in ddl.fetchall()) == FROZEN
                _, status = stage(writer, url, "ok", expected_snapshot="frozen-v2", baseline=1)
                assert status == "rejected" and visible() == (published, "C", 500)

            print(f"MySQL {version}: offset reported=6 distinct=6 missing=C wrong_top=D(+1%)")
            print("no snapshot / HTTP 410 / token drift: published version unchanged")
            print("frozen BCDEFX: published top=C(+5%); stale publisher could not replace it")
        finally:
            server.shutdown()
            serve.join(timeout=3)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
