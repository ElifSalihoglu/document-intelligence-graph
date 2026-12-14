import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from neo4j.exceptions import ConstraintError

from document_intelligence.upload_repository import UploadedFile, UploadRepository


class ScriptedDriver:
    """Stands in for the Neo4j driver; the MERGE loses a race to a concurrent upload."""

    def __init__(self, winner: dict[str, Any]) -> None:
        self.winner = winner
        self.queries: list[str] = []

    async def execute_query(self, query: str, params: dict[str, Any] | None = None):
        self.queries.append(query)
        if query.startswith("MERGE"):
            raise ConstraintError()
        if query.startswith("MATCH"):
            return [{"file": self.winner, "created": False}], None, None
        return [], None, None  # schema statements


def test_a_lost_creation_race_returns_the_existing_record_as_a_duplicate() -> None:
    winner = UploadedFile(
        id=uuid4(),
        filename="first.pdf",
        size_bytes=10,
        page_count=1,
        sha256="a" * 64,
        uploaded_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    driver = ScriptedDriver(winner.model_dump(mode="json"))
    loser = winner.model_copy(update={"id": uuid4(), "filename": "second.pdf"})

    repository = UploadRepository(driver)  # type: ignore[arg-type]
    record, created = asyncio.run(repository.create_or_get(loser))

    assert created is False
    assert record == winner
    # The unique constraints exist before the first write.
    assert [q.split()[0] for q in driver.queries] == ["CREATE", "CREATE", "MERGE", "MATCH"]
