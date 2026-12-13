"""Discover and validate catalog provider registrations shipped with BCD."""

from __future__ import annotations

import importlib
import pkgutil
from functools import lru_cache

from src.shared.catalog_providers import CatalogProviderDefinition


@lru_cache(maxsize=1)
def discover_catalog_providers() -> tuple[CatalogProviderDefinition, ...]:
    """Import provider modules and collect their declarative registrations."""
    package = importlib.import_module(f"{__package__}.providers")
    discovered: list[CatalogProviderDefinition] = []
    for module_info in pkgutil.iter_modules(package.__path__):
        if module_info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{package.__name__}.{module_info.name}")
        definition = getattr(module, "CATALOG_PROVIDER", None)
        if definition is None:
            continue
        if not isinstance(definition, CatalogProviderDefinition):
            raise TypeError(f"{module.__name__}.CATALOG_PROVIDER has an unsupported type")
        discovered.append(definition)

    sources = [provider.source for provider in discovered]
    if len(sources) != len(set(sources)):
        raise ValueError("Catalog provider registrations must have unique source ids")
    return tuple(discovered)


def catalog_provider_map() -> dict[str, CatalogProviderDefinition]:
    return {provider.source: provider for provider in discover_catalog_providers()}


def catalog_provider_ids() -> tuple[str, ...]:
    return tuple(provider.source for provider in discover_catalog_providers())
