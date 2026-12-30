"""API and service tests for Accounts CRUD, CSV import, deduplication, filtering, and pagination."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services.csv_utils import MAX_CSV_BYTES


def test_create_account_deduplication_and_update(client: TestClient) -> None:
    create_resp = client.post(
        "/api/accounts",
        json={
            "company_name": "Acme Cloud Systems",
            "domain": "https://www.Acme-Cloud.example:443/pricing?utm=test",
            "industry": "B2B SaaS",
            "employee_count": 420,
            "country": "US",
            "metadata_json": {"segment": "Mid-Market"},
            "primary_contact": {
                "full_name": "Jordan Vance",
                "email": "Jordan.Vance@acme-cloud.example",
                "title": "VP RevOps",
            },
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["normalized_domain"] == "acme-cloud.example"
    assert created["metadata_json"] == {"segment": "Mid-Market"}

    # Duplicate domain via different URL format must return 409
    dup_resp = client.post(
        "/api/accounts",
        json={"company_name": "Acme Cloud Dup", "domain": "acme-cloud.example/about"},
    )
    assert dup_resp.status_code == 409

    # PATCH update records audit log
    patch_resp = client.patch(
        f"/api/accounts/{created['id']}",
        json={"employee_count": 480, "industry": "Cloud Infrastructure"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["employee_count"] == 480
    assert patch_resp.json()["industry"] == "Cloud Infrastructure"

    # Detail includes primary contact
    detail_resp = client.get(f"/api/accounts/{created['id']}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert len(detail["contacts"]) == 1
    assert detail["contacts"][0]["email"] == "jordan.vance@acme-cloud.example"

    # Audit logs recorded both create and update
    audit_resp = client.get(f"/api/audit-logs?account_id={created['id']}")
    assert audit_resp.status_code == 200
    events = {item["event_type"] for item in audit_resp.json()["items"]}
    assert {"account_created", "account_updated"}.issubset(events)


def test_import_accounts_csv_validation_and_deduplication(client: TestClient) -> None:
    csv_content = (
        b"company_name,domain,industry,employee_count,country,segment,metadata_json,contact_name,contact_email,contact_title\n"
        b'Quartz Commerce,https://www.Quartz-Commerce.example/home,B2B SaaS,340,US,Mid-Market,"{""tier"":""A""}",Sonia Patel,sonia@quartz-commerce.example,VP RevOps\n'
        b"Quartz Duplicate In File,quartz-commerce.example/careers,B2B SaaS,340,US,Mid-Market,,,,\n"
        b"Bad Domain Corp,not_a_valid_domain,FinTech,100,US,,,,,\n"
        b"Bad Employees Corp,valid-co.example,FinTech,-5,US,,,,,\n"
        b"Bad Email Corp,email-co.example,FinTech,80,UK,,,Alex Doe,not-an-email,CTO\n"
        b",missing-name.example,FinTech,50,US,,,,,\n"
        b"Lumen HealthOps,lumen-healthops.example,Healthcare SaaS,520,CA,Enterprise,,Devon Brooks,devon@lumen-healthops.example,Head of Growth\n"
    )

    resp = client.post(
        "/api/accounts/import",
        files={"file": ("accounts.csv", csv_content, "text/csv")},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_rows"] == 7
    assert data["created_count"] == 2
    assert data["skipped_duplicate_count"] == 1
    assert data["error_count"] == 4
    assert [err["row_number"] for err in data["errors"]] == [4, 5, 6, 7]
    assert data["duplicates"][0]["row_number"] == 3

    # Re-upload in 'update' mode updates Quartz Commerce metadata & employee count
    update_csv = (
        b"company_name,domain,industry,employee_count,country,contact_name,contact_email,contact_title\n"
        b"Quartz Commerce Updated,www.quartz-commerce.example,B2B SaaS,395,US,Sonia Patel,sonia@quartz-commerce.example,SVP RevOps\n"
    )
    update_resp = client.post(
        "/api/accounts/import?duplicate_strategy=update",
        files={"file": ("accounts_update.csv", update_csv, "text/csv")},
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["updated_count"] == 1

    listed = client.get("/api/accounts?search=quartz").json()
    assert listed["items"][0]["company_name"] == "Quartz Commerce Updated"
    assert listed["items"][0]["employee_count"] == 395


def test_import_accounts_csv_missing_required_headers(client: TestClient) -> None:
    bad_csv = b"company_name,industry\nAcme,SaaS\n"
    resp = client.post(
        "/api/accounts/import",
        files={"file": ("bad.csv", bad_csv, "text/csv")},
    )
    assert resp.status_code == 400
    assert "domain" in resp.json()["detail"]


def test_accounts_search_filter_sort_and_pagination(client: TestClient) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "samples" / "sample_accounts.csv"
    resp = client.post(
        "/api/accounts/import",
        files={"file": ("sample_accounts.csv", sample_path.read_bytes(), "text/csv")},
    )
    assert resp.status_code == 200
    assert resp.json()["created_count"] == 3

    # Pagination: page_size=2 across 3 accounts
    page1 = client.get("/api/accounts?page=1&page_size=2&sort_by=company_name&sort_order=asc").json()
    page2 = client.get("/api/accounts?page=2&page_size=2&sort_by=company_name&sort_order=asc").json()
    assert page1["total"] == 3
    assert page1["total_pages"] == 2
    assert len(page1["items"]) == 2
    assert len(page2["items"]) == 1
    assert [a["company_name"] for a in page1["items"]] == ["Apex Telemetry", "Lumen HealthOps"]
    assert page2["items"][0]["company_name"] == "Quartz Commerce"

    # Filter by country and min_employees
    filtered = client.get("/api/accounts?country=CA&min_employees=400").json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["normalized_domain"] == "lumen-healthops.example"


def test_import_accounts_csv_rejects_oversized_upload(client: TestClient) -> None:
    oversized = b"company_name,domain\n" + (b"a" * MAX_CSV_BYTES)
    resp = client.post(
        "/api/accounts/import",
        files={"file": ("huge.csv", oversized, "text/csv")},
    )
    assert resp.status_code == 400
    assert "maximum allowed size" in resp.json()["detail"].lower()


@pytest.mark.parametrize(
    "payload",
    [
        {"company_name": None},
        {"company_name": "   "},
        {"account_status": None},
        {"account_status": "   "},
        {"metadata_json": None},
    ],
)
def test_patch_account_rejects_null_or_blank_non_nullable_fields(
    client: TestClient, payload: dict[str, object]
) -> None:
    created = client.post(
        "/api/accounts",
        json={
            "company_name": "Valid Corp",
            "domain": "valid-corp.example",
            "industry": "B2B SaaS",
            "country": "US",
            "employee_count": 200,
        },
    ).json()

    resp = client.patch(f"/api/accounts/{created['id']}", json=payload)
    assert resp.status_code == 422


def test_patch_account_allows_clearing_nullable_fields(client: TestClient) -> None:
    created = client.post(
        "/api/accounts",
        json={
            "company_name": "Nullable Clear Corp",
            "domain": "nullable-clear.example",
            "industry": "FinTech",
            "country": "US",
            "employee_count": 150,
            "website_url": "https://nullable-clear.example/about",
        },
    ).json()

    resp = client.patch(
        f"/api/accounts/{created['id']}",
        json={
            "industry": None,
            "country": "   ",
            "employee_count": None,
            "website_url": None,
        },
    )
    assert resp.status_code == 200
    updated = resp.json()
    assert updated["company_name"] == "Nullable Clear Corp"
    assert updated["account_status"] == "active"
    assert updated["industry"] is None
    assert updated["country"] is None
    assert updated["employee_count"] is None
    assert updated["website_url"] is None


def test_primary_contact_demotion_and_reassignment_on_imports(client: TestClient) -> None:
    created = client.post(
        "/api/accounts",
        json={
            "company_name": "Contact Switch Corp",
            "domain": "contact-switch.example",
            "primary_contact": {
                "full_name": "Alice Primary",
                "email": "alice@contact-switch.example",
                "title": "VP Sales",
            },
        },
    ).json()

    # Import update introducing Bob as new primary contact -> Alice must be demoted
    csv_bob = (
        b"company_name,domain,contact_name,contact_email,contact_title\n"
        b"Contact Switch Corp,contact-switch.example,Bob NewPrimary,bob@contact-switch.example,CRO\n"
    )
    r1 = client.post(
        "/api/accounts/import?duplicate_strategy=update",
        files={"file": ("bob.csv", csv_bob, "text/csv")},
    )
    assert r1.status_code == 200
    assert r1.json()["updated_count"] == 1

    detail_after_bob = client.get(f"/api/accounts/{created['id']}").json()
    primaries_after_bob = [c for c in detail_after_bob["contacts"] if c["is_primary"]]
    assert len(primaries_after_bob) == 1
    assert primaries_after_bob[0]["email"] == "bob@contact-switch.example"

    # Re-import Alice -> Bob must be demoted, Alice becomes sole primary again
    csv_alice = (
        b"company_name,domain,contact_name,contact_email,contact_title\n"
        b"Contact Switch Corp,contact-switch.example,Alice Primary,alice@contact-switch.example,SVP Sales\n"
    )
    r2 = client.post(
        "/api/accounts/import?duplicate_strategy=update",
        files={"file": ("alice.csv", csv_alice, "text/csv")},
    )
    assert r2.status_code == 200
    assert r2.json()["updated_count"] == 1

    # Repeat same import -> still exactly 1 primary contact and no duplicate contact rows
    r3 = client.post(
        "/api/accounts/import?duplicate_strategy=update",
        files={"file": ("alice_repeat.csv", csv_alice, "text/csv")},
    )
    assert r3.status_code == 200

    detail_final = client.get(f"/api/accounts/{created['id']}").json()
    assert len(detail_final["contacts"]) == 2
    primaries_final = [c for c in detail_final["contacts"] if c["is_primary"]]
    assert len(primaries_final) == 1
    assert primaries_final[0]["email"] == "alice@contact-switch.example"
    assert primaries_final[0]["title"] == "SVP Sales"


def test_repeated_imports_without_contact_email_do_not_duplicate(client: TestClient) -> None:
    csv_dana_1 = (
        b"company_name,domain,contact_name,contact_title\n"
        b"NoEmail Corp,no-email.example,Dana Mercer,Director of RevOps\n"
    )
    r1 = client.post(
        "/api/accounts/import?duplicate_strategy=update",
        files={"file": ("dana1.csv", csv_dana_1, "text/csv")},
    )
    assert r1.status_code == 200
    account_id = r1.json()["created_account_ids"][0]

    # Re-import same contact without email (with whitespace/casing difference) -> no duplicate
    csv_dana_2 = (
        b"company_name,domain,contact_name,contact_title\n"
        b"NoEmail Corp,no-email.example,  dana   mercer ,VP RevOps\n"
    )
    r2 = client.post(
        "/api/accounts/import?duplicate_strategy=update",
        files={"file": ("dana2.csv", csv_dana_2, "text/csv")},
    )
    assert r2.status_code == 200
    assert r2.json()["updated_count"] == 1

    detail_dana = client.get(f"/api/accounts/{account_id}").json()
    assert len(detail_dana["contacts"]) == 1
    assert detail_dana["contacts"][0]["full_name"] == "dana mercer"
    assert detail_dana["contacts"][0]["email"] is None
    assert detail_dana["contacts"][0]["title"] == "VP RevOps"
    assert detail_dana["contacts"][0]["is_primary"] is True

    # Import a different email-less contact -> demotes Dana, Evan becomes sole primary
    csv_evan = (
        b"company_name,domain,contact_name,contact_title\n"
        b"NoEmail Corp,no-email.example,Evan Cole,CRO\n"
    )
    assert (
        client.post(
            "/api/accounts/import?duplicate_strategy=update",
            files={"file": ("evan.csv", csv_evan, "text/csv")},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/accounts/import?duplicate_strategy=update",
            files={"file": ("evan2.csv", csv_evan, "text/csv")},
        ).status_code
        == 200
    )

    detail_evan = client.get(f"/api/accounts/{account_id}").json()
    assert len(detail_evan["contacts"]) == 2
    primaries = [c for c in detail_evan["contacts"] if c["is_primary"]]
    assert len(primaries) == 1
    assert primaries[0]["full_name"] == "Evan Cole"


def test_emailless_contact_ambiguity_with_multiple_same_name_contacts(
    client: TestClient,
) -> None:
    acc = client.post(
        "/api/accounts",
        json={
            "company_name": "Ambiguous Names Inc",
            "domain": "ambiguous-names.example",
            "primary_contact": {
                "full_name": "John Smith",
                "email": "john1@ambiguous-names.example",
                "title": "VP Sales",
            },
        },
    ).json()

    # Add a second distinct John Smith with a different email
    csv_john2 = (
        b"company_name,domain,contact_name,contact_email,contact_title\n"
        b"Ambiguous Names Inc,ambiguous-names.example,John Smith,john2@ambiguous-names.example,VP Marketing\n"
    )
    assert (
        client.post(
            "/api/accounts/import?duplicate_strategy=update",
            files={"file": ("john2.csv", csv_john2, "text/csv")},
        ).status_code
        == 200
    )

    # Importing John Smith without email must not overwrite john1 or john2,
    # and repeating that email-less import reuses the single email-less record.
    csv_john_no_email = (
        b"company_name,domain,contact_name,contact_title\n"
        b"Ambiguous Names Inc,ambiguous-names.example,John Smith,Director of Ops\n"
    )
    for idx in range(2):
        assert (
            client.post(
                "/api/accounts/import?duplicate_strategy=update",
                files={"file": (f"john_no_email_{idx}.csv", csv_john_no_email, "text/csv")},
            ).status_code
            == 200
        )

    detail = client.get(f"/api/accounts/{acc['id']}").json()
    assert len(detail["contacts"]) == 3
    emails = sorted(c["email"] or "" for c in detail["contacts"])
    assert emails == ["", "john1@ambiguous-names.example", "john2@ambiguous-names.example"]
    primaries = [c for c in detail["contacts"] if c["is_primary"]]
    assert len(primaries) == 1
    assert primaries[0]["email"] is None
    assert primaries[0]["title"] == "Director of Ops"
