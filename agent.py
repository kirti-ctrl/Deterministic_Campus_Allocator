"""Public deterministic campus allocation agent facade."""

from pathlib import Path
from typing import Any

from allocator import CampusAllocator
from database import DATABASE_PATH, initialize_database


class CampusAllocationAgent:
    """Initialize persistence and expose the allocation operations to clients."""

    def __init__(
        self, db_path: str | Path = DATABASE_PATH, config_path: str | Path | None = None
    ) -> None:
        self.db_path = Path(db_path)
        initialize_database(self.db_path)
        self.allocator = CampusAllocator(self.db_path, config_path)

    def allocate(self, request: dict[str, Any], queue_only: bool = False) -> dict[str, Any]:
        return self.allocator.allocate(request, queue_only=queue_only)

    def process_pending(self) -> list[dict[str, Any]]:
        return self.allocator.process_pending()

    def available_resources(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        return self.allocator.available_resources(request)

    def modify_booking(
        self, booking_id: int, request: dict[str, Any]
    ) -> dict[str, Any]:
        return self.allocator.modify_booking(booking_id, request)

    def cancel_booking(self, booking_id: int) -> None:
        self.allocator.cancel_booking(booking_id)
