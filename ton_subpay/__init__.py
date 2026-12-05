"""ton-subpay: accept TON and USDT-on-TON for subscriptions, verified on-chain, credited exactly once."""

from .address import Address, AddressError, same_address
from .config import TonPayConfig
from .links import ton_connect_request, ton_uri, tonkeeper_link
from .matcher import Verdict, match
from .models import (IncomingTransfer, PaymentIntent, fmt_units, usd_cents_to_nano,
                     usd_cents_to_usdt_units)
from .providers import ProviderError, ToncenterProvider, TonapiProvider, make_provider
from .rates import RateError, StaticRate, TonapiRates
from .settler import PollReport, TonSettler
from .store import TransferStore

__all__ = [n for n in dir() if not n.startswith("_")]
__version__ = "0.1.0"
