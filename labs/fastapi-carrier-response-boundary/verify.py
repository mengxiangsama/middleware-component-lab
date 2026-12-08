#!/usr/bin/env python3
import asyncio
from importlib.metadata import version

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, ConfigDict

PUBLIC_STOCK = {"shipment_id": "000042", "status": "packed", "units": 0}
ROW = PUBLIC_STOCK | {"warehouse_tag": "internal-example"}

class PublicShipment(BaseModel):
    model_config = ConfigDict(strict=True)
    shipment_id: str
    status: str
    units: int

def app_with(mode):
    app = FastAPI()

    @app.get("/shipment", response_model=PublicShipment)
    async def details():
        data = ROW.copy()
        if mode == "direct":
            return JSONResponse(data)
        if mode == "explicit":
            return JSONResponse(PublicShipment.model_validate(data).model_dump(mode="json"))
        if mode == "invalid":
            data["units"] = "0"
        return data

    return app

async def request(mode):
    app = app_with(mode)
    async with AsyncClient(transport=ASGITransport(app, raise_app_exceptions=False),
                           base_url="http://test.internal") as client:
        schema = (await client.get("/openapi.json")).json()
        assert set(schema["components"]["schemas"]["PublicShipment"]["properties"]) == set(PUBLIC_STOCK)
        return await client.get("/shipment")

async def check():
    standard = await request("standard")
    direct = await request("direct")
    explicit = await request("explicit")
    invalid = await request("invalid")
    assert standard.status_code == explicit.status_code == direct.status_code == 200
    assert standard.json() == explicit.json() == PUBLIC_STOCK
    assert direct.json() == ROW
    assert invalid.status_code == 500 and "warehouse_tag" not in invalid.text
    versions = " ".join(f"{p}={version(p)}" for p in ("fastapi", "starlette", "pydantic", "httpx"))
    print(f"{versions}; return_data={standard.json()}; direct_extra={direct.json()['warehouse_tag']}; "
          f"explicit_public={explicit.json()}; invalid_http={invalid.status_code}")

if __name__ == "__main__":
    asyncio.run(check())
