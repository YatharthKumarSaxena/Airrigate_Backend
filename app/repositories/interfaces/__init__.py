"""
Repository Interfaces Package.

Defines lightweight `typing.Protocol` contracts for persistence operations
so services depend on behavioral abstractions rather than concrete SQL details.
"""

from app.repositories.interfaces.base_interfaces import (
    DeviceRepositoryProtocol,
    FarmRepositoryProtocol,
    ReadingRepositoryProtocol,
    RejectionRepositoryProtocol,
    ZoneRepositoryProtocol,
)

__all__ = [
    "FarmRepositoryProtocol",
    "ZoneRepositoryProtocol",
    "DeviceRepositoryProtocol",
    "ReadingRepositoryProtocol",
    "RejectionRepositoryProtocol",
]
