import httpx

from worker import read_available_stock


def test_reads_available_stock():
    def warehouse(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/stock"
        assert request.url.params["sku"] == "SKU-101"
        return httpx.Response(200, json={"available": 17})

    with httpx.Client(
        base_url="https://warehouse.test",
        transport=httpx.MockTransport(warehouse),
    ) as client:
        assert read_available_stock(client, "SKU-101") == 17
