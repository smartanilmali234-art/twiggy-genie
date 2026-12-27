"""Call all 8 MCP tools over real Streamable HTTP. Start the server first, then: python mcp_check.py [url]"""
import asyncio, sys
import httpx
from mcp.client.client import Client
from mcp.client.streamable_http import streamable_http_client

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"

async def main():
    r = httpx.post(URL + "/api/eval/token", json={"diet": "eggetarian", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    r.raise_for_status()
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + r.json()["token"]}) as http:
        async with Client(streamable_http_client(URL + "/mcp", http_client=http)) as c:
            async def call(tool, ok=True, **args):
                out = (await c.call_tool(tool, args)).structured_content
                assert out and out["ok"] is ok, (tool, out)
                print("PASS", tool, "" if ok else "(correctly refused)")
                return out.get("result")
            place = (await call("search_restaurants", veg=True, min_rating=3, max_eta=90))[0]
            dish = (await call("get_menu", restaurant_id=place["id"]))[0]
            await call("add_to_cart", dish_id=dish["id"], quantity=2)
            await call("view_cart")
            await call("place_order", ok=False, confirmation_id="made-up")
            quote = await call("preview_order")
            order = await call("place_order", confirmation_id=quote["confirmation_id"])
            assert (await call("track_order", order_id=order["order_id"]))["status"] == "PLACED"
            assert (await call("cancel_order", order_id=order["order_id"]))["status"] == "CANCELLED"
    print("All 8 tools work.")

asyncio.run(main())
