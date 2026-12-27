# Twiggy Genie: order food from any AI assistant, over MCP

## Deploy with Docker or Render
The repository includes a `Dockerfile` and Render Blueprint in `render.yaml`. Deploy the repository root on Render using the Docker runtime. The Blueprint uses a paid `0.5c-512mb` service and a 1 GB persistent disk for SQLite; Render charges for paid compute and disk. It sets `LIVE_ORDERS=1` so staff control order status, generates `STAFF_KEY`, and prompts for optional LLM and Razorpay credentials. Add live Razorpay credentials only in Render's environment settings; never commit them. In Razorpay, configure a `payment.captured` webhook to `https://YOUR-SERVICE.onrender.com/pay/webhook` and set its webhook secret in Render. The container listens on Render's `PORT` and serves the API, frontend, and staff dashboards.

To run the container locally:
```bash
cp .env.example .env
docker build -t twiggy-genie .
docker run --rm -p 8000:8000 --env-file .env twiggy-genie
```

The assistant can search and fill the cart, but **only the user can approve an order**, on the Twiggy web page. The MCP token cannot approve.

## Folders
- `backend/`: Python server (API, MCP tools, safety rules, AI agent, tests)
- `frontend/`: web page (`index.html`, `style.css`, `app.js`)

## Run (Python 3.10+)
The backend also serves the frontend, so you start only one server.
```bash
cd backend
pip install -r requirements.txt
python -m pytest -q
python eval.py
uvicorn genie.app:app        # open http://127.0.0.1:8000
```
The sample data has some restaurants open only 10:00-23:00 and some 18:00-02:00. To rehearse at any hour: `GENIE_NOW=13:00 uvicorn genie.app:app` (Windows PowerShell: `$env:GENIE_NOW="13:00"` first).

## Turn on the AI agent
Without these the chat runs in "simple mode" (fixed rules). Set them before starting, using any OpenAI-compatible provider with tool calling:
```bash
export LLM_BASE_URL=...   # the provider's OpenAI-compatible base URL
export LLM_API_KEY=...    # never commit this
export LLM_MODEL=...      # a model that supports tool calls
```

## Test token and MCP check
```bash
curl -X POST http://127.0.0.1:8000/api/eval/token -H "Content-Type: application/json" -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
python mcp_check.py   # in backend/, with the server running: exercises all 8 tools
```
The returned token is the MCP bearer token and may place an order after `preview_order`. Tokens from web signup still need approval on the web page. Confirmation ids expire after 5 minutes. The token endpoint is open, as the test contract requires.

## Connect another assistant
Sign up on the web page, open "Connect another AI assistant", and copy the token. For clients that only run local commands (needs Node.js):
```json
{"mcpServers": {"twiggy": {"command": "npx",
  "args": ["mcp-remote", "http://127.0.0.1:8000/mcp", "--header", "Authorization:${AUTH}"],
  "env": {"AUTH": "Bearer YOUR_MCP_TOKEN"}}}}
```
`python -m genie.server`, run inside `backend/` (stdio), is for local testing only: one user, no web approval.

## The website
Six cities, restaurant search, cuisine filters and sorting, menus with blocked dishes marked, cart, cash on delivery, order tracking and cancel, food profile, and the Genie chat.

## Staff dashboards
Set a key before starting the server (`export STAFF_KEY=choose-one`, PowerShell `$env:STAFF_KEY="choose-one"`), then open http://127.0.0.1:8000/staff. Without it, the dashboards are off.
Restaurant: accepted, preparing, ready. Delivery partner: out for delivery, delivered. Untouched orders move on a demo clock.
On HTTPS, the delivery dashboard can publish the partner's browser GPS while an order is out for delivery. Customers see those live coordinates on the order map. Keep the dashboard open and allow location access during delivery.

## Payments, coupons, map, photos
- Online payment uses Razorpay when keys are set (below); otherwise UPI is a demo.
- Coupons: `TWIGGY50` (Rs 50 off from Rs 300), `WELCOME10` (10%, up to Rs 100).
- Map: Leaflet and OpenStreetMap (needs internet). Customer location uses the saved device location when available; delivery partner GPS updates the rider marker over live events. Without GPS, the rider marker is estimated.
- Photos: none included. Add your own or freely licensed images as `frontend/images/biryani.jpg`, `south-indian.jpg` and so on.
- Reviews: one per delivered order. They are never sent to the AI assistant.

The bundled restaurants and menus are sample catalog data. Orders are managed by this app's staff dashboard; this project is not connected to Swiggy/Zomato merchant systems or an external restaurant network. Replace the sample catalog and onboard the restaurants and delivery partners you operate before taking marketplace orders.

## Demo
1. Sign up, then save: veg, Bengaluru, allergy `peanut`.
2. Open a restaurant: unsafe dishes show "Unavailable".
3. Add two dishes, open Cart, enter an address and tap **Place order**.
4. Watch the status on Orders, then cancel.
5. Tap **Ask Genie**: "something spicy under 300 in 30 minutes", then approve it from the Cart.

## Safety
Allergen and diet checks on every step; restaurant descriptions dropped at load; assistants can only tighten a profile; second confirmation above Rs 2000; no duplicate orders.

## Limits
- Accounts and orders are saved in SQLite; Render mounts a 1 GB persistent disk at `/var/data`. Carts and browser logins reset on restart.
- One server process only. No rate limiting; use HTTPS if deployed.
- One shared staff key covers all restaurants and partners.
- Local delivery status follows a demo clock; Render sets `LIVE_ORDERS=1` so staff advance orders.
- The address is stored with the order; delivery time is estimated from the restaurant and saved device coordinates.
- Razorpay charges the one configured merchant account. Restaurant split settlements and external restaurant dispatch integrations are not included.
- `eval.py` tests the rules and simple agent, not an AI model.

## Real payments (Razorpay)
```bash
export RAZORPAY_KEY_ID=...  RAZORPAY_KEY_SECRET=...  RAZORPAY_WEBHOOK_SECRET=...   # never commit these
```
Start with test keys (`rzp_test_...`), then switch to live keys after Razorpay activates your account. Live use needs HTTPS. In the Razorpay dashboard add a webhook to `https://YOUR_DOMAIN/pay/webhook` for `payment.captured`.

## Live updates
The cart and order status update on screen by themselves (`/events`, server-sent events), including changes made by a connected assistant. Set `LIVE_ORDERS=1` to stop the demo clock, so orders move only when staff update them on `/staff`. The rider position is still simulated.

## Chat extras
The chat shows each tool call as it runs and a small cart. The microphone button (browsers with speech recognition) takes voice input and reads the reply aloud. Say "my usual" to preview your most frequent order.
