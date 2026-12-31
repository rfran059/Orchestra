import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from engine import review_judge, workflow
from engine.state import State


class ArtifactReviewTests(unittest.TestCase):
    def test_catalog_supports_completed_non_software_deliverables(self):
        entry = next((item for item in workflow.catalog() if item['id'] == 'artifact'), None)
        self.assertIsNotNone(entry)
        self.assertEqual(entry['title'], 'Artifact review')
        self.assertEqual(tuple(entry['checks']), (
            'review_scope_defined', 'artifact_identified', 'requirements_checked', 'disposition_recorded',
        ))

    def test_artifact_review_is_required_only_when_selected(self):
        for selected, expected in [(['feature'], 'on_demand'), (['artifact'], 'required')]:
            policy = {'review': {'mode': 'required', 'required_workflows': selected}}
            self.assertEqual(review_judge.mode(policy, 'artifact'), expected)
        self.assertEqual(review_judge.mode({}, 'artifact'), 'off')

    @unittest.skipUnless(importlib.util.find_spec('agent'), 'requires Hermes host package')
    def test_chat_catalog_and_doctor_work_without_turning_on_workflow_or_writing(self):
        from engine import integration

        with TemporaryDirectory() as temp:
            root = Path(temp)
            state = State(root / 'state.sqlite3')
            with patch.object(integration, 'profile_state', return_value=state):
                catalog = integration.command_handler('catalog', session_id='owner')
                doctor = integration.command_handler('doctor', session_id='owner')
            self.assertIn('Artifact review (artifact): Off', catalog)
            self.assertIn('Session orchestration: off', doctor)
            self.assertIn('Workflow engine: passed', doctor)
            self.assertFalse(list(root.iterdir()))