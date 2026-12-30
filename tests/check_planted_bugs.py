"""Plant one bug at a time in a copy of the code and check that its test fails.

    uv run python tests/check_planted_bugs.py

A test that has never failed proves nothing. The project's own files are not touched.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent.parent


def run_test(code: Path, test: str) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", test],
        cwd=code,
        env={**os.environ, "PYTHONPATH": str(code / "src"), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout


def copy_code(to: Path) -> Path:
    for part in ("src", "tests", "bench", "docs"):
        shutil.copytree(ROOT / part, to / part, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("pyproject.toml", "README.md", "LAB_NOTES.md", "LICENSE"):
        shutil.copy(ROOT / name, to)
    return to


def try_bug(bug: dict[str, str]) -> str:
    """'caught', or what went wrong."""
    with tempfile.TemporaryDirectory(prefix="blamebox-bug-") as folder:
        code = copy_code(Path(folder))
        target = code / bug["file"]
        source = target.read_text()
        if source.count(bug["find"]) != 1:
            return f"cannot plant: the text appears {source.count(bug['find'])} times"
        target.write_text(source.replace(bug["find"], bug["replace"]))
        status, output = run_test(code, bug["test"])
        # 1 is a failed test. Anything else, such as a crash on import, is not a catch.
        if status == 1 and " error" not in output.splitlines()[-1]:
            return "caught"
        return "MISSED: the test still passes" if status == 0 else f"pytest exit code {status}"


def main() -> int:
    bugs = json.loads((ROOT / "tests/planted_bugs.json").read_text())
    with (
        tempfile.TemporaryDirectory(prefix="blamebox-clean-") as folder,
        ThreadPoolExecutor(5) as pool,
    ):
        clean = pool.submit(run_test, copy_code(Path(folder)), "tests")
        results = list(pool.map(try_bug, bugs))
        status, output = clean.result()
    if status != 0:
        print(output)
        print("The tests fail without any bug planted. Fix that first.")
        return 1
    for bug, result in zip(bugs, results, strict=True):
        print(f"{result:8} {bug['why']}\n         {bug['test'].partition('::')[2]}")
    caught = results.count("caught")
    print(f"\n{caught} of {len(bugs)} planted bugs caught")
    return 0 if caught == len(bugs) else 1


if __name__ == "__main__":
    sys.exit(main())
