import multiprocessing
import tempfile
import unittest
from pathlib import Path

from engine.policy import PolicyError, parse_policy
from engine.state import Conflict, Refused, State


def route_policy():
    return {
        "enabled": True,
        "aliases": {
            "draft": {"provider": "custom:local", "model": "acme/small", "request_limit": 1},
            "visual": {"provider": "hosted", "model": "acme/vision", "vision": True},
        },
        "roles": {"scout": ["draft", "visual"]},
    }


def admit_once(path, results):
    try:
        results.put(State(path).admit({"agent_role": "scout", "goal": "Inspect"})["alias"])
    except Refused:
        results.put("refused")


class PolicyTests(unittest.TestCase):
    def test_rejects_non_boolean_and_unknown_keys(self):
        for policy in ({"enabled": "false"}, {"max_parallel": True}, {"fallback": []}):
            with self.subTest(policy=policy), self.assertRaises(PolicyError):
                parse_policy(policy)

    def test_rejects_undeclared_duplicate_and_too_long_chain(self):
        for routes in (["missing"], ["draft", "draft"], ["draft"] * 5):
            policy = route_policy()
            policy["roles"]["scout"] = routes
            with self.subTest(routes=routes), self.assertRaises(PolicyError):
                parse_policy(policy)

    def test_rejects_url_and_credential_fields(self):
        for field, value in (("provider", "https://example.com"), ("api_key", "example")):
            policy = route_policy()
            policy["aliases"]["draft"][field] = value
            with self.subTest(field=field), self.assertRaises(PolicyError):
                parse_policy(policy)


class StateTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "orchestra.sqlite3"
        self.state = State(self.path)

    def test_unconfigured_fails_closed(self):
        with self.assertRaises(Refused):
            self.state.admit({"goal": "Inspect"})
        self.assertEqual(0, self.state.get_policy()[0])

    def test_malformed_briefs_are_refused_not_crashed(self):
        policy = route_policy()
        self.state.save_policy(0, policy)
        for brief in (None, [], "goal", {"goal": ""}, {"goal": "   "}, {"goal": "Inspect", "vision_required": "yes"},
                      {"goal": "Inspect", "alias": 7}, {"goal": "Inspect", "agent_role": "coding-role"},
                      {"goal": "Inspect", "min_context_tokens": True}):
            with self.subTest(brief=brief), self.assertRaises(PolicyError):
                self.state.admit(brief)
        self.assertEqual([], [event for event in self.state.overview()["events"] if event["kind"].startswith("route_")])

    def test_stale_operator_write_does_not_overwrite(self):
        self.state.save_policy(0, route_policy())
        with self.assertRaises(Conflict):
            State(self.path).save_policy(0, {})
        self.assertTrue(self.state.get_policy()[1]["enabled"])

    def test_cap_reroute_uses_configured_chain_only(self):
        self.state.save_policy(0, route_policy())
        brief = {"agent_role": "scout", "goal": "Inspect"}
        self.assertEqual("draft", self.state.admit(brief)["alias"])
        self.assertEqual("visual", self.state.admit(brief)["alias"])
        with self.assertRaises(Refused):
            self.state.admit({**brief, "alias": "draft"})
        with self.assertRaises(Refused):
            self.state.admit({**brief, "agent_role": "coder"})

    def test_vision_and_context_are_checked_before_reservation(self):
        self.state.save_policy(0, route_policy())
        brief = {"agent_role": "scout", "goal": "Inspect"}
        self.assertEqual("visual", self.state.admit({**brief, "vision_required": True})["alias"])
        with self.assertRaises(Refused):
            self.state.admit({**brief, "context": "😀" * 3500})
        self.assertEqual("draft", self.state.admit(brief)["alias"])

    def test_manual_route_and_batch_ceiling_do_not_admit(self):
        policy = route_policy()
        policy["max_parallel"] = 1
        policy["aliases"]["draft"]["availability"] = "manual"
        self.state.save_policy(0, policy)
        brief = {"agent_role": "scout", "goal": "Inspect"}
        self.assertEqual("visual", self.state.admit(brief)["alias"])
        with self.assertRaises(Refused):
            self.state.admit({**brief, "index": 1})

    def test_concurrent_processes_do_not_double_book(self):
        policy = route_policy()
        policy["roles"]["scout"] = ["draft"]
        self.state.save_policy(0, policy)
        context = multiprocessing.get_context("spawn")
        results = context.Queue()
        workers = [context.Process(target=admit_once, args=(self.path, results)) for _ in range(4)]
        for worker in workers:
            worker.start()
        try:
            observed = [results.get(timeout=10) for _ in workers]
            self.assertCountEqual(["draft", "refused", "refused", "refused"], observed)
        finally:
            for worker in workers:
                worker.join(10)
                if worker.is_alive():
                    worker.terminate()
                    worker.join()
                self.assertEqual(0, worker.exitcode)
            results.close()

    def test_audit_never_keeps_brief_and_tracks_admission(self):
        self.state.save_policy(0, route_policy())
        self.state.admit({"agent_role": "scout", "goal": "Sensitive source not for audit"})
        overview = self.state.overview()
        self.assertEqual("route_admitted", overview["events"][0]["kind"])
        self.assertNotIn("Sensitive source", repr(overview))


if __name__ == "__main__":
    unittest.main()
