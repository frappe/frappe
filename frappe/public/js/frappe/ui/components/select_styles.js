// badge style per Select value (lowercase keys); unknown values get a guessed color
export const SELECT_STYLES = {
	low: { theme: "gray", icon: "priority-low" },
	medium: { theme: "amber", icon: "priority-medium" },
	high: { theme: "red", icon: "priority-high" },
	urgent: { theme: "red", icon: "priority-urgent" },

	draft: { theme: "gray", icon: "circle-dashed" },
	submitted: { theme: "blue", icon: "send" },
	cancelled: { theme: "red", icon: "circle-x" },
	canceled: { theme: "red", icon: "circle-x" },

	"not started": { theme: "gray", icon: "circle" },
	todo: { theme: "gray", icon: "circle" },
	open: { theme: "gray", icon: "circle" },
	queued: { theme: "gray", icon: "circle-dashed" },
	scheduled: { theme: "gray", icon: "circle-dashed" },
	backlog: { theme: "gray", icon: "circle-dashed" },

	"in progress": { theme: "blue", icon: "circle-dot" },
	working: { theme: "blue", icon: "circle-dot" },
	running: { theme: "blue", icon: "circle-dot" },
	started: { theme: "blue", icon: "circle-dot" },
	processing: { theme: "blue", icon: "circle-dot" },

	"on hold": { theme: "amber", icon: "circle-pause" },
	paused: { theme: "amber", icon: "circle-pause" },
	pending: { theme: "amber", icon: "hourglass" },
	"pending review": { theme: "amber", icon: "eye" },
	"under review": { theme: "amber", icon: "eye" },
	"awaiting approval": { theme: "amber", icon: "user-check" },
	"pending approval": { theme: "amber", icon: "user-check" },
	blocked: { theme: "red", icon: "ban" },
	retrying: { theme: "amber", icon: "loader" },

	done: { theme: "green", icon: "circle-check" },
	success: { theme: "green", icon: "circle-check" },
	completed: { theme: "green", icon: "circle-check" },
	closed: { theme: "green", icon: "circle-check" },
	approved: { theme: "green", icon: "circle-check" },
	resolved: { theme: "green", icon: "circle-check" },
	verified: { theme: "green", icon: "circle-check" },

	// Explicit: fallback would treat "Partially Failed" as a plain failure.
	"partial success": { theme: "amber", icon: "circle-ellipsis" },
	"partially failed": { theme: "amber", icon: "circle-alert" },
	"partially completed": { theme: "amber", icon: "circle-ellipsis" },
	"timed out": { theme: "amber", icon: "clock-alert" },
	timeout: { theme: "amber", icon: "clock-alert" },

	failed: { theme: "red", icon: "circle-x" },
	error: { theme: "red", icon: "circle-x" },
	rejected: { theme: "red", icon: "circle-x" },
	expired: { theme: "red", icon: "clock-alert" },
	overdue: { theme: "red", icon: "timer" },

	active: { theme: "green", icon: "circle-check" },
	enabled: { theme: "green", icon: "circle-check" },
	inactive: { theme: "gray", icon: "circle" },
	disabled: { theme: "gray", icon: "circle-off" },
	archived: { theme: "gray", icon: "archive" },
};
