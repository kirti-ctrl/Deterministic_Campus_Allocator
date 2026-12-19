import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from agent import CampusAllocationAgent
from database import add_resource, get_connection, initialize_database


def request(**changes):
    values = {
        "requester_name": "Alex Morgan",
        "department": "Computer Science",
        "category": "Classroom",
        "booking_date": (date.today() + timedelta(days=1)).isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
        "students": 35,
        "required_facilities": [],
        "purpose": "Lecture",
        "priority": "Normal",
    }
    values.update(changes)
    return values


class AllocatorTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.db"
        initialize_database(self.db_path)
        self.agent = CampusAllocationAgent(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_successful_allocation_chooses_smallest_sufficient_capacity(self):
        result = self.agent.allocate(request())
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["resource"]["name"], "Room A102")
        self.assertTrue(result["rules_passed"])
        self.assertFalse(result["rules_failed"])

    def test_insufficient_capacity_is_explained(self):
        result = self.agent.allocate(request(students=61))
        self.assertEqual(result["status"], "rejected")
        self.assertIn("capacity", result["reason"].lower())

    def test_already_booked_and_overlapping_request_are_rejected(self):
        first = self.agent.allocate(request())
        second = self.agent.allocate(request(start_time="09:30", end_time="10:30"))
        self.assertEqual(first["resource"]["name"], "Room A102")
        self.assertEqual(second["status"], "confirmed")
        self.assertNotEqual(second["resource"]["resource_id"], first["resource"]["resource_id"])
        third = self.agent.allocate(
            request(start_time="09:45", end_time="10:15", students=60)
        )
        self.assertEqual(third["status"], "rejected")
        self.assertTrue(third["alternatives"])

    def test_adjacent_time_slots_do_not_conflict(self):
        first = self.agent.allocate(request(start_time="09:00", end_time="10:00", students=40))
        adjacent = self.agent.allocate(request(start_time="10:00", end_time="11:00", students=40))
        self.assertEqual(first["resource"]["resource_id"], adjacent["resource"]["resource_id"])

    def test_missing_facilities_reject_resource(self):
        result = self.agent.allocate(
            request(required_facilities=["Specialized 3D Printer"])
        )
        self.assertEqual(result["status"], "rejected")
        self.assertIn("facilities", result["reason"].lower())

    def test_multiple_resources_are_selected_by_capacity_then_id(self):
        first_id = add_resource(
            {
                "name": "Tie Room One", "category": "Classroom", "capacity": 35,
                "building": "B", "floor": "1", "facilities": [],
            },
            self.db_path,
        )
        add_resource(
            {
                "name": "Tie Room Two", "category": "Classroom", "capacity": 35,
                "building": "B", "floor": "1", "facilities": [],
            },
            self.db_path,
        )
        result = self.agent.allocate(request(students=35))
        self.assertEqual(result["resource"]["resource_id"], first_id)

    def test_database_rejects_direct_double_booking(self):
        result = self.agent.allocate(request())
        connection = get_connection(self.db_path)
        try:
            with self.assertRaisesRegex(Exception, "overlaps"):
                connection.execute(
                    """
                    INSERT INTO bookings
                        (requester_name, department, category, booking_date, start_time,
                         end_time, students, required_facilities, purpose, priority,
                         resource_id, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed')
                    """,
                    (
                        "Another Requester", "Math", "Classroom",
                        request()["booking_date"], "09:30", "10:30", 20,
                        "[]", "Seminar", "Normal", result["resource"]["resource_id"],
                    ),
                )
        finally:
            connection.close()

    def test_invalid_date_and_time_are_rejected_consistently(self):
        for invalid in (
            request(booking_date="2026-02-30"),
            request(start_time="10:00", end_time="09:00"),
            request(start_time="9am"),
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    self.agent.allocate(invalid)

    def test_no_matching_category_produces_rejection(self):
        result = self.agent.allocate(request(category="Equipment"))
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["resource"]["category"], "Equipment")
        impossible = self.agent.allocate(request(category="Laboratory", students=200))
        self.assertEqual(impossible["status"], "rejected")

    def test_pending_queue_uses_priority_before_submission_order(self):
        low = self.agent.allocate(request(priority="Low"), queue_only=True)
        urgent = self.agent.allocate(
            request(start_time="09:00", end_time="10:00", priority="Urgent"),
            queue_only=True,
        )
        outcomes = self.agent.process_pending()
        self.assertEqual([item["booking_id"] for item in outcomes], [
            urgent["booking_id"], low["booking_id"]
        ])
        self.assertEqual(outcomes[0]["status"], "confirmed")
        self.assertEqual(outcomes[1]["status"], "confirmed")


if __name__ == "__main__":
    unittest.main()
