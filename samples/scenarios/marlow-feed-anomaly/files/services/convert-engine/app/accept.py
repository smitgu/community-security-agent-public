"""POST /v2/conversions: accept a locked quote and book the conversion.

Quotes are created and locked by quote-api and stored in ledger-db (table quotes).
"""
from datetime import datetime, timezone
from decimal import Decimal

from . import events, ledger, limits, quotes
from .config import PRICING  # config/pricing.yaml
from .errors import Expired, NotFound, Paused
from .flags import flags

LARGE_EUR = Decimal(PRICING["large_conversion_eur"])


async def accept_quote(quote_id: str, account) -> dict:
    if not flags.is_enabled("ops.convert.enabled"):
        raise Paused("CONVERSIONS_PAUSED")

    quote = await quotes.get(quote_id)
    if quote is None or quote.account_id != account.id:
        raise NotFound("QUOTE_NOT_FOUND")
    if quote.status != "open":  # accepted, expired or voided (marlowctl quotes void)
        raise NotFound("QUOTE_NOT_OPEN")
    if quote.expires_at <= datetime.now(timezone.utc):
        raise Expired("QUOTE_EXPIRED")

    # Terms 4.2: a locked quote is firm until it expires. Book at the locked rate.
    limits.check(account, quote)  # per-conversion and daily caps, config/pricing.yaml

    conv = await ledger.book_conversion(
        account_id=account.id,
        quote_id=quote.id,
        sell_ccy=quote.sell_ccy,
        sell_amount=quote.sell_amount,
        buy_ccy=quote.buy_ccy,
        buy_amount=quote.sell_amount * quote.rate,
        rate=quote.rate,
        vellum_seq=quote.vellum_seq,  # seq of the Vellum message the quote was priced from
    )
    await quotes.mark_accepted(quote.id, conv.id)

    if quote.sell_amount_eur >= LARGE_EUR:
        events.large_conversion(conv)  # counted by convert_engine_large_conversions_total
    return conv.as_dict()
