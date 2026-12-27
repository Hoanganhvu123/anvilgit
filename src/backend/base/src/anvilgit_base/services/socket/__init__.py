"""Socket service package: WebSocket/SSE fanout for live CI job logs, merge batch lanes, and trail events."""

from .base import SocketBase
from .factory import create_socket_service
from .service import SocketService
from .settings import SocketSettings
from .types import SocketSnapshot, SocketState

__all__ = [
    "SocketBase",
    "SocketService",
    "SocketSettings",
    "SocketSnapshot",
    "SocketState",
    "create_socket_service",
]
