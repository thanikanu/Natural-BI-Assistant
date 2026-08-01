import sqlite3

import pytest

from app.db import Database


@pytest.fixture
def small_db(tmp_path):
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE members (member_id INTEGER PRIMARY KEY, first_name TEXT, status TEXT);
        INSERT INTO members VALUES (1, 'Ada', 'active');
        INSERT INTO members VALUES (2, 'Grace', 'active');
        INSERT INTO members VALUES (3, 'Alan', 'cancelled');
        """
    )
    conn.commit()
    conn.close()
    db = Database(str(db_path))
    yield db
    db.close()
