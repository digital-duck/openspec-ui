import sys

from openspec_ui.test_runner import run_tests

PY = sys.executable


def test_passing_command(tmp_path):
    r = run_tests(f"{PY} -c \"print('3 passed')\"", tmp_path)
    assert r.passed and r.exit_code == 0 and "3 passed" in r.output


def test_failing_command_captures_output_and_code(tmp_path):
    r = run_tests(f"{PY} -c \"import sys; print('1 failed'); sys.stderr.write('trace'); sys.exit(2)\"", tmp_path)
    assert not r.passed and r.exit_code == 2
    assert "1 failed" in r.output and "trace" in r.output


def test_runs_in_given_directory(tmp_path):
    (tmp_path / "marker.txt").write_text("x")
    r = run_tests(f"{PY} -c \"import os; print(os.listdir('.'))\"", tmp_path)
    assert "marker.txt" in r.output


def test_missing_command_and_empty_do_not_raise(tmp_path):
    assert run_tests("definitely-not-a-command", tmp_path).exit_code == 127
    assert run_tests("   ", tmp_path).exit_code == 127


def test_timeout(tmp_path):
    r = run_tests(f"{PY} -c \"import time; time.sleep(5)\"", tmp_path, timeout=0.5)
    assert r.exit_code == 124 and "timed out" in r.output


def test_huge_output_truncated(tmp_path):
    r = run_tests(f"{PY} -c \"print('x' * 500000)\"", tmp_path)
    assert r.truncated and len(r.output) < 250_000
