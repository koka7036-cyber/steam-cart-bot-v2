"""Declarative marketplace adapter contract; no network or order side effects."""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

class Marketplace(StrEnum):
    FUNPAY = "funpay"
    PLAYEROK = "playerok"

class MarketplaceCapability(StrEnum):
    READ_ORDERS = "read_orders"
    READ_CATALOG = "read_catalog"
    PREVIEW_DELIVERY = "preview_delivery"

@dataclass(frozen=True)
class MarketplaceDescriptor:
    marketplace: Marketplace
    adapter_version: str
    capabilities: frozenset[MarketplaceCapability]
    enabled: bool = False

class MarketplaceAdapter(Protocol):
    descriptor: MarketplaceDescriptor
    def read_only_status(self) -> object: ...

def validate_descriptor(descriptor: MarketplaceDescriptor) -> MarketplaceDescriptor:
    if not isinstance(descriptor, MarketplaceDescriptor):
        raise ValueError("descriptor is required")
    if not isinstance(descriptor.adapter_version, str) or not descriptor.adapter_version.strip():
        raise ValueError("adapter_version is required")
    if not isinstance(descriptor.capabilities, frozenset) or not descriptor.capabilities.issubset(set(MarketplaceCapability)):
        raise ValueError("unknown marketplace capability")
    # Enabling an adapter is a deployment decision, never implied by registration.
    if descriptor.enabled:
        raise ValueError("marketplace adapters must remain disabled until explicit activation")
    return descriptor

class MarketplaceRegistry:
    def __init__(self) -> None:
        self._descriptors: dict[Marketplace, MarketplaceDescriptor] = {}
    def register(self, descriptor: MarketplaceDescriptor) -> None:
        validate_descriptor(descriptor)
        if descriptor.marketplace in self._descriptors:
            raise ValueError("marketplace already registered")
        self._descriptors[descriptor.marketplace] = descriptor
    def snapshot(self) -> tuple[MarketplaceDescriptor, ...]:
        return tuple(self._descriptors[key] for key in sorted(self._descriptors, key=lambda x: x.value))
