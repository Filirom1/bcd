"""Defaults and normalization for the configurable catalog endpoints."""

from __future__ import annotations

from typing import Any

from src.bcd_api.core.config import settings

from .provider_registry import catalog_provider_map

CATALOG_PROVIDER_DEFINITIONS = catalog_provider_map()
# Derived from provider modules declaring CATALOG_PROVIDER; keep no second ID list.
CATALOG_PROVIDER_IDS = tuple(CATALOG_PROVIDER_DEFINITIONS)


def default_catalog_endpoints() -> dict[str, list[dict[str, Any]]]:
    """Return endpoint rows matching the currently deployed BnF and Sudoc setup."""
    bnf_protocol = settings.bnf_catalog_protocol
    bnf_z3950 = {
        "id": "bnf-z3950",
        "protocol": bnf_protocol if bnf_protocol.startswith("z3950-") else "z3950-intermarc",
        "enabled": bnf_protocol.startswith("z3950-"),
        "host": settings.bnf_z3950_host,
        "port": settings.bnf_z3950_port,
        "database": settings.bnf_z3950_database,
        "username": settings.bnf_z3950_username,
        "password": settings.bnf_z3950_password,
        "record_encoding": settings.bnf_z3950_record_encoding,
    }
    bnf_sru = {
        "id": "bnf-sru",
        "protocol": "sru",
        "enabled": True,
        "url": settings.bnf_api_url,
    }
    bnf_endpoints = [bnf_z3950, bnf_sru]
    if bnf_protocol == "sru":
        bnf_endpoints = [bnf_sru, bnf_z3950]

    sudoc_protocol = settings.sudoc_catalog_protocol
    sudoc_z3950 = {
        "id": "sudoc-z3950",
        "protocol": "z3950-unimarc",
        "enabled": sudoc_protocol == "z3950-unimarc",
        "host": settings.sudoc_z3950_host,
        "port": settings.sudoc_z3950_port,
        "database": settings.sudoc_z3950_database,
        "username": "",
        "password": "",
    }
    sudoc_sru = {
        "id": "sudoc-sru",
        "protocol": "sru",
        "enabled": True,
        "url": settings.sudoc_api_url,
    }
    sudoc_endpoints = [sudoc_sru, sudoc_z3950]
    if sudoc_protocol == "z3950-unimarc":
        sudoc_endpoints = [sudoc_z3950, sudoc_sru]

    return {
        "bnf": bnf_endpoints,
        "sudoc": sudoc_endpoints,
        "wikidata": [
            {
                "id": "wikidata-sparql",
                "protocol": "sparql",
                "enabled": True,
                "url": "https://query.wikidata.org/sparql",
            }
        ],
    }


def normalize_catalog_endpoint_protocols(
    configured: Any, fallback: dict[str, list[dict[str, Any]]]
) -> Any:
    """Drop endpoint protocols no longer supported by their catalog provider."""
    if not isinstance(configured, dict):
        return configured
    providers = catalog_provider_map()
    normalized = {}
    for source, rows in configured.items():
        provider = providers.get(source)
        if provider is None or not provider.endpoint_protocols or not isinstance(rows, list):
            normalized[source] = rows
            continue
        valid_rows = [
            endpoint
            for endpoint in rows
            if isinstance(endpoint, dict)
            and endpoint.get("protocol") in provider.endpoint_protocols
        ]
        normalized[source] = valid_rows or (fallback.get(source, []) if rows else [])
    return normalized


def decode_json_setting(value: Any, fallback: Any) -> Any:
    """Decode a JSON text setting, returning its fallback for absent/invalid data."""
    import json

    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str) or not value.strip():
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def effective_catalog_endpoints(system_settings=None) -> dict[str, list[dict[str, Any]]]:
    """Return validated database configuration or the environment-backed defaults."""
    fallback = default_catalog_endpoints()
    if system_settings is None:
        return fallback
    configured = decode_json_setting(getattr(system_settings, "catalog_endpoints", None), None)
    if not isinstance(configured, dict):
        return fallback
    providers = catalog_provider_map()
    configured = normalize_catalog_endpoint_protocols(configured, fallback)
    result = {}
    for source, rows in configured.items():
        provider = providers.get(source)
        if provider is None or not provider.endpoint_protocols or not isinstance(rows, list):
            continue
        result[source] = rows
    for source, provider in providers.items():
        if not provider.endpoint_protocols or source in result:
            continue
        result[source] = fallback.get(source, [])
    return result


def effective_provider_order(system_settings=None) -> list[str]:
    """Return a unique order containing every existing catalog provider."""
    value = getattr(system_settings, "catalog_provider_order", None)
    decoded = decode_json_setting(value, list(CATALOG_PROVIDER_IDS))
    requested = list(dict.fromkeys(decoded)) if isinstance(decoded, list) else []
    return [source for source in requested if source in CATALOG_PROVIDER_IDS] + [
        source for source in CATALOG_PROVIDER_IDS if source not in requested
    ]


def effective_provider_settings(system_settings=None) -> dict[str, dict[str, Any]]:
    """Return generic provider settings, using provider metadata for defaults."""
    saved = decode_json_setting(getattr(system_settings, "catalog_provider_settings", None), {})
    saved = saved if isinstance(saved, dict) else {}
    language = getattr(system_settings, "language", None)
    result = {}
    for source, provider in CATALOG_PROVIDER_DEFINITIONS.items():
        configured = saved.get(source, {})
        configured = configured if isinstance(configured, dict) else {}
        enabled = configured.get("enabled")
        timeout = configured.get("timeout")
        configured_identifier_types = configured.get("identifier_types")
        identifier_types = (
            configured_identifier_types
            if isinstance(configured_identifier_types, list)
            else sorted(
                provider.identifier_types
                if provider.default_identifier_types is None
                else provider.default_identifier_types
            )
        )
        result[source] = {
            "enabled": bool(
                provider.enabled_by_default_for_language(language)
                if enabled is None
                else enabled
            ),
            "timeout": int(provider.default_timeout if timeout is None else timeout),
            "identifier_types": [
                identifier_type
                for identifier_type in sorted(provider.identifier_types)
                if identifier_type in identifier_types
            ],
        }
    return result
