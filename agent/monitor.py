"""Price monitoring loop — polls Coinbase and triggers the buying agent."""
from __future__ import annotations

import asyncio
import traceback

import structlog
from agents import Agent, InputGuardrailTripwireTriggered, Runner
from opentelemetry import metrics, trace
from opentelemetry.trace import StatusCode
from rich.console import Console

from agent.agent import build_buying_agent
from agent.coinbase.client import CoinbaseClient, CoinbaseError
from agent.context import AgentContext
from agent.core.config import Settings
from agent.core.telemetry import get_meter, get_tracer
from agent.notifications.email import notify_agent_error
from agent.state.tracker import SpendTracker

logger = structlog.get_logger()
console = Console()


async def run_monitor(settings: Settings) -> None:
    """Start the price monitoring loop.  Runs until cancelled (Ctrl-C)."""
    tracker = SpendTracker.load(settings.state_dir)
    buying_agent = build_buying_agent(settings)
    tracer = get_tracer()
    meter = get_meter()

    price_counter = meter.create_counter(
        "price_check_total", description="Total price checks performed"
    )

    async with CoinbaseClient(settings) as client:
        context = AgentContext(
            settings=settings,
            tracker=tracker,
            client=client,
            tracer=tracer,
            meter=meter,
        )

        console.print(
            f"[bold green]Monitoring[/bold green] {settings.coin} "
            f"— target ≤ [bold]${settings.target_price_usd:,.2f}[/bold] "
            f"— polling every {settings.poll_interval_seconds}s"
        )
        if settings.dry_run:
            console.print("[yellow]DRY RUN mode — no real orders will be placed[/yellow]")
        if settings.require_approval:
            console.print("[yellow]APPROVAL mode — you will be prompted before each buy[/yellow]")

        while True:
            try:
                await _poll_once(
                    settings=settings,
                    context=context,
                    buying_agent=buying_agent,
                    tracer=tracer,
                    price_counter=price_counter,
                )
            except asyncio.CancelledError:
                logger.info("monitor_stopping")
                break
            except Exception as exc:
                logger.error("monitor_error", error=str(exc), traceback=traceback.format_exc())
                notify_agent_error(settings, coin=settings.coin, error=traceback.format_exc())

            await asyncio.sleep(settings.poll_interval_seconds)


async def _poll_once(
    *,
    settings: Settings,
    context: AgentContext,
    buying_agent: Agent[AgentContext],
    tracer: trace.Tracer,
    price_counter: metrics.Counter,
) -> None:
    with tracer.start_as_current_span("price_poll") as span:
        client: CoinbaseClient = context.client  # type: ignore[assignment]
        ticker = await client.get_ticker(settings.coin)
        price = ticker.price_float

        span.set_attribute("coin", settings.coin)
        span.set_attribute("price_usd", price)
        span.set_attribute("target_price_usd", settings.target_price_usd)

        price_counter.add(1, {"coin": settings.coin})

        logger.info(
            "price_checked",
            coin=settings.coin,
            price_usd=price,
            target_usd=settings.target_price_usd,
        )

        if price > settings.target_price_usd:
            return  # price above target — nothing to do

        # Price at or below target — invoke the buying agent
        console.print(
            f"[bold cyan]Price trigger![/bold cyan] "
            f"{settings.coin} = ${price:,.2f} ≤ target ${settings.target_price_usd:,.2f}"
        )
        span.set_attribute("trigger", True)
        context.trigger_price = price

        prompt = (
            f"The current price of {settings.coin} is ${price:,.2f} USD, "
            f"which is at or below the target of ${settings.target_price_usd:,.2f} USD. "
            f"Please evaluate this opportunity and execute a buy if appropriate."
        )

        with tracer.start_as_current_span("agent_run") as agent_span:
            try:
                result = await Runner.run(
                    buying_agent,
                    prompt,
                    context=context,
                )
                output = result.final_output
                agent_span.set_attribute("agent_output", str(output)[:500])
                logger.info("agent_completed", output=output)
                console.print(f"[green]Agent:[/green] {output}")
            except InputGuardrailTripwireTriggered as exc:
                reason = str(exc)
                agent_span.set_status(StatusCode.ERROR, reason)
                logger.warning("agent_guardrail_tripped", reason=reason)
                console.print(f"[yellow]Guardrail:[/yellow] {reason}")
            except CoinbaseError as exc:
                agent_span.set_status(StatusCode.ERROR, str(exc))
                logger.error("coinbase_error_in_agent", error=str(exc))
                console.print(f"[red]Coinbase error:[/red] {exc}")
                notify_agent_error(settings, coin=settings.coin, error=str(exc))
