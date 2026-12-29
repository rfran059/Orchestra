"""Keep text loaded by Hermes small; these are byte caps, not token estimates."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ContextBudgetTests(unittest.TestCase):
    def test_shipped_skill_index_has_one_entry(self):
        skills = sorted(path.relative_to(ROOT / "skills").as_posix()
                        for path in (ROOT / "skills").rglob("SKILL.md"))
        self.assertEqual(skills, ["workflow/SKILL.md"])

    def test_workflow_skill_fits_one_and_a_half_kib(self):
        self.assertLessEqual((ROOT / "skills/workflow/SKILL.md").stat().st_size, 1536)

    def test_bundled_workflow_requires_the_parent_to_work_in_parallel(self):
        skill = (ROOT / "skills/workflow/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Keep at least one concrete task for yourself", skill)
        self.assertIn("do it while workers run", skill)
