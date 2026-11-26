"""HTTP replies used by trial tests without contacting public services."""
import json

import httpx
import pytest

from ports_support import ports


FIXED_REPLIES = {
    "defillama_hacks": "[{\"name\": \"Sample incident\", \"technique\": \"Unexpected transfer\", \"date\": 1767225600}]",
    "kev": "{\"vulnerabilities\": [{\"cveID\": \"CVE-2099-0001\"}]}",
    "ofac_eth": "0x0000000000000000000000000000000000000001",
    "aadapt": "version: 1\nmatrices:\n- techniques:\n  - {id: T001, name: Sample technique}\n",
    "fbi_psa_bybit": "0x0000000000000000000000000000000000000002",
}


@pytest.fixture
def trial_connections(monkeypatch):
    """Use the normal HTTP clients and record requests at their transport boundary."""
    from orrery import chain, feeds

    sources = {source["id"]: source["url"] for source in feeds.shipped() if source["enabled"]}
    fixed = {url: FIXED_REPLIES[name] for name, url in sources.items() if name in FIXED_REPLIES}
    requests, unexpected = [], []
    sync_send = httpx.HTTPTransport.handle_request
    async_send = httpx.AsyncHTTPTransport.handle_async_request

    def response(request):
        url = request.url
        if url.host in {"127.0.0.1", "::1", "localhost"} and url.port in ports():
            return None
        method, address = request.method, str(url)
        requests.append(request)
        if method == "GET" and address in fixed:
            return httpx.Response(200, text=fixed[address])
        if method == "GET" and address == f"{sources['osv_modified']}/PyPI/modified_id.csv":
            return httpx.Response(200, text="")
        if method == "POST" and address == f"{sources['osv_query']}/querybatch":
            return httpx.Response(200, json={"results": [{} for _ in json.loads(request.content)["queries"]]})
        if method == "GET" and str(url.copy_with(query=None)) == sources["epss"]:
            return httpx.Response(200, json={"data": []})
        if method == "POST" and address in chain.DEFAULT_RPCS:
            call = json.loads(request.content)
            result = {"eth_call": "0x" + "0" * 128, "eth_blockNumber": "0x100"}.get(call["method"])
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": call["id"], "result": result})
        unexpected.append((method, url.host, url.port))
        raise httpx.ConnectError("Unexpected destination for the trial test", request=request)

    def send(transport, request):
        stub = response(request)
        return stub if stub is not None else sync_send(transport, request)

    async def send_async(transport, request):
        stub = response(request)
        return stub if stub is not None else await async_send(transport, request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send_async)
    yield requests
    assert not unexpected
