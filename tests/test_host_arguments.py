import unittest

from engine.arguments import attachment_directive


class AttachmentTests(unittest.TestCase):
    def test_images_drive_vision_without_changing_unrelated_tasks(self):
        args = {"tasks": [{"goal": "Draw", "images": ["image.png"], "vision_required": False}, {"goal": "Explain"}]}
        directive = attachment_directive(args)
        self.assertEqual("modify", directive["action"])
        self.assertIs(directive["args"]["tasks"][0]["vision_required"], True)
        self.assertNotIn("vision_required", directive["args"]["tasks"][1])
        self.assertIs(args["tasks"][0]["vision_required"], False)

    def test_top_level_single_goal_preserves_host_single_goal_contract(self):
        self.assertIsNone(attachment_directive({"goal": "Read"}))
        directive = attachment_directive({"goal": "See the supplied screenshot", "images": ["s.png"], "context": "C"})
        self.assertEqual([{"goal": "See the supplied screenshot", "context": "C", "vision_required": True}],
                         directive["args"]["tasks"])

    def test_task_json_string_is_not_a_way_to_hide_attachments(self):
        directive = attachment_directive({"tasks": '[{"goal":"Look", "images":["image.png"]}]'})
        self.assertIs(directive["args"]["tasks"][0]["vision_required"], True)

    def test_malformed_native_shape_refuses_without_echo(self):
        directive = attachment_directive({"tasks": "not JSON"})
        self.assertEqual("block", directive["action"])
        self.assertNotIn("not JSON", directive["message"])
