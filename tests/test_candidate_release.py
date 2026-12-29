"""The release runner must bind its verdict to the source it actually ran."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts import verify_candidate_release as release

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
HOST_EVIDENCE = {"hermes_commit": "a" * 40, "hermes_tree": "b" * 40, "archive_sha256": "c" * 64,
                 "overlay_sha256": {name: "d" * 64 for name in ("admission", "refusal", "deadline", "ordered_steps")}}


class CandidateReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.repo = self.base / "orchestra"
        self.repo.mkdir()
        self.host = self.base / "hermes"
        self.host.mkdir()
        self.git("init", "-q", "--template=", cwd=self.host)
        self.git("init", "-q", "--template=")
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        self.react = self.base / "node_modules"
        for name, source in {
            "react/index.js": "module.exports = {};",
            "react/jsx-runtime.js": "exports.jsx = (_, props) => props.children;",
            "react-dom/server.node.js": "exports.renderToStaticMarkup = require('./renderer.cjs');",
            "react-dom/renderer.cjs": "module.exports = text => '<span>' + text + '</span>';",
        }.items():
            path = self.react / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        self.overlay = self.base / "overlay.patch"
        self.overlay.touch()
        for name in ("__init__.py", "plugin.yaml", "engine/engine.py", "dashboard/manifest.json",
                     "desktop/plugin.js", "skills/workflow/SKILL.md"):
            self.put(name, "reviewed bytes\n")
        self.put("scripts/verify.py", "from pathlib import Path\nprint(Path('proof.txt').read_text().strip())\n")
        self.put("proof.txt", "reviewed proof\n")
        self.put("scripts/verify_pinned_host.py", "import sys\nprint(sys.argv[sys.argv.index('--scratch') + 1])\n"
                 f"print({'PREPARED pinned-host ' + json.dumps(HOST_EVIDENCE)!r})\n")
        for name in ("verify_candidate_package.py", "prepare_host_fixture.py"):
            shutil.copyfile(SCRIPTS / name, self.repo / "scripts" / name)
        self.commit = self.save()

    def git(self, *args, cwd=None):
        return subprocess.check_output([
            "git", "-c", "user.name=Orchestra Fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args,
        ], cwd=cwd or self.repo, stderr=subprocess.PIPE).decode().strip()

    def put(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode())

    def save(self):
        self.git("add", "--", *(path.name for path in sorted(self.repo.iterdir()) if path.name != ".git"))
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def run_gate(self, *, commit=None, scratch=None):
        stdout = StringIO()
        with redirect_stdout(stdout):
            result = release.main([
                "--repo", str(self.repo), "--commit", commit or self.commit,
                "--hermes-repo", str(self.host), "--admission-overlay", str(self.overlay),
                "--react-root", str(self.react), "--scratch", str(scratch or self.scratch),
            ])
        return result, stdout.getvalue()

    def run_dir(self):
        directories = list(self.scratch.iterdir())
        self.assertEqual(len(directories), 1)
        return directories[0]

    def test_archived_commit_and_gates_produce_one_bound_receipt(self):
        self.put("scripts/verify.py", "raise SystemExit('must not run the newer commit')\n")
        self.assertNotEqual(self.commit, self.save())
        self.put("proof.txt", "dirty checkout text\n")
        self.put("scripts/verify.py", "raise SystemExit('must not run the checkout')\n")
        self.put("scripts/verify_candidate_package.py", "raise SystemExit('must not run the checkout')\n")
        result, output = self.run_gate()
        self.assertEqual(result, 0, output)
        root = self.run_dir()
        evidence = json.loads((root / "receipt.json").read_text())
        self.assertEqual(evidence["commit"], self.commit)
        self.assertEqual(evidence["tree"], self.git("rev-parse", f"{self.commit}^{{tree}}"))
        self.assertEqual(evidence["run_id"], root.name)
        self.assertEqual(evidence["hermes"], HOST_EVIDENCE)
        self.assertEqual(evidence["roots"], {"package": "source", "desktop": "desktop-copy"})
        self.assertEqual(set(evidence["sha256"]), {"candidate.tar", "package.log", "portable.log", "host.log"})
        self.assertEqual(2, evidence["schema"])
        self.assertEqual({"status": "pass", "archive_sha256": hashlib.sha256((root / "candidate.tar").read_bytes()).hexdigest(),
                          "findings": []}, evidence["privacy"])
        for name, digest in evidence["sha256"].items():
            self.assertEqual(digest, hashlib.sha256((root / name).read_bytes()).hexdigest(), name)
        summary = (root / "release-summary.md").read_text(encoding="utf-8")
        self.assertIn(f"- Orchestra commit: `{evidence['commit']}`", summary)
        self.assertIn(f"- Orchestra tree: `{evidence['tree']}`", summary)
        self.assertIn(f"- Hermes fixture commit: `{HOST_EVIDENCE['hermes_commit']}`", summary)
        verified = summary.split("## Verified in this run\n", 1)[1].split("## Unverified coverage", 1)[0]
        for name in ("package.log", "portable.log", "host.log"):
            self.assertIn(f"[{name}]({name})", verified)
        self.assertIn("exited zero", verified)
        self.assertIn("## Unverified coverage", summary)
        self.assertIn("Native Electron and installer-to-loader", summary)
        self.assertIn("## Operator actions", summary)
        self.assertIn("does not authorize", summary)
        self.assertNotIn("reviewed proof", summary)
        self.assertNotIn(str(self.base), summary)
        self.assertEqual((root / "portable.log").read_text().strip(), "reviewed proof")
        self.assertEqual(Path((root / "host.log").read_text().splitlines()[0]), self.scratch)
        self.assertEqual((root / "desktop-copy/plugin.js").read_bytes(), (root / "source/desktop/plugin.js").read_bytes())
        self.assertFalse((root / "desktop-copy/plugin.js").samefile(root / "source/desktop/plugin.js"))

    def test_input_errors_never_create_a_run_directory(self):
        internal = self.host / "scratch"
        internal.mkdir()
        for kwargs, message in (({"commit": self.commit[:7]}, "full commit ID"),
                                ({"scratch": internal}, "outside the source checkouts")):
            with self.subTest(kwargs=kwargs):
                code, output = self.run_gate(**kwargs)
                self.assertEqual(code, 2, output)
                self.assertIn(message, output)
        self.assertEqual(list(internal.iterdir()), [])
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_outcome_overlay_in_candidate_enables_lane_and_binds_receipt(self):
        overlay = "fixture outcome overlay\n"
        self.put("docs/patches/bound-child-outcomes.patch", overlay)
        digest = hashlib.sha256(overlay.encode()).hexdigest()
        evidence = {**HOST_EVIDENCE, "overlay_sha256": {
            **HOST_EVIDENCE["overlay_sha256"], "bound_outcomes": digest}}
        self.put("scripts/verify_pinned_host.py", "import sys\n"
                 "assert '--bound-outcomes' in sys.argv\n"
                 f"print({'PREPARED pinned-host ' + json.dumps(evidence)!r})\n")
        self.commit = self.save()
        code, output = self.run_gate()
        self.assertEqual(code, 0, output)
        receipt = json.loads((self.run_dir() / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["hermes"], evidence)

    def test_outcome_candidate_cannot_get_receipt_without_matching_overlay_evidence(self):
        self.put("docs/patches/bound-child-outcomes.patch", "fixture outcome overlay\n")
        for digest in (None, "e" * 64):
            with self.subTest(outcome_digest=digest):
                self.scratch = self.base / ("scratch-incorrect" if digest else "scratch-missing")
                self.scratch.mkdir()
                evidence = {**HOST_EVIDENCE, "overlay_sha256": dict(HOST_EVIDENCE["overlay_sha256"])}
                if digest:
                    evidence["overlay_sha256"]["bound_outcomes"] = digest
                self.put("scripts/verify_pinned_host.py",
                         f"print({'PREPARED pinned-host ' + json.dumps(evidence)!r})\n")
                self.commit = self.save()
                code, output = self.run_gate()
                self.assertEqual(code, 2, output)
                self.assertIn("host preparation record", output)
                self.assertFalse((self.run_dir() / "receipt.json").exists())

    def provider_guard_candidate(self, *, missing_marker=None, bad_digest=None, missing_file=None, legacy=False,
                                 session_routing=False, worker_runtime=False, missing_evidence=None,
                                 worker_marker=None, duplicate_worker_marker=False,
                                 unguarded_worker_marker=False, unguarded_worker_keys=False):
        worker_files = {"worker_authority": "orchestra-worker-authority",
                        "worker_authority_no_tools": "orchestra-worker-authority-no-tools",
                        "worker_supervision": "orchestra-worker-supervision"}
        overlays = {}
        for key, file in {"bound_outcomes": "bound-child-outcomes", "basalt": "orchestra-basalt",
                          "parallel_slots": "orchestra-parallel", "provider_guard": "orchestra-provider-guard",
                          "resident_identity": "orchestra-resident-identity", **worker_files}.items():
            if (key == missing_file or (legacy and key in {"provider_guard", "resident_identity"})
                    or (key in worker_files and not worker_runtime)):
                continue
            text = f"fixture {key} overlay\n"
            self.put(f"docs/patches/{file}.patch", text)
            overlays[key] = hashlib.sha256(text.encode()).hexdigest()
        for feature in ("parallel", "provider_guard"):
            if missing_file != feature + "_smoke" and not (legacy and feature == "provider_guard"):
                self.put(f"scripts/{feature}_loopback_smoke.py", "# fixture smoke\n")
        if session_routing:
            for name in ("orchestra-session-routing", "orchestra-session-routing-outcome"):
                payload = f"fixture {name}\n"
                self.put(f"docs/patches/{name}.patch", payload)
                overlays[name] = hashlib.sha256(payload.encode()).hexdigest()
            payload = "fixture orchestra-native-goal\n"
            self.put("docs/patches/orchestra-native-goal.patch", payload)
            overlays["native_goal"] = hashlib.sha256(payload.encode()).hexdigest()
        unguarded_routing = overlays.pop("orchestra-session-routing-outcome", None)
        if session_routing:
            overlays["session_routing"] = overlays.pop("orchestra-session-routing")
        verified = {**HOST_EVIDENCE["overlay_sha256"], **overlays}
        if bad_digest:
            verified[bad_digest] = "e" * 64
        if missing_evidence:
            verified.pop(missing_evidence, None)
        evidence = {**HOST_EVIDENCE, "host_source": "guarded", "overlay_sha256": verified}
        unguarded_overlays = {**HOST_EVIDENCE["overlay_sha256"], "bound_outcomes": overlays["bound_outcomes"]}
        if unguarded_routing is not None:
            unguarded_overlays["session_routing"] = unguarded_routing
            unguarded_overlays["native_goal"] = overlays["native_goal"]
        if unguarded_worker_keys:
            for key in worker_files:
                unguarded_overlays[key] = overlays[key]
        unguarded = {**HOST_EVIDENCE, "host_source": "unguarded", "overlay_sha256": unguarded_overlays}
        guarded = ["PREPARED pinned-host " + json.dumps(evidence)]
        if not legacy:
            guarded.extend(f"PASS host-orchestra-provider-guard-{mode}" for mode in ("in_process", "host")
                           if mode != missing_marker)
            guarded.extend(f"PASS host-orchestra-basalt-{mode}" for mode in ("in_process", "host")
                           if f"resident-{mode}" != missing_marker)
            if missing_marker != "resident-unit":
                guarded.append("PASS host-orchestra-resident-identity-unit")
        if session_routing:
            for mode in ("in_process", "host"):
                if missing_marker != "routing-" + mode:
                    guarded.append(f"PASS session-routing admission ({mode})")
                if missing_marker != "goal-" + mode:
                    guarded.append(f"PASS native owning-chat goal create/readback ({mode})")
                guarded.append(f"PASS native owning-chat task list merge/readback ({mode})")
            guarded.append("PASS host-orchestra-session-routing-unit")
            guarded.append("PASS host-orchestra-native-goal-unit")
        if worker_runtime and missing_marker != "worker":
            marker = "PASS host-orchestra-worker-runtime" if worker_marker is None else worker_marker
            guarded.append(marker)
            if duplicate_worker_marker:
                guarded.append(marker)
        if worker_runtime:
            guarded.extend(f"PASS host-orchestra-plan-judge-{mode}" for mode in ("in_process", "host")
                           if missing_marker != f"plan-judge-{mode}")
        unguarded_lines = ["PREPARED Basalt-unguarded " + json.dumps(unguarded)]
        if unguarded_worker_marker:
            unguarded_lines.append("PASS host-orchestra-worker-runtime")
        unguarded_lines.extend(f"PASS host-orchestra-basalt-unsupported-{mode}" for mode in ("in_process", "host"))
        has_worker = all(key in overlays for key in worker_files)
        self.put("scripts/verify_pinned_host.py", "import sys\nassert '--parallel-slots' in sys.argv\n"
                 + f"assert ('--provider-guard' in sys.argv) is {not legacy!r}\n"
                 + f"assert ('--session-routing' in sys.argv) is {session_routing!r}\n"
                 + f"assert ('--worker-runtime' in sys.argv) is {has_worker!r}\n"
                 + "".join(f"print({line!r})\n" for line in (*guarded, *unguarded_lines)))
        self.commit = self.save()
        return {key: value for key, value in evidence.items() if key != "host_source"}

    def test_provider_guard_candidate_binds_both_mode_proofs(self):
        evidence = self.provider_guard_candidate()
        code, output = self.run_gate()
        self.assertEqual(0, code, output)
        receipt = json.loads((self.run_dir() / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(evidence, receipt["hermes"])
        self.assertEqual(2, receipt["schema"])
        self.assertEqual("pass", receipt["privacy"]["status"])

    def test_session_routing_candidate_binds_exact_patches_and_requires_both_admission_markers(self):
        evidence = self.provider_guard_candidate(session_routing=True)
        code, output = self.run_gate()
        self.assertEqual(0, code, output)
        receipt = json.loads((self.run_dir() / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(evidence, receipt["hermes"])

        for marker in ("routing-host", "goal-host"):
            with self.subTest(marker=marker):
                self.scratch = self.base / f"missing-{marker}-proof"
                self.scratch.mkdir()
                self.provider_guard_candidate(session_routing=True, missing_marker=marker)
                code, output = self.run_gate()
                self.assertEqual(2, code, output)
                self.assertFalse((self.run_dir() / "receipt.json").exists())

    def test_worker_runtime_candidate_binds_patches_flag_and_guarded_marker(self):
        evidence = self.provider_guard_candidate(session_routing=True, worker_runtime=True)
        code, output = self.run_gate()
        self.assertEqual(0, code, output)
        receipt = json.loads((self.run_dir() / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(evidence, receipt["hermes"])
        for key in ("worker_authority", "worker_authority_no_tools", "worker_supervision"):
            self.assertIn(key, receipt["hermes"]["overlay_sha256"])
        host_log = (self.run_dir() / "host.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(1, host_log.count("PASS host-orchestra-worker-runtime"))

    def test_worker_runtime_requires_all_three_patches_and_full_stack_before_lanes(self):
        worker_patches = ("docs/patches/orchestra-worker-authority.patch",
                          "docs/patches/orchestra-worker-authority-no-tools.patch",
                          "docs/patches/orchestra-worker-supervision.patch")
        cases = (({"missing_file": "worker_authority"}, "worker-runtime"),
                 ({"missing_file": "worker_authority_no_tools"}, "worker-runtime"),
                 ({"missing_file": "worker_supervision"}, "worker-runtime"),
                 ({"session_routing": False}, "session-routing"),
                 ({"session_routing": True, "missing_file": "provider_guard"}, "provider guard"))
        for index, (options, message) in enumerate(cases):
            with self.subTest(options=options):
                for name in worker_patches:
                    (self.repo / name).unlink(missing_ok=True)
                for name in ("docs/patches/orchestra-provider-guard.patch",
                             "docs/patches/orchestra-session-routing.patch",
                             "docs/patches/orchestra-session-routing-outcome.patch",
                             "docs/patches/orchestra-native-goal.patch"):
                    (self.repo / name).unlink(missing_ok=True)
                self.scratch = self.base / f"worker-incomplete-{index}"
                self.scratch.mkdir()
                self.provider_guard_candidate(session_routing=options.get("session_routing", True),
                                              worker_runtime=True, missing_file=options.get("missing_file"))
                code, output = self.run_gate()
                self.assertEqual(2, code, output)
                self.assertIn(message, output)
                root = self.run_dir()
                self.assertFalse((root / "package.log").exists())
                self.assertFalse((root / "receipt.json").exists())

    def test_worker_runtime_cannot_bind_missing_or_mismatched_evidence(self):
        cases = ({"missing_marker": "worker"},
                 {"missing_marker": "plan-judge-in_process"},
                 {"missing_marker": "plan-judge-host"},
                 {"worker_marker": "PASS host-orchestra-worker-runtime-extra"},
                 {"duplicate_worker_marker": True},
                 {"unguarded_worker_marker": True},
                 {"missing_evidence": "worker_authority"},
                 {"bad_digest": "worker_authority"},
                 {"bad_digest": "worker_authority_no_tools"},
                 {"bad_digest": "worker_supervision"},
                 {"unguarded_worker_keys": True})
        for index, case in enumerate(cases):
            with self.subTest(case=case):
                self.scratch = self.base / f"worker-evidence-{index}"
                self.scratch.mkdir()
                self.provider_guard_candidate(session_routing=True, worker_runtime=True, **case)
                code, output = self.run_gate()
                self.assertEqual(2, code, output)
                self.assertIn("host preparation record", output)
                self.assertFalse((self.run_dir() / "receipt.json").exists())

    def test_older_parallel_candidate_does_not_require_provider_guard(self):
        evidence = self.provider_guard_candidate(legacy=True)
        code, output = self.run_gate()
        self.assertEqual(0, code, output)
        receipt = json.loads((self.run_dir() / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(evidence, receipt["hermes"])

    def test_provider_guard_cannot_bind_missing_markers_or_different_digests(self):
        for index, case in enumerate(({"missing_marker": "in_process"}, {"missing_marker": "host"},
                                      {"missing_marker": "resident-host"}, {"missing_marker": "resident-unit"},
                                      {"bad_digest": "provider_guard"}, {"bad_digest": "parallel_slots"},
                                      {"bad_digest": "resident_identity"})):
            with self.subTest(case=case):
                self.scratch = self.base / f"guard-evidence-{index}"
                self.scratch.mkdir()
                self.provider_guard_candidate(**case)
                code, output = self.run_gate()
                self.assertEqual(2, code, output)
                self.assertIn("host preparation record", output)
                self.assertFalse((self.run_dir() / "receipt.json").exists())

    def test_incomplete_provider_guard_candidate_rejects_before_running_lanes(self):
        for index, missing in enumerate(("provider_guard", "provider_guard_smoke", "parallel_slots", "resident_identity")):
            with self.subTest(missing=missing):
                for name in ("docs/patches/orchestra-provider-guard.patch", "scripts/provider_guard_loopback_smoke.py",
                             "docs/patches/orchestra-parallel.patch", "docs/patches/orchestra-resident-identity.patch"):
                    (self.repo / name).unlink(missing_ok=True)
                self.scratch = self.base / f"guard-incomplete-{index}"
                self.scratch.mkdir()
                self.provider_guard_candidate(missing_file=missing)
                code, output = self.run_gate()
                self.assertEqual(2, code, output)
                self.assertFalse((self.run_dir() / "package.log").exists())

    def test_missing_react_fixture_never_emits_a_receipt(self):
        (self.react / "react/index.js").unlink()
        code, output = self.run_gate()
        self.assertEqual(code, 2, output)
        self.assertIn("React fixture", output)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_missing_transitive_react_dependency_never_runs_candidate_gates(self):
        (self.react / "react-dom/renderer.cjs").unlink()
        code, output = self.run_gate()
        self.assertEqual(2, code, output)
        self.assertIn("React fixture", output)
        root = self.run_dir()
        self.assertFalse((root / "package.log").exists())
        self.assertFalse((root / "receipt.json").exists())

    def test_zero_without_a_host_preparation_record_does_not_issue_a_receipt(self):
        self.put("scripts/verify_pinned_host.py", "print('no host preparation took place')\n")
        self.commit = self.save()
        code, output = self.run_gate()
        self.assertEqual(code, 2, output)
        self.assertIn("host preparation record", output)
        self.assertFalse((self.run_dir() / "receipt.json").exists())

    def test_new_run_cannot_inherit_a_prior_success_receipt(self):
        result, output = self.run_gate()
        self.assertEqual(result, 0, output)
        original = self.run_dir()
        self.put("scripts/verify_pinned_host.py", "raise SystemExit(1)\n")
        self.commit = self.save()
        result, output = self.run_gate()
        self.assertEqual(result, 1, output)
        other, = set(self.scratch.iterdir()) - {original}
        self.assertNotIn(str(original), output)
        self.assertIn(str(other), output)
        self.assertTrue((original / "receipt.json").exists())
        self.assertFalse((other / "receipt.json").exists())
        self.assertTrue((original / "release-summary.md").exists())
        self.assertFalse((other / "release-summary.md").exists())

    def test_export_omission_is_rejected_before_any_test_runs(self):
        self.put(".gitattributes", "proof.txt export-ignore\n")
        self.commit = self.save()
        code, output = self.run_gate()
        self.assertEqual(code, 1, output)
        self.assertIn("proof.txt", output)
        root = self.run_dir()
        self.assertFalse((root / "package.log").exists())
        self.assertFalse((root / "receipt.json").exists())

    def test_privacy_finding_stops_before_extraction_or_candidate_checks(self):
        self.put(".env", "ORCHESTRA_TEST_PRIVATE=fixture-canary\n")
        commit = self.save()
        (self.repo / ".env").unlink()
        code, output = self.run_gate(commit=commit)
        self.assertEqual(1, code, output)
        root = self.run_dir()
        report_path = root / "privacy.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual("fail", report["status"])
        self.assertEqual(["env-file"], [row["code"] for row in report["findings"]])
        self.assertEqual(hashlib.sha256((root / "candidate.tar").read_bytes()).hexdigest(), report["archive_sha256"])
        self.assertNotIn("fixture-canary", output + report_path.read_text(encoding="utf-8"))
        for name in ("source", "package.log", "receipt.json"):
            self.assertFalse((root / name).exists(), name)

    def test_lane_failure_keeps_logs_without_a_pass_receipt(self):
        for status in (1, 2):
            with self.subTest(status=status):
                self.scratch = self.base / f"scratch-{status}"
                self.scratch.mkdir()
                self.put("scripts/verify_pinned_host.py", f"print('host cannot pass')\nraise SystemExit({status})\n")
                self.commit = self.save()
                code, output = self.run_gate()
                self.assertEqual(code, status, output)
                root = self.run_dir()
                self.assertFalse((root / "receipt.json").exists())
                self.assertEqual((root / "host.log").read_text().strip(), "host cannot pass")

    def test_a_test_run_that_changes_archived_source_cannot_get_a_receipt(self):
        self.put("scripts/verify.py", "from pathlib import Path\nPath('proof.txt').write_text('changed')\n")
        self.commit = self.save()
        code, output = self.run_gate()
        self.assertEqual(code, 1, output)
        self.assertIn("proof.txt", output)
        self.assertFalse((self.run_dir() / "receipt.json").exists())
