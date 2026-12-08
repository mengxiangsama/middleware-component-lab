#!/usr/bin/env python3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

OLD = b"manifest rev 7\x00\n"
NEW = b"manifest rev 8\x00\nrows=18\n"
DIGEST = sha256(NEW).digest()

def ingest(con, chunks, size, digest):
    if not 0 < size <= 64 * 1024:
        raise ValueError("manifest size out of bounds")
    with con:
        con.execute("BEGIN IMMEDIATE")
        (rowid,) = con.execute(
            "UPDATE exports SET payload=zeroblob(?), revision=8 WHERE name=? RETURNING rowid",
            (size, "east"),
        ).fetchone()
        seen = 0
        computed = sha256()
        with con.blobopen("exports", "payload", rowid) as blob:
            for part in chunks:
                blob.write(part)  # SQLite itself refuses writing outside the fixed BLOB length
                seen += len(part)
                computed.update(part)
        if seen != size:
            raise ValueError("truncated manifest")
        if computed.digest() != digest:
            raise ValueError("manifest checksum mismatch")

with TemporaryDirectory(prefix="sqlite-export-blob-") as directory:
    db = Path(directory) / "export.db"

    def read_cached():
        with closing(sqlite3.connect(db)) as outside:
            return outside.execute("SELECT revision,payload FROM exports WHERE name='east'").fetchone()

    with closing(sqlite3.connect(db)) as writer:
        with writer:
            writer.execute("CREATE TABLE exports(name TEXT UNIQUE,revision INTEGER,payload BLOB)")
            writer.execute("INSERT INTO exports VALUES('east',7,?)", (OLD,))

        rejected = []
        for chunks, reason in (
            ([NEW[:-1]], "short"),
            ([NEW + b"x"], "oversized"),
            ([b"x" + NEW[1:]], "bad_checksum"),
        ):
            try:
                ingest(writer, iter(chunks), len(NEW), DIGEST)
            except ValueError:
                rejected.append(reason)
            else:
                raise AssertionError(f"accepted {reason}")
            assert read_cached() == (7, OLD), reason

        ingest(writer, (NEW[i:i+5] for i in range(0, len(NEW), 5)), len(NEW), DIGEST)
        revision, body = read_cached()
        assert revision == 8 and body == NEW and sha256(body).digest() == DIGEST

print(f"SQLite={sqlite3.sqlite_version} rejects={rejected} rejects_kept_rev=7 "
      f"new_rev={revision} payload_bytes={len(body)} sha256={sha256(body).hexdigest()} "
      f"temp_removed={not db.exists()}")
