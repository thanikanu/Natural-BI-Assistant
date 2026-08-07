import pytest

from app.validate import SQLValidationError, validate_select

SCHEMA = {
    "members": {"member_id", "first_name", "last_name", "status"},
    "bookings": {"booking_id", "member_id", "class_id", "status"},
}


def test_valid_select_passes_and_gets_limit_injected():
    result = validate_select("SELECT first_name FROM members WHERE status = 'active'", SCHEMA, row_limit=50)
    assert "LIMIT 50" in result.sql.upper()


def test_existing_limit_is_preserved():
    result = validate_select("SELECT first_name FROM members LIMIT 5", SCHEMA, row_limit=200)
    assert "LIMIT 5" in result.sql.upper()
    assert "LIMIT 200" not in result.sql.upper()


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE members",
        "DELETE FROM members WHERE member_id = 1",
        "INSERT INTO members (member_id) VALUES (1)",
        "UPDATE members SET status = 'active'",
        "PRAGMA table_info(members)",
        "ATTACH DATABASE 'x.db' AS x",
    ],
)
def test_non_select_statements_are_rejected(sql):
    with pytest.raises(SQLValidationError):
        validate_select(sql, SCHEMA)


def test_multiple_statements_rejected():
    with pytest.raises(SQLValidationError):
        validate_select("SELECT * FROM members; DROP TABLE members;", SCHEMA)


def test_unknown_table_rejected():
    with pytest.raises(SQLValidationError, match="Unknown table"):
        validate_select("SELECT * FROM secret_table", SCHEMA)


def test_unknown_column_rejected():
    with pytest.raises(SQLValidationError, match="Unknown column"):
        validate_select("SELECT ssn FROM members", SCHEMA)


def test_join_across_known_tables_passes():
    sql = (
        "SELECT m.first_name, b.status FROM members m "
        "JOIN bookings b ON b.member_id = m.member_id"
    )
    result = validate_select(sql, SCHEMA)
    assert "JOIN" in result.sql.upper()


def test_select_alias_referenced_in_order_by_is_allowed():
    sql = (
        "SELECT status, COUNT(*) AS total FROM bookings "
        "GROUP BY status ORDER BY total DESC"
    )
    result = validate_select(sql, SCHEMA)
    assert "ORDER BY" in result.sql.upper()
