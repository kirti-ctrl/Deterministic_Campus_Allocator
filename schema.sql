PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS resources (
    resource_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('Classroom', 'Laboratory', 'Equipment')),
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    building TEXT NOT NULL,
    floor TEXT NOT NULL,
    facilities TEXT NOT NULL DEFAULT '[]',
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (name, category)
);

CREATE TABLE IF NOT EXISTS bookings (
    booking_id INTEGER PRIMARY KEY AUTOINCREMENT,
    requester_name TEXT NOT NULL,
    department TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('Classroom', 'Laboratory', 'Equipment')),
    booking_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    students INTEGER NOT NULL CHECK (students > 0),
    required_facilities TEXT NOT NULL DEFAULT '[]',
    purpose TEXT NOT NULL,
    priority TEXT NOT NULL CHECK (priority IN ('Urgent', 'High', 'Normal', 'Low')),
    resource_id INTEGER REFERENCES resources(resource_id) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (status IN ('pending', 'confirmed', 'rejected', 'cancelled')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (start_time < end_time),
    CHECK (status != 'confirmed' OR resource_id IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_bookings_date_status
    ON bookings (booking_date, status);
CREATE INDEX IF NOT EXISTS idx_bookings_resource_time
    ON bookings (resource_id, booking_date, status, start_time, end_time);

CREATE TABLE IF NOT EXISTS decision_logs (
    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER REFERENCES bookings(booking_id) ON DELETE SET NULL,
    decision_status TEXT NOT NULL,
    reason TEXT NOT NULL,
    rules_passed TEXT NOT NULL DEFAULT '[]',
    rules_failed TEXT NOT NULL DEFAULT '[]',
    request_details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TRIGGER IF NOT EXISTS prevent_confirmed_booking_overlap_insert
BEFORE INSERT ON bookings
WHEN NEW.status = 'confirmed'
BEGIN
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM bookings
        WHERE resource_id = NEW.resource_id
          AND booking_date = NEW.booking_date
          AND status = 'confirmed'
          AND start_time < NEW.end_time
          AND end_time > NEW.start_time
    ) THEN RAISE(ABORT, 'confirmed booking overlaps an existing booking') END;
END;

CREATE TRIGGER IF NOT EXISTS prevent_confirmed_booking_overlap_update
BEFORE UPDATE OF resource_id, booking_date, start_time, end_time, status ON bookings
WHEN NEW.status = 'confirmed'
BEGIN
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM bookings
        WHERE resource_id = NEW.resource_id
          AND booking_date = NEW.booking_date
          AND status = 'confirmed'
          AND booking_id != NEW.booking_id
          AND start_time < NEW.end_time
          AND end_time > NEW.start_time
    ) THEN RAISE(ABORT, 'confirmed booking overlaps an existing booking') END;
END;
