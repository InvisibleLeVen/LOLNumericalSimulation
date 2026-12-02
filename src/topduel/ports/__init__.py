"""Port definitions for data and result adapters.

The application layer may depend on these protocols; concrete adapters live in
``topduel.adapters``.  This keeps the simulation core independent of files and
SQLite.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Protocol

from ..domain.models import ChampionDefinition


class ChampionRepository(Protocol):
    patch: str
    data_hash: str
    engine_version: str

    def get_champion(self, champion_id: str) -> ChampionDefinition:
        ...

    def roster_entries(self, tier: str = "all") -> List[Dict[str, Any]]:
        ...

    def coverage_summary(self) -> Dict[str, int]:
        ...


class ResultStore(Protocol):
    def save(self, result: Dict[str, Any]) -> None:
        ...

    def find_by_request(self, request_key: str) -> Optional[Dict[str, Any]]:
        ...

    def fetch(self, patch: Optional[str] = None, level: Optional[int] = None) -> List[Dict[str, Any]]:
        ...


class CachePort(Protocol):
    def get(self, key: Any) -> Optional[Any]:
        ...

    def put(self, key: Any, value: Any) -> None:
        ...
