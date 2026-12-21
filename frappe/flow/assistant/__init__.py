# Re-exported so the hooks stay reachable at frappe.flow.assistant.<name>.
from frappe.flow.assistant.assistant import (
	ASSISTANT_AGENT_NAME,
	ASSISTANT_AGENT_TITLE,
	ASSISTANT_INSTRUCTIONS,
	sync_assistant_skills,
	sync_builtin_assistant,
)

__all__ = [
	"ASSISTANT_AGENT_NAME",
	"ASSISTANT_AGENT_TITLE",
	"ASSISTANT_INSTRUCTIONS",
	"sync_assistant_skills",
	"sync_builtin_assistant",
]
