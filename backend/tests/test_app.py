import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.guard import UnsafeSQL, check
from app.ingest import clean_name
from app.llm import LLM
from app.main import create_app
from app.store import Store
from evals.run import score


def fake_llm(monkeypatch, *replies):
    """A stand-in model that returns the given replies in order and keeps the prompts."""
    for k, v in {"LLM_API_KEY": "k", "LLM_BASE_URL": "http://model.test/v1", "LLM_MODEL": "fake"}.items():
        monkeypatch.setenv(k, v)
    queue, seen = list(replies), []

    def handler(request):
        seen.append(json.loads(request.content)["messages"][1]["content"])
        reply = queue.pop(0)
        if reply is None:
            return httpx.Response(500)
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reply)}}]})

    llm = LLM(transport=httpx.MockTransport(handler))
    llm.seen = seen
    return llm


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)


@pytest.fixture
def client():
    return TestClient(create_app(Store(":memory:"), LLM()))


def ready(client, approve=True):
    """Load the sample, approve every suggestion and run."""
    ds = client.post("/api/datasets/sample").json()["id"]
    rules = client.post(f"/api/datasets/{ds}/suggest").json()["rules"]
    if approve:
        for r in rules:
            r["status"] = "approved"
        assert client.put(f"/api/datasets/{ds}/rules", json=rules).status_code == 200
        run = client.post(f"/api/datasets/{ds}/runs")
        assert run.status_code == 200, run.text
        return ds, run.json()
    return ds, rules


def upload(client, text):
    return client.post("/api/datasets", files={"file": ("t.csv", text.encode())})


# Pipeline
def test_every_row_ends_up_clean_or_held(client):
    _, run = ready(client)
    assert run["loaded"] == run["clean"] + run["held"] == 3000
    assert run["held"] > 0


def test_running_twice_gives_the_same_result(client):
    ds, first = ready(client)
    second = client.post(f"/api/datasets/{ds}/runs").json()
    assert {k: first[k] for k in ("clean", "held", "by_rule")} == {k: second[k] for k in ("clean", "held", "by_rule")}


def test_same_file_is_loaded_once(client):
    a, b = upload(client, "id,x\n1,2\n").json(), upload(client, "id,x\n1,2\n").json()
    assert a["id"] == b["id"] and b["profile"]["rows"] == 1


def test_nothing_runs_without_approval(client):
    ds, _ = ready(client, approve=False)
    assert client.post(f"/api/datasets/{ds}/runs").status_code == 409
    assert client.post(f"/api/datasets/{ds}/ask", json={"question": "how many orders"}).status_code == 409


def test_a_held_row_says_which_rule_it_broke(client):
    ds, _ = ready(client)
    rows = client.get(f"/api/datasets/{ds}/held", params={"rule": "city:allowed_values"}).json()
    assert {r["city"] for r in rows} == {"Banglore"}


def test_first_copy_of_a_repeated_key_is_kept(client):
    ds = upload(client, "id,x\nA,1\nA,2\nB,3\n").json()["id"]
    rule = {"column": "id", "kind": "unique", "status": "approved"}
    client.put(f"/api/datasets/{ds}/rules", json=[rule])
    run = client.post(f"/api/datasets/{ds}/runs").json()
    assert (run["clean"], run["held"]) == (2, 1)


# Input handling
def test_codes_with_leading_zeros_stay_text(client):
    d = upload(client, "pin,n\n00411,1\n00412,2\n").json()
    assert [c["type"] for c in d["profile"]["columns"]] == ["VARCHAR", "BIGINT"]


def test_column_names_are_made_safe():
    taken = set()
    assert [clean_name(n, taken) for n in ('Order "ID"; DROP', "2026", "Order ID DROP")] == [
        "order_id_drop", "c_2026", "order_id_drop_2"]


@pytest.mark.parametrize("rule", [
    {"column": "nope", "kind": "not_null"},
    {"column": "x", "kind": "range"},
    {"column": "x", "kind": "pattern", "pattern": "["},
    {"column": "x", "kind": "range", "min": "'; DROP TABLE datasets; --"},
])
def test_bad_rules_are_refused(client, rule):
    ds = upload(client, "id,x\n1,2\n").json()["id"]
    assert client.put(f"/api/datasets/{ds}/rules", json=[rule]).status_code == 422
    assert client.get(f"/api/datasets/{ds}").status_code == 200


def test_quotes_in_values_are_data(client):
    ds = upload(client, "id,x\n1,O'Brien\n2,Lee\n").json()["id"]
    rule = {"column": "x", "kind": "allowed_values", "values": ["O'Brien"], "status": "approved"}
    client.put(f"/api/datasets/{ds}/rules", json=[rule])
    assert client.post(f"/api/datasets/{ds}/runs").json()["held"] == 1


@pytest.mark.parametrize("text", ["", "a,b\n"])
def test_empty_files_get_a_clear_error(client, text):
    assert upload(client, text).status_code == 422


# SQL guard
@pytest.mark.parametrize("sql", [
    "DROP TABLE clean",
    "SELECT 1; DELETE FROM clean",
    "SELECT * FROM datasets",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM '/etc/passwd'",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM duckdb_settings()",
    "SELECT * FROM clean WHERE x IN (SELECT rules FROM datasets)",
    "WITH clean AS (SELECT 1) SELECT * FROM clean",
    "COPY clean TO 'out.csv'",
    "SET enable_external_access = true",
    "ATTACH 'x.db'",
    "not sql at all",
])
def test_guard_blocks(sql):
    with pytest.raises(UnsafeSQL):
        check(sql, "silver_x")


def test_guard_allows_normal_analysis():
    sql = "WITH t AS (SELECT city, count(*) n FROM clean GROUP BY 1) SELECT * FROM t JOIN clean c USING (city)"
    assert "silver_x" in check(sql, "silver_x")


def test_database_itself_cannot_read_files():
    with pytest.raises(Exception, match="(?i)disabled|permission"):
        Store(":memory:").rows("SELECT * FROM read_csv('/etc/passwd')")


# Questions
def test_unknown_word_is_refused_not_guessed(client):
    ds, _ = ready(client)
    res = client.post(f"/api/datasets/{ds}/ask", json={"question": "total order amount by warehouse"})
    assert res.status_code == 422 and "warehouse" in res.json()["detail"]


def test_unsafe_model_sql_is_retried_then_answered(monkeypatch):
    llm = fake_llm(monkeypatch, {"rules": []},
                   {"sql": "SELECT * FROM datasets", "explanation": "x"},
                   {"sql": "SELECT count(*) AS n FROM clean", "explanation": "Counts orders."})
    client = TestClient(create_app(Store(":memory:"), llm))
    ds, run = ready(client)
    res = client.post(f"/api/datasets/{ds}/ask", json={"question": "how many orders"}).json()
    assert res["mode"] == "model" and res["rows"] == [[run["clean"]]]
    assert "was refused" in llm.seen[-1]


def test_model_outage_falls_back_to_the_parser(monkeypatch):
    client = TestClient(create_app(Store(":memory:"), fake_llm(monkeypatch, None, None)))
    ds, run = ready(client)
    res = client.post(f"/api/datasets/{ds}/ask", json={"question": "how many orders"}).json()
    assert res["mode"] == "parser" and res["note"] and res["rows"] == [[run["clean"]]]


def test_bad_model_rules_are_dropped_and_good_ones_wait_for_approval(monkeypatch):
    llm = fake_llm(monkeypatch, {"rules": [
        {"column": "ghost", "kind": "not_null"},
        {"column": "city", "kind": "explode"},
        {"column": "city", "kind": "pattern", "pattern": "Atlantis", "reason": "would hold every row"},
        {"column": "order_amount", "kind": "range", "max": 100000, "reason": "Far above normal.", "status": "approved"},
    ]})
    client = TestClient(create_app(Store(":memory:"), llm))
    _, rules = ready(client, approve=False)
    ai = [r for r in rules if r["source"] == "ai"]
    assert all(r["status"] == "suggested" for r in rules)
    assert not [r for r in rules if r["column"] == "ghost" or r["kind"] == "pattern" and r["column"] == "city"]
    assert len(ai) <= 1


def test_scores_do_not_drop():
    s = score(verbose=False)
    assert s["caught"] >= 108 and s["false_alarms"] == 0
    assert s["wrong"] == []
