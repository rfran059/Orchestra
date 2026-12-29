"""Rehearse evidence, approval, and archive through the installed host surfaces."""

import argparse
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from scripts.host_registration_smoke import _render_timeline, assert_policy_readback, copy_runtime_fixture

CHECKS = ("requirements_defined", "implementation_complete", "tests_added", "tests_pass")
PREFIX = "/api/plugins/orchestra"
OWNER = "workflow-fixture-owner"
OTHER = "workflow-fixture-other"
ROOT = Path(__file__).resolve().parents[1]


def _operator_cli(manager):
    from hermes_cli.main import _attach_plugin_cli_command

    parser = argparse.ArgumentParser(prog="hermes")
    _attach_plugin_cli_command(parser.add_subparsers(required=True), manager._cli_commands["orchestra"])

    def invoke(*argv):
        args = parser.parse_args(["orchestra", *map(str, argv)])
        output = io.StringIO()
        with redirect_stdout(output):
            args.func(args)
        return json.loads(output.getvalue())

    return invoke


def _verify_revised_artifact(tool, operator, submitted, fixed_artifact, read_detail):
    run_id = submitted["id"]
    blocked = operator("attest", run_id, "--version", submitted["version"], "--artifact", submitted["artifact"],
                       "--check", "tests_pass", "--outcome", "fail")
    assert blocked["state"] == "blocked" and blocked["blocked_from"] == "verifying"
    assert blocked["evidence"]["checks"]["tests_pass"] == {"outcome": "fail", "actor": "operator"}
    resumed = tool("resume", run_id=run_id, version=blocked["version"])
    assert resumed["state"] == "verifying" and resumed["blocked_from"] is None
    assert resumed["evidence"] == blocked["evidence"]
    before = read_detail()
    assert before["run"]["version"] == resumed["version"] and before["run"]["evidence"] == resumed["evidence"]
    assert not tool("request_review", run_id=run_id, version=resumed["version"])["ok"]
    revised = tool("revise", run_id=run_id, version=resumed["version"], artifact=fixed_artifact)
    assert revised["state"] == "building" and revised["artifact"] == fixed_artifact
    pending = {check: {"outcome": "not_verified", "actor": None} for check in CHECKS}
    assert revised["evidence"] == {"artifact": fixed_artifact, "revision": 0, "approval": None, "checks": pending}
    resubmitted = tool("submit", run_id=run_id, version=revised["version"])
    assert resubmitted["state"] == "verifying" and resubmitted["evidence"] == revised["evidence"]
    after = read_detail()
    assert after["run"]["version"] == resubmitted["version"] and after["run"]["evidence"] == resubmitted["evidence"]
    return resubmitted, {"before_revision": before, "after_revision": after}


def _approval(tool, operator, home, client, dashboard_headers, owner_headers):
    artifact_file = home / "synthetic-feature.txt"
    artifact_file.write_bytes(b"Orchestra workflow fixture: approved feature artifact\n")
    artifact = sha256(artifact_file.read_bytes()).hexdigest()
    original_artifact = sha256(artifact_file.read_bytes() + b"unfixed\n").hexdigest()
    catalog = tool("catalog")
    assert tuple(next(row["checks"] for row in catalog["workflows"] if row["id"] == "feature")) == CHECKS

    planned = tool("create", workflow="feature", artifact=original_artifact)
    assert planned["state"] == "planned" and planned["artifact"] == original_artifact
    run_id = planned["id"]
    assert not tool("get", session=OTHER, run_id=run_id)["ok"]
    started = tool("start", run_id=run_id, version=planned["version"])
    assert started["state"] == "building"
    submitted = tool("submit", run_id=run_id, version=started["version"])
    assert submitted["state"] == "verifying"
    assert not tool("request_review", run_id=run_id, version=submitted["version"])["ok"]

    detail_path = f"{PREFIX}/workflow-runs/{run_id}"

    def read_detail():
        response = client.get(detail_path, headers=dashboard_headers)
        assert response.status_code == 200, response.text
        return response.json()

    current, comparison = _verify_revised_artifact(tool, operator, submitted, artifact, read_detail)
    for check in CHECKS[:-1]:
        current = operator("attest", run_id, "--version", current["version"], "--artifact", artifact,
                           "--check", check, "--outcome", "pass")
    assert read_detail()["operator_writes"] is False
    check_payload = {"version": current["version"], "artifact": artifact, "check": CHECKS[-1], "outcome": "pass"}
    preview_snapshot = client.get(f"{PREFIX}/overview", headers=dashboard_headers)
    preview_detail = client.get(detail_path, headers=owner_headers())
    assert preview_snapshot.status_code == preview_detail.status_code == 200
    assert preview_detail.json()["run"]["version"] == check_payload["version"]
    assert client.post(f"{detail_path}/checks", json=check_payload).status_code == 401
    assert client.post(f"{detail_path}/checks", headers=dashboard_headers, json=check_payload).status_code == 403
    receipt = client.post(f"{detail_path}/checks", headers=owner_headers(), json=check_payload)
    assert receipt.status_code == 200, receipt.text
    assert receipt.headers["cache-control"] == "no-store"
    assert receipt.json() == {**check_payload, "ok": True, "id": run_id, "version": current["version"] + 1, "revision": 0}
    check_receipt = receipt.json()
    response = client.get(detail_path, headers=owner_headers())
    assert response.status_code == 200, response.text
    assert response.json()["operator_writes"] is True
    current = response.json()["run"]
    assert current["version"] == receipt.json()["version"] and current["artifact"] == artifact
    assert current["evidence"]["checks"] == {check: {"actor": "operator", "outcome": "pass"} for check in CHECKS}
    review = tool("request_review", run_id=run_id, version=current["version"])
    assert review["state"] == "review"
    before_refusal = operator("status")
    agent_approval = tool("approve", run_id=run_id, version=review["version"], artifact=artifact)
    assert agent_approval == {"ok": False, "error": "Choose an action from this tool's schema."}
    assert operator("status") == before_refusal
    try:
        operator("approve", run_id, "--version", review["version"], "--artifact", original_artifact)
    except SystemExit as error:
        assert str(error) == "Operator evidence is for a different artifact."
    else:
        raise AssertionError("Approval accepted a different artifact.")
    assert operator("status") == before_refusal

    review_detail = client.get(detail_path, headers=owner_headers())
    assert review_detail.status_code == 200, review_detail.text
    assert review_detail.json()["operator_writes"] is True
    assert review_detail.json()["run"]["allowed_actions"] == ["record_judge_verdict", "approve"]
    report = sha256(b"Orchestra synthetic judge report: final fixture passes review\n").hexdigest()
    verdict_path = f"{detail_path}/judge-verdict"
    judge_payload = {"version": review["version"], "artifact": artifact, "decision": "pass", "report_digest": report}
    assert client.post(verdict_path, headers=dashboard_headers, json=judge_payload).status_code == 403
    verdict_receipt = client.post(verdict_path, headers=owner_headers(), json=judge_payload)
    assert verdict_receipt.status_code == 200, verdict_receipt.text
    verdict = {"decision": "pass", "report_digest": report, "artifact": artifact, "revision": 0,
               "reviewed_version": review["version"], "recorded_by": "operator"}
    assert verdict_receipt.json() == {"ok": True, "id": run_id, "artifact": artifact, "revision": 0,
                                     "version": review["version"] + 1, "judge_verdict": verdict}
    review_detail = client.get(detail_path, headers=owner_headers())
    assert review_detail.status_code == 200, review_detail.text
    review = review_detail.json()["run"]
    assert review["state"] == "review" and review["allowed_actions"] == ["approve"]
    assert review["evidence"]["judge_verdict"] == verdict and review["evidence"]["approval"] is None
    approval_path = f"{detail_path}/approval"
    payload = {"version": review["version"], "artifact": artifact}
    assert client.post(approval_path, headers=dashboard_headers, json=payload).status_code == 403
    wrong = client.post(approval_path, headers=owner_headers(), json={**payload, "artifact": original_artifact})
    assert wrong.status_code == 409, wrong.text
    receipt = client.post(approval_path, headers=owner_headers(), json=payload)
    assert receipt.status_code == 200, receipt.text
    assert receipt.headers["cache-control"] == "no-store"
    approval = {"actor": "operator", "artifact": artifact, "revision": 0, "decision": "approved"}
    assert receipt.json() == {"ok": True, "id": run_id, "version": review["version"] + 1, "artifact": artifact,
                              "revision": 0, "approval": approval}
    confirmed = client.get(detail_path, headers=owner_headers())
    assert confirmed.status_code == 200, confirmed.text
    ready = tool("get", run_id=run_id)
    assert ready.pop("ok") is True and ready["policy_stale"] is False
    assert confirmed.json()["run"] == {**ready, "allowed_actions": ["archive"]}
    assert ready["state"] == "ready" and ready["version"] == receipt.json()["version"]
    assert ready["evidence"]["approval"] == approval
    assert ready["evidence"]["judge_verdict"] == verdict
    print("PASS exact judge verdict readback followed by separate owner approval (synthetic report)", flush=True)
    return ready, {**comparison, "review_detail": review_detail.json(), "check_preview": {
        "overview": preview_snapshot.json(), "detail": preview_detail.json(), "payload": check_payload,
        "receipt": check_receipt,
        "readback": response.json(),
    }}


def _same_overview_state(before, after):
    # The observation timestamp changes on read; keep comparing every other field.
    def state_fields(snapshot):
        return {key: value for key, value in snapshot.items() if key != "admissions_as_of"}

    return state_fields(before) == state_fields(after)


def _snapshots(client, headers, tool, operator, ready, owner_headers):
    from fastapi.testclient import TestClient

    path = f"{PREFIX}/overview"
    detail_path = f"{PREFIX}/workflow-runs/{ready['id']}"
    denied = client.get(path)
    assert denied.status_code == 401 and denied.headers.get("cache-control") == "no-store"
    assert client.get(detail_path).status_code == 401
    client.headers.update(headers)

    def overview(revision):
        response = client.get(path)
        assert response.status_code == 200 and response.headers.get("cache-control") == "no-store"
        data = response.json()
        assert data["revision"] == revision and data["policy"]["enabled"] is False
        return data

    approved = overview(0)
    assert approved["runs"] == [{**ready, "policy_stale": False}]
    detail = client.get(detail_path)
    assert detail.status_code == 200 and detail.headers.get("cache-control") == "no-store"
    approved_detail = detail.json()
    assert {k: v for k, v in approved_detail.items() if k != "history"} == {
        "ok": True, "operator_writes": False, "run": {**approved["runs"][0], "allowed_actions": ["archive"]},
    }
    history = approved_detail["history"]
    assert history["partial"] is False
    entries = history["entries"]
    assert [entry["version"] for entry in entries] == list(range(ready["version"], 0, -1))
    assert entries[0]["action"] == "approve" and entries[-1]["action"] == "create"
    changes = [entry for entry in entries if entry["artifact"] is not None]
    assert len(changes) == 2 and changes[0]["action"] == "revise" and changes[0]["artifact"] == ready["artifact"]
    assert changes[1]["action"] == "create" and changes[1]["artifact"] != ready["artifact"]
    requested = {**approved["policy"], "max_parallel": 3}
    policy_path = f"{PREFIX}/policy"
    payload = {"revision": 0, "policy": requested}
    with TestClient(client.app) as anonymous:
        for headers in ({}, {next(iter(headers)): "wrong-fixture-session"}):
            rejected = anonymous.put(policy_path, headers=headers, json=payload)
            assert rejected.status_code == 401 and rejected.headers.get("cache-control") == "no-store"
            assert _same_overview_state(approved, overview(0))

    preview_request = {"scenario": {"agent_role": "scout", "brief_bytes": 512}, "draft": payload}
    response = client.post(f"{PREFIX}/route-preview", json=preview_request)
    assert response.status_code == 200 and response.headers.get("cache-control") == "no-store", response.text
    preview = response.json()
    assert preview["revision"] == 0 and preview["runtime_availability"] == "not_checked"
    for field in ("current", "proposed"):
        assert preview[field]["selected"] is None and preview[field]["reason"] == "policy_disabled", preview
    assert _same_overview_state(approved, overview(0)), "Preview changed policy or activity."

    # Start would be legal for this planned run if the policy were still current.
    waiting = tool("create", workflow="feature", artifact=ready["artifact"])
    assert waiting["state"] == "planned" and waiting["revision"] == 0
    saved = client.put(policy_path, json=payload)
    expected = {"ok": True, "revision": 1, "policy": requested}
    assert saved.status_code == 200 and saved.json() == expected
    readback = client.get(policy_path)
    assert_policy_readback(readback, expected)
    before_stale_start = overview(1)
    assert before_stale_start["events"][0]["kind"] == "policy_saved"
    assert before_stale_start["events"][0]["detail"] == {"revision": 1, "changes": {"max_parallel": [4, 3]}}
    assert not any(row["kind"].startswith("route_") for row in before_stale_start["events"])
    denied_progress = tool("start", run_id=waiting["id"], version=waiting["version"])
    assert not denied_progress["ok"] and "older policy" in denied_progress["error"]
    assert _same_overview_state(before_stale_start, overview(1))
    waiting_record = {key: value for key, value in waiting.items() if key != "ok"}
    assert operator("archive", waiting["id"], "--version", waiting["version"]) == {
        **waiting_record, "policy_stale": True,
    }
    historical = overview(1)
    assert historical["policy"] == requested
    assert historical["runs"] == [{**ready, "policy_stale": True}]
    archive_detail = client.get(detail_path, headers=owner_headers())
    assert archive_detail.status_code == 200 and archive_detail.json()["operator_writes"] is True
    archive_path = f"{detail_path}/archive"
    payload = {"version": ready["version"], "artifact": ready["artifact"]}
    assert client.get(archive_path).status_code == 404
    assert client.post(archive_path, json=payload).status_code == 403
    assert _same_overview_state(historical, overview(1))
    response = client.post(archive_path, headers=owner_headers(), json=payload)
    assert response.status_code == 200 and response.headers.get("cache-control") == "no-store", response.text
    receipt = response.json()["receipt"]
    assert receipt == {**payload, "id": ready["id"], "revision": 0, "state": "ready", "policy_stale": True}
    marker = client.get(archive_path)
    assert marker.status_code == 200 and marker.headers.get("cache-control") == "no-store", marker.text
    assert marker.json() == {"ok": True, "archive": {"id": ready["id"], "workflow": "feature",
                                                     "state": "ready", "action": "archive"}}
    assert not tool("get", run_id=ready["id"])["ok"]
    assert client.get(detail_path).status_code == 404
    archived = overview(1)
    assert archived["runs"] == []
    archive_event, *prior_events = archived["events"]
    assert archive_event["kind"] == "workflow" and archive_event["detail"] == {
        "id": ready["id"], "workflow": "feature", "state": "ready", "action": "archive",
    }
    assert prior_events == historical["events"]
    for _ in range(51):
        new_run = tool("create", workflow="feature", artifact=ready["artifact"])
        assert new_run["ok"] and new_run["id"] != ready["id"]
    busy = overview(1)
    assert len(busy["events"]) == 50 and all(event["detail"].get("id") != ready["id"] for event in busy["events"])
    retained_response = client.get(f"{PREFIX}/activity", params={"run_id": ready["id"]})
    assert retained_response.status_code == 200 and retained_response.headers.get("cache-control") == "no-store"
    retained = retained_response.json()
    assert retained == {"ok": True, "run_id": ready["id"], "next_before": None, "events": [
        event for event in archived["events"] if event["kind"] == "workflow" and event["detail"]["id"] == ready["id"]
    ]}
    return {"approved": approved, "historical": historical, "archived": archived,
            "approved_detail": approved_detail, "archive_receipt": receipt,
            "archive_detail": archive_detail.json(), "archive_marker": marker.json(),
            "busy": busy, "retained": retained,
            "policy_rehearsal": {"request": preview_request, "preview": preview, "saved": saved.json(),
                                 "readback": readback.json(), "activity": before_stale_start}}


def _native_owner_fixture(app, home):
    from gateway.runtime_bootstrap import TicketStore
    from gateway.session_authorities import SessionAuthorities
    from hermes_cli import web_server
    from hermes_cli.dashboard_auth.native_http import HEADER

    profile = str(home)
    instance_id = uuid4().hex
    store = TicketStore(instance_id, frozenset({profile}))
    authorities = SessionAuthorities(home)
    authorities.add(home, SimpleNamespace(profile_id=profile, instance_id=instance_id))
    app.state.gateway_runner = SimpleNamespace(
        _draining=False, session_authorities=authorities, session_ticket_store=store,
        session_runtime_descriptor={"state": "ready", "instance_id": instance_id,
                                    "served_profiles": [{"profile_id": profile, "home": profile}]},
    )

    @app.middleware("http")
    async def local_scope(request, call_next):
        # TestClient is in-process; give the real Hermes middleware a loopback peer fixture.
        request.scope["hermes.gateway_socket_peer"] = ("127.0.0.1", 0)
        return await web_server._token_auth_seam(request, call_next)

    def headers():
        return {HEADER: store.mint(profile_id=profile, subject="workflow-fixture", purpose="native-http")}

    return headers


def _session_completion(tool, client, headers):
    artifact = sha256(b"Orchestra routine session artifact\n").hexdigest()
    run = tool("create", workflow="feature", artifact=artifact)
    run_id = run["id"]
    for action in ("start", "submit", "complete"):
        run = tool(action, run_id=run_id, version=run["version"])
        assert run["ok"], run
    assert run["state"] == "complete" and run["artifact"] == artifact
    assert run["evidence"]["approval"] is None
    assert all(cell == {"outcome": "not_verified", "actor": None} for cell in run["evidence"]["checks"].values())
    response = client.get(f"{PREFIX}/workflow-runs/{run_id}", headers=headers)
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["operator_writes"] is False
    assert detail["run"] == {key: value for key, value in run.items() if key != "ok"} | {
        "allowed_actions": ["archive"], "policy_stale": False,
    }
    assert detail["history"]["entries"][0]["action"] == "complete"
    return detail


def _exercise(home):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from hermes_cli import web_server
    from hermes_cli.plugin_command_dispatch import invoke_plugin_command
    from hermes_cli.web_server_dashboard import _mount_one_plugin_api
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    from tools.registry import registry

    discover_plugins()
    manager = get_plugin_manager()
    operator = _operator_cli(manager)
    handler = manager._plugin_commands["orchestra"]["handler"]
    for session in (OWNER, OTHER):
        fresh = invoke_plugin_command(handler, "status", session_id=session)
        assert "Session orchestration: off" in fresh and "Session routing: on" in fresh, fresh
        assert "Judge gates: on" in fresh, fresh
        enabled = invoke_plugin_command(handler, "on", session_id=session)
        assert "Session orchestration: on" in enabled and "Session routing: on" in enabled, enabled
        routing_off = invoke_plugin_command(handler, "routing off", session_id=session)
        assert "Session orchestration: on" in routing_off and "Session routing: off" in routing_off, routing_off

    def tool(action, session=OWNER, **fields):
        return json.loads(registry.dispatch("orchestra_workflow", {"action": action, **fields}, session_id=session))

    app = FastAPI()
    panel = {"_api_file": "plugin_api.py", "_dir": str(home / "plugins/orchestra/dashboard"),
             "source": "user", "name": "orchestra"}
    assert _mount_one_plugin_api(app, panel, {"orchestra"}, set())
    owner_headers = _native_owner_fixture(app, home)
    session = uuid4().hex
    headers = {web_server._SESSION_HEADER_NAME: session}
    with patch.object(web_server, "_SESSION_TOKEN", session), TestClient(app) as client:
        snapshots = {"session_completion": _session_completion(tool, client, headers)}
        routine = snapshots["session_completion"]["run"]
        assert operator("archive", routine["id"], "--version", routine["version"])["state"] == "complete"
        ready, details = _approval(tool, operator, home, client, headers, owner_headers)
        snapshots.update(_snapshots(client, headers, tool, operator, ready, owner_headers))
        snapshots.update(details)
    preview = subprocess.run([sys.executable, "-B", str(ROOT / "examples/local_workflow.py"), "feature", "--preview-json"],
                             cwd=ROOT, capture_output=True, encoding="utf-8", timeout=45, check=True)
    snapshots["local_receipt_preview"] = json.loads(preview.stdout)
    _render_timeline(home, home / "plugins/orchestra/desktop/plugin.js", snapshots, scenario="workflow")
    print(json.dumps({"workflow": "feature", "artifact_sha256": ready["artifact"],
                      "operator_checks": list(CHECKS), "dashboard_check": CHECKS[-1], "dashboard_approval": ready["evidence"]["approval"]["decision"],
                      "approval_policy_revision": ready["revision"],
                      "current_policy_revision": snapshots["archived"]["revision"],
                      "wrong_artifact_refused": True, "stale_progress_refused": True, "revised_evidence_reset": True,
                      "session_completion": "host tool, exact authenticated readback, zero approvals or verified checks",
                      "run_history": "ordered and artifact-bound", "revision_comparison": "observed reset rendered", "handoff": "rendered export matches authenticated snapshot", "archived": True, "dashboard_archive": "matched receipt, audit marker, and absent run", "routing_enabled": False, "surface": "host + React, not native Electron"}),
          flush=True)
    print("PASS host-policy-preview-save-activity (authenticated disposable host + React; no route admitted)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if (not __debug__ or os.environ.get("ORCHESTRA_HOST_SMOKE") != "1"
            or Path(os.environ.get("HERMES_HOME", "")).resolve() != Path(tempfile.gettempdir()).resolve()):
        parser.error("Use scripts/verify.py --host-source CHECKOUT --workflow-lifecycle to isolate the fixture.")
    # The outer verifier removes the home only after this process releases Windows handles.
    home = Path(tempfile.mkdtemp(prefix="orchestra-workflow-")).resolve()
    os.environ["HERMES_HOME"] = str(home)
    copy_runtime_fixture(home)
    (home / "config.yaml").write_text("plugins:\n  enabled: [orchestra]\n  isolation: in_process\n"
                                      "delegation:\n  backend: default\n", encoding="utf-8")
    os.chdir(home)
    _exercise(home)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())