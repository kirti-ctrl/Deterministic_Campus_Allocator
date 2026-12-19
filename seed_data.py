"""Idempotent starter inventory for a new campus allocator database."""

import json
import sqlite3


SEED_RESOURCES = (
    ("Room A101", "Classroom", 60, "Academic Block A", "1",
     ["Projector", "Whiteboard", "Air Conditioning", "Accessible"]),
    ("Room A102", "Classroom", 40, "Academic Block A", "1",
     ["Whiteboard", "Air Conditioning"]),
    ("Computer Lab 1", "Laboratory", 45, "Technology Centre", "2",
     ["Computers", "Projector", "Whiteboard", "Air Conditioning"]),
    ("Computer Lab 2", "Laboratory", 30, "Technology Centre", "2",
     ["Computers", "Projector", "Whiteboard"]),
    ("Electronics Lab", "Laboratory", 25, "Engineering Block", "Ground",
     ["Electronics Benches", "Oscilloscopes", "Whiteboard"]),
    ("Projector P01", "Equipment", 100, "Central Stores", "Ground",
     ["HDMI", "Portable"]),
    ("Projector P02", "Equipment", 100, "Central Stores", "Ground",
     ["HDMI", "Portable"]),
)


def seed_resources(connection: sqlite3.Connection) -> None:
    """Insert the sample inventory once; existing user data is never replaced."""
    connection.executemany(
        """
        INSERT OR IGNORE INTO resources
            (name, category, capacity, building, floor, facilities)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (name, category, capacity, building, floor, json.dumps(facilities))
            for name, category, capacity, building, floor, facilities in SEED_RESOURCES
        ],
    )


if __name__ == "__main__":
    from database import initialize_database

    initialize_database()
    print("Sample resource inventory is ready.")
