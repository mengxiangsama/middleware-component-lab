import gzip
from pathlib import Path
import shutil


def compress_report(source: Path, output: Path):
    with source.open("rb") as plain, output.open("xb") as encoded:
        with gzip.GzipFile(filename="", mode="wb", fileobj=encoded, mtime=0,
                           compresslevel=6) as stream:
            shutil.copyfileobj(plain, stream, length=64 * 1024)
