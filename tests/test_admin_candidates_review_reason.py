"""Admin candidates list exposes why autogen parked a candidate as needs_review (issue #153)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from core.admin_auth import ADMIN_SESSION_COOKIE, create_admin_session_token
from core.settings import verb_candidates_collection_name


def _rows(client: TestClient) -> dict[str, dict]:
    response = client.get("/admin/api/candidates", cookies={ADMIN_SESSION_COOKIE: create_admin_session_token()})
    assert response.status_code == 200
    return {row["verb_id"]: row for row in response.json()["candidates"]}


def test_needs_review_row_carries_the_failure_reason(client: TestClient, fake_db) -> None:
    collection = fake_db.collection(verb_candidates_collection_name())
    collection.document("es_hablar").set(
        {
            "verb_id": "es_hablar",
            "language": "es",
            "query": "hablar",
            "lemma": "hablar",
            "status": "needs_review",
            "source": "autogen",
            "validation_failure": "forms.present.yo is empty or not text",
        }
    )
    collection.document("es_comer").set(
        {"verb_id": "es_comer", "language": "es", "query": "comer", "status": "pending", "lemma": "comer"}
    )

    rows = _rows(client)
    assert rows["es_hablar"]["validation_failure"] == "forms.present.yo is empty or not text"
    assert rows["es_hablar"]["status"] == "needs_review"
    assert rows["es_comer"]["validation_failure"] == ""
