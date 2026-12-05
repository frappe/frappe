import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path

_XML_DECLARATION = re.compile(r"<\?xml[^>]*\?>\s*")


def merge_junit_fragments(sources: Sequence[Path], output: Path) -> None:
	"""Combine concatenated xmlrunner JUnit fragments into one valid `<testsuites>` document."""
	root = ET.Element("testsuites")
	for source in sources:
		if not source.exists():
			continue
		body = _XML_DECLARATION.sub("", source.read_text(encoding="utf-8")).strip()
		if not body:
			continue
		wrapped = ET.fromstring(f"<root>{body}</root>")
		for child in wrapped:
			if child.tag == "testsuites":
				for suite in child:
					root.append(suite)
			else:
				root.append(child)

	output.parent.mkdir(parents=True, exist_ok=True)
	ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
