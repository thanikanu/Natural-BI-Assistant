"""Generates a realistic wellness-studio operational SQLite database.

Run: python data/seed.py
Produces data/wellness_studio.db with locations, instructors, members,
classes, bookings, and payments -- enough relational depth to support
non-trivial BI questions (attendance trends, revenue by location,
no-show rates, instructor utilization, membership churn signals).
"""

import os
import random
import sqlite3
from datetime import date, datetime, timedelta

from faker import Faker

random.seed(42)
fake = Faker()
Faker.seed(42)

DB_PATH = os.path.join(os.path.dirname(__file__), "wellness_studio.db")

LOCATIONS = [
    ("Downtown Loft", "Toronto"),
    ("Riverside Studio", "Toronto"),
    ("Uptown Annex", "Mississauga"),
]

CLASS_CATALOG = [
    ("Vinyasa Flow", "Yoga", 60),
    ("Power Yoga", "Yoga", 45),
    ("Restorative Yoga", "Yoga", 60),
    ("HIIT Circuit", "Fitness", 45),
    ("Strength & Conditioning", "Fitness", 60),
    ("Spin", "Cycling", 45),
    ("Pilates Reformer", "Pilates", 50),
    ("Mat Pilates", "Pilates", 45),
    ("Barre Sculpt", "Barre", 45),
]

MEMBERSHIP_TYPES = ["Unlimited Monthly", "8-Class Pack", "Drop-In", "Annual Unlimited"]
PAYMENT_TYPES = {
    "Unlimited Monthly": 179.00,
    "8-Class Pack": 149.00,
    "Drop-In": 28.00,
    "Annual Unlimited": 1699.00,
}
BOOKING_STATUSES_WEIGHTED = ["attended"] * 72 + ["no_show"] * 13 + ["cancelled"] * 15

START_DATE = date.today() - timedelta(days=180)
END_DATE = date.today()


def daterange(start, end):
    for n in range((end - start).days + 1):
        yield start + timedelta(days=n)


def build():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE locations (
            location_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            city TEXT NOT NULL
        );

        CREATE TABLE instructors (
            instructor_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            specialty TEXT NOT NULL
        );

        CREATE TABLE members (
            member_id INTEGER PRIMARY KEY,
            first_name TEXT NOT NULL,
            last_name TEXT NOT NULL,
            email TEXT NOT NULL,
            join_date TEXT NOT NULL,
            membership_type TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active','paused','cancelled'))
        );

        CREATE TABLE classes (
            class_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            instructor_id INTEGER NOT NULL REFERENCES instructors(instructor_id),
            location_id INTEGER NOT NULL REFERENCES locations(location_id),
            duration_minutes INTEGER NOT NULL,
            capacity INTEGER NOT NULL,
            class_date TEXT NOT NULL,
            start_time TEXT NOT NULL
        );

        CREATE TABLE bookings (
            booking_id INTEGER PRIMARY KEY,
            member_id INTEGER NOT NULL REFERENCES members(member_id),
            class_id INTEGER NOT NULL REFERENCES classes(class_id),
            booked_at TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('attended','no_show','cancelled'))
        );

        CREATE TABLE payments (
            payment_id INTEGER PRIMARY KEY,
            member_id INTEGER NOT NULL REFERENCES members(member_id),
            amount REAL NOT NULL,
            payment_date TEXT NOT NULL,
            payment_type TEXT NOT NULL
        );
        """
    )

    for i, (name, city) in enumerate(LOCATIONS, start=1):
        cur.execute("INSERT INTO locations VALUES (?,?,?)", (i, name, city))

    specialties = ["Yoga", "Fitness", "Cycling", "Pilates", "Barre"]
    instructors = []
    for i in range(1, 13):
        name = fake.name()
        specialty = random.choice(specialties)
        cur.execute("INSERT INTO instructors VALUES (?,?,?)", (i, name, specialty))
        instructors.append((i, specialty))

    members = []
    for i in range(1, 421):
        join_date = fake.date_between(start_date=START_DATE - timedelta(days=365), end_date=END_DATE)
        status = random.choices(["active", "paused", "cancelled"], weights=[75, 10, 15])[0]
        membership_type = random.choices(
            MEMBERSHIP_TYPES, weights=[40, 25, 20, 15]
        )[0]
        first, last = fake.first_name(), fake.last_name()
        email = f"{first.lower()}.{last.lower()}{i}@example.com"
        cur.execute(
            "INSERT INTO members VALUES (?,?,?,?,?,?,?)",
            (i, first, last, email, join_date.isoformat(), membership_type, status),
        )
        members.append((i, join_date, status, membership_type))

    class_id = 1
    classes = []
    for day in daterange(START_DATE, END_DATE):
        num_classes_today = random.randint(4, 9)
        for _ in range(num_classes_today):
            cname, category, duration = random.choice(CLASS_CATALOG)
            eligible_instructors = [iid for iid, spec in instructors if spec == category] or [
                iid for iid, _ in instructors
            ]
            instructor_id = random.choice(eligible_instructors)
            location_id = random.randint(1, len(LOCATIONS))
            capacity = random.choice([12, 16, 20, 24])
            start_hour = random.choice([6, 7, 9, 12, 17, 18, 19])
            start_time = f"{start_hour:02d}:{random.choice(['00','15','30'])}"
            cur.execute(
                "INSERT INTO classes VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    class_id,
                    cname,
                    category,
                    instructor_id,
                    location_id,
                    duration,
                    capacity,
                    day.isoformat(),
                    start_time,
                ),
            )
            classes.append((class_id, day, capacity))
            class_id += 1

    active_member_ids = [m[0] for m in members if m[2] != "cancelled"]
    booking_id = 1
    payment_id = 1
    for cid, class_day, capacity in classes:
        n_bookings = random.randint(max(1, capacity // 3), capacity)
        attendees = random.sample(active_member_ids, min(n_bookings, len(active_member_ids)))
        for member_id in attendees:
            status = random.choice(BOOKING_STATUSES_WEIGHTED)
            booked_at = datetime.combine(
                class_day - timedelta(days=random.randint(0, 5)), datetime.min.time()
            )
            cur.execute(
                "INSERT INTO bookings VALUES (?,?,?,?,?)",
                (booking_id, member_id, cid, booked_at.isoformat(), status),
            )
            booking_id += 1

    for member_id, join_date, status, membership_type in members:
        month_cursor = max(join_date, START_DATE)
        while month_cursor <= END_DATE:
            if membership_type in ("Unlimited Monthly", "Annual Unlimited"):
                amount = PAYMENT_TYPES[membership_type] / (12 if membership_type == "Annual Unlimited" else 1)
                cur.execute(
                    "INSERT INTO payments VALUES (?,?,?,?,?)",
                    (payment_id, member_id, round(amount, 2), month_cursor.isoformat(), membership_type),
                )
                payment_id += 1
            month_cursor += timedelta(days=30)
        if membership_type in ("8-Class Pack", "Drop-In") and random.random() < 0.6:
            pay_date = join_date + timedelta(days=random.randint(0, 150))
            if pay_date <= END_DATE:
                cur.execute(
                    "INSERT INTO payments VALUES (?,?,?,?,?)",
                    (payment_id, member_id, PAYMENT_TYPES[membership_type], pay_date.isoformat(), membership_type),
                )
                payment_id += 1

    conn.commit()
    counts = {
        t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ["locations", "instructors", "members", "classes", "bookings", "payments"]
    }
    conn.close()
    print(f"Seeded {DB_PATH}")
    for table, count in counts.items():
        print(f"  {table}: {count} rows")


if __name__ == "__main__":
    build()
