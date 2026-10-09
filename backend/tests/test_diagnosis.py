from app.services.diagnosis import diagnose_run, grounded_assistant_reply


def test_diagnose_missing_run():
    payload = diagnose_run("missing")
    assert payload["available"] is False


def test_grounded_assistant_does_not_invent_success():
    reply = grounded_assistant_reply(
        "What should I do?",
        ["Tester executed=True status=FAIL log_excerpt=POST /students HTTP 422"],
        {
            "failed": True,
            "agent": "tester",
            "stage": "TESTING",
            "actual_error": "POST /students returned HTTP 422",
            "likely_cause": "The request model requires email.",
            "recommended_solutions": ["Make email optional.", "Update the test payload."],
        },
    )
    assert "422" in reply
    assert "PASS" not in reply
    assert "email" in reply.lower()
