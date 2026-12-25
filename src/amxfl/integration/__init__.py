"""Transport-agnostic integration adapters (WebXR gateway, M5)."""
from amxfl.integration.webxr import (
    WebXRGateway,
    WebXRMessage,
    WebXROutbound,
    WebXRError,
)

__all__ = [
    "WebXRGateway",
    "WebXRMessage",
    "WebXROutbound",
    "WebXRError",
]
