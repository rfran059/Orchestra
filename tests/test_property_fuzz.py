"""Deterministic property/fuzz checks for policy, admission, and workflow invariants."""

import random
import tempfile
import unittest
from pathlib import Path

from engine import workflow
from engine.policy import EFFORTS, PolicyError, parse_policy
from engine.state import Refused, State
from engine.workflow_store import WorkflowStore

ALIAS_NAMES = ("a", "b", "c", "d", "custom", "qwen4")
PROVIDERS = ("p", "custom:local", "Acme_Co", "org.provider-1")
MODELS = ("m", "org/model", "qwen:latest", "org/model:+@-x")
EFFORTS = (None, *EFFORTS)


def make_policy(rng):
    names = rng.sample(ALIAS_NAMES, rng.randint(0, len(ALIAS_NAMES)))
    aliases = {}
    identities = set()
    for name in names:
        for _ in range(10):
            provider = rng.choice(PROVIDERS)
            model = rng.choice(MODELS)
            identity = (provider.casefold(), model)
            if identity not in identities:
                identities.add(identity)
                break
        else:
            continue
        aliases[name] = {
            "provider": provider, "model": model, "vision": rng.choice((True, False)),
            "context_tokens": rng.choice((1_024, 32_768, 262_144, 10_000_000)),
            "reasoning_effort": rng.choice(EFFORTS), "enabled": rng.choice((True, False)),
            "availability": rng.choice(("configured", "manual")),
            "request_limit": rng.choice((0, 1, 2, 7, 1_000_000)),
            "window_seconds": rng.choice((60, 300, 86_400, 2_678_400)),
        }
    roles = {}
    if names:
        for role in ("scout", "coder", "thinker", "specialist", "reviewer"):
            if rng.random() < 0.7:
                count = rng.randint(1, min(4, len(names)))
                roles[role] = rng.sample(names, count)
    return {"enabled": rng.choice((True, False)), "max_parallel": rng.choice((1, 4, 12)),
            "max_brief_bytes": rng.choice((1_024, 12_000, 64_000)), "aliases": aliases, "roles": roles}


class PropertyFuzzTests(unittest.TestCase):
    def test_random_valid_policies_round_trip_and_single_mutations_fail_closed(self):
        rng = random.Random(20261219)
        for index in range(120):
            raw = make_policy(rng)
            with self.subTest(index=index):
                parsed = parse_policy(raw)
                self.assertEqual(raw, parsed)
                self.assertEqual(parsed, parse_policy(parsed))
                mut = dict(parsed)
                key = rng.choice(("unknown", "max_parallel", "max_brief_bytes", "enabled", "aliases", "roles"))
                if key == "unknown":
                    mut["unknown"] = True
                    with self.assertRaises(PolicyError):
                        parse_policy(mut)
                elif key == "max_parallel":
                    mut[key] = rng.choice((0, 13, True, "4", 2_000))
                    with self.assertRaises(PolicyError):
                        parse_policy(mut)
                elif key == "max_brief_bytes":
                    mut[key] = rng.choice((1_023, 64_001, False, "12000"))
                    with self.assertRaises(PolicyError):
                        parse_policy(mut)
                elif key == "enabled":
                    mut[key] = rng.choice((1, 0, "true", None))
                    with self.assertRaises(PolicyError):
                        parse_policy(mut)
                elif key == "aliases":
                    mut[key] = rng.choice(([], None, "aliases"))
                    with self.assertRaises(PolicyError):
                        parse_policy(mut)
                else:
                    mut[key] = rng.choice(([], None, "roles", {"worker": ["a"]}))
                    with self.assertRaises(PolicyError):
                        parse_policy(mut)

    def test_admission_accounting_tracks_exactly_successful_attempts(self):
        rng = random.Random(987654)
        with tempfile.TemporaryDirectory() as tmp:
            clock = [100_000]
            state = State(Path(tmp) / "state.sqlite3", clock=lambda: clock[0])
            raw = {
                "enabled": True, "max_parallel": 6, "max_brief_bytes": 12_000,
                "aliases": {
                    "alpha": {"provider": "p", "model": "m/a", "vision": True, "context_tokens": 262_144,
                              "enabled": True, "availability": "configured", "request_limit": 3, "window_seconds": 100},
                    "beta": {"provider": "p", "model": "m/b", "vision": True, "context_tokens": 32_768,
                             "enabled": True, "availability": "configured", "request_limit": 2, "window_seconds": 60},
                    "gamma": {"provider": "p", "model": "m/c", "vision": False, "context_tokens": 1_024,
                              "enabled": True, "availability": "configured", "request_limit": 0, "window_seconds": 60},
                },
                "roles": {"scout": ["alpha", "beta", "gamma"], "coder": ["gamma", "alpha"]},
            }
            state.save_policy(0, raw)
            expected_used = {"alpha": 0, "beta": 0, "gamma": 0}
            for step in range(90):
                clock[0] += rng.choice((0, 1, 5, 30, 61))
                task = {
                    "agent_role": rng.choice(("scout", "coder")),
                    "goal": rng.choice(("x", "Read a file", "y" * 500, "z" * 1200)),
                    "index": rng.choice((0, 5, 6)),
                    "vision_required": rng.choice((True, False)),
                }
                if rng.random() < 0.3:
                    task["alias"] = rng.choice(("alpha", "beta", "gamma"))
                if rng.random() < 0.15:
                    task["min_context_tokens"] = 50_000
                before = {row["alias"]: row["used"] for row in state.overview()["active"]}
                try:
                    chosen = state.admit(task)["alias"]
                except Refused:
                    after = {row["alias"]: row["used"] for row in state.overview()["active"]}
                    self.assertEqual(before, after, f"refusal charged usage at step {step}")
                else:
                    expected_used[chosen] += 1
                    after = {row["alias"]: row["used"] for row in state.overview()["active"]}
                    self.assertEqual(before[chosen] + 1, after[chosen], f"success missing at step {step}")
                    self.assertEqual({k: v for k, v in before.items() if k != chosen},
                                     {k: v for k, v in after.items() if k != chosen})
            overview = state.overview()
            self.assertLessEqual(sum(row["used"] for row in overview["active"]), 90)
            self.assertEqual(overview["policy"], parse_policy(raw))

    def test_random_workflow_action_sequences_keep_runs_valid_and_owned(self):
        rng = random.Random(424242)
        actions = ("start", "submit", "request_review", "block", "resume", "revise",
                   "record_check", "approve")
        with tempfile.TemporaryDirectory() as tmp:
            state = State(Path(tmp) / "state.sqlite3", clock=lambda: 1000)
            state.save_policy(0, {"enabled": True, "aliases": {"r": {"provider": "p", "model": "m"}}})
            store = WorkflowStore(state)
            for sequence in range(18):
                name = workflow.catalog()[sequence % len(workflow.catalog())]["id"]
                checks = next(item["checks"] for item in workflow.catalog() if item["id"] == name)
                digest = ("%064x" % rng.getrandbits(256))
                run = store.begin("session-a", name, digest)
                for step in range(rng.randint(5, 18)):
                    current = store.get(run["id"], owner="session-a")
                    action = rng.choice(actions)
                    version = current["version"]
                    try:
                        if action in ("record_check", "approve"):
                            outcome = rng.choice(workflow.OUTCOMES)
                            check = rng.choice(checks)
                            artifact = rng.choice((digest, "0" * 64))
                            updated = store.operator_step(run["id"], version, action, artifact=artifact,
                                                          check=check, outcome=outcome)
                        else:
                            artifact = rng.choice((None, digest, ("%064x" % rng.getrandbits(256))))
                            updated = store.agent_step("session-a", run["id"], version, action,
                                                       artifact=artifact)
                    except ValueError:
                        unchanged = store.get(run["id"], owner="session-a")
                        self.assertEqual(version, unchanged["version"], f"seq {sequence} step {step}")
                        self.assertEqual(current["state"], unchanged["state"])
                        self.assertEqual(current["evidence"], unchanged["evidence"])
                    else:
                        validated = workflow.validate_run({k: v for k, v in updated.items()
                                                           if k not in ("id", "version", "policy_stale")})
                        self.assertEqual(validated, {k: v for k, v in updated.items()
                                                     if k not in ("id", "version", "policy_stale")})
                        self.assertIn(updated["state"], workflow.STATES)
                        self.assertEqual(version + 1, updated["version"])
                        self.assertEqual(run["id"], updated["id"])
                        self.assertTrue(set(updated["evidence"]["checks"]) <= set(checks))
                        if updated["evidence"]["approval"] is not None:
                            self.assertEqual("ready", updated["state"])
                            self.assertEqual("operator", updated["evidence"]["approval"]["actor"])
                final = store.get(run["id"], owner="session-a")
                self.assertIn(final["state"], workflow.STATES)
                self.assertLessEqual(len(final["evidence"]["checks"]), len(checks))


if __name__ == "__main__":
    unittest.main()
