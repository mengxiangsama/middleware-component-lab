from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request


def create_app(warehouse_url: str) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(
            base_url=warehouse_url,
            timeout=httpx.Timeout(2.0),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            trust_env=False,
        ) as warehouse:
            app.state.warehouse = warehouse
            yield

    app = FastAPI(lifespan=lifespan)

    @app.get("/parcels/{parcel_id}")
    async def parcel_status(parcel_id: str, request: Request):
        warehouse: httpx.AsyncClient = request.app.state.warehouse
        try:
            result = await warehouse.get("/parcels", params={"parcel_id": parcel_id})
            result.raise_for_status()
        except httpx.HTTPError as error:
            raise HTTPException(status_code=502, detail="Warehouse lookup failed") from error
        return result.json()

    return app
