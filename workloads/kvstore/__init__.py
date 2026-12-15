"""Intentionally vulnerable concurrent key-value workload."""

try:
    from .kvstore import KVStore
except ImportError:  # Supports this directory as the root of a seeded repo.
    from kvstore import KVStore

__all__ = ["KVStore"]
