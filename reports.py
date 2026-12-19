"""Pandas-backed booking summaries and utilization reports."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from database import DATABASE_PATH, get_connection


def bookings_frame(
    db_path: str | Path = DATABASE_PATH, start_date: date | None = None,
    end_date: date | None = None,
) -> pd.DataFrame:
    connection = get_connection(db_path)
    try:
        query = """
            SELECT b.booking_id, b.requester_name, b.department, b.category,
                   b.booking_date, b.start_time, b.end_time, b.students, b.priority,
                   b.status, r.name AS resource_name, r.building
            FROM bookings b LEFT JOIN resources r ON r.resource_id = b.resource_id
            WHERE 1 = 1
        """
        parameters: list[str] = []
        if start_date:
            query += " AND b.booking_date >= ?"
            parameters.append(start_date.isoformat())
        if end_date:
            query += " AND b.booking_date <= ?"
            parameters.append(end_date.isoformat())
        query += " ORDER BY b.booking_date, b.start_time, b.booking_id"
        return pd.read_sql_query(query, connection, params=parameters)
    finally:
        connection.close()


def resource_utilization(
    db_path: str | Path = DATABASE_PATH,
    start_date: date | None = None,
    end_date: date | None = None,
) -> pd.DataFrame:
    start_date = start_date or date.today() - timedelta(days=29)
    end_date = end_date or date.today()
    if end_date < start_date:
        raise ValueError("Report end date must be on or after the start date.")
    connection = get_connection(db_path)
    try:
        resources = pd.read_sql_query(
            """
            SELECT resource_id, name, category, capacity, building
            FROM resources ORDER BY category, name COLLATE NOCASE, resource_id
            """,
            connection,
        )
        bookings = pd.read_sql_query(
            """
            SELECT resource_id, booking_date, start_time, end_time
            FROM bookings WHERE status = 'confirmed'
              AND booking_date >= ? AND booking_date <= ?
            """,
            connection,
            params=(start_date.isoformat(), end_date.isoformat()),
        )
    finally:
        connection.close()
    total_days = (end_date - start_date).days + 1
    available_hours = total_days * 10
    booked_hours: dict[int, float] = {}
    for row in bookings.itertuples(index=False):
        start = datetime.combine(
            date.fromisoformat(row.booking_date),
            datetime.strptime(row.start_time, "%H:%M").time(),
        )
        end = datetime.combine(
            date.fromisoformat(row.booking_date),
            datetime.strptime(row.end_time, "%H:%M").time(),
        )
        clipped_start = max(start, datetime.combine(start.date(), time(8, 0)))
        clipped_end = min(end, datetime.combine(end.date(), time(18, 0)))
        if clipped_end > clipped_start:
            booked_hours[row.resource_id] = (
                booked_hours.get(row.resource_id, 0.0)
                + (clipped_end - clipped_start).total_seconds() / 3600
            )
    resources["booked_hours"] = resources["resource_id"].map(booked_hours).fillna(0.0)
    resources["utilization_pct"] = (
        resources["booked_hours"] / available_hours * 100
    ).clip(upper=100).round(1)
    return resources


def dashboard_summary(db_path: str | Path = DATABASE_PATH) -> dict[str, int]:
    connection = get_connection(db_path)
    try:
        resource_counts = connection.execute(
            """
            SELECT
                SUM(CASE WHEN category = 'Classroom' AND is_active = 1 THEN 1 ELSE 0 END) classrooms,
                SUM(CASE WHEN category = 'Laboratory' AND is_active = 1 THEN 1 ELSE 0 END) laboratories,
                SUM(CASE WHEN category = 'Equipment' AND is_active = 1 THEN 1 ELSE 0 END) equipment,
                SUM(CASE WHEN is_active = 1 THEN 1 ELSE 0 END) active
            FROM resources
            """
        ).fetchone()
        booking_counts = connection.execute(
            """
            SELECT
                SUM(CASE WHEN booking_date = ? AND status = 'confirmed' THEN 1 ELSE 0 END) today,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) pending
            FROM bookings
            """,
            (date.today().isoformat(),),
        ).fetchone()
        unavailable = connection.execute(
            """
            SELECT COUNT(DISTINCT resource_id) FROM bookings
            WHERE status = 'confirmed' AND booking_date = ?
              AND start_time <= ? AND end_time > ?
            """,
            (
                date.today().isoformat(),
                datetime.now().strftime("%H:%M"),
                datetime.now().strftime("%H:%M"),
            ),
        ).fetchone()[0]
        return {
            "classrooms": int(resource_counts["classrooms"] or 0),
            "laboratories": int(resource_counts["laboratories"] or 0),
            "equipment": int(resource_counts["equipment"] or 0),
            "available": max(int(resource_counts["active"] or 0) - unavailable, 0),
            "today": int(booking_counts["today"] or 0),
            "pending": int(booking_counts["pending"] or 0),
        }
    finally:
        connection.close()


def department_usage(
    db_path: str | Path = DATABASE_PATH,
    start_date: date | None = None,
    end_date: date | None = None,
) -> pd.DataFrame:
    bookings = bookings_frame(db_path, start_date, end_date)
    if bookings.empty:
        return pd.DataFrame(columns=["department", "bookings", "hours"])
    confirmed = bookings[bookings["status"] == "confirmed"].copy()
    if confirmed.empty:
        return pd.DataFrame(columns=["department", "bookings", "hours"])
    start = pd.to_datetime(
        confirmed["booking_date"] + " " + confirmed["start_time"]
    )
    end = pd.to_datetime(confirmed["booking_date"] + " " + confirmed["end_time"])
    confirmed["hours"] = (end - start).dt.total_seconds() / 3600
    return (
        confirmed.groupby("department", as_index=False)
        .agg(bookings=("booking_id", "count"), hours=("hours", "sum"))
        .sort_values(["bookings", "department"], ascending=[False, True])
    )


def frequent_resources(
    db_path: str | Path = DATABASE_PATH,
    start_date: date | None = None,
    end_date: date | None = None,
) -> pd.DataFrame:
    bookings = bookings_frame(db_path, start_date, end_date)
    confirmed = bookings[bookings["status"] == "confirmed"]
    if confirmed.empty:
        return pd.DataFrame(columns=["resource_name", "bookings"])
    return (
        confirmed.groupby("resource_name", as_index=False)
        .size()
        .rename(columns={"size": "bookings"})
        .sort_values(["bookings", "resource_name"], ascending=[False, True])
    )
