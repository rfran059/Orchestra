"""Orchestra's Hermes entry point."""

from .engine.host import OrchestraProvider, SKILL_PATH, flag_attachments
from .engine.integration import TOOL_SCHEMA, command_handler, register_operator, workflow_tool


def register(ctx):
    ctx.register_delegation_provider(OrchestraProvider())
    ctx.register_skill("workflow", SKILL_PATH, description="Use for evidence-led software work with Orchestra.")
    ctx.register_tool("orchestra_workflow", "orchestra", TOOL_SCHEMA, workflow_tool)
    ctx.register_hook("pre_tool_call", flag_attachments)
    ctx.register_command("orchestra", command_handler, description="Show Orchestra's active policy summary.")
    register_operator(ctx)
