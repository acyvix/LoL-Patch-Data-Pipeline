"""Run the whole pipeline in order and finish with a pass/fail summary.

Steps: download -> load (with automatic checks) -> optional audit against
the official notes -> build the dashboard. Stops at the first step that fails.
"""
import argparse
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent


def run(name, script, *args):
    """Run one step, show its output, and return (passed, output)."""
    print(f"\n=== {name} ===", flush=True)
    result = subprocess.run([sys.executable, str(SRC / script), *args],
                            capture_output=True, text=True)
    output = result.stdout + result.stderr
    print(output.rstrip())
    return result.returncode == 0, output


def main():
    parser = argparse.ArgumentParser(description="Run the full pipeline")
    parser.add_argument("--skip-fetch", action="store_true", help="use files already downloaded")
    args = parser.parse_args()

    summary = []
    steps = [] if args.skip_fetch else [("Download", "fetch_data.py")]
    steps += [("Load and check", "load_db.py")]
    for name, script in steps:
        ok, output = run(name, script)
        if not ok:
            summary.append(f"FAILED  {name}: see the error above")
            break
        if script == "load_db.py" and "Loaded patch" not in output:
            summary.append("FAILED  Load: no downloaded data found (run without --skip-fetch)")
            break
        if script == "load_db.py":
            summary.append("OK      Load" if "Checks: all passed" in output
                           else "WARN    Load: read the checks above"
                           if "Checks found problems" in output else "OK      Load")
        else:
            summary.append(f"OK      {name}")
    else:
        ok, output = run("Audit against official notes (optional)", "validate.py")
        if "No expected file" in output:
            summary.append("SKIP    Audit: no expected list for this patch")
        else:
            lines = [l.strip() for l in output.splitlines() if l.strip()]
            line = next((l for l in lines if "correct" in l), lines[-1] if lines else "no output")
            summary.append(f"{'INFO' if ok else 'FAILED'}    Audit: {line}")
        ok, _ = run("Build dashboard", "build_dashboard.py")
        summary.append("OK      Dashboard: open dashboard.html" if ok else "FAILED  Dashboard")

    print("\n=== Summary ===")
    print("\n".join(summary))
    sys.exit(1 if any(s.startswith("FAILED") for s in summary) else 0)


if __name__ == "__main__":
    main()
