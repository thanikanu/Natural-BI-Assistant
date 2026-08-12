"""Generates a realistic sales-operations SQLite database.

Run: python data/seed.py
Produces data/sales.db with regions, sales reps, customers, products,
orders, and order line items -- enough relational depth to support
non-trivial BI questions (revenue by region, rep performance, top
products, customer segments, order cancellation/return rates).
"""

import os
import random
import sqlite3
from datetime import date, timedelta

from faker import Faker

random.seed(42)
fake = Faker()
Faker.seed(42)

DB_PATH = os.path.join(os.path.dirname(__file__), "sales.db")

REGIONS = [
    ("Northeast", "US"),
    ("Midwest", "US"),
    ("West", "US"),
    ("South", "US"),
]

PRODUCT_CATALOG = [
    ("Wireless Mouse", "Electronics", 24.99),
    ("Mechanical Keyboard", "Electronics", 79.99),
    ("USB-C Hub", "Electronics", 34.50),
    ("27in Monitor", "Electronics", 219.00),
    ("Standing Desk", "Furniture", 349.00),
    ("Ergonomic Chair", "Furniture", 289.00),
    ("Desk Lamp", "Furniture", 42.00),
    ("Notebook 3-Pack", "Office Supplies", 9.99),
    ("Printer Paper (case)", "Office Supplies", 38.50),
    ("Sticky Notes Set", "Office Supplies", 6.25),
    ("Project Management License", "Software", 15.00),
    ("Design Suite License", "Software", 52.00),
    ("Cloud Storage 1TB (annual)", "Software", 99.00),
    ("Canvas Tote", "Apparel", 18.00),
    ("Branded Hoodie", "Apparel", 45.00),
]

CUSTOMER_SEGMENTS = ["SMB", "Mid-Market", "Enterprise", "Individual"]
ORDER_STATUSES_WEIGHTED = ["completed"] * 78 + ["cancelled"] * 9 + ["returned"] * 13

START_DATE = date.today() - timedelta(days=365)
END_DATE = date.today()


def random_date(start, end):
    delta = (end - start).days
    return start + timedelta(days=random.randint(0, max(delta, 0)))


def build():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE regions (
            region_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            country TEXT NOT NULL
        );

        CREATE TABLE sales_reps (
            rep_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            region_id INTEGER NOT NULL REFERENCES regions(region_id),
            hire_date TEXT NOT NULL
        );

        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            segment TEXT NOT NULL,
            region_id INTEGER NOT NULL REFERENCES regions(region_id),
            signup_date TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active','churned'))
        );

        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            unit_price REAL NOT NULL
        );

        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
            rep_id INTEGER NOT NULL REFERENCES sales_reps(rep_id),
            order_date TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('completed','cancelled','returned'))
        );

        CREATE TABLE order_items (
            order_item_id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES orders(order_id),
            product_id INTEGER NOT NULL REFERENCES products(product_id),
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL
        );
        """
    )

    for i, (name, country) in enumerate(REGIONS, start=1):
        cur.execute("INSERT INTO regions VALUES (?,?,?)", (i, name, country))

    reps = []
    for i in range(1, 16):
        name = fake.name()
        region_id = random.randint(1, len(REGIONS))
        hire_date = random_date(START_DATE - timedelta(days=730), START_DATE)
        cur.execute("INSERT INTO sales_reps VALUES (?,?,?,?)", (i, name, region_id, hire_date.isoformat()))
        reps.append((i, region_id))

    customers = []
    for i in range(1, 501):
        name = fake.name()
        email = f"{name.lower().replace(' ', '.')}{i}@example.com"
        segment = random.choices(CUSTOMER_SEGMENTS, weights=[35, 25, 15, 25])[0]
        region_id = random.randint(1, len(REGIONS))
        signup_date = random_date(START_DATE - timedelta(days=365), END_DATE)
        status = random.choices(["active", "churned"], weights=[82, 18])[0]
        cur.execute(
            "INSERT INTO customers VALUES (?,?,?,?,?,?,?)",
            (i, name, email, segment, region_id, signup_date.isoformat(), status),
        )
        customers.append((i, signup_date, status))

    for i, (name, category, price) in enumerate(PRODUCT_CATALOG, start=1):
        cur.execute("INSERT INTO products VALUES (?,?,?,?)", (i, name, category, price))

    active_customer_ids = [c[0] for c in customers]
    order_id = 1
    order_item_id = 1
    num_orders = 3000
    for _ in range(num_orders):
        customer_id = random.choice(active_customer_ids)
        rep_id = random.randint(1, len(reps))
        order_date = random_date(START_DATE, END_DATE)
        status = random.choice(ORDER_STATUSES_WEIGHTED)
        cur.execute(
            "INSERT INTO orders VALUES (?,?,?,?,?)",
            (order_id, customer_id, rep_id, order_date.isoformat(), status),
        )

        n_items = random.randint(1, 5)
        chosen_products = random.sample(range(1, len(PRODUCT_CATALOG) + 1), n_items)
        for product_id in chosen_products:
            _, _, base_price = PRODUCT_CATALOG[product_id - 1]
            quantity = random.randint(1, 4)
            cur.execute(
                "INSERT INTO order_items VALUES (?,?,?,?,?)",
                (order_item_id, order_id, product_id, quantity, base_price),
            )
            order_item_id += 1

        order_id += 1

    conn.commit()
    counts = {
        t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ["regions", "sales_reps", "customers", "products", "orders", "order_items"]
    }
    conn.close()
    print(f"Seeded {DB_PATH}")
    for table, count in counts.items():
        print(f"  {table}: {count} rows")


if __name__ == "__main__":
    build()
