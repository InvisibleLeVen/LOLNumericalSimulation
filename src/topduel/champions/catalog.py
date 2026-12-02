"""Champion catalog facade over a patch repository."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..adapters.json_data import PatchRepository
from ..domain.models import ChampionDefinition
from .handlers import ChampionHandler, get_handler


class ChampionCatalog:
    def __init__(self, repository: PatchRepository) -> None:
        self.repository = repository

    def get(self, champion_id: str) -> ChampionDefinition:
        return self.repository.get_champion(champion_id)

    def handler(self, champion_id: str) -> Optional[ChampionHandler]:
        return get_handler(self.get(champion_id).handler)

    def coverage(self, champion_id: str) -> str:
        return self.get(champion_id).coverage

    def implemented_ids(self) -> List[str]:
        return [entry["id"] for entry in self.repository.roster_entries("pilot")]

    def summary(self) -> Dict[str, Any]:
        return {
            "patch": self.repository.patch,
            "data_hash": self.repository.data_hash,
            "coverage": self.repository.coverage_summary(),
            "implemented": self.implemented_ids(),
        }
