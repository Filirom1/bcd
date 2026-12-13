#!/usr/bin/env python
import argparse
import os
import subprocess
import sys
import time


def print_header(title):
    print("\n" + "=" * 60)
    print(f" {title:^58}")
    print("=" * 60)


FAST_TEST_MARKER = "not e2e and not slow and not external and not asyncio"
FAST_ASYNC_TEST_MARKER = "asyncio and not e2e and not slow and not external"
SLOW_OR_EXTERNAL_TEST_MARKER = "not e2e and not asyncio and (slow or external)"
SLOW_OR_EXTERNAL_ASYNC_TEST_MARKER = "asyncio and not e2e and (slow or external)"
CLI_E2E_TEST_MARKER = "e2e and external"
BROWSER_SMOKE_MARKER = "browser_smoke"
CI_TRUE_VALUES = {"1", "true", "yes"}


def should_show_logs(verbose):
    """Return whether suite output should stream to the terminal."""
    return verbose or os.environ.get("CI", "").lower() in CI_TRUE_VALUES


def run_command(cmd, name, verbose=False):
    """Run a suite, showing its output only when requested or on failure."""
    if verbose:
        print(f"🚀 Running {name}...")
        print(f"   Command: {' '.join(cmd)}")
    else:
        print(f"🚀 Running {name}... ", end="", flush=True)
    started_at = time.monotonic()

    try:
        if verbose:
            result = subprocess.run(cmd, check=False)
            returncode = result.returncode
            stdout_content = ""
        else:
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=env,
            )
            captured = []
            while True:
                char = process.stdout.read(1)
                if not char and process.poll() is not None:
                    break
                if char:
                    sys.stdout.write(char)
                    sys.stdout.flush()
                    captured.append(char)
            returncode = process.wait()
            stdout_content = "".join(captured)
    except OSError as exc:
        print(f"\n❌ {name} could not start: {exc}")
        return False

    duration = time.monotonic() - started_at
    if returncode == 0:
        if not verbose:
            if stdout_content and not stdout_content.endswith("\n"):
                print()
        print(f"✅ {name} passed in {duration:.1f}s")
        return True

    if not verbose:
        if stdout_content and not stdout_content.endswith("\n"):
            print()
    print(f"❌ {name} failed with exit code {returncode} after {duration:.1f}s")
    if not verbose and stdout_content:
        print("\n--- Captured test output ---")
        print(stdout_content.rstrip())
    print()
    return False


def pytest_command(*paths, marker=None, coverage=False, append_coverage=False, verbose=False):
    """Build an isolated pytest command for one test-suite boundary."""
    command = [sys.executable, "-m", "pytest", *paths]
    if not verbose:
        command.append("-q")
    if marker:
        command.extend(["-m", marker])
    if coverage:
        command.extend(
            [
                "--cov=src",
                "--cov-report=term-missing",
                "--cov-report=html",
                "--cov-report=xml",
            ]
        )
        if append_coverage:
            command.append("--cov-append")
    return command


def python_unit_suite(coverage=False, verbose=False):
    """Return the focused Python unit-test suite."""
    return (
        "Python Pytest (unit)",
        pytest_command(
            "tests/unit",
            "libs/async-z3950/tests",
            marker="not e2e and not asyncio",
            coverage=coverage,
            verbose=verbose,
        ),
    )


def python_test_suites(fast, coverage, verbose=False):
    """Return Python suites split at event-loop and server ownership boundaries.

    Playwright's synchronous API keeps an event loop alive for the lifetime of
    its session fixtures. Running browser E2E tests in the same pytest process
    as pytest-asyncio tests makes their loop lifecycles overlap. The CLI E2E
    suite also owns a real uvicorn process. Each of those suites therefore gets
    its own pytest process.
    """
    suites = [
        (
            "Python Pytest (fast)",
            pytest_command(
                "tests",
                "libs/async-z3950/tests",
                marker=FAST_TEST_MARKER,
                coverage=coverage,
                verbose=verbose,
            ),
        ),
        (
            "Python Pytest (fast async)",
            pytest_command(
                "tests",
                "libs/async-z3950/tests",
                marker=FAST_ASYNC_TEST_MARKER,
                coverage=coverage,
                append_coverage=coverage,
                verbose=verbose,
            ),
        ),
    ]

    if fast:
        return suites

    suites.extend(
        [
            (
                "Python Pytest (slow/external)",
                pytest_command(
                    "tests",
                    marker=SLOW_OR_EXTERNAL_TEST_MARKER,
                    coverage=coverage,
                    append_coverage=coverage,
                    verbose=verbose,
                ),
            ),
            (
                "Python Pytest (slow/external async)",
                pytest_command(
                    "tests",
                    marker=SLOW_OR_EXTERNAL_ASYNC_TEST_MARKER,
                    coverage=coverage,
                    append_coverage=coverage,
                    verbose=verbose,
                ),
            ),
            (
                "CLI end-to-end Pytest",
                pytest_command(
                    "tests/cli/test_e2e_real_data.py",
                    marker=CLI_E2E_TEST_MARKER,
                    coverage=coverage,
                    append_coverage=coverage,
                    verbose=verbose,
                ),
            ),
            (
                "Browser smoke Pytest",
                pytest_command(
                    "tests/e2e",
                    marker=BROWSER_SMOKE_MARKER,
                    coverage=coverage,
                    append_coverage=coverage,
                    verbose=verbose,
                ),
            ),
        ]
    )
    return suites


def main():
    parser = argparse.ArgumentParser(
        description="BCD Unified Test Suite Runner (Python + JavaScript + Godot)"
    )
    parser.add_argument(
        "suite",
        choices=["unit", "python", "js", "godot", "all"],
        help="Test suite to run: 'unit', 'python', 'js', 'godot', or 'all'",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Run fast tests only (skips slow, external, and E2E tests)",
    )
    parser.add_argument(
        "--cov",
        "--coverage",
        action="store_true",
        dest="coverage",
        help="Run with coverage collection enabled",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        "--show-logs",
        action="store_true",
        dest="verbose",
        help="Stream complete test-suite output (enabled automatically in CI)",
    )

    args = parser.parse_args()
    verbose = should_show_logs(args.verbose)

    # Determine which suites to run based on the mandatory 'suite' argument
    run_js_suite = args.suite in ("js", "all")
    run_py_suite = args.suite in ("python", "all")
    run_godot_suite = args.suite in ("godot", "all")
    run_unit_suite = args.suite == "unit"

    success = True

    if run_unit_suite:
        if verbose:
            print_header("Python Unit Test Suite")
        suite_name, unit_cmd = python_unit_suite(args.coverage, verbose)
        if not run_command(unit_cmd, suite_name, verbose):
            success = False

    # 1. Run JavaScript Test Suite
    if run_js_suite:
        if verbose:
            print_header("JavaScript Vitest Suite")
        js_cmd = ["npm", "run"]
        if args.coverage:
            js_cmd.append("test:js:coverage")
        else:
            js_cmd.append("test:js")

        js_ok = run_command(js_cmd, "JavaScript Vitest", verbose)
        if not js_ok:
            success = False

    # 2. Run Python Test Suite
    if run_py_suite:
        if verbose:
            print_header("Python Pytest Suite")
        for suite_name, py_cmd in python_test_suites(args.fast, args.coverage, verbose):
            if not run_command(py_cmd, suite_name, verbose):
                success = False

    # 3. Run Godot headless tests
    if run_godot_suite:
        if verbose:
            print_header("Godot Headless Suite")
        godot_command = [sys.executable, "scripts/run_godot_tests.py"]
        if args.coverage:
            godot_command.append("--coverage")
        godot_ok = run_command(
            godot_command,
            "Godot headless tests",
            verbose,
        )
        if not godot_ok:
            success = False

    # 4. Final Summary
    if verbose:
        print_header("Test Suite Summary")
    if success:
        print("🟢 SUCCESS: All selected test suites passed!")
        sys.exit(0)
    else:
        print("🔴 FAILURE: One or more test suites failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()
