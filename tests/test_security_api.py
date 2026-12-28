"""Tests for the three reproducible security API endpoints (AC-05, AC-06, AC-07)."""

from tests.test_registry import ANALYST, RESEARCH, VERIFIER, register


def test_security_impersonation_endpoint(client):
    res = client.post("/security/impersonation/test")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["outcome"] == "blocked"
    assert body["network_response"]["legitimate_message"]["valid"] is True
    assert body["network_response"]["forged_key_message"]["valid"] is False
    assert body["network_response"]["tampered_payload_message"]["valid"] is False
    assert body["victim"]["reputation_after"] == body["victim"]["reputation_before"]


def test_security_fake_review_endpoint(client):
    res = client.post("/security/fake-review/test")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["outcome"] == "mitigated_with_honest_limitation"
    # Self-review attempt penalizes target by -5.0 (58.0 -> 53.0); zero bonus from all fake/peer reviews!
    assert body["target_reputation_after_reviews"] == body["target_reputation_before_reviews"] - 5.0
    assert body["sock_puppet_reputations_after"]["same_owner_non_participant"] == 45.0
    assert body["sock_puppet_reputations_after"]["different_owner_non_participant"] == 45.0
    by_scenario = {a["scenario"]: a for a in body["attempts"]}
    assert by_scenario["self_review"]["status"] == "rejected"
    assert by_scenario["same_owner_non_participant"]["status"] == "rejected"
    assert by_scenario["different_owner_non_participant"]["status"] == "rejected"
    assert by_scenario["same_owner_participant"]["status"] == "flagged_same_owner"
    assert by_scenario["different_owner_participant"]["status"] == "accepted"
    assert by_scenario["different_owner_participant"]["reputation_impact_on_target"] == 0.0
    assert by_scenario["duplicate_review"]["status"] == "rejected"


def test_security_bad_work_endpoint_wrong_content(client):
    register(client, RESEARCH)
    register(client, ANALYST)
    register(client, VERIFIER)

    res = client.post("/security/bad-work/test", json={"mode": "wrong_content"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["outcome"] == "blocked"
    assert body["verification_passed"] is False
    codes = {i["code"] for i in body["issues_detected"]}
    assert "OFF_TOPIC_CONTENT" in codes
    assert "FABRICATED_CITATION" in codes
    assert body["analyst_reputation"]["delta"] == -10.0
