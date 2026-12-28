"""What is said in or about ELI's rooms, and a correction of what ELI said of itself, tried in this order after the readers of commands; the
last is the command parser's looser reading. Each takes `(text, raw, low, text_l)` and returns a route, or None to pass."""
from __future__ import annotations

from eli.execution.routing.command_parser import route_command_tail
from eli.execution.routing.intents.self_report import route_self_report
from eli.execution.routing.intents.world_games import route_world_games
from eli.execution.routing.intents.world_held import route_world_held
from eli.execution.routing.intents.world_models import route_world_models

INTENT_STAGES = (
    ("world_held", route_world_held),
    ("self_report", route_self_report),
    ("world_games", route_world_games),
    ("world_models", route_world_models),
    ("command_parser_tail", route_command_tail),
)

__all__ = ["INTENT_STAGES"]
