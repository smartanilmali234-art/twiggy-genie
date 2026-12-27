# Architecture

One FastAPI process serves the web page, REST API and MCP endpoint (`/mcp`). All three call `core.Session`, so rules cannot differ between them.

**Why the confirmation id lives in code.** A prompt can be ignored or overridden by injected text. `preview_order` stores the quote and a random id; placing needs that exact id, unexpired, with the cart unchanged, and diet and allergens are checked again. A lock stops double orders.

**Who may approve.** Web accounts approve on the page. Test-token users may call `place_order`.

**Payments.** The server sets the amount, verifies Razorpay's signature and payment status, and only then creates the order. If the order cannot be created, or is cancelled, the payment is refunded.

**Ask or act.** The rule-based agent asks when a request names no dish, cuisine, budget or meal; the LLM agent is told to ask one question when a request is vague. Neither places orders.

**Untrusted data.** Restaurant descriptions are dropped at load.

**Known limits.** In-memory carts, SQLite, one process.
