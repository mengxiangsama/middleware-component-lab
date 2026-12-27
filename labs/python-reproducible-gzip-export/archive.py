import gzip
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


def compress_report(source: Path, output: Path):
    """Publish one immutable local file. An existing destination is a conflict."""
    with TemporaryDirectory(dir=output.parent, prefix=".shipment-") as work:
        staged = Path(work) / "pending"
        with source.open("rb") as plain, staged.open("xb") as encoded:
            with gzip.GzipFile(filename="", mode="wb", fileobj=encoded, mtime=0,
                               compresslevel=6) as stream:
                shutil.copyfileobj(plain, stream, length=64 * 1024)
        # Both streams closed successfully. Do not overwrite a competing export.
        os.link(staged, output)
