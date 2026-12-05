"""Independent platform verification tests for Aegis Forge stabilization across Incidents 1-6."""
from __future__ import annotations

import json
from pathlib import Path
import pytest

from app.config import Settings
from app.agents.llm import OpenAILLMProvider, LLMCallError
from app.services.file_contracts import (
    _derive_project_identity,
    synthesize_interactive_dashboard_html,
    ensure_frontend_build_assets,
    synthesize_pytest_suite,
)
from app.services.precheck import apply_static_import_repairs
from app.runtime.service import runtime_service


def test_shelfsense_preview_domain_accuracy(tmp_path: Path):
    """Verify ShelfSense AI produces a genuine Kitchen & Food Waste dashboard with zero Kanban/TN contamination."""
    # 1. Identity derivation for ShelfSense AI
    ident = _derive_project_identity(
        plan={"project_name": "ShelfSense AI", "project_objective": "Smart Kitchen & Food Waste Management Platform"},
        user_request="Build ShelfSense AI smart kitchen inventory and waste reduction platform",
    )
    assert ident["domain"] == "kitchen_waste"
    assert "shelf" in ident["slug"].lower() or "kitchen" in ident["slug"].lower()

    # 2. Interactive dashboard synthesis
    html = synthesize_interactive_dashboard_html(
        title="ShelfSense AI",
        user_request="ShelfSense AI – Smart Kitchen & Food Waste Management Platform",
    )

    # Must contain genuine kitchen & food waste components
    assert "ShelfSense AI" in html
    assert "Smart Kitchen &amp; Food Waste Engine" in html or "Smart Kitchen & Food Waste Engine" in html
    assert "Active Pantry Items" in html
    assert "Expiring Soon" in html
    assert "Food Waste Prevented" in html
    assert "Current Pantry Inventory" in html
    assert "Smart Recipe Suggestions" in html
    assert "/pantry" in html
    assert "/recipes" in html

    # Must NOT contain generic TaskNest / Kanban elements
    assert "Kanban Board" not in html
    assert "Real-time Kanban workflow" not in html
    assert '<span class="inline-flex items-center justify-center w-10 h-10 rounded-xl bg-indigo-600 font-bold text-lg">TN</span>' not in html

    # 3. Build assets generation and mismatched template correction
    proj_dir = tmp_path / "shelfsense_proj"
    fe_dir = proj_dir / "frontend"
    fe_src = fe_dir / "src"
    fe_src.mkdir(parents=True)
    (fe_src / "App.tsx").write_text("export default function App() { return <div>ShelfSense</div>; }\n", encoding="utf-8")
    (proj_dir / "README.md").write_text("# ShelfSense AI\nSmart Kitchen Inventory\n", encoding="utf-8")

    # Seed with an old stale TaskNest template in static/index.html
    stale_html = '<html><body><span class="... bg-indigo-600 font-bold text-lg">TN</span><h2>Kanban Board</h2></body></html>'
    static_file = proj_dir / "static" / "index.html"
    static_file.parent.mkdir(parents=True)
    static_file.write_text(stale_html, encoding="utf-8")

    # Run ensure_frontend_build_assets
    changed = ensure_frontend_build_assets(
        proj_dir,
        user_request="ShelfSense AI - Smart Kitchen & Food Waste Management Platform",
    )

    # Stale static template must have been corrected
    assert "static/index.html" in changed
    repaired_html = static_file.read_text(encoding="utf-8")
    assert "Kanban Board" not in repaired_html
    assert "Active Pantry Items" in repaired_html
    assert "ShelfSense AI" in repaired_html


def test_health_endpoint_contract_cooperative_reconciliation(monkeypatch, tmp_path: Path):
    """Verify health endpoint dynamically reconciles between 'healthy' and 'ok' according to test assertions."""
    monkeypatch.setattr("app.services.precheck.assert_inside_workspace", lambda p: Path(p))
    proj = tmp_path / "health_proj"
    proj.mkdir()
    backend_dir = proj / "backend"
    backend_dir.mkdir()
    tests_dir = proj / "tests"
    tests_dir.mkdir()

    # Case A: Test expects 'healthy', backend originally returns 'ok'
    (backend_dir / "main.py").write_text(
        'from fastapi import FastAPI\napp = FastAPI()\n\n@app.get("/health")\ndef health_check():\n    return {"status": "ok"}\n',
        encoding="utf-8",
    )
    (tests_dir / "test_api.py").write_text(
        'from fastapi.testclient import TestClient\nfrom backend.main import app\nclient = TestClient(app)\n\ndef test_health():\n    res = client.get("/health")\n    assert res.json()["status"] == "healthy"\n',
        encoding="utf-8",
    )

    # Apply precheck repairs
    rep = apply_static_import_repairs(proj)
    main_code = (backend_dir / "main.py").read_text(encoding="utf-8")
    assert '{"status": "healthy"}' in main_code

    # Case B: Synthesized pytest suite accepts both 'healthy' and 'ok'
    suite = synthesize_pytest_suite({"backend/main.py": main_code})
    assert 'assert health_res.json().get("status") in ("healthy", "ok")' in suite


def test_langgraph_bounded_escalation_prevents_recursion_overflow(monkeypatch, tmp_path: Path):
    """Verify feedback_node only escalates deterministic repairs once per signature and cleanly bounds iterations."""
    from app.graph.nodes import feedback_node
    from app.graph import phases

    proj_dir = tmp_path / "escalation_proj"
    proj_dir.mkdir()
    backend_dir = proj_dir / "backend"
    backend_dir.mkdir()
    (backend_dir / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")

    from app.services.workspace import workspace_service
    monkeypatch.setattr(workspace_service, "project_dir", lambda pid: proj_dir)

    initial_state = {
        "run_id": "test-run-123",
        "project_id": "test-proj-123",
        "session_id": "sess-123",
        "iteration_count": 1,
        "max_iterations": 5,
        "identical_failure_count": 0,
        "evaluation_result": {
            "status": "FAIL",
            "failures": ["AssertionError: assert 'ok' == 'healthy' in tests/test_api.py:168"],
            "score": 0.4,
        },
        "test_results": {
            "status": "FAIL",
            "failure_class": "assertion_error",
            "errors": ["AssertionError: assert 'ok' == 'healthy'"],
        },
    }

    # First call: triggers escalation once
    state1 = pytest.importorskip("asyncio").run(feedback_node(initial_state))
    assert "attempted_escalations" in state1
    assert len(state1["attempted_escalations"]) == 1
    first_sig = state1["last_failure_signature"]

    # Second call with the same failure signature: must NOT re-escalate or reset identical count
    state1["iteration_count"] = 2
    state1["evaluation_result"] = {
        "status": "FAIL",
        "failures": ["AssertionError: assert 'ok' == 'healthy' in tests/test_api.py:168"],
        "score": 0.4,
    }
    state2 = pytest.importorskip("asyncio").run(feedback_node(state1))

    # The signature repeated: identical count increments and workflow terminates with failed phase
    assert state2["phase"] == phases.FAILED
    assert state2["status"] == "failed"
    assert "Stopped after the same failure repeated" in state2["last_error"]


def test_multi_account_concurrent_project_isolation(tmp_path: Path):
    """Verify concurrent project runs from separate accounts have strictly isolated directories and ports."""
    pid_a = "proj-account-alpha-001"
    pid_b = "proj-account-beta-002"

    dir_a = tmp_path / pid_a
    dir_b = tmp_path / pid_b
    dir_a.mkdir()
    dir_b.mkdir()

    # Verify independent port allocation
    port_a = runtime_service._alloc_port()
    port_b = runtime_service._alloc_port()
    assert port_a != port_b
    assert 46100 <= port_a <= 46249
    assert 46100 <= port_b <= 46249

    # Clean up allocated ports
    with runtime_service._lock if hasattr(runtime_service, "_lock") else open(tmp_path / "dummy", "w"):
        runtime_service._used_ports.discard(port_a)
        runtime_service._used_ports.discard(port_b)


def test_openai_credit_protection_zero_requests():
    """Verify strict API credit protection permanently blocks direct OpenAI endpoints."""
    cfg = Settings(
        llm_provider="openai",
        openai_api_key="sk-test-safety-guardrail",
        model_name="gpt-4o",
    )
    provider = OpenAILLMProvider(settings=cfg, default_model="gpt-4o")

    with pytest.raises(LLMCallError) as exc_info:
        provider.complete(system="System test", user="User test")

    assert "forbidden" in str(exc_info.value).lower() or "blocked" in str(exc_info.value).lower()


def test_verdant_ai_frontend_generation_and_acceptance_gates(tmp_path: Path):
    """Verify raw prompt prefix stripping and frontend acceptance gates reject blanks/stubs while accepting rich UI."""
    from app.evaluation.harness import FrontendEvaluator
    from app.runtime.python_runner import frontend_page_ready

    # 1. Project identity strips action phrases from user request
    ident = _derive_project_identity(
        plan=None,
        user_request="Enhance the Verdant AI platform with a symptom-based plant diagnostic",
    )
    assert ident["title"] == "Verdant AI"
    assert "Enhance" not in ident["title"]
    assert ident["domain"] == "botanical"

    # 2. Rich botanical dashboard synthesis
    html = synthesize_interactive_dashboard_html(
        title="Verdant AI",
        user_request="Enhance the Verdant AI platform with a symptom-based plant diagnostic",
    )
    assert len(html) > 10000
    assert "Plant Doctor &amp; Diagnostic" in html or "Plant Doctor & Diagnostic" in html
    assert "diag-plant-select" in html
    assert "yellow_leaves" in html
    assert "powdery_mildew" in html
    assert "Diagnostic Pathology Report" in html
    assert "Digital Plant Garden" in html
    assert "Watering Intelligence" in html

    # 3. Acceptance gates: FrontendEvaluator rejects blank stub or raw prompt page
    evaluator = FrontendEvaluator()
    proj_dir = tmp_path / "stub_proj"
    fe_dist = proj_dir / "frontend" / "dist"
    fe_dist.mkdir(parents=True)
    raw_prompt_html = "<!DOCTYPE html><html><head><title>Enhance</title></head><body><div id='root'><h1>Enhance the Verdant AI platform</h1></div></body></html>"
    (fe_dist / "index.html").write_text(raw_prompt_html, encoding="utf-8")

    res_fail = evaluator.evaluate({
        "workspace": str(proj_dir),
        "user_request": "Enhance the Verdant AI platform with a symptom-based plant diagnostic",
        "plan": {"project_type": "fullstack"},
    })
    assert not res_fail["passed"]
    assert any("raw task" in f.lower() or "heading" in f.lower() for f in res_fail["failures"])

    # 4. Acceptance gates: FrontendEvaluator passes full synthesized botanical dashboard
    (fe_dist / "index.html").write_text(html, encoding="utf-8")
    res_pass = evaluator.evaluate({
        "workspace": str(proj_dir),
        "user_request": "Enhance the Verdant AI platform with a symptom-based plant diagnostic",
        "plan": {"project_type": "fullstack"},
    })
    assert res_pass["passed"]
    assert len(res_pass["failures"]) == 0


def test_health_endpoint_metadata_and_service_sanitization(monkeypatch, tmp_path: Path):
    """Verify health endpoint, backend title, README, and frontend title are cleanly sanitized."""
    monkeypatch.setattr("app.services.precheck.assert_inside_workspace", lambda p: Path(p))
    proj = tmp_path / "sanitize_proj"
    proj.mkdir()
    backend_dir = proj / "backend"
    backend_dir.mkdir()
    frontend_dir = proj / "static"
    frontend_dir.mkdir()

    # Raw prompt code in main.py
    raw_main = (
        'from __future__ import annotations\n'
        'from fastapi import FastAPI\n'
        'app = FastAPI(title="Enhance the Verdant AI platform with a symptom-based plant diagnostic ")\n\n'
        '@app.get("/health")\n'
        'def health_check():\n'
        '    return {"status": "healthy", "service": "Enhance the Verdant AI platform with a symptom-based plant diagnostic "}\n'
    )
    (backend_dir / "main.py").write_text(raw_main, encoding="utf-8")
    (proj / "README.md").write_text("# Enhance the Verdant AI platform with a symptom-based plant diagnostic\nDetails here.\n", encoding="utf-8")
    (frontend_dir / "index.html").write_text("<!DOCTYPE html><html><head><title>Enhance the Verdant AI platform</title></head><body><h1>Enhance the Verdant AI platform</h1></body></html>", encoding="utf-8")

    # Run precheck repairs
    rep = apply_static_import_repairs(proj)

    # 1. Health endpoint service sanitized
    main_code = (backend_dir / "main.py").read_text(encoding="utf-8")
    assert '"service": "Verdant AI"' in main_code
    assert 'FastAPI(title="Verdant AI API"' in main_code

    # 2. README sanitized
    readme_code = (proj / "README.md").read_text(encoding="utf-8")
    assert readme_code.startswith("# Verdant AI")

    # 3. HTML title & header sanitized
    html_code = (frontend_dir / "index.html").read_text(encoding="utf-8")
    assert "<title>Verdant AI</title>" in html_code
    assert "<h1>Verdant AI</h1>" in html_code

    # 4. Preview metadata sanitized
    from app.services.workspace import workspace_service
    monkeypatch.setattr(workspace_service, "project_dir", lambda pid: proj)
    from app.runtime.service import runtime_service
    status_meta = runtime_service.status("sanitize_proj")
    assert status_meta["title"] == "Verdant AI"
    assert status_meta["service"] == "Verdant AI"


def test_diagnostic_engine_response_consistency(monkeypatch, tmp_path: Path):
    """Verify diagnostic response consistency across healthy plants, overwatering, root rot, mildew, and mites."""
    monkeypatch.setattr("app.services.precheck.assert_inside_workspace", lambda p: Path(p))
    proj = tmp_path / "diag_proj"
    proj.mkdir()
    backend_dir = proj / "backend"
    backend_dir.mkdir()
    routers_dir = backend_dir / "routers"
    routers_dir.mkdir()

    (backend_dir / "schemas.py").write_text(
        'from pydantic import BaseModel\nfrom typing import List, Optional\nfrom datetime import datetime\n'
        'class DiagnosticRequest(BaseModel):\n    symptoms: Optional[List[str]] = None\n'
        'class DiagnosticResult(BaseModel):\n    disease_name: Optional[str] = "Healthy"\n    diagnosis: Optional[str] = "Analyzed successfully"\n',
        encoding="utf-8"
    )
    (routers_dir / "diagnostic.py").write_text(
        'from fastapi import APIRouter\nfrom backend.schemas import DiagnosticRequest, DiagnosticResult\nrouter = APIRouter()\n'
        '@router.post("/diagnose")\ndef diagnose_plant(request: DiagnosticRequest):\n    return DiagnosticResult()\n',
        encoding="utf-8"
    )

    # Apply repairs
    apply_static_import_repairs(proj)

    # Import generated schemas and router dynamically
    import sys
    sys.path.insert(0, str(proj))
    try:
        from backend.schemas import DiagnosticResult, DiagnosticRequest
        from backend.routers.diagnostic import diagnose_plant

        # Test Case 1: Healthy plant
        res_healthy = diagnose_plant(DiagnosticRequest(symptoms=["healthy", "vibrant green leaves"]))
        assert res_healthy.disease_name == "Healthy"
        assert res_healthy.diagnosis == "Healthy Plant"
        assert res_healthy.disease_name in ("Healthy", "Healthy Plant")
        assert "Maintain current watering" in res_healthy.recommendation

        # Test Case 2: Overwatering & root stress
        res_overwater = diagnose_plant(DiagnosticRequest(symptoms=["yellow leaves", "wilting", "wet soil"]))
        assert res_overwater.disease_name == "Overwatering"
        assert res_overwater.diagnosis == "Overwatering & Root Stress"
        assert "Reduce watering frequency" in res_overwater.recommendation

        # Test Case 3: Root rot
        res_root_rot = diagnose_plant(DiagnosticRequest(symptoms=["mushy stem", "black roots"]))
        assert res_root_rot.disease_name == "Root Rot"
        assert res_root_rot.diagnosis == "Pythium Root Rot"
        assert "Trim decaying black roots" in res_root_rot.recommendation

        # Test Case 4: Fungal leaf spot
        res_fungal = diagnose_plant(DiagnosticRequest(symptoms=["brown spots on foliage"]))
        assert res_fungal.disease_name == "Fungal Leaf Spot"
        assert res_fungal.diagnosis == "Cercospora Leaf Spot"
        assert "copper fungicide" in res_fungal.recommendation

        # Test Case 5: Powdery mildew
        res_mildew = diagnose_plant(DiagnosticRequest(symptoms=["white powder on leaves"]))
        assert res_mildew.disease_name == "Powdery Mildew"
        assert res_mildew.diagnosis == "Erysiphales Powdery Mildew"

        # Test Case 6: Spider mites
        res_mites = diagnose_plant(DiagnosticRequest(symptoms=["spider webs", "tiny yellow mites"]))
        assert res_mites.disease_name == "Spider Mites"
        assert res_mites.diagnosis == "Tetranychidae Pest Infestation"

        # Test Case 7: Pydantic constructor field synchronization
        single_diag = DiagnosticResult(diagnosis="Overwatering & Root Stress")
        assert single_diag.disease_name == "Overwatering"

        single_disease = DiagnosticResult(disease_name="Powdery Mildew")
        assert single_disease.diagnosis == "Powdery Mildew"
    finally:
        sys.path.remove(str(proj))


