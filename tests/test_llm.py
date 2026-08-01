from types import SimpleNamespace

from app.llm import BIAssistant


def tool_use_block(sql, reasoning, call_id="call_1"):
    return SimpleNamespace(type="tool_use", id=call_id, input={"sql": sql, "reasoning": reasoning})


def text_block(text):
    return SimpleNamespace(type="text", text=text)


class FakeMessages:
    """Scripted stand-in for client.messages so tests never hit the network."""

    def __init__(self, responses):
        self._responses = iter(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return next(self._responses)


def make_assistant(small_db, responses):
    assistant = BIAssistant(small_db, model="test-model", api_key="test-key")
    assistant.client.messages = FakeMessages(responses)
    return assistant


def test_ask_happy_path(small_db):
    responses = [
        SimpleNamespace(content=[tool_use_block("SELECT first_name FROM members WHERE status='active'", "Filters active members")]),
        SimpleNamespace(content=[text_block("There are 2 active members: Ada and Grace.")]),
    ]
    assistant = make_assistant(small_db, responses)

    result = assistant.ask("Who is active?")

    assert result["attempts"] == 1
    assert len(result["rows"]) == 2
    assert "Ada" in result["answer"] or "active" in result["answer"].lower()


def test_ask_retries_on_invalid_sql_then_succeeds(small_db):
    responses = [
        SimpleNamespace(content=[tool_use_block("SELECT ssn FROM members", "oops, wrong column", call_id="c1")]),
        SimpleNamespace(content=[tool_use_block("SELECT first_name FROM members", "corrected query", call_id="c2")]),
        SimpleNamespace(content=[text_block("Here are all members.")]),
    ]
    assistant = make_assistant(small_db, responses)

    result = assistant.ask("List members")

    assert result["attempts"] == 2
    assert len(result["rows"]) == 3


def test_ask_raises_after_exhausting_retries(small_db):
    bad = SimpleNamespace(content=[tool_use_block("SELECT nonexistent_col FROM members", "still wrong")])
    assistant = make_assistant(small_db, [bad, bad, bad])

    try:
        assistant.ask("bad question")
        assert False, "expected RuntimeError"
    except RuntimeError as e:
        assert "Failed after" in str(e)
