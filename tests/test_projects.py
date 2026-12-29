"""Profile-local settings and the filesystem boundary for project context."""
import os
from pathlib import Path
import tempfile
import unittest

from engine.projects import ProjectsDirectory, scaffold
from engine.state import State, Refused


class ProjectsTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state = State(self.base / "profile1" / "state.sqlite3")
        self.root = self.base / "my projects"
        self.projects = ProjectsDirectory(self.state)

    def test_setting_persists_only_in_own_profile_without_creating_target(self):
        default = str(Path.home() / "hermes workspace" / "projects")
        self.assertEqual(default, self.projects.read())
        self.assertFalse(self.state.session_controls.path.exists())
        before = self.state.read_policy_snapshot()
        self.assertEqual(str(self.root), self.projects.save(str(self.root)))
        self.assertEqual(str(self.root), ProjectsDirectory(self.state).read())
        second = State(self.base / "profile2" / "state.sqlite3")
        self.assertEqual(default, ProjectsDirectory(second).read())
        self.assertNotEqual(self.state.session_controls.path, second.session_controls.path)
        self.assertFalse(self.root.exists())
        self.assertEqual(before, self.state.read_policy_snapshot())

    def test_invalid_roots_and_project_names_never_change_destination(self):
        self.projects.save(str(self.root))
        regular = self.base / "regular"
        regular.write_text("file", encoding="utf-8")
        for raw in ("relative", "", str(self.base / ".." / "moved"), str(regular), str(regular / "child")):
            with self.subTest(raw=raw), self.assertRaises(Refused):
                self.projects.save(raw)
        for name in ("../outside", "/absolute", "C:relative", "a/b", "a\\b", "NUL", "name.", ".hidden", "a\n# injection"):
            with self.subTest(name=name), self.assertRaises(Refused):
                self.projects.destination(name)
        self.assertEqual(str(self.root), self.projects.read())

    def test_scaffold_preserves_context_and_does_not_move_or_initialize_repo(self):
        self.projects.save(str(self.root))
        project = self.projects.destination("Read Tools")
        cwd = Path.cwd()
        first = scaffold(project)
        path = Path(first["agents_md"])
        self.assertTrue(first["created"])
        self.assertEqual(self.root / "Read Tools" / "AGENTS.md", path)
        self.assertEqual(cwd, Path.cwd())
        self.assertFalse((path.parent / ".git").exists())
        path.write_text("existing project instructions", encoding="utf-8")
        self.assertFalse(scaffold(project)["created"])
        self.assertEqual("existing project instructions", path.read_text(encoding="utf-8"))
        override = path.with_name("AGENTS.override.md")
        override.write_text("standing override", encoding="utf-8")
        self.assertEqual(str(override), scaffold(project)["higher_priority_context"])
        self.assertEqual("standing override", override.read_text(encoding="utf-8"))

    def test_existing_lowercase_agents_file_is_reused(self):
        self.projects.save(str(self.root))
        path = self.projects.destination("existing")
        path.mkdir(parents=True)
        lower = path / "agents.md"
        lower.write_text("existing", encoding="utf-8")
        self.assertEqual(str(lower), scaffold(path)["agents_md"])
        self.assertEqual([lower.name], os.listdir(path))

    def test_scaffold_refuses_an_escaping_directory_link(self):
        self.projects.save(str(self.root))
        path = self.projects.destination("new-project")
        self.root.mkdir()
        outside = self.base / "outside"
        outside.mkdir()
        try:
            path.symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Directory symlink unavailable: {exc.winerror if os.name == 'nt' else exc.errno}")
        with self.assertRaisesRegex(Refused, "link"):
            scaffold(path)
        self.assertFalse((outside / "AGENTS.md").exists())
