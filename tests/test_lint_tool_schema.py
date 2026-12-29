"""Exercise the offline checker against the real registration and broken schemas."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/lint_tool_schema.py")


def run_lint(root, cwd):
    return subprocess.run([sys.executable, "-I", str(root / SCRIPT)], cwd=cwd,
                          capture_output=True, text=True, timeout=60)


class ToolSchemaLintTests(unittest.TestCase):
    def test_command_lints_the_real_tool_and_both_task_fragments_from_another_directory(self):
        result = run_lint(ROOT, ROOT.parent)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("1 registered tool", result.stdout)
        self.assertIn("2 task parameter fragments", result.stdout)
        self.assertEqual("", result.stderr)

    def test_command_rejects_broken_checkout_without_rewriting_it(self):
        # Run the same CLI against a disposable checkout with deliberate defects.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            shutil.copyfile(ROOT / SCRIPT, root / SCRIPT)
            shutil.copytree(ROOT / "engine", root / "engine", ignore=shutil.ignore_patterns("__pycache__"))
            entry = root / "__init__.py"
            entry.write_text((ROOT / entry.name).read_text(encoding="utf-8") + '''

_original_register = register

def register(ctx):
    _original_register(ctx)
    ctx.register_tool("orchestra_workflow", "orchestra", TOOL_SCHEMA, workflow_tool)

TOOL_SCHEMA.pop("description")
TOOL_SCHEMA["parameters"]["required"] = ["action", "action", None, "unknown"]
TOOL_SCHEMA["parameters"]["properties"]["signals"]["items"]["required"] = "bad"

_original_parameters = OrchestraProvider.task_parameters

def _broken_parameters(self, config):
    properties = _original_parameters(self, config)
    if "enum" in properties["alias"]:
        properties["alias"]["description"] = "  "
    return properties

OrchestraProvider.task_parameters = _broken_parameters
''', encoding="utf-8")
            before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
            result = run_lint(root, ROOT)
            after = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual("", result.stdout)
        for diagnostic in (
            "duplicate registered tool name 'orchestra_workflow'",
            "description: expected a non-blank string",
            "required[1]: duplicate name 'action'",
            "required[2]: expected a non-blank string",
            "required[3]: 'unknown' is not declared in properties",
            "['signals'].items.required: expected an array",
            "task_parameters[configured].properties['alias'].description:",
        ):
            with self.subTest(diagnostic=diagnostic):
                self.assertIn(diagnostic, result.stderr)
        self.assertEqual(before, after)

    def test_checks_required_against_local_properties_and_rejects_invalid_shapes(self):
        from scripts.lint_tool_schema import lint_registered_tools

        for bad_required in (None, (), {}, True, "key"):
            with self.subTest(required=bad_required):
                schema = {"name": "tool", "description": "A tool", "parameters": {"required": bad_required}}
                self.assertIn(".parameters.required: expected an array", lint_registered_tools([("tool", schema)])[0])
        schema = {"name": "wrong", "description": 42, "parameters": {"properties": {
            "key": {}, "nested": {"required": ["key", " "], "properties": {}},
            "broken": {"properties": []},
        }}}
        output = "\n".join(lint_registered_tools([("tool", schema)]))
        for diagnostic in (
            ".name: expected registered name 'tool'",
            ".description: expected a non-blank string",
            "['nested'].required[0]: 'key' is not declared in properties",
            "['nested'].required[1]: expected a non-blank string",
            "['broken'].properties: expected an object",
        ):
            with self.subTest(diagnostic=diagnostic):
                self.assertIn(diagnostic, output)

    def test_rejects_overdeep_or_cyclic_schema_instead_of_silently_skipping(self):
        from scripts.lint_tool_schema import lint_registered_tools

        cycle = {}
        cycle["items"] = cycle
        schema = {"name": "tool", "description": "A tool", "parameters": cycle}
        self.assertIn("schema depth exceeds", lint_registered_tools([("tool", schema)])[0])

    def test_does_not_lint_below_non_schema_keywords(self):
        from scripts.lint_tool_schema import lint_registered_tools

        schema = {"name": "tool", "description": "A tool", "parameters": {
            "required": [], "default": {"required": "data, not a schema"},
            "properties": {"nested": {"required": ["key"], "properties": {"key": {}}}},
        }}
        self.assertEqual([], lint_registered_tools([("tool", schema)]))
