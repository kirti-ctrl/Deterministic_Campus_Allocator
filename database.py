"""SQLite connection and resource-management helpers."""

import json
import sqlite3
from pathlib import Path
from typing import Any


PROJECT_DIR = Path(__file__).resolve().parent
DATABASE_PATH = PROJECT_DIR / "database.db"


def get_connection(db_path: str | Path = DATABASE_PATH) -> sqlite3.Connection:
    """Open a configured SQLite connection."""
    connection = sqlite3.connect(str(db_path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize_database(db_path: str | Path = DATABASE_PATH) -> None:
    """Create the schema and add the idempotent starter inventory."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = get_connection(path)
    try:
        connection.executescript((PROJECT_DIR / "schema.sql").read_text(encoding="utf-8"))
        from seed_data import seed_resources

        seed_resources(connection)
        connection.commit()
    finally:
        connection.close()


def list_resources(
    db_path: str | Path = DATABASE_PATH, include_inactive: bool = False
) -> list[dict[str, Any]]:
    connection = get_connection(db_path)
    try:
        query = "SELECT * FROM resources"
        if not include_inactive:
            query += " WHERE is_active = 1"
        query += " ORDER BY category, name COLLATE NOCASE, resource_id"
        rows = connection.execute(query).fetchall()
        return [_resource_dict(row) for row in rows]
    finally:
        connection.close()


def add_resource(
    resource: dict[str, Any], db_path: str | Path = DATABASE_PATH
) -> int:
    values = _validate_resource(resource)
    connection = get_connection(db_path)
    try:
        cursor = connection.execute(
            """
            INSERT INTO resources (name, category, capacity, building, floor, facilities)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (*values[:5], json.dumps(values[5])),
        )
        connection.commit()
        return int(cursor.lastrowid)
    finally:
        connection.close()


def update_resource(
    resource_id: int,
    resource: dict[str, Any],
    db_path: str | Path = DATABASE_PATH,
) -> None:
    values = _validate_resource(resource)
    connection = get_connection(db_path)
    try:
        cursor = connection.execute(
            """
            UPDATE resources
            SET name = ?, category = ?, capacity = ?, building = ?, floor = ?, facilities = ?
            WHERE resource_id = ?
            """,
            (*values[:5], json.dumps(values[5]), resource_id),
        )
        if cursor.rowcount == 0:
            raise ValueError(f"Resource {resource_id} does not exist.")
        connection.commit()
    finally:
        connection.close()


def set_resource_active(
    resource_id: int, is_active: bool, db_path: str | Path = DATABASE_PATH
) -> None:
    connection = get_connection(db_path)
    try:
        cursor = connection.execute(
            "UPDATE resources SET is_active = ? WHERE resource_id = ?",
            (int(is_active), resource_id),
        )
        if cursor.rowcount == 0:
            raise ValueError(f"Resource {resource_id} does not exist.")
        connection.commit()
    finally:
        connection.close()


def delete_resource(
    resource_id: int, db_path: str | Path = DATABASE_PATH
) -> str:
    """Delete unused inventory, or deactivate inventory referenced by bookings."""
    connection = get_connection(db_path)
    try:
        referenced = connection.execute(
            "SELECT 1 FROM bookings WHERE resource_id = ? LIMIT 1", (resource_id,)
        ).fetchone()
        if referenced:
            cursor = connection.execute(
                "UPDATE resources SET is_active = 0 WHERE resource_id = ?",
                (resource_id,),
            )
            action = "deactivated"
        else:
            cursor = connection.execute(
                "DELETE FROM resources WHERE resource_id = ?", (resource_id,)
            )
            action = "deleted"
        if cursor.rowcount == 0:
            raise ValueError(f"Resource {resource_id} does not exist.")
        connection.commit()
        return action
    finally:
        connection.close()


def list_bookings(
    db_path: str | Path = DATABASE_PATH, status: str | None = None
) -> list[dict[str, Any]]:
    connection = get_connection(db_path)
    try:
        query = """
            SELECT b.*, r.name AS resource_name, r.building, r.floor
            FROM bookings b
            LEFT JOIN resources r ON r.resource_id = b.resource_id
        """
        parameters: tuple[Any, ...] = ()
        if status:
            query += " WHERE b.status = ?"
            parameters = (status,)
        query += " ORDER BY b.booking_date DESC, b.start_time, b.booking_id"
        return [_booking_dict(row) for row in connection.execute(query, parameters)]
    finally:
        connection.close()


def get_booking(
    booking_id: int, db_path: str | Path = DATABASE_PATH
) -> dict[str, Any] | None:
    connection = get_connection(db_path)
    try:
        row = connection.execute(
            """
            SELECT b.*, r.name AS resource_name, r.building, r.floor
            FROM bookings b LEFT JOIN resources r ON r.resource_id = b.resource_id
            WHERE b.booking_id = ?
            """,
            (booking_id,),
        ).fetchone()
        return _booking_dict(row) if row else None
    finally:
        connection.close()


def _validate_resource(resource: dict[str, Any]) -> tuple[Any, ...]:
    name = str(resource.get("name", "")).strip()
    category = str(resource.get("category", "")).strip()
    building = str(resource.get("building", "")).strip()
    floor = str(resource.get("floor", "")).strip()
    try:
        capacity = int(resource.get("capacity", 0))
    except (TypeError, ValueError) as error:
        raise ValueError("Capacity must be a positive whole number.") from error
    facilities = sorted(
        {str(item).strip() for item in resource.get("facilities", []) if str(item).strip()},
        key=str.casefold,
    )
    if not name or not building or not floor:
        raise ValueError("Name, building, and floor are required.")
    if category not in {"Classroom", "Laboratory", "Equipment"}:
        raise ValueError("Choose a valid resource category.")
    if capacity < 1:
        raise ValueError("Capacity must be at least 1.")
    return name, category, capacity, building, floor, facilities


def _resource_dict(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["facilities"] = json.loads(value["facilities"])
    value["is_active"] = bool(value["is_active"])
    return value


def _booking_dict(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["required_facilities"] = json.loads(value["required_facilities"])
    return value
