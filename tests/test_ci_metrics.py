"""The published numbers must match what pytest actually did."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("ci_metrics", ROOT / "scripts" / "ci_metrics.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="4" failures="0" errors="2" skipped="1" time="1.5">
    <testcase classname="tests.test_api" name="test_one" time="0.1" />
    <testcase classname="tests.test_api" name="test_two" time="0.2" />
    <testcase classname="tests.test_api" name="test_three" time="0.3">
      <skipped type="pytest.skip" message="needs postgres" />
    </testcase>
    <testcase classname="tests.test_api" name="test_four" time="0.4" />
  </testsuite>
</testsuites>
"""


def test_suite_errors_are_not_counted_as_failures(tmp_path):
    metrics = _load()
    path = tmp_path / "report.xml"
    path.write_text(JUNIT, encoding="utf-8")
    counts = metrics.read_junit(path)
    assert counts["total"] == 4
    assert counts["failed"] == 0, "a suite's errors attribute is not a failure count"
    assert counts["passed"] == 3
    assert counts["skipped"] == 1
    assert counts["errors"] == 0


def test_a_real_failure_is_counted(tmp_path):
    metrics = _load()
    path = tmp_path / "report.xml"
    path.write_text(
        '<?xml version="1.0"?><testsuite tests="2" failures="1" errors="0">'
        '<testcase name="ok" time="0.1" />'
        '<testcase name="bad" time="0.1"><failure message="boom" /></testcase>'
        "</testsuite>",
        encoding="utf-8",
    )
    counts = metrics.read_junit(path)
    assert counts["failed"] == 1
    assert counts["passed"] == 1
