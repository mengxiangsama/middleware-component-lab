import httpx


def read_available_stock(client: httpx.Client, sku: str) -> int:
    response = client.get("/stock", params={"sku": sku})
    response.raise_for_status()
    return response.json()["available"]
