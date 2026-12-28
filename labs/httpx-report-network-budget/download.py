import asyncio
import hashlib
import os
import re
from pathlib import Path
import tempfile

import httpx


async def download_report(client: httpx.AsyncClient, url: str, destination: Path,
                          *, total_seconds: float | None, expected_size: int,
                          expected_sha256: str):
    if expected_size <= 0 or not re.fullmatch("[0-9a-f]{64}", expected_sha256):
        raise ValueError("invalid report manifest")
    digest = hashlib.sha256()
    received = 0
    stage = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=destination.parent, prefix=".report-", suffix=".part", delete=False,
        ) as out:
            stage = Path(out.name)
            async with asyncio.timeout(total_seconds):
                async with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                    response.raise_for_status()
                    if (response.status_code != 200 or "content-range" in response.headers
                            or response.headers.get("content-encoding", "identity").lower() != "identity"):
                        raise ValueError("expected a full identity response")
                    async for chunk in response.aiter_raw():
                        received += len(chunk)
                        if received > expected_size:
                            raise ValueError("report exceeds manifest size")
                        digest.update(chunk)
                        out.write(chunk)
                    if received != expected_size or digest.hexdigest() != expected_sha256:
                        raise ValueError("report differs from manifest")
        os.replace(stage, destination)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


def latest_report(directory: Path) -> Path:
    """One private, append-only directory per report series. Read after writers finish."""
    versions = (p for p in directory.iterdir()
                if re.fullmatch(r"[0-9]{19}[.]csv", p.name))
    latest = max(versions, key=lambda p: p.name, default=None)
    if latest is None:
        raise FileNotFoundError("no published version")
    return latest


async def download_version(client: httpx.AsyncClient, url: str, directory: Path,
                           *, version: int, total_seconds: float | None,
                           expected_size: int, expected_sha256: str) -> Path:
    """Publish exactly one immutable file per trusted, increasing revision."""
    if type(version) is not int or not 0 < version < 10**19:
        raise ValueError("invalid report version")
    target = directory / f"{version:019d}.csv"
    with tempfile.TemporaryDirectory(dir=directory, prefix=".download-") as temp:
        candidate = Path(temp) / "verified.csv"
        await download_report(client, url, candidate, total_seconds=total_seconds,
                              expected_size=expected_size, expected_sha256=expected_sha256)
        try:
            os.link(candidate, target)
        except FileExistsError:
            if target.read_bytes() != candidate.read_bytes():
                raise ValueError("conflicting report version") from None
    return target
