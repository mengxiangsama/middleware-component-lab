"""One trusted XLSX, ordered fixed blocks, then an explicitly retriable import."""
from contextlib import closing
from dataclasses import asdict, dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from werkzeug.exceptions import BadRequest
from werkzeug.wrappers import Request

from import_shipments import read_verified_shipments
from register_batch import BatchConflict, ShipmentConflict, _receipt, insert_batch, write_transaction
from resume_http import _plan
from shipment_http import reply


@dataclass(frozen=True)
class FilePlan:
    length: int
    width: int
    digest: str
    blocks: tuple[str, ...]

    def __post_init__(self):
        if (type(self.length) is not int or not 0 < self.length <= 64_000_000
                or type(self.width) is not int or not 1024 <= self.width <= 1_000_000
                or not isinstance(self.blocks, tuple)
                or len(self.blocks) != (self.length + self.width - 1) // self.width
                or not all(re.fullmatch("[0-9a-f]{64}", v) for v in (self.digest, *self.blocks))):
            raise ValueError("invalid frozen file plan")

    def check(self, start, body):
        if (not 0 <= start < self.length or start % self.width
                or len(body) != min(self.width, self.length - start)
                or sha256(body).hexdigest() != self.blocks[start // self.width]):
            raise ValueError("invalid block")


def freeze_file(source, width=1_000_000):
    """Producer side only. Persist the resulting plan independently of the upload."""
    if type(width) is not int or not 1024 <= width <= 1_000_000:
        raise ValueError("invalid block width")
    whole, length, blocks = sha256(), 0, []
    while chunk := source.read(width):
        length += len(chunk)
        if length > 64_000_000:
            raise ValueError("file too large")
        whole.update(chunk)
        blocks.append(sha256(chunk).hexdigest())
    return FilePlan(length, width, whole.hexdigest(), tuple(blocks))


def byte_app(database: Path, supplier: str, batch_id: str, manifest, file: FilePlan):
    """Bind one authorized batch to a frozen source. Use a dedicated database."""
    plan, target = _plan(supplier, batch_id, [("file", manifest)])
    key = supplier, batch_id
    stamp = json.dumps(["byte-v1", *key, target.digest, asdict(file)], sort_keys=True)
    token = sha256(stamp.encode()).hexdigest()

    def load(db):
        row = db.execute("SELECT upload_id, plan_digest, accepted, committed FROM shipment_file "
                         "WHERE supplier=? AND batch_id=?", key).fetchone()
        receipt = _receipt(db, *key)
        if row is None:
            if receipt:
                raise BatchConflict("receipt without file identity")
            return 0, None
        saved, digest, accepted, committed = row
        if (saved, digest) != (token, target.digest):
            raise BatchConflict("restore original file and manifest")
        if (not 0 < accepted <= file.length or (accepted < file.length and accepted % file.width)
                or (committed and (accepted != file.length or receipt != target))
                or (not committed and receipt)):
            raise sqlite3.DatabaseError("inconsistent upload state")
        return accepted, receipt

    def progress(offset, receipt=None, *, status=200, replayed=False):
        state = "READY" if offset == file.length else "RECEIVING" if offset else "EMPTY"
        return reply(status, state="COMMITTED" if receipt else state, next_offset=offset,
                     upload_id=token, sha256=file.digest, length=file.length, width=file.width,
                     receipt=asdict(receipt) if receipt else None, replayed=replayed)

    def append(start, payload):
        file.check(start, payload)  # Also validate late retries after deleting stored blocks.
        with write_transaction(database) as db:
            offset, receipt = load(db)
            if start > offset:
                return reply(409, error="gap", next_offset=offset)
            if start < offset:
                return progress(offset, receipt, replayed=True)
            end = start + len(payload)
            if not offset:
                db.execute("INSERT INTO shipment_file VALUES (?,?,?,?,?,0)",
                           (*key, token, target.digest, end))
            else:
                db.execute("UPDATE shipment_file SET accepted=? WHERE supplier=? AND batch_id=?",
                           (end, *key))
            db.execute("INSERT INTO shipment_block VALUES (?,?,?,?)", (*key, start, payload))
            return progress(end, status=202)

    def read_or_finish(finish):
        with closing(sqlite3.connect(database.absolute().as_uri() + "?mode=ro",
                                     uri=True, isolation_level=None, timeout=2)) as db:
            db.execute("BEGIN")
            offset, receipt = load(db)
            if not finish or receipt:
                return progress(offset, receipt, replayed=finish)
            if offset != file.length:
                return reply(409, error="incomplete", next_offset=offset)
            buffer = BytesIO()
            for start, payload in db.execute(
                "SELECT start_byte, payload FROM shipment_block "
                "WHERE supplier=? AND batch_id=? ORDER BY start_byte", key
            ):
                if start != buffer.tell():
                    raise sqlite3.DatabaseError("noncontiguous stored file")
                buffer.write(payload)
            if buffer.tell() != file.length or sha256(buffer.getbuffer()).hexdigest() != file.digest:
                raise sqlite3.DatabaseError("stored file mismatch")

        # No write lock during parsing. This API only appends and never resets an upload.
        with buffer:
            buffer.seek(0)
            rows = read_verified_shipments(buffer, plan["file"])
        with write_transaction(database) as db:
            offset, receipt = load(db)
            if receipt:
                return progress(offset, receipt, replayed=True)
            if offset != file.length:
                raise BatchConflict("progress changed")
            db.execute("UPDATE shipment_file SET committed=1 WHERE supplier=? AND batch_id=?", key)
            insert_batch(db, target, {"file": rows})
            db.execute("DELETE FROM shipment_block WHERE supplier=? AND batch_id=?", key)
            return progress(offset, target, status=201)

    def handle(request):
        if request.query_string or request.path not in ("/file", "/commit"):
            return reply(404, error="unknown route")
        if request.method == "GET" and request.path == "/file":
            return read_or_finish(False)
        if request.method != "POST":
            return reply(405, error="method not supported")
        if request.headers.get("X-Upload-Id") != token:
            return reply(409, error="check file identity")
        length = request.content_length
        if request.headers.get("Transfer-Encoding") or length is None:
            return reply(411, error="fixed content length required")
        if request.path == "/commit":
            if length:
                return reply(400, error="expected empty body")
            return read_or_finish(True)
        if length > file.width:
            return reply(413, error="block too large")
        raw = request.headers.get("X-Offset", "")
        if not re.fullmatch("0|[1-9][0-9]{0,7}", raw) or request.mimetype != "application/octet-stream":
            return reply(400, error="expected byte offset and binary block")
        return append(int(raw), request.get_data(cache=False))

    def application(environ, start_response):
        with Request(environ) as request:
            try:
                response = handle(request)
            except (BatchConflict, ShipmentConflict):
                response = reply(409, error="check original file, manifest and waybill ownership")
            except (BadRequest, ValueError, BadZipFile, ParseError, KeyError):
                response = reply(400, error="check block, workbook and manifest")
            except (sqlite3.Error, OSError):
                response = reply(503, error="check storage and query progress")
        return response(environ, start_response)

    return application
