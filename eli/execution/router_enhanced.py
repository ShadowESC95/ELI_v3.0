"""Where a message is read into an action: `route(text)` gives {"action", "args", "confidence", "meta"}.

How it is read is in eli/execution/routing/: whole_message.py takes the message apart, reading_order.py says which reader is tried when,
command_parser.py reads a command, and each other file reads one kind of thing."""
from __future__ import annotations

from eli.execution.routing.whole_message import route

route_intent = route_command = classify = route

__all__ = ["classify", "route", "route_command", "route_intent"]
