"""The scripted chat for `serve --demo`: a fixed reply, so the demo makes no API calls."""

def demo_chat(repo, settings):
    from .agent.base import FakeAgent
    from .chat import ChatService
    from .roadmap import RoadmapTool
    from .runner.events import AgentEvent, EventKind

    reply = AgentEvent(EventKind.MESSAGE, {"text": "Demo mode: no agent is running. Start without `--demo` to talk to Claude Code."})
    return ChatService(repo, settings, RoadmapTool(settings.store_command, store_dir=settings.store_dirs, default=settings.store_command_is_default),
                       runner_factory=lambda: FakeAgent([[reply]]), sign_in=lambda: None)
