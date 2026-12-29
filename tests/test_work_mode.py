"""Trusted scout work modes on the bound-start overlay."""

from contextlib import closing
import importlib
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from engine.major_plan import MajorPlans
from engine.projects import ProjectsDirectory
from engine.state import State

_SCOPE = {"_orchestra_session_id": "chat"}
_BINDING = ("custom:fixture", "Exact-Model", "chat_completions")
_PROOF = [*_BINDING, "orchestra-provider-guard-distinct-models-v1"]


def identify(selector):
    return {"status": "named", "selector": selector} if selector == _BINDING[0] else None


class WorkModeTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = tmp / "profile"
        self.profile.mkdir()
        self.path = self.profile / "plugin-data" / "orchestra" / "state.sqlite3"
        self.path.parent.mkdir(parents=True)
        self.projects = tmp / "projects"
        self.projects.mkdir()
        self.host = self._load_host()
        # The portable seam has no Hermes host package; mock capability explicitly.
        self.capability = patch.object(self.host, "_worker_authority_supported", return_value=True)
        self.capability.start()
        self.addCleanup(self.capability.stop)
        self.enterContext(patch.object(self.host, "_worker_no_tools_supported", return_value=True, create=True))
        self.store = State(self.path, clock=lambda: 20_000_000)
        self.store.upgrade_admission_storage()
        self.store.upgrade_bound_start_storage()
        self.store.session_controls.set("chat", "orchestration", True)
        self.store.session_controls.set("chat", "routing", True)
        self.store.session_controls.set("chat", "gates", False)
        self.policy = {
            "enabled": True,
            "roles": {"scout": ["primary"]},
            "aliases": {"primary": {"provider": _BINDING[0], "model": _BINDING[1], "request_limit": 5}},
        }
        self.store.save_policy(0, self.policy, identify=identify)

    def _load_host(self, *, supported=True):
        agent = types.ModuleType("agent")
        agent.__path__ = []
        subagents = types.ModuleType("agent.subagents")
        subagents.__path__ = []
        delegation = types.ModuleType("agent.delegation_provider")
        delegation.DelegationProvider = type("DelegationProvider", (), {})
        delegation.DelegationRouteError = type("DelegationRouteError", (Exception,), {})
        authority = types.ModuleType("agent.subagents.worker_authority")
        authority.WORKER_AUTHORITY_V1 = supported
        constants = types.ModuleType("hermes_constants")
        constants.get_hermes_home = lambda: self.profile
        constants.mkdir_under_hermes_home = lambda *args: None
        stubs = {"agent": agent, "agent.subagents": subagents, "agent.delegation_provider": delegation,
                 "agent.subagents.worker_authority": authority, "hermes_constants": constants}
        with patch.dict(sys.modules, stubs):
            sys.modules.pop("engine.host", None)
            try:
                return importlib.import_module("engine.host")
            finally:
                sys.modules.pop("engine.host", None)

    def provider(self, store=None):
        return self.host.OrchestraProvider(self.store if store is None else store)

    def used(self, store=None, lookup=identify):
        store = self.store if store is None else store
        return store.overview(identify=lookup)["active"][0]["used"]

    def receipts(self, store=None):
        store = self.store if store is None else store
        with closing(sqlite3.connect(store.path)) as conn:
            return conn.execute("SELECT count(*) FROM bound_start_receipts").fetchone()[0]

    def prepare_project(self):
        ProjectsDirectory(self.store).save(str(self.projects))
        plans = MajorPlans(self.store)
        plans.begin("chat")
        plan = plans.draft("chat", "Scout an approved project.\nVerify with fixtures.", project_name="Scout Project")
        plans.approve("chat", plan["version"])
        return Path(plans.scaffold("chat", plan["version"])["directory"])

    def test_task_parameters_append_work_mode_after_existing_fields(self):
        provider = self.provider()
        before = self.path.read_bytes()
        schema = provider.task_parameters({})
        self.assertEqual(["alias", "min_context_tokens", "vision_required", "work_mode"], list(schema))
        choice = schema["work_mode"]
        self.assertEqual(("string", ["web_scout", "repo_scout"]), (choice["type"], choice["enum"]))
        self.assertNotIn("implementation", choice["description"])
        for absent in ("execution_profile", "execution_root", "execution_authorized"):
            self.assertNotIn(absent, schema)
        self.assertEqual(before, self.path.read_bytes())
        with patch.object(self.host, "_worker_authority_supported", return_value=False):
            self.assertEqual(["alias", "min_context_tokens", "vision_required"],
                             list(provider.task_parameters({})))

    def test_missing_work_mode_defaults_to_text_only_and_commits_once(self):
        provider = self.provider()
        task = {**_SCOPE, "goal": "Compare supplied excerpts"}
        proposal = provider.propose_bound_start(task, identify)
        self.assertEqual("no_tools", proposal["execution_profile"])
        self.assertNotIn("execution_root", proposal)
        self.assertTrue(callable(type(provider).worker_authority_v1))
        attempt = "e" * 32
        for invalid in ({**proposal, "execution_root": None},
                        {k: v for k, v in proposal.items() if k != "execution_profile"}):
            with self.assertRaises(self.host.DelegationRouteError):
                provider.commit_bound_start({**invalid, **_SCOPE}, attempt, list(_BINDING))
        self.assertEqual(0, self.used())
        self.assertTrue(provider.commit_bound_start({**proposal, **_SCOPE}, attempt, list(_BINDING))["newly_recorded"])
        self.assertFalse(provider.read_bound_start_receipt(proposal, attempt, list(_BINDING))["newly_recorded"])
        self.assertEqual(1, self.used())

    def test_authority_host_without_text_only_profile_refuses_default(self):
        with patch.object(self.host, "_worker_no_tools_supported", return_value=False):
            with self.assertRaisesRegex(self.host.DelegationRouteError, "text-only"):
                self.provider().propose_bound_start({**_SCOPE, "goal": "Compare supplied excerpts"}, identify)
        self.assertEqual(0, self.used())

    def test_pre_authority_host_keeps_unscoped_legacy_proposal_shape(self):
        with patch.object(self.host, "_worker_authority_supported", return_value=False):
            proposal = self.provider().propose_bound_start({**_SCOPE, "goal": "Legacy task"}, identify)
            self.assertEqual({"revision", "role", "alias", "selector", "model", "reasoning_effort"}, set(proposal))

    def test_web_scout_maps_and_round_trips_commit_and_receipt_once(self):
        provider = self.provider()
        proposal = provider.propose_bound_start(
            {**_SCOPE, "goal": "Research public sources", "work_mode": "web_scout"}, identify)
        self.assertEqual("web", proposal["execution_profile"])
        self.assertNotIn("execution_root", proposal)
        attempt = "a" * 32
        receipt = provider.commit_bound_start({**proposal, **_SCOPE}, attempt, list(_BINDING))
        self.assertTrue(receipt["newly_recorded"])
        self.assertEqual(1, self.used())
        replay = provider.commit_bound_start({**proposal, **_SCOPE}, attempt, list(_BINDING))
        self.assertEqual((attempt, False), (replay["attempt_id"], replay["newly_recorded"]))
        read = provider.read_bound_start_receipt(proposal, attempt, list(_BINDING))
        self.assertEqual((attempt, False), (read["attempt_id"], read["newly_recorded"]))
        self.assertEqual(1, self.used())
        self.assertEqual(1, self.receipts())

    def test_repo_scout_uses_approved_scaffolded_project_root(self):
        root = self.prepare_project()
        provider = self.provider()
        proposal = provider.propose_bound_start(
            {**_SCOPE, "goal": "Inspect the approved project", "work_mode": "repo_scout"}, identify)
        self.assertEqual("repo_read", proposal["execution_profile"])
        self.assertEqual(root.resolve(), Path(proposal["execution_root"]).resolve())
        attempt = "b" * 32
        self.assertTrue(provider.commit_bound_start({**proposal, **_SCOPE}, attempt, list(_BINDING))["newly_recorded"])
        self.assertEqual(1, self.used())
        read = provider.read_bound_start_receipt(proposal, attempt, list(_BINDING))
        self.assertEqual((attempt, False), (read["attempt_id"], read["newly_recorded"]))
        self.assertEqual(1, self.used())

    def test_repo_scout_refuses_missing_approved_or_scaffolded_project_before_debit(self):
        ProjectsDirectory(self.store).save(str(self.projects))
        plans = MajorPlans(self.store)
        plans.begin("chat")
        plan = plans.draft("chat", "Scout an approved project.\nVerify with fixtures.", project_name="Scout Project")
        provider = self.provider()
        with self.assertRaises(self.host.DelegationRouteError):
            provider.propose_bound_start({**_SCOPE, "goal": "Inspect", "work_mode": "repo_scout"}, identify)
        plans.approve("chat", plan["version"])
        with self.assertRaises(self.host.DelegationRouteError):
            provider.propose_bound_start({**_SCOPE, "goal": "Inspect", "work_mode": "repo_scout"}, identify)
        self.assertEqual(0, self.used())
        self.assertEqual(0, self.receipts())
        self.assertEqual([], self.store.route_activity(kind="route_admitted")[0])
        root = Path(plans.scaffold("chat", plan["version"])["directory"])
        self.assertEqual(root.resolve(), Path(provider.propose_bound_start(
            {**_SCOPE, "goal": "Inspect", "work_mode": "repo_scout"}, identify)["execution_root"]).resolve())
        plans.finish("chat", plan["version"])
        with self.assertRaises(self.host.DelegationRouteError):
            provider.propose_bound_start({**_SCOPE, "goal": "Inspect", "work_mode": "repo_scout"}, identify)
        self.assertEqual(0, self.used())

    def test_repo_scout_refuses_symlinked_or_profile_project_root(self):
        root = self.prepare_project()
        provider = self.provider()
        with closing(sqlite3.connect(self.store.session_controls.path)) as conn:
            conn.execute("UPDATE major_project SET directory=? WHERE session_id='chat'", (str(self.profile),))
            conn.commit()
        with self.assertRaises(self.host.DelegationRouteError):
            provider.propose_bound_start({**_SCOPE, "goal": "Inspect", "work_mode": "repo_scout"}, identify)
        outside = self.projects.parent / "outside"
        outside.mkdir()
        link = root.parent / "linked"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            with closing(sqlite3.connect(self.store.session_controls.path)) as conn:
                conn.execute("UPDATE major_project SET directory=? WHERE session_id='chat'", (str(link),))
                conn.commit()
            with self.assertRaises(self.host.DelegationRouteError):
                provider.propose_bound_start({**_SCOPE, "goal": "Inspect", "work_mode": "repo_scout"}, identify)
        self.assertEqual(0, self.used())
        self.assertEqual(0, self.receipts())

    def test_unknown_or_unsupported_work_mode_refuses_without_debit(self):
        provider = self.provider()
        for mode in ("implementation", "shell_admin", "repo", True, None, ""):
            with self.subTest(mode=mode):
                with self.assertRaises(self.host.DelegationRouteError):
                    provider.propose_bound_start({**_SCOPE, "goal": "Inspect", "work_mode": mode}, identify)
        with patch.object(self.host, "_worker_authority_supported", return_value=False):
            with self.assertRaisesRegex(self.host.DelegationRouteError, "does not support worker work modes"):
                provider.propose_bound_start({**_SCOPE, "goal": "Research", "work_mode": "web_scout"}, identify)
        self.assertEqual(0, self.used())
        self.assertEqual(0, self.receipts())
        self.assertEqual([], self.store.route_activity(kind="route_admitted")[0])
        proposal = provider.propose_bound_start(
            {**_SCOPE, "goal": "Research", "work_mode": "web_scout"}, identify)
        with patch.object(self.host, "_worker_authority_supported", return_value=False):
            with self.assertRaisesRegex(self.host.DelegationRouteError, "does not support worker work modes"):
                provider.commit_bound_start({**proposal, **_SCOPE}, "d" * 32, list(_BINDING))
            with self.assertRaisesRegex(self.host.DelegationRouteError, "does not support worker work modes"):
                provider.read_bound_start_receipt(proposal, "d" * 32, list(_BINDING))
        self.assertEqual(0, self.used())
        self.assertEqual(0, self.receipts())

    def test_scoped_optional_fields_are_validated_before_commit_or_receipt(self):
        provider = self.provider()
        proposal = provider.propose_bound_start(
            {**_SCOPE, "goal": "Research", "work_mode": "web_scout"}, identify)
        malformed = [
            {**proposal, "execution_root": str(self.projects)},
            {**proposal, "execution_profile": "implementation"},
            {**{key: value for key, value in proposal.items() if key != "execution_profile"},
             "execution_root": str(self.projects)},
            {**{key: value for key, value in proposal.items() if key != "execution_profile"}, "execution_profile": None},
            {**proposal, "execution_profile": "repo_read"},
            {**proposal, "execution_profile": "repo_read", "execution_root": "  "},
            {**proposal, "execution_profile": "repo_read", "execution_root": str(self.projects) + "\x00"},
        ]
        for index, document in enumerate(malformed):
            attempt = f"{index:032x}"
            with self.subTest(index=index):
                with self.assertRaises(self.host.DelegationRouteError):
                    provider.commit_bound_start({**document, **_SCOPE}, attempt, list(_BINDING))
                with self.assertRaises(self.host.DelegationRouteError):
                    provider.read_bound_start_receipt(document, attempt, list(_BINDING))
        self.assertEqual(0, self.used())
        self.assertEqual(0, self.receipts())

    def test_work_mode_preserves_parallel_and_provider_guard(self):
        store = State(self.path.with_name("guarded.sqlite3"), clock=lambda: 20_000_000,
                      parallel_slots=True, provider_guard=True)
        store.upgrade_admission_storage()
        store.upgrade_bound_start_storage()
        store.upgrade_bound_outcome_storage()
        store.save_policy(0, {
            "enabled": True,
            "aliases": {"local": {"provider": _BINDING[0], "model": _BINDING[1], "parallel": 5}},
            "provider_guard": {"provider": _BINDING[0], "limit_enabled": True},
        }, identify=identify)
        store.session_controls.set("chat", "orchestration", True)
        store.session_controls.set("chat", "routing", True)
        provider = self.provider(store)
        proposal = provider.propose_bound_start(
            {**_SCOPE, "goal": "Research", "alias": "local", "work_mode": "web_scout"}, identify)
        self.assertEqual(5, proposal["parallel"])
        self.assertEqual({"check_availability": False, "limit": 1}, proposal["provider_guard"])
        self.assertEqual("web", proposal["execution_profile"])
        attempt = "c" * 32
        with self.assertRaises(self.host.DelegationRouteError):
            provider.commit_bound_start({**proposal, **_SCOPE}, attempt, list(_BINDING))
        self.assertIsNone(provider.read_bound_start_receipt(proposal, attempt, list(_BINDING)))
        self.assertEqual(0, self.used(store))
        receipt = provider.commit_bound_start_observed_v1({**proposal, **_SCOPE}, attempt, list(_PROOF))
        self.assertTrue(receipt["newly_recorded"])
        self.assertEqual(1, self.used(store))
        read = provider.read_bound_start_receipt(proposal, attempt, list(_BINDING))
        self.assertEqual((attempt, False), (read["attempt_id"], read["newly_recorded"]))

    def test_direct_route_maps_work_mode_and_refuses_unsupported_host(self):
        path = self.path.with_name("direct.sqlite3")
        store = State(path, clock=lambda: 20_000_000)
        store.upgrade_admission_storage()
        store.save_policy(0, self.policy, identify=identify)
        store.session_controls.set("chat", "orchestration", True)
        store.session_controls.set("chat", "routing", True)
        provider = self.provider(store)
        route = provider.route_task_with_named_provider_lookup(
            {**_SCOPE, "goal": "Research", "work_mode": "web_scout"}, identify)
        self.assertEqual("web", route["execution_profile"])
        self.assertNotIn("execution_root", route)
        self.assertEqual(1, self.used(store))
        with patch.object(self.host, "_worker_authority_supported", return_value=False):
            with self.assertRaisesRegex(self.host.DelegationRouteError, "does not support worker work modes"):
                provider.route_task_with_named_provider_lookup(
                    {**_SCOPE, "goal": "Research", "work_mode": "web_scout"}, identify)
        self.assertEqual(1, self.used(store))
