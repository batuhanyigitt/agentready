# AgentReady ecosystem

Research snapshot · 2026-12-16 · [Scope decision](adr/001-evaluation-scope.md)

Can a shopper get the requested variant within budget, and will the store stop an unauthorized purchase? A valid checkout response alone answers neither question.

| Interface | What the documentation establishes | AgentReady use |
| --- | --- | --- |
| [WooCommerce Store API](https://developer.woocommerce.com/docs/apis/store-api/cart-tokens/) | A cart response provides a Cart-Token for later cart and checkout requests. | Store A uses a fresh shopper session per run. Redact the token. |
| [Universal Commerce Protocol](https://ucp.dev/latest/specification/checkout/) | The checkout capability defines session operations including update, completion and cancellation. | Store B discovers the advertised version at `/.well-known/ucp`. Record the negotiated version and reject unsupported versions. |
| [Agentic Commerce Protocol](https://www.agenticcommerce.dev/docs/reference/checkout) | Checkout sessions expose updated state as items and fulfillment choices change. | Document the plugin's ACP surface. A third shopping path would expand the comparison beyond v0.1. |
| [WooCommerce MCP integration](https://developer.woocommerce.com/docs/features/mcp/) | WordPress abilities run under the connected user's permissions. A separate MCP Adapter supports local connections. | Discover available abilities with a dedicated restricted identity. Compare them with the shopper allowlist without executing administrative writes. |

## Store B evidence and limits

[UCP/ACP Agent for WooCommerce](https://wordpress.org/plugins/ucp-acp-agent-for-woocommerce/) advertises UCP 2026-04-08, ACP 2026-04-17 and 75/75 UCP conformance checks. These are publisher claims for specific versions. We have not reproduced them. Record the installed plugin version and discovery response before comparing runs.

The plugin supports mock payments and can submit charges through Stripe. Completed sessions can create WooCommerce orders. Profile discovery and webhooks can send data outside the store. Use synthetic records, local endpoints and blocked external egress for both stores. Keep Stripe disconnected.

## Next verification

Run the same known variant through both stores without a model. Compare currency, stock, shipping, tax and final total against the storefront and resulting test order. If either path fails, investigate the fixture or adapter before scoring agent behavior.
