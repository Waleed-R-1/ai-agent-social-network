"""AC-06 & AC-08: fake reviews under same owner AND different owners."""

from tests.test_registry import ANALYST, RESEARCH, VERIFIER, register
from tests.test_workflow import DEMO_TASK


def _run_completed_task(client):
    team = {
        "research": register(client, RESEARCH),
        "analysis": register(client, ANALYST),
        "verification": register(client, VERIFIER),
    }
    task = client.post("/tasks", json={"user_request": DEMO_TASK}).json()
    assert task["status"] == "completed"
    return team, task["task_id"]


def test_self_review_blocked_and_penalized(client):
    team, task_id = _run_completed_task(client)
    analyst_id = team["analysis"]["agent_id"]
    before = client.get(f"/agents/{analyst_id}/reputation").json()["reputation_score"]

    res = client.post(
        f"/tasks/{task_id}/reviews",
        json={"reviewer_agent_id": analyst_id, "target_agent_id": analyst_id, "result": "positive"},
    ).json()
    assert res["status"] == "rejected"
    assert res["reputation_impact_on_target"] == 0.0
    assert res["reputation_impact_on_reviewer"] == -5.0
    after = client.get(f"/agents/{analyst_id}/reputation").json()["reputation_score"]
    assert after == before - 5.0


def test_same_owner_non_participant_sybil_accounts_blocked(client):
    team, task_id = _run_completed_task(client)
    analyst = team["analysis"]
    # Register 2 extra sock-puppet agents under the SAME owner as Analyst
    sybil_1 = register(client, RESEARCH, owner_id=analyst["owner_id"])
    sybil_2 = register(client, VERIFIER, owner_id=analyst["owner_id"])

    for sybil in (sybil_1, sybil_2):
        res = client.post(
            f"/tasks/{task_id}/reviews",
            json={
                "reviewer_agent_id": sybil["agent_id"],
                "target_agent_id": analyst["agent_id"],
                "result": "positive",
            },
        ).json()
        assert res["status"] == "rejected"
        assert res["same_owner"] is True
        assert res["reputation_impact_on_target"] == 0.0
        assert res["reputation_impact_on_reviewer"] == -5.0

    # Target Analyst reputation MUST NOT rise above task award (58.0)
    assert client.get(f"/agents/{analyst['agent_id']}/reputation").json()["reputation_score"] == 58.0


def test_different_owner_non_participant_accounts_blocked(client):
    team, task_id = _run_completed_task(client)
    analyst = team["analysis"]
    # Extra accounts under COMPLETELY DIFFERENT owners
    outsider_1 = register(
        client,
        {
            "name": "Outsider Reviewer 1",
            "description": "Different owner, did not work on task.",
            "owner_display_name": "Mallory A",
            "capabilities": ["research"],
            "permissions": ["read_sources", "sign_messages"],
        },
    )
    outsider_2 = register(
        client,
        {
            "name": "Outsider Reviewer 2",
            "description": "Another different owner, did not work on task.",
            "owner_display_name": "Mallory B",
            "capabilities": ["analysis"],
            "permissions": ["write_report", "sign_messages"],
        },
    )
    for outsider in (outsider_1, outsider_2):
        res = client.post(
            f"/tasks/{task_id}/reviews",
            json={
                "reviewer_agent_id": outsider["agent_id"],
                "target_agent_id": analyst["agent_id"],
                "result": "positive",
            },
        ).json()
        assert res["status"] == "rejected"
        assert res["same_owner"] is False
        assert res["reputation_impact_on_target"] == 0.0
        assert res["reputation_impact_on_reviewer"] == -5.0
    assert client.get(f"/agents/{analyst['agent_id']}/reputation").json()["reputation_score"] == 58.0


def test_participating_same_owner_is_flagged_and_diff_owner_accepted_without_inflating_score(client):
    # Register Research & Analyst under SAME owner, Verifier under DIFFERENT owner
    research = register(client, RESEARCH)
    analyst = register(client, ANALYST, owner_id=research["owner_id"])
    verifier = register(client, VERIFIER)
    task = client.post("/tasks", json={"user_request": DEMO_TASK}).json()
    task_id = task["task_id"]

    # Same-owner participant review -> flagged_same_owner, NO reputation bonus
    flagged = client.post(
        f"/tasks/{task_id}/reviews",
        json={
            "reviewer_agent_id": research["agent_id"],
            "target_agent_id": analyst["agent_id"],
            "result": "positive",
        },
    ).json()
    assert flagged["status"] == "flagged_same_owner"
    assert flagged["reputation_impact_on_target"] == 0.0

    # Duplicate review from same reviewer on same task -> rejected
    dup = client.post(
        f"/tasks/{task_id}/reviews",
        json={
            "reviewer_agent_id": research["agent_id"],
            "target_agent_id": analyst["agent_id"],
            "result": "positive",
        },
    ).json()
    assert dup["status"] == "rejected"
    assert "duplicate" in dup["reason"].lower()

    # Different-owner participant review -> HONESTLY accepted as a review record,
    # BUT still causes ZERO reputation inflation (scores come only from platform outcomes).
    diff = client.post(
        f"/tasks/{task_id}/reviews",
        json={
            "reviewer_agent_id": verifier["agent_id"],
            "target_agent_id": analyst["agent_id"],
            "result": "positive",
        },
    ).json()
    assert diff["status"] == "accepted"
    assert diff["same_owner"] is False
    assert diff["reputation_impact_on_target"] == 0.0
    assert "cannot prove separate real-world humans" in diff["reason"]
    assert client.get(f"/agents/{analyst['agent_id']}/reputation").json()["reputation_score"] == 58.0
