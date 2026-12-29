"""Adversarial boundary and failure-path coverage for policy, state, and attachments."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import state as state_module
from engine.arguments import attachment_directive
from engine.policy import MAX_WINDOW, PolicyError, boolean, integer, object_fields, parse_policy
from engine.state import Brief, Conflict, Refused, State


def alias(provider="fixture", model="model", **fields):
    return {"provider": provider, "model": model, **fields}


def enabled_policy(**alias_fields):
    return {
        "enabled": True,
        "aliases": {"route": alias(**alias_fields)},
        "roles": {"scout": ["route"]},
    }


class PolicyHardeningTests(unittest.TestCase):
    def test_defaults_normalize_to_complete_shape(self):
        self.assertEqual(
            {"enabled": False, "max_parallel": 4, "max_brief_bytes": 12_000,
             "aliases": {}, "roles": {}},
            parse_policy({}),
        )
        alias_shape = parse_policy({"aliases": {"route": {"provider": "custom:local", "model": "org/model:tag@1+cu/path"}}})
        self.assertEqual(
            {"provider": "custom:local", "model": "org/model:tag@1+cu/path", "vision": False,
             "context_tokens": 32_768, "reasoning_effort": None, "enabled": True,
             "availability": "configured", "request_limit": 0, "window_seconds": 86_400},
            alias_shape["aliases"]["route"],
        )

    def test_all_inclusive_bounds_are_accepted(self):
        for field, low, high in (
            ("max_parallel", 1, 12), ("max_brief_bytes", 1_024, 64_000),
        ):
            for value in (low, high):
                with self.subTest(field=field, value=value):
                    parse_policy({field: value})
        for field, low, high in (
            ("context_tokens", 1_024, 10_000_000), ("request_limit", 0, 1_000_000),
            ("window_seconds", 60, MAX_WINDOW),
        ):
            for value in (low, high):
                with self.subTest(field=field, value=value):
                    parsed = parse_policy(enabled_policy(**{field: value}))
                    self.assertEqual(value, parsed["aliases"]["route"][field])
        for effort in ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"):
            with self.subTest(effort=effort):
                parse_policy(enabled_policy(reasoning_effort=effort))
        parse_policy(enabled_policy(availability="manual", vision=True, enabled=False))

    def test_out_of_range_and_wrong_typed_fields_fail_closed(self):
        invalid = [
            (None,), ([],), ("policy",), (1,), ({1: 2},),
            ({"enabled": 1},), ({"enabled": "true"},),
            ({"max_parallel": 0},), ({"max_parallel": 13},), ({"max_parallel": 4.0},), ({"max_parallel": True},),
            ({"max_brief_bytes": 1_023},), ({"max_brief_bytes": 64_001},), ({"max_brief_bytes": False},),
            ({"aliases": []},), ({"aliases": None},), ({"roles": []},), ({"roles": None},),
            ({"aliases": {"route": {"provider": "p"}}},), ({"aliases": {"route": {"model": "m"}}},),
            ({"aliases": {"route": "x"}},), ({"aliases": {"route": None}},),
            ({"aliases": {"route": alias(extra=1)}},),
            ({"aliases": {"Route": alias()}},), ({"aliases": {"1route": alias()}},), ({"aliases": {"a" * 49: alias()}},),
            ({"aliases": {"route": alias(provider="")}},), ({"aliases": {"route": alias(provider="auto")}},),
            ({"aliases": {"route": alias(provider="AUTO")}},), ({"aliases": {"route": alias(provider="inherit")}},),
            ({"aliases": {"route": alias(provider="default")}},), ({"aliases": {"route": alias(provider="https://example.com")}},),
            ({"aliases": {"route": alias(provider="p" * 193)}},), ({"aliases": {"route": alias(model="")}},),
            ({"aliases": {"route": alias(model="auto")}},), ({"aliases": {"route": alias(model="Default")}},),
            ({"aliases": {"route": alias(model="/leading")}},), ({"aliases": {"route": alias(model="trailing/")}},),
            ({"aliases": {"route": alias(model="a" * 193)}},),
            ({"aliases": {"route": alias(vision="yes")}},), ({"aliases": {"route": alias(vision=1)}},),
            ({"aliases": {"route": alias(enabled=0)}},), ({"aliases": {"route": alias(context_tokens=1_023)}},),
            ({"aliases": {"route": alias(context_tokens=10_000_001)}},), ({"aliases": {"route": alias(context_tokens=True)}},),
            ({"aliases": {"route": alias(request_limit=-1)}},), ({"aliases": {"route": alias(request_limit=1_000_001)}},),
            ({"aliases": {"route": alias(window_seconds=59)}},), ({"aliases": {"route": alias(window_seconds=MAX_WINDOW + 1)}},),
            ({"aliases": {"route": alias(reasoning_effort="turbo")}},), ({"aliases": {"route": alias(reasoning_effort=3)}},),
            ({"aliases": {"route": alias(availability="auto")}},), ({"aliases": {"route": alias(availability=["configured"])}},),
        ]
        for (raw,) in invalid:
            with self.subTest(raw=raw), self.assertRaises(PolicyError):
                parse_policy(raw)

    def test_route_chains_and_alias_cardinality_bounds(self):
        base = enabled_policy()
        four = {f"a{i}": alias(provider="p", model=f"m{i}") for i in range(4)}
        parsed = parse_policy({"aliases": four, "roles": {"scout": list(reversed(list(four)))}})
        self.assertEqual(list(reversed(list(four))), parsed["roles"]["scout"])
        many = {f"a{i}": alias(provider="p", model=f"m{i}") for i in range(49)}
        with self.assertRaises(PolicyError):
            parse_policy({"aliases": many})
        for role, chain in (
            ("unknown", ["route"]), ("scout", []), ("scout", ["route"] * 5),
            ("scout", ["missing"]), ("scout", ["route", "route"]), ("scout", [1]), ("scout", "route"),
        ):
            raw = {**base, "roles": {role: chain}}
            with self.subTest(role=role, chain=chain), self.assertRaises(PolicyError):
                parse_policy(raw)

    def test_duplicate_provider_model_identity_is_rejected_case_insensitively_by_provider(self):
        raw = enabled_policy()
        raw["aliases"]["copy"] = alias(provider="FIXTURE", model="model")
        with self.assertRaises(PolicyError):
            parse_policy(raw)

    def test_uri_drive_and_credential_shaped_identifiers_are_refused(self):
        for field, value in (
            ("provider", "http://example"), ("provider", "C:/route"), ("provider", "/tmp/route"),
            ("model", "file://model"), ("model", "https://example.invalid/v1"), ("model", "sk-proj-abc"),
            ("model", "ghp_" + "a" * 20), ("model", "AKIA" + "A" * 16),
            ("model", "org/sk-proj-abc"), ("model", "skills/deep/ghp_" + "a" * 20),
            ("model", "C:/models/x"), ("model", "\\\\server\\model"),
        ):
            entry = {"provider": "custom", "model": "model", "context_tokens": 1024}
            entry[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(PolicyError):
                parse_policy({"aliases": {"route": entry}})
        parse_policy({"aliases": {"route": {"provider": "custom:local", "model": "qwen:latest"}}})
        parse_policy({"aliases": {"route": {"provider": "file:x", "model": "data:tag"}}})
        parse_policy({"aliases": {"route": {"provider": "openrouter", "model": "org/model:tag"}}})
        parse_policy({"aliases": {"route": {"provider": "p", "model": "org/task-model"}}})

    def test_policy_rejects_additional_credential_families(self):
        for prefix in ("sk_test_", "ghs_", "ghu_", "ghr_", "glpat-"):
            sample = prefix + "fixture"
            for field, aliases in (
                ("alias", {sample: {"provider": "p", "model": "m"}}),
                ("provider", {"route": {"provider": f"custom:{sample}", "model": "m"}}),
                ("model", {"route": {"provider": "p", "model": f"org/nested/{sample.upper()}"}}),
            ):
                with self.subTest(prefix=prefix, field=field):
                    with self.assertRaises(PolicyError) as raised:
                        parse_policy({"aliases": aliases})
                    self.assertNotIn(sample, str(raised.exception).casefold())

    def test_primitive_validators_refuse_bool_and_key_mismatch(self):
        self.assertIs(False, boolean(False, "flag"))
        self.assertEqual(3, integer(3, "n", 1, 4))
        self.assertEqual({"a": 1}, object_fields({"a": 1}, "obj", frozenset({"a"})))
        for raw in (1, 2, 5.0, "true", None):
            with self.subTest(raw=raw), self.assertRaises(PolicyError):
                boolean(raw, "flag")
        for raw in (True, False, 1.0, "1", None, 0, 5):
            with self.subTest(raw=raw), self.assertRaises(PolicyError):
                integer(raw, "n", 1, 4)
        with self.assertRaises(PolicyError):
            object_fields([], "obj", frozenset())


class StateHardeningTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "orchestra.sqlite3"
        self.time = 1000
        self.state = State(self.path, clock=lambda: self.time)

    def test_noop_save_does_not_increment_or_log_and_cas_bad_revisions_are_rejected(self):
        policy = parse_policy(enabled_policy(request_limit=2))
        self.assertEqual((1, policy), self.state.save_policy(0, policy))
        self.assertEqual((1, policy), self.state.save_policy(1, policy))
        self.assertEqual(1, self.state.get_policy()[0])
        self.assertEqual(1, len(self.state.overview()["events"]))
        self.assertEqual("policy_saved", self.state.overview()["events"][0]["kind"])
        for bad in (-1, 1.0, True, False, "1", 2**53):
            with self.subTest(expected=bad), self.assertRaises(PolicyError):
                self.state.save_policy(bad, policy)
        with self.assertRaises(PolicyError):
            self.state.save_policy(1, {"unknown": 1})
        with self.assertRaises(Conflict):
            State(self.path).save_policy(0, policy)
        self.assertEqual((1, policy), self.state.get_policy())

    def test_failed_admissions_record_reasons_without_storing_briefs_or_charging(self):
        cases = [
            ({"enabled": False, "max_parallel": 2}, {"goal": "Inspect"}, "policy_disabled"),
            ({**enabled_policy(), "max_parallel": 1}, {"goal": "Inspect", "index": 1}, "batch_limit"),
            ({**enabled_policy(), "max_brief_bytes": 1_024}, {"goal": "x" * 1_025}, "brief_limit"),
            (enabled_policy(), {"goal": "Inspect", "agent_role": "scout", "alias": "visual"}, "alias_not_in_role_chain"),
            ({**enabled_policy(), "max_parallel": 2}, {"goal": "Inspect", "agent_role": "coder"}, "no_eligible_route"),
            ({**enabled_policy(), "max_parallel": 3}, {"goal": "Inspect", "agent_role": "coder"}, "no_eligible_route"),
        ]
        for revision, (raw, task, reason) in enumerate(cases):
            with self.subTest(reason=reason):
                updated = self.state.save_policy(revision, raw)
                self.assertEqual(revision + 1, updated[0])
                with self.assertRaises(Refused) as caught:
                    self.state.admit(task)
                self.assertIn(reason, str(caught.exception))
                event = self.state.overview()["events"][0]
                self.assertEqual("route_refused", event["kind"])
                self.assertEqual(reason, event["detail"]["reason"])
                self.assertNotIn(task.get("goal", "Inspect"), repr(event))
                self.assertEqual(0, sum(item["used"] for item in self.state.overview()["active"]))

    def test_confirmed_route_pin_checks_revision_and_binding_before_admission(self):
        policy = enabled_policy(request_limit=2)
        revision, saved = self.state.save_policy(0, policy)
        name = saved["roles"]["scout"][0]
        entry = saved["aliases"][name]
        pin = {"revision": revision, **{k: entry[k] for k in ("provider", "model", "reasoning_effort")}}
        task = {"goal": "Private fixture brief", "agent_role": "scout", "alias": name, "route_pin": pin}
        for edits in ({"model": "Wrong-Model"}, {"provider": "custom:other"},
                      {"reasoning_effort": "high" if pin["reasoning_effort"] != "high" else None}, {"revision": 0}):
            reason = "route_pin_stale" if "revision" in edits else "route_pin_mismatch"
            with self.subTest(edits=edits), self.assertRaisesRegex(Refused, reason):
                self.state.admit({**task, "route_pin": {**pin, **edits}})
            self.assertTrue(all(item["used"] == 0 for item in self.state.overview()["active"]))
            events, _ = self.state.route_activity(kind="route_refused")
            self.assertEqual({"role": "scout", "revision": revision, "reason": reason, "skipped": []}, events[0]["detail"])
        self.assertEqual(name, self.state.admit(task)["alias"])
        with self.assertRaisesRegex(Refused, "vision_required"):
            self.state.admit({**task, "vision_required": True})
        self.state.save_policy(revision, {**policy, "max_parallel": 12})
        with self.assertRaisesRegex(Refused, "route_pin_stale"):
            self.state.admit(task)
        self.assertEqual(name, self.state.admit({k: v for k, v in task.items() if k != "route_pin"})["alias"])

    def test_confirmed_route_pin_requires_explicit_role_alias_and_complete_object(self):
        pin = {"revision": 1, "provider": "custom:fixture", "model": "Fixture", "reasoning_effort": None}
        task = {"goal": "Read", "agent_role": "scout", "alias": "text", "route_pin": pin}
        bad_tasks = [{k: v for k, v in task.items() if k != field} for field in ("agent_role", "alias")]
        bad_pins = [None, {}, {**pin, "extra": True}, {**pin, "model": "https://bad.invalid"},
                    {**pin, "reasoning_effort": {}}, *({**pin, "revision": n} for n in (True, 1.0, -1, 2**53))]
        for malformed in bad_tasks + [{**task, "route_pin": bad} for bad in bad_pins]:
            with self.subTest(malformed=malformed), self.assertRaisesRegex(PolicyError, "route_pin"):
                self.state.admit(malformed)
        self.assertFalse(self.path.exists())

    def test_explicit_alias_never_falls_back_and_skipped_reasons_are_exposed(self):
        policy = {
            "enabled": True,
            "aliases": {
                "off": alias(model="m1", enabled=False),
                "manual": alias(model="m2", availability="manual"),
                "novision": alias(model="m3", vision=False),
                "capped": alias(model="m4", request_limit=1, window_seconds=60),
                "ready": alias(model="m5"),
            },
            "roles": {"scout": ["off", "manual", "novision", "ready"], "coder": ["capped", "ready"]},
        }
        self.state.save_policy(0, policy)
        with self.assertRaises(Refused) as caught:
            self.state.admit({"goal": "Look", "vision_required": True})
        message = str(caught.exception)
        self.assertIn("off: inactive", message)
        self.assertIn("manual: inactive", message)
        self.assertIn("novision: vision_required", message)
        self.assertIn("ready: vision_required", message)
        event = self.state.overview()["events"][0]
        self.assertEqual("no_eligible_route", event["detail"]["reason"])
        self.assertEqual(["off", "manual", "novision", "ready"],
                         [row["alias"] for row in event["detail"]["skipped"]])
        self.assertEqual(["inactive", "inactive", "vision_required", "vision_required"],
                         [row["reason"] for row in event["detail"]["skipped"]])
        self.assertEqual("capped", self.state.admit({"goal": "Code", "agent_role": "coder"})["alias"])
        with self.assertRaisesRegex(Refused, "capped: admission_limit"):
            self.state.admit({"goal": "Code", "agent_role": "coder", "alias": "capped"})
        self.assertEqual(["capped"], [item["alias"] for item in self.state.overview()["active"] if item["used"]])

    def test_brief_and_context_limits_use_utf8_bytes(self):
        self.state.save_policy(0, enabled_policy(context_tokens=1_024))
        self.assertEqual("route", self.state.admit({"goal": "é" * 256})["alias"])
        with self.assertRaisesRegex(Refused, "context_window"):
            self.state.admit({"goal": "é" * 257})
        self.assertEqual("route", self.state.admit({"goal": "😀" * 128})["alias"])
        with self.assertRaisesRegex(Refused, "context_window"):
            self.state.admit({"goal": "😀" * 129})
        self.assertEqual("route", self.state.admit({"goal": "Check", "context": "é" * 253})["alias"])
        with self.assertRaisesRegex(Refused, "context_window"):
            self.state.admit({"goal": "Check", "context": "é" * 254})
        self.assertEqual(3, self.state.overview()["active"][0]["used"])

    def test_brief_limit_boundary_is_exact_utf8_and_counts_goal_plus_context(self):
        raw = {"enabled": True, "max_brief_bytes": 1_024,
               "aliases": {"route": alias(context_tokens=10_000_000)}, "roles": {"scout": ["route"]}}
        self.state.save_policy(0, raw)
        self.assertEqual("route", self.state.admit({"goal": "x" * 1_024})["alias"])
        with self.assertRaisesRegex(Refused, "brief_limit"):
            self.state.admit({"goal": "x" * 1_025})
        self.assertEqual("route", self.state.admit({"goal": "x" * 500, "context": "y" * 524})["alias"])
        with self.assertRaisesRegex(Refused, "brief_limit"):
            self.state.admit({"goal": "x" * 500, "context": "y" * 525})
        with self.assertRaisesRegex(Refused, "brief_limit"):
            self.state.admit({"goal": "😀" * 300})
        self.assertEqual(2, self.state.overview()["active"][0]["used"])

    def test_rolling_window_boundary_clock_rollback_and_expired_usage_cleanup(self):
        self.state.save_policy(0, enabled_policy(request_limit=1, window_seconds=60))
        self.assertEqual("route", self.state.admit({"goal": "First"})["alias"])
        self.time = 1059
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.state.admit({"goal": "Second"})
        self.time = 1060
        self.assertEqual("route", self.state.admit({"goal": "Second"})["alias"])
        self.time = 1059
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.state.admit({"goal": "Clock went back"})
        self.time = 1000 + MAX_WINDOW + 1_000
        self.assertEqual("route", self.state.admit({"goal": "After expiry"})["alias"])
        with self.state.transaction() as conn:
            rows = [row["at"] for row in conn.execute("SELECT at FROM usage ORDER BY at")]
        self.assertTrue(all(at > self.time - MAX_WINDOW for at in rows), rows)
        self.assertEqual(1, self.state.overview()["active"][0]["used"])

    def test_overview_reports_unreadable_usage_instead_of_an_invented_total(self):
        _, policy = self.state.save_policy(0, enabled_policy(request_limit=1))
        route = policy["aliases"]["route"]
        with self.state.transaction(write=True) as conn:
            conn.execute("INSERT INTO usage VALUES(?,?,?,?)",
                         (route["provider"], route["model"], self.time, "unknown"))
        with self.assertRaisesRegex(Refused, "Stored admission count is invalid"):
            self.state.overview()
        with self.assertRaisesRegex(Refused, "Stored admission count is invalid"):
            self.state.admit({"goal": "Check the synthetic fixture"})
        with self.state.transaction() as conn:
            self.assertEqual("unknown", conn.execute("SELECT count FROM usage").fetchone()[0])
            self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM events WHERE kind='route_admitted'").fetchone()[0])

    def test_event_ring_keeps_only_newest_configured_number(self):
        self.state.save_policy(0, enabled_policy())
        with patch.object(state_module, "MAX_EVENTS", 3):
            for _ in range(7):
                self.state.admit({"goal": "Event"})
            with self.state.transaction() as conn:
                count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        overview = self.state.overview()
        self.assertEqual(3, count)
        self.assertEqual(["route_admitted", "route_admitted", "route_admitted"],
                         [event["kind"] for event in overview["events"]])
        self.assertGreater(overview["events"][0]["id"], overview["events"][-1]["id"])

    def test_malformed_and_oversized_briefs_fail_before_any_state_change(self):
        self.state.save_policy(0, enabled_policy())
        bad = (
            None, [], "goal", {"goal": 1}, {"goal": "Inspect", "context": []},
            {"goal": "Inspect", "alias": ""}, {"goal": "Inspect", "alias": "a" * 49},
            {"goal": "Inspect", "alias": False}, {"goal": "Inspect", "agent_role": None},
            {"goal": "Inspect", "agent_role": ["scout"]}, {"goal": "Inspect", "vision_required": 1},
            {"goal": "Inspect", "index": -1}, {"goal": "Inspect", "index": 100_001},
            {"goal": "Inspect", "index": False}, {"goal": "Inspect", "min_context_tokens": -1},
            {"goal": "Inspect", "min_context_tokens": 10_000_001},
            {"goal": "x" * 64_001}, {"goal": "Inspect", "context": "y" * 64_000},
            {"goal": "bad\ud800"}, {"goal": "Inspect", "context": "bad\udfff"},
        )
        for task in bad:
            with self.subTest(task=repr(task)[:100]), self.assertRaises(PolicyError):
                self.state.admit(task)
        self.assertEqual([], [event for event in self.state.overview()["events"] if event["kind"].startswith("route_")])
        self.assertEqual(0, self.state.overview()["active"][0]["used"])

    def test_brief_required_context_uses_larger_of_hint_and_byte_estimate(self):
        self.assertEqual(512 + 3, Brief("scout", None, 0, False, 3, 0).required_context_tokens)
        self.assertEqual(7_000, Brief("scout", None, 0, False, 3, 7_000).required_context_tokens)
        self.assertEqual(1_000 + 512, Brief("scout", None, 0, False, 1_000, 10).required_context_tokens)
        vision = Brief("scout", None, 0, True, 3, 0).required_context_tokens
        self.assertEqual(512 + 3 + state_module.MAX_TASK_IMAGES * state_module.VISION_TOKENS_PER_IMAGE, vision)

    def test_vision_admission_reserves_maximum_image_budget(self):
        policy = enabled_policy(context_tokens=1_024)
        policy["aliases"]["route"]["vision"] = True
        self.state.save_policy(0, policy)
        self.assertEqual("route", self.state.admit({"goal": "Text"})["alias"])
        with self.assertRaisesRegex(Refused, "context_window"):
            self.state.admit({"goal": "See", "vision_required": True})
        policy["aliases"]["route"]["context_tokens"] = 512 + 16_384 + 3
        self.state.save_policy(1, policy)
        self.assertEqual("route", self.state.admit({"goal": "See", "vision_required": True})["alias"])

    def test_future_usage_rows_beyond_horizon_are_pruned_and_cannot_poison_admission(self):
        self.state.save_policy(0, enabled_policy(request_limit=1, window_seconds=60))
        with self.state.transaction(write=True) as conn:
            conn.execute("INSERT INTO usage VALUES(?,?,?,?)", ("p", "m", self.time + MAX_WINDOW + 1, 1))
        self.assertEqual("route", self.state.admit({"goal": "Now"})["alias"])
        self.time += MAX_WINDOW + 1_000
        self.assertEqual("route", self.state.admit({"goal": "Forward"})["alias"])
        self.time = 1000
        self.assertEqual("route", self.state.admit({"goal": "Back"})["alias"])
        with self.state.transaction() as conn:
            rows = [row["at"] for row in conn.execute("SELECT at FROM usage")]
        self.assertEqual([1000], rows)

    def test_future_usage_rows_within_horizon_stay_conservative(self):
        self.state.save_policy(0, enabled_policy(request_limit=1, window_seconds=60))
        entry = self.state.get_policy()[1]["aliases"]["route"]
        with self.state.transaction(write=True) as conn:
            conn.execute("INSERT INTO usage VALUES(?,?,?,?)",
                         (entry["provider"].casefold(), entry["model"], self.time + 10, 1))
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.state.admit({"goal": "Now"})

    def test_concurrent_threads_bound_admission_without_double_booking(self):
        self.state.save_policy(0, enabled_policy(request_limit=2, window_seconds=60))
        def attempt(_):
            try:
                return self.state.admit({"goal": "Parallel"})["alias"]
            except Refused:
                return "refused"
        with ThreadPoolExecutor(max_workers=8) as pool:
            observed = list(pool.map(attempt, range(8)))
        self.assertEqual(2, observed.count("route"))
        self.assertEqual(6, observed.count("refused"))
        self.assertEqual(2, self.state.overview()["active"][0]["used"])

    def test_initializing_schema_concurrently_keeps_one_usable_store(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            policies = list(pool.map(lambda _: State(self.path).get_policy(), range(4)))
        self.assertTrue(all(revision == 0 and policy["enabled"] is False for revision, policy in policies))
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(1, conn.execute("PRAGMA user_version").fetchone()[0])


class AttachmentHardeningTests(unittest.TestCase):
    def test_non_mapping_args_and_bad_shapes_fail_closed(self):
        for raw in (None, [], "tasks", 7):
            with self.subTest(raw=raw):
                directive = attachment_directive(raw)
                self.assertEqual("block", directive["action"])
                self.assertIsInstance(directive["message"], str)
        for tasks in ("{}", "1", "null", '"text"', 7, {"goal": "x"}, [{"goal": "x"}, "bad"], ["bad"]):
            with self.subTest(tasks=tasks):
                self.assertEqual("block", attachment_directive({"tasks": tasks})["action"])

    def test_legacy_json_size_and_deep_recursion_are_bounded_blocks(self):
        oversized = " " * (1_200_001)
        directive = attachment_directive({"tasks": oversized})
        self.assertEqual("block", directive["action"])
        self.assertNotIn(oversized[:40], directive["message"])
        deep = "[" * 50_000 + "]" * 50_000
        directive = attachment_directive({"tasks": deep})
        self.assertEqual("block", directive["action"])
        self.assertNotIn("[[[[", directive["message"])
        multibyte = "😀" * 300_001
        self.assertEqual("block", attachment_directive({"tasks": multibyte})["action"])
        invalid = attachment_directive({"tasks": '["\ud800"]'})
        self.assertEqual("block", invalid["action"])
        self.assertIn("valid Unicode", invalid["message"])

    def test_top_level_single_goal_copies_all_supported_fields_and_images(self):
        args = {"tasks": [], "goal": "Describe", "context": "C", "role": "reviewer",
                "output_schema": {"type": "object"}, "images": ["a.png"], "max_iterations": 4}
        directive = attachment_directive(args)
        self.assertEqual("modify", directive["action"])
        self.assertEqual([{"goal": "Describe", "context": "C", "role": "reviewer",
                           "output_schema": {"type": "object"}, "vision_required": True}],
                         directive["args"]["tasks"])
        self.assertNotIn("max_iterations", directive["args"]["tasks"][0])
        self.assertEqual("modify", attachment_directive({"tasks": None, "goal": "See", "images": "a.png"})["action"])
        for images in (None, [], "", 0):
            with self.subTest(images=images):
                self.assertIsNone(attachment_directive({"goal": "Read", "tasks": [], "images": images}))

    def test_images_are_attached_only_to_the_eligible_single_task(self):
        top = ["top.png"]
        self.assertIsNone(attachment_directive({"tasks": [{"goal": "A"}, {"goal": "B"}], "images": top}))
        self.assertIsNone(attachment_directive({"tasks": [{"goal": "A", "images": []}], "images": top}))
        self.assertIsNone(attachment_directive({"tasks": [{"goal": "A", "vision_required": True}]}))
        scalar = attachment_directive({"tasks": [{"goal": "A", "images": "one.png"}]})
        self.assertIs(scalar["args"]["tasks"][0]["vision_required"], True)
        one = attachment_directive({"tasks": [{"goal": "A"}], "images": top})
        self.assertEqual([{"goal": "A", "vision_required": True}], one["args"]["tasks"])
        explicit = attachment_directive({"tasks": [{"goal": "A", "images": top, "vision_required": False}]})
        self.assertIs(explicit["args"]["tasks"][0]["vision_required"], True)
        self.assertIs(explicit["args"]["tasks"][0]["images"], top)

    def test_directive_never_mutates_caller_shapes(self):
        tasks = [{"goal": "Look", "images": ["a.png"], "vision_required": False}, {"goal": "Explain"}]
        snapshot = [{"goal": "Look", "images": ["a.png"], "vision_required": False}, {"goal": "Explain"}]
        args = {"tasks": tasks}
        directive = attachment_directive(args)
        self.assertEqual(snapshot, tasks)
        self.assertEqual(args, {"tasks": tasks})
        self.assertIsNot(directive["args"]["tasks"], tasks)
        self.assertIsNot(directive["args"]["tasks"][0], tasks[0])
        legacy = {"tasks": '[{"goal":"Look","images":["a.png"]}]'}
        directive = attachment_directive(legacy)
        self.assertEqual(legacy, {"tasks": '[{"goal":"Look","images":["a.png"]}]'})
        self.assertIsNot(directive["args"]["tasks"], legacy["tasks"])


if __name__ == "__main__":
    unittest.main()
