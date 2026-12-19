"""Validation and deterministic allocation rule evaluation."""

import json
from datetime import date, datetime, time
from pathlib import Path
from typing import Any


CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
RULE_NAMES = {
    "type": "Rule 1 — Resource type",
    "capacity": "Rule 2 — Capacity",
    "availability": "Rules 3 and 6 — Availability and overlap",
    "facilities": "Rule 4 — Facility compatibility",
    "priority": "Rule 5 — Priority management",
    "selection": "Rule 7 — Deterministic resource selection",
    "alternatives": "Rule 8 — Alternative suggestions",
    "double_booking": "Rule 9 — Double-booking prevention",
    "explanation": "Rule 10 — Decision explanation",
}


def load_config(config_path: str | Path = CONFIG_PATH) -> dict[str, Any]:
    with Path(config_path).open(encoding="utf-8") as file:
        config = json.load(file)
    required = {"Classroom", "Laboratory", "Equipment"}
    if set(config.get("categories", [])) != required:
        raise ValueError("config.json must define the supported resource categories.")
    priorities = config.get("priorities", {})
    if not priorities or sorted(priorities.values()) != list(range(1, len(priorities) + 1)):
        raise ValueError("Priority ranks must be unique consecutive integers starting at 1.")
    return config


def normalize_request(
    request: dict[str, Any], config: dict[str, Any]
) -> dict[str, Any]:
    """Validate all request fields and return normalized values."""
    requester = str(request.get("requester_name", "")).strip()
    department = str(request.get("department", "")).strip()
    category = str(request.get("category", "")).strip()
    purpose = str(request.get("purpose", "")).strip()
    priority = str(request.get("priority", "")).strip()
    booking_date = str(request.get("booking_date", "")).strip()
    start_time = str(request.get("start_time", "")).strip()
    end_time = str(request.get("end_time", "")).strip()
    if not requester or not department or not purpose:
        raise ValueError("Requester name, department, and purpose are required.")
    if category not in config["categories"]:
        raise ValueError("Choose a valid resource category.")
    if priority not in config["priorities"]:
        raise ValueError("Choose a priority category from config.json.")
    try:
        parsed_date = date.fromisoformat(booking_date)
    except ValueError as error:
        raise ValueError("Date must be a valid ISO date (YYYY-MM-DD).") from error
    try:
        start = time.fromisoformat(start_time)
        end = time.fromisoformat(end_time)
    except ValueError as error:
        raise ValueError("Start and end times must be valid 24-hour times (HH:MM).") from error
    if start.strftime("%H:%M") != start_time or end.strftime("%H:%M") != end_time:
        raise ValueError("Start and end times must use HH:MM format.")
    if start >= end:
        raise ValueError("End time must be later than start time.")
    try:
        students = int(request.get("students", 0))
    except (TypeError, ValueError) as error:
        raise ValueError("Number of students must be a positive whole number.") from error
    if students < 1:
        raise ValueError("Number of students must be a positive whole number.")
    raw_facilities = request.get("required_facilities", [])
    if isinstance(raw_facilities, str):
        raw_facilities = [part.strip() for part in raw_facilities.split(",")]
    facilities = sorted(
        {str(item).strip() for item in raw_facilities if str(item).strip()},
        key=str.casefold,
    )
    return {
        "requester_name": requester,
        "department": department,
        "category": category,
        "booking_date": parsed_date.isoformat(),
        "start_time": start_time,
        "end_time": end_time,
        "students": students,
        "required_facilities": facilities,
        "purpose": purpose,
        "priority": priority,
    }


def intervals_overlap(
    existing_start: str,
    existing_end: str,
    requested_start: str,
    requested_end: str,
) -> bool:
    """Return whether two half-open time ranges overlap."""
    return existing_start < requested_end and existing_end > requested_start


def decision_summary(
    request: dict[str, Any],
    evaluations: list[dict[str, Any]],
    has_selected_resource: bool,
) -> tuple[list[str], list[str], str]:
    passed: list[str] = []
    failed: list[str] = []
    if any(item["type_match"] for item in evaluations):
        passed.append(RULE_NAMES["type"])
    else:
        failed.append(RULE_NAMES["type"])

    matching = [item for item in evaluations if item["type_match"]]
    if matching and any(item["capacity_match"] for item in matching):
        passed.append(RULE_NAMES["capacity"])
    elif matching:
        failed.append(RULE_NAMES["capacity"])

    if matching and any(item["available"] for item in matching):
        passed.append(RULE_NAMES["availability"])
    elif matching:
        failed.append(RULE_NAMES["availability"])

    if matching and any(item["facilities_match"] for item in matching):
        passed.append(RULE_NAMES["facilities"])
    elif matching:
        failed.append(RULE_NAMES["facilities"])

    passed.append(
        f"{RULE_NAMES['priority']} — {request['priority']} (rank "
        f"{load_config()['priorities'][request['priority']]})"
    )
    if has_selected_resource:
        passed.extend((RULE_NAMES["selection"], RULE_NAMES["double_booking"]))
        reason = (
            f"Allocated {request['category']} by fixed priority and capacity/ID ordering. "
            "The selected resource passed type, capacity, availability, and facility checks."
        )
    else:
        failed.append(RULE_NAMES["selection"])
        failed.append(RULE_NAMES["double_booking"])
        if not matching:
            reason = f"No active resource matches the requested category {request['category']}."
        elif not any(item["capacity_match"] for item in matching):
            reason = (
                f"No active {request['category'].lower()} has capacity for "
                f"{request['students']} students."
            )
        elif not any(item["facilities_match"] for item in matching):
            reason = "No matching resource contains all required facilities."
        elif not any(item["available"] for item in matching):
            reason = "All otherwise suitable resources have an overlapping confirmed booking."
        else:
            reason = "No resource passed all deterministic allocation checks."
    passed.append(RULE_NAMES["explanation"])
    return passed, failed, reason


def parse_resource_facilities(value: str) -> set[str]:
    return {str(item).casefold() for item in json.loads(value)}


def current_timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")
