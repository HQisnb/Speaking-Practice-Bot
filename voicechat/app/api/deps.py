from fastapi import Request

from app.providers.registry import ProviderRegistry
from app.store.db import SessionStore


def get_store(request: Request) -> SessionStore:
    return request.app.state.store


def get_registry(request: Request) -> ProviderRegistry:
    return request.app.state.registry
