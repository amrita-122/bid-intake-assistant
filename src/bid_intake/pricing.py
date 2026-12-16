"""Cost per extraction, from the token usage the API returns.

List prices in USD per million tokens (input, output, 5-minute cache write, cache read),
taken from the Claude model pages. Update them when prices change. An unknown model
returns None rather than a guessed number.
"""

from __future__ import annotations

PRICES_PER_MTOK: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
}


def cost_usd(model: str, usage: dict) -> float | None:
    prices = PRICES_PER_MTOK.get(model)
    if prices is None or not usage:
        return None
    p_in, p_out, p_write, p_read = prices
    total = (
        usage.get("input_tokens", 0) * p_in
        + usage.get("output_tokens", 0) * p_out
        + usage.get("cache_creation_input_tokens", 0) * p_write
        + usage.get("cache_read_input_tokens", 0) * p_read
    )
    return round(total / 1_000_000, 4)
