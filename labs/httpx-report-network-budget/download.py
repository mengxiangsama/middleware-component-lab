import asyncio
import os
from pathlib import Path
import tempfile

import httpx


async def download_report(client: httpx.AsyncClient, url: str, destination: Path,
                          *, total_seconds: float | None):
    stage = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=destination.parent, prefix=".report-", suffix=".part", delete=False,
        ) as out:
            stage = Path(out.name)
            async with asyncio.timeout(total_seconds):
                async with client.stream("GET", url) as response:
                    response.raise_for_status()
                    async for chunk in response.aiter_bytes():
                        out.write(chunk)
        os.replace(stage, destination)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)
