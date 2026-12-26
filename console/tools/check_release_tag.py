"""Refuse a release build whose git tag disagrees with the Console version.

design decision: a commit is a release when a ``console-v<major.minor.patch>`` tag
(optionally followed by ``-<suffix>``, as in the historical
``console-v0.2.3-20261116``) points at it. Every such tag must carry exactly
``controller_config.__version__``; otherwise packaging stops before anything is
built. Commits without a ``console-v`` tag are test builds and pass unchanged,
and other tags (``windows-candidate-…``, ``tool-…``) are ignored.

Tags come from ``git tag --points-at HEAD`` plus, in GitHub Actions, the tag
that triggered the run (a shallow CI checkout does not fetch other tags).
Only the standard library is used, so CI can run it before the venv exists.
"""
from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Mapping

PROJECT = Path(__file__).resolve().parents[1]
TAG_PREFIX = "console-v"
RELEASE_TAG = re.compile(r"console-v(?P<version>\d+\.\d+\.\d+)(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?")
EXIT_MISMATCH = 2


def console_version(project: Path = PROJECT) -> str:
    """Read ``__version__`` from the source without importing the package."""
    source = project / "src" / "controller_config" / "__init__.py"
    for node in ast.parse(source.read_text(encoding="utf-8")).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "__version__"
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            return node.value.value
    raise ValueError(f"No __version__ string in {source}")


def release_tags(tags: Iterable[str]) -> list[str]:
    return sorted({tag for tag in tags if tag.startswith(TAG_PREFIX)})


def tag_issues(version: str, tags: Iterable[str]) -> list[str]:
    """One line per release tag that does not name ``version``."""
    issues = []
    for tag in release_tags(tags):
        match = RELEASE_TAG.fullmatch(tag)
        if match is None:
            issues.append(f"{tag}: release tags must look like console-v<major.minor.patch>")
        elif match["version"] != version:
            issues.append(f"{tag}: tag says {match['version']}, "
                          f"controller_config.__version__ is {version}")
    return issues


def tags_at_head(project: Path = PROJECT,
                 env: Mapping[str, str] | None = None) -> tuple[list[str], str]:
    """Tags on the commit being built, and a warning if git could not say."""
    env = os.environ if env is None else env
    tags = []
    if env.get("GITHUB_REF_TYPE") == "tag" and env.get("GITHUB_REF_NAME"):
        tags.append(env["GITHUB_REF_NAME"])
    try:
        result = subprocess.run(["git", "tag", "--points-at", "HEAD"], cwd=project,
                                capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return tags, f"could not run git ({exc})"
    if result.returncode != 0:
        return tags, f"git tag failed: {result.stderr.strip()}"
    tags.extend(line.strip() for line in result.stdout.splitlines() if line.strip())
    return tags, ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", type=Path, default=PROJECT,
                        help="software/configurator directory (default: this checkout)")
    parser.add_argument("--tag", action="append", default=None,
                        help="check these tags instead of asking git (repeatable)")
    args = parser.parse_args(argv)

    version = console_version(args.project)
    if args.tag is not None:
        tags, warning = args.tag, ""
    else:
        tags, warning = tags_at_head(args.project)
    if warning:
        print(f"warning: {warning}; treating this as an untagged test build", file=sys.stderr)
    issues = tag_issues(version, tags)
    if issues:
        print("Refusing to build: the release tag does not match the Console version.",
              file=sys.stderr)
        for issue in issues:
            print(f"  {issue}", file=sys.stderr)
        print("Fix the tag or src/controller_config/__init__.py, then build again.",
              file=sys.stderr)
        return EXIT_MISMATCH
    found = release_tags(tags)
    if found:
        print(f"Release build {version}: tag {', '.join(found)} matches.")
    else:
        print(f"Test build {version}: no console-v tag on this commit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
