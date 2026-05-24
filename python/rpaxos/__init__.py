"""R-Paxos protocol for session guarantees under rollback."""

from .epoch import Incarnation, EpochLabel
from .client import Client, SessionState
from .replica import Replica, StaleEpochError
from .protocol import RPaxosCluster

__version__ = "0.1.0"
__all__ = [
    "Incarnation",
    "EpochLabel",
    "Client",
    "SessionState",
    "Replica",
    "StaleEpochError",
    "RPaxosCluster",
]
