"""Test the opt-in workflow lifecycle verifier boundary."""

import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.verify import main


class WorkflowLifecycleGateTests(unittest.TestCase):
    def test_requires_explicit_host(self):
        with patch("scripts.verify.run_checks") as run, contextlib.redirect_stderr(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as raised:
                main(["--workflow-lifecycle"])
        self.assertEqual(2, raised.exception.code)
        self.assertIn("--workflow-lifecycle requires --host-source", output.getvalue())
        run.assert_not_called()

    def test_only_adds_the_workflow_check_on_request_and_drops_caller_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "hermes_constants.py").touch()
            (source / "hermes_cli").mkdir()
            (source / "hermes_cli" / "plugins.py").touch()
            argv = ["--host-source", str(source)]
            with patch("scripts.verify.run_check", return_value=0) as run:
                self.assertEqual(0, main(argv))
                baseline = [call.args[0] for call in run.call_args_list]
                run.reset_mock()
                with patch.dict("os.environ", {"ORCHESTRA_REACT_ROOT": "explicit-react",
                                                "ORCHESTRA_TIMELINE_SNAPSHOT": "caller-value"}):
                    self.assertEqual(0, main([*argv, "--workflow-lifecycle"]))
                enabled = [call.args[0] for call in run.call_args_list]
                name, command, env = run.call_args.args
        self.assertEqual([*baseline, "host-workflow-lifecycle"], enabled)
        self.assertEqual("host-workflow-lifecycle", name)
        self.assertEqual(("-m", "scripts.workflow_lifecycle_smoke"), command[-2:])
        self.assertEqual(str(source.resolve()), env["PYTHONPATH"])
        self.assertEqual("explicit-react", env["ORCHESTRA_REACT_ROOT"])
        self.assertNotIn("ORCHESTRA_TIMELINE_SNAPSHOT", env)
        self.assertEqual(env["TMPDIR"], env["HERMES_HOME"])
