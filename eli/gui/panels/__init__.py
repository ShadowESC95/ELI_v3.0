"""ELI's own windows and panels: the start-up window and what its steps hold, the hardware dock, the settings and agent
windows. Each is imported from its own module; the two asked for from other packages are named here."""
from eli.gui.panels.agent_wizard import AgentEditDialog
from eli.gui.panels.settings import AdvancedSettingsDialog

__all__ = ["AgentEditDialog", "AdvancedSettingsDialog"]
