"""Buying agent definition — wires together tools, guardrails, and instructions."""
from __future__ import annotations

from agents import Agent

from agent.context import AgentContext
from agent.core.config import Settings
from agent.guardrails.buying import spending_limit_guardrail
from agent.tools.account import get_account_balance
from agent.tools.orders import place_buy_order
from agent.tools.price import get_current_price

_INSTRUCTIONS_TEMPLATE = """\
You are a disciplined crypto buying agent. Your sole job is to evaluate whether
to buy {coin} and, if so, execute the purchase safely.

When invoked you will be told the current market price and the configured target
price that triggered this session.  Follow this workflow exactly:

1. Call get_current_price to confirm the live price (prices can move quickly).
2. Call get_account_balance to check available USD funds.
3. Decide how much to buy in USD:
   - Never propose less than ${min_buy_usd:.2f}
   - Never propose more than ${max_buy_usd:.2f}
   - Never propose more than the available USD balance
   - Use your judgment: if the price is well below the target, lean toward the
     higher end of the range; if it barely touched the target, lean lower.
4. Call place_buy_order with your chosen amount.
5. Report back clearly: what you decided, why, and the outcome.

If any tool call fails or returns an error, stop and report the error — do not
retry or attempt workarounds.  Safety first.

Guardrail note: spend limits, balance checks, and price-drift checks are all
enforced inside place_buy_order.  You do not need to re-implement them — just
choose an amount in the valid range and let the tool handle the rest.
"""


def build_buying_agent(settings: Settings) -> Agent[AgentContext]:
    """Return a configured buying agent for the given settings."""
    instructions = _INSTRUCTIONS_TEMPLATE.format(
        coin=settings.coin,
        min_buy_usd=settings.min_buy_usd,
        max_buy_usd=settings.max_buy_usd,
    )
    return Agent(
        name="CryptoBuyingAgent",
        model=settings.openai_model,
        instructions=instructions,
        tools=[get_current_price, get_account_balance, place_buy_order],
        input_guardrails=[spending_limit_guardrail],
    )
