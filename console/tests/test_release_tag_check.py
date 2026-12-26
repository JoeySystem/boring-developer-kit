"""design decision: a release tag that disagrees with __version__ stops packaging;
untagged test builds are unaffected. Signed Mac packages lose -unsigned."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
REPO = PROJECT.parents[1]
TOOL = PROJECT / "tools" / "check_release_tag.py"

spec = importlib.util.spec_from_file_location("check_release_tag", TOOL)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


# --- the rule ----------------------------------------------------------------------

def test_the_version_is_read_from_the_source_without_importing():
    from controller_config import __version__
    assert check.console_version(PROJECT) == __version__


@pytest.mark.parametrize("tags", [
    [],
    ["console-v0.3.2"],
    ["console-v0.3.2-20261125"],
    ["windows-candidate-0.3.1-8d219c43", "tool-20261123.01-ga7323e48-run40", "v0.1.67"],
    ["console-v0.3.2", "windows-candidate-0.3.1-8d219c43"],
])
def test_untagged_or_matching_commits_pass(tags):
    assert check.tag_issues("0.3.2", tags) == []


@pytest.mark.parametrize("tag", ["console-v0.3.1", "console-v0.3.10", "console-v0.3.1-20261125"])
def test_a_release_tag_naming_another_version_is_refused(tag):
    issues = check.tag_issues("0.3.2", [tag])
    assert len(issues) == 1 and tag in issues[0] and "0.3.2" in issues[0]


@pytest.mark.parametrize("tag", ["console-v0.3", "console-v0.3.2.1", "console-vnext", "console-v0.3.2-"])
def test_a_malformed_release_tag_is_refused(tag):
    assert len(check.tag_issues("0.3.2", [tag])) == 1


def test_every_release_tag_on_the_commit_must_match():
    issues = check.tag_issues("0.3.2", ["console-v0.3.2", "console-v0.3.1"])
    assert len(issues) == 1 and "console-v0.3.1" in issues[0]


def test_the_tag_that_triggered_a_github_run_is_checked(tmp_path):
    tags, _ = check.tags_at_head(tmp_path, {"GITHUB_REF_TYPE": "tag",
                                            "GITHUB_REF_NAME": "console-v0.3.1"})
    assert "console-v0.3.1" in tags
    tags, _ = check.tags_at_head(tmp_path, {"GITHUB_REF_TYPE": "branch",
                                            "GITHUB_REF_NAME": "console-v0.3.1"})
    assert "console-v0.3.1" not in tags


# --- the command against a real git repository -------------------------------------

def _git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                   cwd=cwd, check=True, capture_output=True, timeout=30)


@pytest.fixture
def project(tmp_path):
    package = tmp_path / "src" / "controller_config"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('"""x"""\n\n__version__ = "0.3.2"\n', encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "x")
    return tmp_path


def _run(project, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    return subprocess.run([sys.executable, str(TOOL), "--project", str(project), *args],
                          capture_output=True, text=True, timeout=60, env=env)


def test_an_untagged_commit_is_a_test_build(project):
    result = _run(project)
    assert result.returncode == 0, result.stderr
    assert "Test build 0.3.2" in result.stdout


def test_a_matching_tag_is_a_release_build(project):
    _git(project, "tag", "console-v0.3.2")
    _git(project, "tag", "windows-candidate-0.3.1-abcdef12")
    result = _run(project)
    assert result.returncode == 0, result.stderr
    assert "Release build 0.3.2" in result.stdout


def test_a_mismatched_tag_stops_the_build(project):
    _git(project, "tag", "-a", "console-v0.3.1", "-m", "annotated")
    result = _run(project)
    assert result.returncode == check.EXIT_MISMATCH
    assert "console-v0.3.1" in result.stderr and "0.3.2" in result.stderr


def test_explicit_tags_replace_asking_git(project):
    _git(project, "tag", "console-v0.3.1")
    assert _run(project, "--tag", "console-v0.3.2").returncode == 0
    assert _run(project, "--tag", "console-v0.3.0").returncode == check.EXIT_MISMATCH


def test_outside_git_it_warns_and_treats_the_build_as_untagged(tmp_path):
    package = tmp_path / "src" / "controller_config"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('__version__ = "0.3.2"\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    env["GIT_CEILING_DIRECTORIES"] = str(tmp_path.parent)
    result = subprocess.run([sys.executable, str(TOOL), "--project", str(tmp_path)],
                            capture_output=True, text=True, timeout=60, env=env)
    assert result.returncode == 0
    assert "warning" in result.stderr


# --- where the check is wired in ------------------------------------------------------

def test_the_mac_build_checks_the_tag_before_removing_the_previous_build():
    script = (PROJECT / "deploy" / "build_macos.sh").read_text(encoding="utf-8")
    call = script.index('"$PYTHON" "$PROJECT_DIR/tools/check_release_tag.py" --project "$PROJECT_DIR"')
    assert script.index('version("Nuitka") == "4.2.1"') < call
    assert call < script.index('rm -rf -- "$BUILD_DIR" "$DIST_DIR"')
    assert script.startswith("#!/bin/sh\nset -eu\n")  # a failed check ends the script


def test_the_windows_build_checks_the_tag_before_removing_the_previous_build():
    script = (PROJECT / "deploy" / "build_windows.ps1").read_text(encoding="utf-8")
    call = script.index("tools\\check_release_tag.py') --project $ProjectDir")
    assert "throw 'Release tag does not match controller_config.__version__'" in script[call:call + 200]
    assert call < script.index("Remove-Item -LiteralPath $Target -Recurse -Force")


@pytest.mark.skip(reason="检查私有仓库的 CI 配置，公开仓库没有")
def test_ci_builds_console_tags_and_checks_them_before_the_tests():
    workflow = (REPO / ".github" / "workflows" / "windows-candidate.yml").read_text(encoding="utf-8")
    assert "tags: ['console-v*']" in workflow
    check_step = workflow.index("python tools/check_release_tag.py")
    assert workflow.index("actions/setup-python") < check_step
    assert check_step < workflow.index("pip install -e")
    assert check_step < workflow.index("build_windows.ps1")


# --- the Mac artifact name follows the signature --------------------------------------

def _artifact_name(**env):
    script = (PROJECT / "deploy" / "build_macos.sh").read_text(encoding="utf-8")
    head = script.split('\nSTAGE_ROOT=""\n', 1)[0]
    base = {k: v for k, v in os.environ.items()
            if not k.startswith(("BORING_CONSOLE_", "BORING_MACOS_"))}
    result = subprocess.run(["sh", "-c", head + '\nprintf "%s" "$ARTIFACT_BASENAME"\n'],
                            capture_output=True, text=True, timeout=30, cwd=PROJECT,
                            env={**base, **env})
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("origin, product", [("official", "BORING-Console"),
                                             ("custom", "BORING-Console-DIY")])
@pytest.mark.skip(reason="社区版打包脚本只出社区版，包名不同")
def test_signed_packages_drop_unsigned_from_the_name(origin, product):
    assert _artifact_name(BORING_CONSOLE_BUILD_ORIGIN=origin) == f"{product}-macOS-unsigned"
    assert _artifact_name(BORING_CONSOLE_BUILD_ORIGIN=origin,
                          BORING_MACOS_SIGN_IDENTITY="-") == f"{product}-macOS-unsigned"
    assert _artifact_name(BORING_CONSOLE_BUILD_ORIGIN=origin,
                          BORING_MACOS_SIGN_IDENTITY="Developer ID Application: Example (TEAMID1234)"
                          ) == f"{product}-macOS"


@pytest.mark.skip(reason="社区版打包脚本只出社区版，包名不同")
def test_development_packages_keep_their_dated_name():
    for identity in ("", "Developer ID Application: Example (TEAMID1234)"):
        assert _artifact_name(BORING_CONSOLE_BUILD_ORIGIN="official",
                              BORING_CONSOLE_DEV_BUILD="豆包联动",
                              BORING_CONSOLE_DEV_DATE="20261125",
                              BORING_MACOS_SIGN_IDENTITY=identity
                              ) == "BORING-Console-Dev-macOS-20261125"


def test_a_developer_id_build_signs_the_disk_image_before_notarising_it():
    script = (PROJECT / "deploy" / "build_macos.sh").read_text(encoding="utf-8")
    sign = script.index('/usr/bin/codesign --force --timestamp -s "$BORING_MACOS_SIGN_IDENTITY" \\\n'
                        '    "$STAGE_DIST/$ARTIFACT_BASENAME.dmg"')
    assert script.index("hdiutil create") < sign < script.index("xcrun notarytool submit")
    guard = script.rindex('if [ -n "${BORING_MACOS_SIGN_IDENTITY:-}" ]; then', 0, sign)
    assert script[guard:sign].count("\n") <= 3  # only Developer ID builds sign it
