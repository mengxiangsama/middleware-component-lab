"""Small, trusted XLSX uploads for one server-assigned shipment batch (WSGI)."""
from contextlib import ExitStack
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl.utils.exceptions import InvalidFileException
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge
from werkzeug.wrappers import Request, Response

from register_batch import (BatchConflict, PendingUpload, ProgressConflict, ShipmentConflict,
                            UploadCancelled, lookup, register)


class BatchRequest(Request):
    max_content_length = 256 * 1024
    max_form_parts = 8

    def __init__(self, environ):
        super().__init__(environ)
        self._streams = ExitStack()

    def _get_file_stream(self, *args, **kwargs):
        # A parser that aborts at part 9 never publishes the first 8 in request.files.
        stream = super()._get_file_stream(*args, **kwargs)
        self._streams.callback(stream.close)
        return stream

    def close(self):
        try:
            super().close()
        finally:
            self._streams.close()


def reply(status, **payload):
    return Response(json.dumps(payload), status=status, mimetype="application/json",
                    headers={"Cache-Control": "no-store"})


def shipment_app(database: Path, staging: Path, supplier: str, batch_id: str, manifest):
    """Bind a trusted scope and a snapshot of the independent manifest at setup."""
    plan = [(part, list(rows)) for part, rows in manifest]
    def fetch():
        receipt = lookup(database, supplier, batch_id)
        if receipt is None:
            return reply(404, error="no committed receipt")
        return reply(200, receipt=asdict(receipt))

    def submit(uploads):
        receipt, replayed = register(database, supplier, batch_id, uploads, plan)
        return reply(200 if replayed else 201, receipt=asdict(receipt), replayed=replayed)

    return batch_endpoint(f"/batches/{batch_id}", staging, fetch, submit)


def batch_endpoint(route, staging, fetch, submit, *, cancel=None):
    """Keep repeated file fields and per-request cleanup identical for both protocols."""

    def handle(request):
        if request.path != route or request.query_string:
            return reply(404, error="unknown batch")
        if request.method == "GET":
            return fetch()
        if request.method == "DELETE" and cancel is not None:
            if request.content_length or request.headers.get("Transfer-Encoding"):
                return reply(400, error="no body expected")
            return cancel(request.headers.get("X-Upload-Version", ""))
        if request.method != "POST":
            response = reply(405, error="method not allowed")
            response.allow = ["GET", "POST"] + (["DELETE"] if cancel is not None else [])
            return response
        if request.mimetype != "multipart/form-data":
            return reply(415, error="expected multipart/form-data")
        if request.form:
            return reply(400, error="file parts only")

        with TemporaryDirectory(dir=staging, prefix="shipment-http-") as folder:
            uploads = []
            # Ordinary items() hides repeated fields. Never use the client's filename as a path.
            for i, (part, file) in enumerate(request.files.items(multi=True)):
                path = Path(folder) / f"{i}.xlsx"
                file.save(path)
                uploads.append((part, path))
            return submit(uploads)

    def application(environ, start_response):
        with BatchRequest(environ) as request:
            try:
                response = handle(request)
            except RequestEntityTooLarge:
                response = reply(413, error="request exceeds limit")
            except ShipmentConflict:
                response = reply(409, error="waybill already registered in another batch")
            except PendingUpload:
                response = reply(409, error="pending upload for this batch")
            except UploadCancelled:
                response = reply(409, error="upload cancelled")
            except ProgressConflict:
                response = reply(409, error="check current upload progress")
            except BatchConflict:
                response = reply(409, error="batch already registered with different contents")
            except (BadRequest, ValueError, BadZipFile, InvalidFileException, ParseError):
                response = reply(400, error="invalid parts, workbook or manifest mismatch")
            except (sqlite3.Error, OSError):
                response = reply(503, error="check receipt and resolve storage failure before retry")
        return response(environ, start_response)

    return application
