import frappe


def execute():
	# Letter heads are now split into DocType and Report ones; existing ones all became DocType.
	set_default_report_letter_head()
	move_report_letter_head_links()


def set_default_report_letter_head():
	if frappe.db.exists("Letter Head", {"letter_head_for": "Report", "is_default": 1}):
		return

	default = frappe.db.get_value(
		"Letter Head", {"letter_head_for": "DocType", "is_default": 1, "disabled": 0}
	)
	if not default:
		return

	name = get_report_letter_head(default)
	if not name:
		return

	letter_head = frappe.get_doc("Letter Head", name)
	letter_head.is_default = 1
	letter_head.save(ignore_permissions=True)


def move_report_letter_head_links():
	# Report.letter_head was renamed to default_letter_head; its old column still holds the values.
	if not frappe.db.has_column("Report", "letter_head"):
		return

	Report = frappe.qb.DocType("Report")
	reports = (
		frappe.qb.from_(Report)
		.select(Report.name, Report.letter_head)
		.where(Report.is_standard == "No")
		.where(Report.letter_head.isnotnull() & (Report.letter_head != ""))
		.where(Report.default_letter_head.isnull() | (Report.default_letter_head == ""))
		.run(as_dict=True)
	)

	for report in reports:
		if not frappe.db.exists("Letter Head", {"name": report.letter_head, "disabled": 0}):
			continue

		if name := get_report_letter_head(report.letter_head):
			frappe.db.set_value("Report", report.name, "default_letter_head", name, update_modified=False)


def get_report_letter_head(name: str) -> str | None:
	if frappe.db.get_value("Letter Head", name, "letter_head_for") == "Report":
		return name

	copy_name = f"{name} - Report"
	if existing := frappe.db.get_value(
		"Letter Head", copy_name, ["letter_head_for", "disabled"], as_dict=True
	):
		return copy_name if existing.letter_head_for == "Report" and not existing.disabled else None

	# Copy instead of converting, so documents keep printing with the original.
	letter_head = frappe.copy_doc(frappe.get_doc("Letter Head", name))
	letter_head.letter_head_name = copy_name
	letter_head.letter_head_for = "Report"
	letter_head.standard = "No"
	letter_head.module = None
	letter_head.is_default = 0
	letter_head.insert(ignore_permissions=True)
	return copy_name
