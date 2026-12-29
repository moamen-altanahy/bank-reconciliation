import csv
import io
import json

from app.sample import build_dataset, to_csv_rows


def _csv(rows):
    buffer = io.StringIO()
    csv.writer(buffer).writerows(rows)
    return buffer.getvalue().encode()


def _sample_run(client):
    runs = client.get("/api/runs").json()
    return runs["runs"][0]["id"]


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"


def test_sample_run_is_bootstrapped(client):
    body = client.get("/api/runs").json()
    assert body["count"] >= 1
    assert body["runs"][0]["counts"]["bank_lines"] == 113


def test_run_summary(client):
    run = client.get(f"/api/runs/{_sample_run(client)}").json()
    assert run["counts"]["discrepancies"] == 18
    assert run["amounts_cents"]["unaccounted_bank"] == 0
    assert run["status_counts"]["open"] == 18


def test_unknown_run_is_404(client):
    response = client.get("/api/runs/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == 404


def test_discrepancy_filters(client):
    run = _sample_run(client)
    high = client.get(f"/api/runs/{run}/discrepancies?severity=high").json()
    assert high["total"] >= 1
    assert all(item["severity"] == "high" for item in high["items"])
    typed = client.get(f"/api/runs/{run}/discrepancies?type=duplicate_payment").json()
    assert typed["total"] == 1


def test_discrepancy_search_and_paging(client):
    run = _sample_run(client)
    found = client.get(f"/api/runs/{run}/discrepancies?q=fee").json()
    assert found["total"] >= 1
    page = client.get(f"/api/runs/{run}/discrepancies?limit=5&offset=0").json()
    assert len(page["items"]) == 5 and page["total"] == 18


def test_discrepancy_detail_has_reason_action_and_sources(client):
    run = _sample_run(client)
    listing = client.get(f"/api/runs/{run}/discrepancies?type=bank_fee").json()
    disc_id = listing["items"][0]["id"]
    detail = client.get(f"/api/runs/{run}/discrepancies/{disc_id}").json()
    assert detail["reason"] and detail["action"]
    assert detail["bank_description"] and detail["payment_ref"] and detail["invoice_no"]
    assert detail["matches"]


def test_unknown_discrepancy_is_404(client):
    run = _sample_run(client)
    assert client.get(f"/api/runs/{run}/discrepancies/nope").status_code == 404


def test_resolve_changes_status(client):
    run = _sample_run(client)
    listing = client.get(f"/api/runs/{run}/discrepancies?limit=1").json()
    disc_id = listing["items"][0]["id"]
    response = client.post(f"/api/runs/{run}/discrepancies/{disc_id}/resolve",
                           json={"status": "resolved", "note": "posted the fee"})
    assert response.status_code == 200
    assert response.json()["status"] == "resolved"
    assert response.json()["resolution_note"] == "posted the fee"
    assert client.get(f"/api/runs/{run}").json()["status_counts"]["resolved"] == 1


def test_resolve_rejects_an_unknown_status(client):
    run = _sample_run(client)
    disc_id = client.get(f"/api/runs/{run}/discrepancies?limit=1").json()["items"][0]["id"]
    response = client.post(f"/api/runs/{run}/discrepancies/{disc_id}/resolve",
                           json={"status": "ignored"})
    assert response.status_code == 422


def test_security_headers_and_request_id(client):
    response = client.get("/api/health", headers={"x-request-id": "req-test-1"})
    assert response.headers["x-request-id"] == "req-test-1"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "content-security-policy" in response.headers
    assert float(response.headers["x-response-time-ms"]) >= 0


def test_export_csv(client):
    run = _sample_run(client)
    response = client.get(f"/api/runs/{run}/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    lines = response.text.strip().splitlines()
    assert lines[0].startswith("severity,type,title,amount,status")
    assert len(lines) == 19


def test_source_rows(client):
    run = _sample_run(client)
    body = client.get(f"/api/runs/{run}/sources/bank?limit=3").json()
    assert body["count"] == 3 and body["rows"][0]["amount_cents"]
    assert client.get(f"/api/runs/{run}/sources/nonsense").status_code == 400


def test_matches_endpoint(client):
    run = _sample_run(client)
    body = client.get(f"/api/runs/{run}/matches?limit=10").json()
    assert body["count"] == 10
    assert body["matches"][0]["match_type"]


def test_upload_creates_a_run(client):
    rows = to_csv_rows(build_dataset())
    files = {
        "bank": ("bank.csv", _csv(rows["bank_statement.csv"]), "text/csv"),
        "ledger": ("ledger.csv", _csv(rows["sales_ledger.csv"]), "text/csv"),
        "payments": ("payments.csv", _csv(rows["payments.csv"]), "text/csv"),
    }
    response = client.post("/api/runs/upload", files=files, data={"label": "Uploaded quarter"})
    assert response.status_code == 201
    body = response.json()
    assert body["source"] == "upload"
    assert body["counts"]["bank_lines"] == 113


def test_upload_rejects_a_broken_file(client):
    good = _csv(to_csv_rows(build_dataset())["sales_ledger.csv"])
    bad = _csv([["date", "description"], ["2026-01-01", "x"]])
    files = {
        "bank": ("bank.csv", bad, "text/csv"),
        "ledger": ("ledger.csv", good, "text/csv"),
        "payments": ("payments.csv", good, "text/csv"),
    }
    response = client.post("/api/runs/upload", files=files)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_file"


def test_refused_write_carries_the_same_request_id_in_body_and_header(client, monkeypatch):
    monkeypatch.setenv("RECON_WRITE_KEY", "secret-key")
    response = client.post("/api/runs")
    assert response.status_code == 401
    body = response.json()["error"]
    assert body["request_id"]
    assert body["request_id"] == response.headers["x-request-id"]


def test_write_key_is_enforced_when_configured(client, monkeypatch):
    monkeypatch.setenv("RECON_WRITE_KEY", "secret-key")
    assert client.post("/api/runs").status_code == 401
    created = client.post("/api/runs", headers={"x-api-key": "secret-key"})
    assert created.status_code == 201


def test_health_checks_the_database(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["checks"]["database"] == "ok"


def test_every_request_writes_one_json_log_line(client, capsys):
    capsys.readouterr()
    response = client.get("/api/health")
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert lines, "no JSON log line was written"
    entry = json.loads(lines[-1])
    assert entry["event"] == "request"
    assert entry["status"] == 200
    assert entry["path"] == "/api/health"
    assert entry["request_id"] == response.headers["x-request-id"]
    assert entry["duration_ms"] >= 0


def test_preview_reconciles_the_sample_without_touching_the_shared_run_list(client):
    before = client.get("/api/runs").json()["count"]
    created = client.post("/api/runs/preview")
    assert created.status_code == 201
    body = created.json()
    assert body["run_id"] == "sample-preview"
    assert body["counts"]["discrepancies"] > 0
    assert body["counts"]["unmatched_bank_lines"] == 0
    assert body["counts"]["bank_lines"] == 113
    # nothing was added to the shared run list
    assert client.get("/api/runs").json()["count"] == before
    listed = client.get("/api/runs/sample-preview/discrepancies").json()
    assert listed["total"] == body["counts"]["discrepancies"]
    detail = client.get("/api/runs/sample-preview/discrepancies/" + listed["items"][0]["id"])
    assert detail.status_code == 200


def test_preview_is_anonymous_while_writes_need_the_key(client, monkeypatch):
    monkeypatch.setenv("RECON_WRITE_KEY", "secret-key")
    assert client.post("/api/runs").status_code == 401
    assert client.post("/api/runs/preview").status_code == 201


def test_health_reports_whether_writes_are_locked(client, monkeypatch):
    assert client.get("/api/health").json()["writes_locked"] is False
    monkeypatch.setenv("RECON_WRITE_KEY", "secret-key")
    body = client.get("/api/health").json()
    assert body["writes_locked"] is True
    assert client.get("/status.json").json()["writes_locked"] is True


def test_metrics_endpoint_is_json(client):
    response = client.get("/api/metrics")
    assert response.status_code == 200
    assert "available" in response.json()


def test_pages_render(client):
    home = client.get("/")
    assert home.status_code == 200 and "Mizan" in home.text
    case = client.get("/case-study")
    assert case.status_code == 200 and "case study" in case.text.lower()


def test_openapi_docs_are_served(client):
    assert client.get("/api/docs").status_code == 200
    assert client.get("/api/openapi.json").status_code == 200
