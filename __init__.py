"""Orchestra's Hermes entry point."""

from .engine.host import OrchestraProvider, SKILL_PATH
from .engine.integration import TOOL_SCHEMA, command_handler, register_operator, session_tool_guard, workflow_tool


def register(ctx):
    def chat_command(raw_args="", *, session_id=None, session_key=None):
        return command_handler(raw_args, session_id=session_id, session_key=session_key,
                               ask_choice=getattr(ctx, "ask_choice", None),
                               inject_message=getattr(ctx, "inject_message", None))

    def chat_workflow(args, session_id=None):
        return workflow_tool(args, session_id=session_id, ensure_goal=getattr(ctx, "ensure_session_goal", None))

    ctx.register_delegation_provider(OrchestraProvider())
    ctx.register_skill("workflow", SKILL_PATH, description="Use for evidence-led software work with Orchestra.")
    ctx.register_tool("orchestra_workflow", "orchestra", TOOL_SCHEMA, chat_workflow)
    ctx.register_hook("pre_tool_call", session_tool_guard)
    ctx.register_command("orchestra", chat_command, description="Control Orchestra for this chat.",
                         args_hint="<help|status|on|off|reset|gates ...|routing ...|afk ...|plan ...>")
    ctx.register_command("orchestrate", chat_command, description="Control orchestration for this chat.",
                         args_hint="<status|on|off|reset>")
    register_operator(ctx)
