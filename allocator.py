"""Transactional deterministic allocation engine."""

import json
import sqlite3
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from database import DATABASE_PATH, get_connection
from rules import (
    RULE_NAMES,
    decision_summary,
    load_config,
    normalize_request,
    parse_resource_facilities,
)


class CampusAllocator:
    """Allocate campus resources using fixed rules and stable ordering."""

    def __init__(
        self,
        db_path: str | Path = DATABASE_PATH,
        config_path: str | Path | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.config = load_config(config_path) if config_path else load_config()

    def allocate(
        self, request: dict[str, Any], queue_only: bool = False
    ) -> dict[str, Any]:
        normalized = normalize_request(request, self.config)
        connection = get_connection(self.db_path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            booking_id = self._insert_booking(
                connection, normalized, "pending"
            )
            if queue_only:
                reason = (
                    f"Request queued as {normalized['priority']} priority "
                    "and will be processed in configured priority order."
                )
                passed = [
                    f"{RULE_NAMES['priority']} — {normalized['priority']} "
                    f"(rank {self.config['priorities'][normalized['priority']]})"
                ]
                self._log_decision(connection, booking_id, "pending", reason, passed, [], normalized)
                connection.commit()
                return self._result(
                    booking_id, "pending", None, reason, passed, [], [], []
                )

            result = self._allocate_existing(connection, booking_id, normalized)
            connection.commit()
            return result
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def process_pending(self) -> list[dict[str, Any]]:
        connection = get_connection(self.db_path)
        outcomes: list[dict[str, Any]] = []
        try:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """
                SELECT booking_id, priority FROM bookings
                WHERE status = 'pending'
                """
            ).fetchall()
            priority_rank = self.config["priorities"]
            queue = sorted(
                rows, key=lambda row: (priority_rank[row["priority"]], row["booking_id"])
            )
            for row in queue:
                booking = connection.execute(
                    "SELECT * FROM bookings WHERE booking_id = ?", (row["booking_id"],)
                ).fetchone()
                if booking is not None and booking["status"] == "pending":
                    normalized = self._booking_request(booking)
                    outcomes.append(
                        self._allocate_existing(connection, row["booking_id"], normalized)
                    )
            connection.commit()
            return outcomes
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def available_resources(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        normalized = normalize_request(request, self.config)
        connection = get_connection(self.db_path)
        try:
            evaluations = self._evaluate_resources(connection, normalized)
            return [
                item["resource"]
                for item in evaluations
                if item["eligible"]
            ]
        finally:
            connection.close()

    def modify_booking(
        self, booking_id: int, request: dict[str, Any]
    ) -> dict[str, Any]:
        normalized = normalize_request(request, self.config)
        connection = get_connection(self.db_path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute(
                "SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)
            ).fetchone()
            if current is None:
                raise ValueError(f"Booking {booking_id} does not exist.")
            if current["status"] != "confirmed":
                raise ValueError("Only confirmed bookings can be modified.")
            evaluations = self._evaluate_resources(
                connection, normalized, exclude_booking_id=booking_id
            )
            selected = self._select_resource(evaluations)
            passed, failed, reason = decision_summary(
                normalized, evaluations, selected is not None
            )
            if selected is None:
                reason = f"Modification not applied. {reason}"
                self._log_decision(
                    connection, booking_id, "rejected", reason, passed, failed, normalized
                )
                connection.commit()
                return self._result(
                    booking_id,
                    "rejected",
                    None,
                    reason,
                    passed,
                    failed,
                    self._alternative_resources(evaluations),
                    self._alternative_slots(connection, normalized, evaluations),
                )
            connection.execute(
                """
                UPDATE bookings SET requester_name = ?, department = ?, category = ?,
                    booking_date = ?, start_time = ?, end_time = ?, students = ?,
                    required_facilities = ?, purpose = ?, priority = ?, resource_id = ?
                WHERE booking_id = ?
                """,
                self._booking_values(normalized)
                + (selected["resource_id"], booking_id),
            )
            reason = f"Booking modified and allocated to {selected['name']}. {reason}"
            self._log_decision(
                connection, booking_id, "confirmed", reason, passed, failed, normalized
            )
            connection.commit()
            return self._result(
                booking_id, "confirmed", selected, reason, passed, failed, [], []
            )
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def cancel_booking(self, booking_id: int) -> None:
        connection = get_connection(self.db_path)
        try:
            cursor = connection.execute(
                """
                UPDATE bookings SET status = 'cancelled'
                WHERE booking_id = ? AND status IN ('pending', 'confirmed')
                """,
                (booking_id,),
            )
            if cursor.rowcount == 0:
                raise ValueError("Booking does not exist or is already closed.")
            connection.commit()
        finally:
            connection.close()

    def _allocate_existing(
        self,
        connection: sqlite3.Connection,
        booking_id: int,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        evaluations = self._evaluate_resources(
            connection, request, exclude_booking_id=booking_id
        )
        selected = self._select_resource(evaluations)
        passed, failed, reason = decision_summary(request, evaluations, selected is not None)
        status = "confirmed" if selected else "rejected"
        if selected:
            reason = (
                f"Allocated {selected['name']} (capacity {selected['capacity']}). {reason}"
            )
        connection.execute(
            "UPDATE bookings SET resource_id = ?, status = ? WHERE booking_id = ?",
            (selected["resource_id"] if selected else None, status, booking_id),
        )
        self._log_decision(
            connection, booking_id, status, reason, passed, failed, request
        )
        alternatives = self._alternative_resources(evaluations) if not selected else []
        slots = (
            self._alternative_slots(connection, request, evaluations)
            if not selected
            else []
        )
        return self._result(
            booking_id, status, selected, reason, passed, failed, alternatives, slots
        )

    def _evaluate_resources(
        self,
        connection: sqlite3.Connection,
        request: dict[str, Any],
        exclude_booking_id: int | None = None,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            "SELECT * FROM resources WHERE is_active = 1 ORDER BY resource_id"
        ).fetchall()
        evaluations: list[dict[str, Any]] = []
        requested_facilities = {item.casefold() for item in request["required_facilities"]}
        for row in rows:
            resource = dict(row)
            resource["facilities"] = json.loads(resource["facilities"])
            type_match = resource["category"] == request["category"]
            capacity_match = resource["capacity"] >= request["students"]
            facilities_match = requested_facilities.issubset(
                parse_resource_facilities(row["facilities"])
            )
            conflict_query = """
                SELECT 1 FROM bookings
                WHERE resource_id = ? AND booking_date = ? AND status = 'confirmed'
                  AND start_time < ? AND end_time > ?
            """
            parameters: tuple[Any, ...] = (
                row["resource_id"],
                request["booking_date"],
                request["end_time"],
                request["start_time"],
            )
            if exclude_booking_id is not None:
                conflict_query += " AND booking_id != ?"
                parameters += (exclude_booking_id,)
            conflict = connection.execute(conflict_query, parameters).fetchone() is not None
            available = not conflict
            eligible = (
                type_match and capacity_match and facilities_match and available
            )
            evaluations.append(
                {
                    "resource": resource,
                    "type_match": type_match,
                    "capacity_match": capacity_match,
                    "facilities_match": facilities_match,
                    "available": available,
                    "eligible": eligible,
                    "conflict": conflict,
                }
            )
        return evaluations

    @staticmethod
    def _select_resource(
        evaluations: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        qualified = [item for item in evaluations if item["eligible"]]
        if not qualified:
            return None
        return min(
            (item["resource"] for item in qualified),
            key=lambda resource: (resource["capacity"], resource["resource_id"]),
        )

    @staticmethod
    def _alternative_resources(
        evaluations: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        alternatives = [
            item["resource"]
            for item in evaluations
            if item["type_match"]
            and item["capacity_match"]
            and item["facilities_match"]
            and not item["available"]
        ]
        return sorted(
            alternatives,
            key=lambda resource: (resource["capacity"], resource["resource_id"]),
        )

    def _alternative_slots(
        self,
        connection: sqlite3.Connection,
        request: dict[str, Any],
        evaluations: list[dict[str, Any]],
    ) -> list[dict[str, str]]:
        resources = [
            item["resource"]
            for item in evaluations
            if item["type_match"] and item["capacity_match"] and item["facilities_match"]
        ]
        if not resources:
            return []
        settings = self.config["business_hours"]
        start_of_day = datetime.strptime(settings["start"], "%H:%M").time()
        end_of_day = datetime.strptime(settings["end"], "%H:%M").time()
        slot_step = timedelta(minutes=int(settings["slot_minutes"]))
        duration = datetime.combine(datetime.min, datetime.strptime(
            request["end_time"], "%H:%M"
        ).time()) - datetime.combine(datetime.min, datetime.strptime(
            request["start_time"], "%H:%M"
        ).time())
        limit = int(self.config["alternative_slot_limit"])
        options: list[dict[str, str]] = []
        cursor = datetime.combine(
            datetime.strptime(request["booking_date"], "%Y-%m-%d").date(),
            start_of_day,
        )
        boundary = datetime.combine(cursor.date(), end_of_day)
        while cursor + duration <= boundary and len(options) < limit:
            slot_start = cursor.strftime("%H:%M")
            slot_end = (cursor + duration).strftime("%H:%M")
            if not (
                slot_start == request["start_time"]
                and slot_end == request["end_time"]
            ):
                for resource in resources:
                    conflict_query = """
                        SELECT 1 FROM bookings
                        WHERE resource_id = ? AND booking_date = ? AND status = 'confirmed'
                          AND start_time < ? AND end_time > ?
                    """
                    conflict = connection.execute(
                        conflict_query,
                        (
                            resource["resource_id"],
                            request["booking_date"],
                            slot_end,
                            slot_start,
                        ),
                    ).fetchone()
                    if not conflict:
                        options.append(
                            {
                                "resource": resource["name"],
                                "date": request["booking_date"],
                                "start_time": slot_start,
                                "end_time": slot_end,
                            }
                        )
                        break
                if len(options) >= limit:
                    break
            cursor += slot_step
        return options

    @staticmethod
    def _booking_values(request: dict[str, Any]) -> tuple[Any, ...]:
        return (
            request["requester_name"],
            request["department"],
            request["category"],
            request["booking_date"],
            request["start_time"],
            request["end_time"],
            request["students"],
            json.dumps(request["required_facilities"]),
            request["purpose"],
            request["priority"],
        )

    def _insert_booking(
        self, connection: sqlite3.Connection, request: dict[str, Any], status: str
    ) -> int:
        cursor = connection.execute(
            """
            INSERT INTO bookings
                (requester_name, department, category, booking_date, start_time, end_time,
                 students, required_facilities, purpose, priority, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            self._booking_values(request) + (status,),
        )
        return int(cursor.lastrowid)

    @staticmethod
    def _log_decision(
        connection: sqlite3.Connection,
        booking_id: int,
        status: str,
        reason: str,
        passed: list[str],
        failed: list[str],
        request: dict[str, Any],
    ) -> None:
        connection.execute(
            """
            INSERT INTO decision_logs
                (booking_id, decision_status, reason, rules_passed, rules_failed, request_details)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                booking_id,
                status,
                reason,
                json.dumps(passed),
                json.dumps(failed),
                json.dumps(request, sort_keys=True),
            ),
        )

    @staticmethod
    def _result(
        booking_id: int,
        status: str,
        resource: dict[str, Any] | None,
        reason: str,
        passed: list[str],
        failed: list[str],
        alternatives: list[dict[str, Any]],
        slots: list[dict[str, str]],
    ) -> dict[str, Any]:
        return {
            "booking_id": booking_id,
            "status": status,
            "resource": resource,
            "reason": reason,
            "rules_passed": passed,
            "rules_failed": failed,
            "alternatives": alternatives,
            "alternative_slots": slots,
        }

    @staticmethod
    def _booking_request(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "requester_name": row["requester_name"],
            "department": row["department"],
            "category": row["category"],
            "booking_date": row["booking_date"],
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "students": row["students"],
            "required_facilities": json.loads(row["required_facilities"]),
            "purpose": row["purpose"],
            "priority": row["priority"],
        }
