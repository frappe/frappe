import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from frappe.testing.junit import merge_junit_fragments
from frappe.testing.parallel import order_modules_lpt, take_next_index


class TestParallelTestingHelpers(unittest.TestCase):
	def test_merge_junit_fragments_combines_multiple_xml_documents(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			frag1 = root / "junit-0.xml"
			frag2 = root / "junit-1.xml"
			out = root / "junit.xml"
			frag1.write_text(
				'<?xml version="1.0" encoding="UTF-8"?>\n'
				'<testsuite name="a" tests="1"><testcase name="t1"/></testsuite>\n'
				'<?xml version="1.0" encoding="UTF-8"?>\n'
				'<testsuite name="b" tests="1"><testcase name="t2"/></testsuite>\n',
				encoding="utf-8",
			)
			frag2.write_text(
				'<?xml version="1.0" encoding="UTF-8"?>\n'
				'<testsuites><testsuite name="c" tests="1"><testcase name="t3"/></testsuite></testsuites>\n',
				encoding="utf-8",
			)

			merge_junit_fragments([frag1, frag2, root / "missing.xml"], out)

			merged = ET.parse(out).getroot()
			self.assertEqual(merged.tag, "testsuites")
			self.assertEqual([s.attrib["name"] for s in merged.findall("testsuite")], ["a", "b", "c"])

	def test_take_next_index_claims_every_index_once_under_concurrency(self):
		with tempfile.TemporaryDirectory() as tmp:
			queue = Path(tmp) / "queue"
			queue.write_text("0", encoding="utf-8")
			total = 40
			claimed: list[int] = []
			lock = threading.Lock()

			def worker():
				while (idx := take_next_index(queue, total)) is not None:
					with lock:
						claimed.append(idx)

			threads = [threading.Thread(target=worker) for _ in range(6)]
			for t in threads:
				t.start()
			for t in threads:
				t.join()

			self.assertEqual(sorted(claimed), list(range(total)))
			self.assertIsNone(take_next_index(queue, total))

	def test_order_modules_lpt_prioritizes_timings_then_test_count(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			small = root / "test_small.py"
			big = root / "test_big.py"
			timed = root / "test_timed.py"
			small.write_text("def test_one(): pass\n", encoding="utf-8")
			big.write_text("def test_1(): pass\ndef test_2(): pass\ndef test_3(): pass\n", encoding="utf-8")
			timed.write_text("def test_slow(): pass\n", encoding="utf-8")

			entries = [
				("app", "app.tests.test_small", small),
				("app", "app.tests.test_big", big),
				("app", "app.tests.test_timed", timed),
			]
			ordered = order_modules_lpt(entries, timings={"test_timed": 42.5})
			self.assertEqual(
				[mod for _app, mod in ordered],
				["app.tests.test_timed", "app.tests.test_big", "app.tests.test_small"],
			)
