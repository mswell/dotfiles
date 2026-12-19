import json
import os
from pathlib import Path
import pty
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "setup/install_team_skills.py"
INTERACTIVE_INSTALLER = ROOT / "setup/install_team_skills.sh"
SOURCE = ROOT / ".agents/skills"


class InstallTeamSkillsTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="team skills ")
        self.addCleanup(workspace.cleanup)
        self.project = Path(workspace.name).resolve()

    def run_installer(self, *args):
        return subprocess.run(
            [sys.executable, str(INSTALLER), *args],
            cwd=self.project,
            capture_output=True,
            text=True,
            env={**os.environ, "PI_CODING_AGENT_DIR": str(self.project / "pi")},
        )

    def test_selected_team_skills_are_live_relative_links(self):
        args = ("--skill", "prepare-issue", "--skill", "verify-pr")
        result = self.run_installer(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        installed = self.project / ".agents/skills"
        self.assertEqual({p.name for p in installed.iterdir()}, {"prepare-issue", "verify-pr"})
        for target in installed.iterdir():
            self.assertTrue(target.is_symlink())
            self.assertFalse(Path(os.readlink(target)).is_absolute())
            self.assertEqual((target / "SKILL.md").resolve(), SOURCE / target.name / "SKILL.md")
        result = self.run_installer(*args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_conflicting_copy_is_preserved_before_installing_other_links(self):
        installed = self.project / ".agents/skills"
        existing = installed / "verify-pr"
        existing.mkdir(parents=True)
        personal = existing / "SKILL.md"
        personal.write_text("personal edits")
        result = self.run_installer("--skill", "deliver-issue", "--skill", "verify-pr")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(existing), result.stderr)
        self.assertEqual(personal.read_text(), "personal edits")
        self.assertFalse(os.path.lexists(installed / "deliver-issue"))

    def test_global_links_share_the_checkout_and_honor_pi_override(self):
        installer = runpy.run_path(str(INSTALLER))
        pi_root = self.project / "alternate pi"
        with patch.object(Path, "home", return_value=self.project), patch.dict(
            os.environ, {"PI_CODING_AGENT_DIR": str(pi_root)}
        ):
            self.assertEqual(installer["main"](["--global", "--skill", "team-code-review"]), 0)
        shared = self.project / ".agents/skills/team-code-review"
        pi = pi_root / "skills/team-code-review"
        self.assertTrue(shared.is_symlink())
        self.assertTrue(pi.is_symlink())
        self.assertEqual((pi.parent / os.readlink(pi)).resolve(), shared.resolve())
        self.assertEqual((pi / "SKILL.md").resolve(), SOURCE / "team-code-review/SKILL.md")

    def test_listing_leaves_project_untouched(self):
        result = self.run_installer("--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            set(result.stdout.splitlines()),
            {"prepare-issue", "deliver-issue", "deliver-spec", "team-code-review", "verify-pr", "verify-spec"},
        )
        self.assertFalse((self.project / ".agents").exists())

    def test_deliver_spec_installs_locally_and_globally(self):
        local = self.run_installer("--skill", "deliver-spec")
        self.assertEqual(local.returncode, 0, local.stderr)
        local_link = self.project / ".agents/skills/deliver-spec"
        self.assertTrue(local_link.is_symlink())
        self.assertFalse(Path(os.readlink(local_link)).is_absolute())
        self.assertEqual((local_link / "SKILL.md").resolve(), SOURCE / "deliver-spec/SKILL.md")

        installer = runpy.run_path(str(INSTALLER))
        home_root = self.project / "global home"
        pi_root = self.project / "global pi"
        with patch.object(Path, "home", return_value=home_root), patch.dict(
            os.environ, {"PI_CODING_AGENT_DIR": str(pi_root)}
        ):
            self.assertEqual(installer["main"](["--global", "--skill", "deliver-spec"]), 0)
        shared = home_root / ".agents/skills/deliver-spec"
        pi = pi_root / "skills/deliver-spec"
        self.assertTrue(shared.is_symlink())
        self.assertTrue(pi.is_symlink())
        self.assertEqual((pi.parent / os.readlink(pi)).resolve(), shared.resolve())
        self.assertEqual((pi / "SKILL.md").resolve(), SOURCE / "deliver-spec/SKILL.md")

    def test_verify_spec_installs_locally_and_globally(self):
        local = self.run_installer("--skill", "verify-spec")
        self.assertEqual(local.returncode, 0, local.stderr)
        local_link = self.project / ".agents/skills/verify-spec"
        self.assertTrue(local_link.is_symlink())
        self.assertFalse(Path(os.readlink(local_link)).is_absolute())
        self.assertEqual((local_link / "SKILL.md").resolve(), SOURCE / "verify-spec/SKILL.md")

        installer = runpy.run_path(str(INSTALLER))
        home_root = self.project / "global home"
        pi_root = self.project / "global pi"
        with patch.object(Path, "home", return_value=home_root), patch.dict(
            os.environ, {"PI_CODING_AGENT_DIR": str(pi_root)}
        ):
            self.assertEqual(installer["main"](["--global", "--skill", "verify-spec"]), 0)
        shared = home_root / ".agents/skills/verify-spec"
        pi = pi_root / "skills/verify-spec"
        self.assertTrue(shared.is_symlink())
        self.assertTrue(pi.is_symlink())
        self.assertEqual((pi.parent / os.readlink(pi)).resolve(), shared.resolve())
        self.assertEqual((pi / "SKILL.md").resolve(), SOURCE / "verify-spec/SKILL.md")

    def test_copy_mode_installs_selected_skill_with_scripts_and_preserves_local_edits(self):
        result = self.run_installer("--copy", "--skill", "verify-spec")
        self.assertEqual(result.returncode, 0, result.stderr)
        copied_skill = self.project / ".agents/skills/verify-spec"
        self.assertTrue(copied_skill.is_dir())
        self.assertFalse(copied_skill.is_symlink())
        self.assertTrue((copied_skill / "SKILL.md").is_file())
        self.assertTrue((copied_skill / "scripts/verify_spec_journeys.py").is_file())
        self.assertFalse(any(copied_skill.rglob("__pycache__")))

        # Local edit must never be overwritten when re-running installer.
        skill_md = copied_skill / "SKILL.md"
        skill_md.write_text("local custom edits", encoding="utf-8")
        conflict = self.run_installer("--copy", "--skill", "deliver-spec", "--skill", "verify-spec")
        self.assertNotEqual(conflict.returncode, 0)
        self.assertIn(str(copied_skill), conflict.stderr)
        self.assertEqual(skill_md.read_text(encoding="utf-8"), "local custom edits")
        self.assertFalse(os.path.lexists(self.project / ".agents/skills/deliver-spec"))

    def test_copy_mode_global_copies_shared_and_links_pi(self):
        installer = runpy.run_path(str(INSTALLER))
        home_root = self.project / "global home"
        pi_root = self.project / "global pi"
        with patch.object(Path, "home", return_value=home_root), patch.dict(
            os.environ, {"PI_CODING_AGENT_DIR": str(pi_root)}
        ):
            self.assertEqual(installer["main"](["--global", "--copy", "--skill", "verify-spec"]), 0)
        shared = home_root / ".agents/skills/verify-spec"
        pi = pi_root / "skills/verify-spec"
        self.assertTrue(shared.is_dir())
        self.assertFalse(shared.is_symlink())
        self.assertTrue(pi.is_symlink())
        self.assertEqual((pi.parent / os.readlink(pi)).resolve(), shared.resolve())
        self.assertTrue((pi / "scripts/verify_spec_journeys.py").is_file())

        # Re-running with shared == source (checkout root as home) must be idempotent for relative pi symlinks.
        checkout_pi_root = self.project / "checkout pi"
        with patch.object(Path, "home", return_value=ROOT), patch.dict(
            os.environ, {"PI_CODING_AGENT_DIR": str(checkout_pi_root)}
        ):
            self.assertEqual(installer["main"](["--global", "--copy", "--skill", "verify-spec"]), 0)
            self.assertEqual(installer["main"](["--global", "--copy", "--skill", "verify-spec"]), 0)


def github_heading_slug(heading: str) -> str:
    text = unicodedata.normalize("NFC", heading.strip().lower())
    text = re.sub(r"[`*_~]", "", text)
    # Keep unicode word chars, spaces, and hyphens; drop punctuation.
    cleaned = "".join(
        ch for ch in text if ch == " " or ch == "-" or unicodedata.category(ch)[0] in ("L", "N")
    )
    return cleaned.replace(" ", "-")


def extract_heading_slugs(markdown_text: str) -> set[str]:
    slugs = set()
    counts: dict[str, int] = {}
    in_fence = False
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^#{1,6}\s+(.+?)\s*#*$", line)
        if match:
            base = github_heading_slug(match.group(1))
            count = counts.get(base, 0)
            slug = base if count == 0 else f"{base}-{count}"
            counts[base] = count + 1
            slugs.add(slug)
    return slugs


def extract_markdown_links(markdown_text: str) -> list[str]:
    links = []
    in_fence = False
    for line in markdown_text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in re.finditer(r"(?<!!)\[[^\]]+\]\(([^)]+)\)", line):
            links.append(match.group(1).strip())
    return links


class CleanInstallExecutionAndLinksTest(unittest.TestCase):
    EXPECTED_HELPERS = (
        ("prepare-issue", "scripts/check_journey_map.py"),
        ("deliver-issue", "scripts/check_repro_brief.py"),
        ("team-code-review", "scripts/check_review_findings.py"),
        ("verify-pr", "scripts/verify_ab_reports.py"),
        ("deliver-spec", "scripts/check_frames.py"),
        ("deliver-spec", "scripts/check_dossier.py"),
        ("deliver-spec", "scripts/plan_next_action.py"),
        ("deliver-spec", "scripts/route_learnings.py"),
        ("deliver-spec", "scripts/summarize_metrics.py"),
        ("verify-spec", "scripts/verify_spec_journeys.py"),
    )

    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="clean-install-")
        self.addCleanup(workspace.cleanup)
        self.consumer = Path(workspace.name).resolve()

    def test_clean_copied_installation_runs_all_helpers_without_checkout_fallback(self):
        install = subprocess.run(
            [sys.executable, str(INSTALLER), "--copy"],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(install.returncode, 0, install.stderr)

        installed_root = self.consumer / ".agents/skills"
        for skill, rel_script in self.EXPECTED_HELPERS:
            script_path = installed_root / skill / rel_script
            self.assertTrue(script_path.is_file(), f"Missing installed helper: {script_path}")
            self.assertFalse((installed_root / skill).is_symlink())

        # Stage consumer-local fixtures so nothing reads from ROOT.
        fixtures = self.consumer / "fixtures"
        shutil.copytree(ROOT / "tests/fixtures/verify-pr/references", fixtures / "references")
        shutil.copy2(ROOT / "tests/fixtures/verify-pr/ab_reports_fixture.py", fixtures / "ab_reports_fixture.py")
        shutil.copy2(ROOT / "tests/fixtures/verify-spec/ab_integrated_fixture.py", fixtures / "ab_integrated_fixture.py")
        shutil.copy2(ROOT / "tests/fixtures/prepare-issue/spec-complete.json", fixtures / "spec-complete.json")
        shutil.copy2(ROOT / "tests/fixtures/deliver-issue/bug-ab-selection-vs-download.json", fixtures / "repro-brief.json")
        shutil.copy2(ROOT / "tests/fixtures/team-code-review/async-protected-variant.json", fixtures / "review.json")
        shutil.copy2(ROOT / "tests/fixtures/deliver-spec/head-change-history-and-legacy.json", fixtures / "dossier.json")
        shutil.copy2(ROOT / "tests/fixtures/deliver-spec/queue/resume-open-pr.json", fixtures / "queue.json")
        shutil.copy2(ROOT / "tests/fixtures/deliver-spec/learning/recurring-ab-report-bug.json", fixtures / "learning.json")
        shutil.copy2(ROOT / "tests/fixtures/deliver-spec/metrics/completed-followup-zero-regressions.json", fixtures / "metrics.json")
        shutil.copytree(ROOT / "tests/fixtures/verify-spec/visual", fixtures / "visual")

        # Every helper must run cleanly with cwd=self.consumer and NO checkout fallback.
        checks = [
            [sys.executable, str(installed_root / "prepare-issue/scripts/check_journey_map.py"), str(fixtures / "spec-complete.json")],
            [sys.executable, str(installed_root / "deliver-issue/scripts/check_repro_brief.py"), str(fixtures / "repro-brief.json")],
            [sys.executable, str(installed_root / "team-code-review/scripts/check_review_findings.py"), str(fixtures / "review.json")],
            [
                sys.executable,
                str(installed_root / "verify-pr/scripts/verify_ab_reports.py"),
                "--fixture",
                str(fixtures / "ab_reports_fixture.py"),
                "--reference-dir",
                str(fixtures / "references"),
                "--before-variant",
                "swapped",
                "--after-variant",
                "correct",
                "--json",
            ],
            [
                sys.executable,
                str(installed_root / "deliver-spec/scripts/check_frames.py"),
                str(fixtures / "visual/frames.json"),
                str(fixtures / "visual/evidence.json"),
            ],
            [sys.executable, str(installed_root / "deliver-spec/scripts/check_dossier.py"), str(fixtures / "dossier.json")],
            [sys.executable, str(installed_root / "deliver-spec/scripts/plan_next_action.py"), str(fixtures / "queue.json"), "--json"],
            [sys.executable, str(installed_root / "deliver-spec/scripts/route_learnings.py"), str(fixtures / "learning.json"), "--json"],
            [sys.executable, str(installed_root / "deliver-spec/scripts/summarize_metrics.py"), str(fixtures / "metrics.json"), "--json"],
            [
                sys.executable,
                str(installed_root / "verify-spec/scripts/verify_spec_journeys.py"),
                "--spec-map",
                str(fixtures / "spec-complete.json"),
                "--fixture",
                str(fixtures / "ab_integrated_fixture.py"),
                "--reference-dir",
                str(fixtures / "references"),
                "--revision-kind",
                "final_base",
                "--evaluated-revision",
                "clean1234",
                "--variant",
                "correct",
                "--json",
            ],
        ]
        for cmd in checks:
            proc = subprocess.run(cmd, cwd=self.consumer, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"Helper failed: {cmd}\nstdout={proc.stdout}\nstderr={proc.stderr}")

        # Verify that running verify-pr / verify-spec WITHOUT explicit fixture paths from a clean
        # installed directory does NOT silently fall back to the dotfiles source checkout.
        no_fallback_pr = subprocess.run(
            [
                sys.executable,
                str(installed_root / "verify-pr/scripts/verify_ab_reports.py"),
                "--before-variant",
                "swapped",
                "--after-variant",
                "correct",
                "--json",
            ],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(no_fallback_pr.returncode, 2, no_fallback_pr.stdout + no_fallback_pr.stderr)
        self.assertEqual(json.loads(no_fallback_pr.stdout)["verdict"], "INCONCLUSIVE")
        self.assertNotIn(str(ROOT), no_fallback_pr.stdout)

        no_fallback_spec = subprocess.run(
            [
                sys.executable,
                str(installed_root / "verify-spec/scripts/verify_spec_journeys.py"),
                "--revision-kind",
                "final_base",
                "--evaluated-revision",
                "clean1234",
                "--variant",
                "correct",
                "--json",
            ],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(no_fallback_spec.returncode, 2, no_fallback_spec.stdout + no_fallback_spec.stderr)
        payload = json.loads(no_fallback_spec.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertNotIn(str(ROOT), no_fallback_spec.stdout)

    def test_symlinked_standalone_verify_spec_and_verify_pr_do_not_fallback_to_source_checkout_defaults(self):
        install = subprocess.run(
            [sys.executable, str(INSTALLER), "--skill", "verify-spec", "--skill", "verify-pr"],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(install.returncode, 0, install.stderr)
        installed_spec_script = self.consumer / ".agents/skills/verify-spec/scripts/verify_spec_journeys.py"
        installed_pr_script = self.consumer / ".agents/skills/verify-pr/scripts/verify_ab_reports.py"

        # Without explicit fixture args, symlinked scripts must resolve defaults relative to the
        # consumer workspace, NOT fall back to the dotfiles checkout.
        proc = subprocess.run(
            [
                sys.executable,
                str(installed_spec_script),
                "--revision-kind",
                "final_base",
                "--evaluated-revision",
                "sym1234",
                "--variant",
                "correct",
                "--json",
            ],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertNotIn(str(ROOT), proc.stdout)

        pr_proc = subprocess.run(
            [
                sys.executable,
                str(installed_pr_script),
                "--before-variant",
                "swapped",
                "--after-variant",
                "correct",
                "--json",
            ],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(pr_proc.returncode, 2, pr_proc.stdout + pr_proc.stderr)
        self.assertEqual(json.loads(pr_proc.stdout)["verdict"], "INCONCLUSIVE")
        self.assertNotIn(str(ROOT), pr_proc.stdout)

    def test_standalone_verify_spec_visual_frame_fallback_works_without_deliver_spec(self):
        install = subprocess.run(
            [sys.executable, str(INSTALLER), "--copy", "--skill", "verify-spec"],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(install.returncode, 0, install.stderr)
        self.assertFalse((self.consumer / ".agents/skills/deliver-spec").exists())

        fixtures = self.consumer / "visual-fixtures"
        shutil.copytree(ROOT / "tests/fixtures/verify-pr/references", fixtures / "references")
        shutil.copy2(ROOT / "tests/fixtures/verify-spec/ab_integrated_fixture.py", fixtures / "ab_integrated_fixture.py")
        shutil.copy2(ROOT / "tests/fixtures/prepare-issue/spec-complete.json", fixtures / "spec-complete.json")
        shutil.copytree(ROOT / "tests/fixtures/verify-spec/visual", fixtures / "visual")

        proc = subprocess.run(
            [
                sys.executable,
                str(self.consumer / ".agents/skills/verify-spec/scripts/verify_spec_journeys.py"),
                "--spec-map",
                str(fixtures / "spec-complete.json"),
                "--fixture",
                str(fixtures / "ab_integrated_fixture.py"),
                "--reference-dir",
                str(fixtures / "references"),
                "--visual-inventory",
                str(fixtures / "visual/frames.json"),
                "--visual-evidence",
                str(fixtures / "visual/evidence.json"),
                "--visual-inspection",
                str(fixtures / "visual/inspection-pass.json"),
                "--revision-kind",
                "final_base",
                "--evaluated-revision",
                "abc1234",
                "--variant",
                "correct",
                "--json",
            ],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["visual_coverage"]["status"], "passed")
        self.assertTrue(data["visual_coverage"]["check_frames_ok"])

    def test_installed_skill_docs_and_repo_guides_have_valid_relative_links_and_anchors(self):
        install = subprocess.run(
            [sys.executable, str(INSTALLER), "--copy"],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(install.returncode, 0, install.stderr)

        # Check every installed SKILL.md inside the clean consumer installation.
        installed_skills = sorted((self.consumer / ".agents/skills").glob("*/SKILL.md"))
        self.assertEqual(len(installed_skills), 6)
        for doc_path in installed_skills:
            self._assert_markdown_links_resolve(doc_path, boundary_root=doc_path.parent)

        # Check repository guides that document team skills and harnesses.
        for repo_doc in (ROOT / "docs/agents/team-skills.md", ROOT / "README.md"):
            self._assert_markdown_links_resolve(repo_doc, boundary_root=ROOT)

    def _assert_markdown_links_resolve(self, doc_path: Path, *, boundary_root: Path):
        text = doc_path.read_text(encoding="utf-8")
        own_slugs = extract_heading_slugs(text)
        for target in extract_markdown_links(text):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if target.startswith("#"):
                anchor = target[1:]
                self.assertIn(
                    anchor,
                    own_slugs,
                    f"Broken same-file anchor #{anchor} in {doc_path} (known: {sorted(own_slugs)})",
                )
                continue
            rel_path, _, anchor = target.partition("#")
            resolved = (doc_path.parent / rel_path).resolve()
            self.assertTrue(
                resolved.exists(),
                f"Broken relative link {target!r} in {doc_path} -> {resolved}",
            )
            self.assertTrue(
                resolved == boundary_root.resolve() or boundary_root.resolve() in resolved.parents,
                f"Relative link {target!r} in {doc_path} escapes boundary {boundary_root}: {resolved}",
            )
            if anchor:
                target_slugs = extract_heading_slugs(resolved.read_text(encoding="utf-8"))
                self.assertIn(
                    anchor,
                    target_slugs,
                    f"Broken anchor #{anchor} in {target!r} referenced from {doc_path}",
                )


class InteractiveInstallTest(unittest.TestCase):
    def run_installer(self, responses, *, via_npx=False):
        with tempfile.TemporaryDirectory(prefix="interactive skills ") as workspace:
            project = Path(workspace)
            command = ["bash", str(INTERACTIVE_INSTALLER)]
            if via_npx:
                package = subprocess.run(
                    ["npm", "pack", "--json", "--pack-destination", str(project)],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(package.returncode, 0, package.stderr)
                archive, = project.glob("*.tgz")
                command = [
                    "npm", "exec", "--yes", "--offline", "--cache", str(project / "npm-cache"),
                    "--package", str(archive), "--", "dotfiles",
                ]
            fake_npx = project / "npx"
            fake_npx.write_text(
                '#!/usr/bin/env bash\n'
                '[[ "$PWD" -ef "$TEST_PROJECT" ]] || exit 23\n'
                'printf "npx"\nprintf " <%s>" "$@"\nprintf "\n"\n'
            )
            fake_npx.chmod(0o755)
            master, terminal = pty.openpty()
            try:
                os.write(master, responses)
                result = subprocess.run(
                    command,
                    cwd=project,
                    stdin=terminal,
                    capture_output=True,
                    text=True,
                    env={
                        **os.environ,
                        "PATH": f"{project}:{os.environ['PATH']}",
                        "TEST_PROJECT": str(project),
                    },
                    timeout=30,
                )
            finally:
                os.close(master)
                os.close(terminal)

        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [line[line.index("npx <"):] for line in result.stdout.splitlines() if "npx <" in line]
        return calls, result.stderr

    def test_npx_package_runs_the_interactive_installer_from_the_consumer(self):
        calls, prompts = self.run_installer(b"n\ns\nn\n", via_npx=True)
        self.assertIn("Abrir o catálogo de skills de Matt Pocock? [s/N]", prompts)
        self.assertIn("Instalar poteto/brainmaxxing? [s/N]", prompts)
        self.assertEqual(
            calls,
            [
                "npx <skills@latest> <add> <mswell/dotfiles>",
                "npx <skills@latest> <add> <https://github.com/cursor/plugins/tree/main/pstack/skills>"
                " <--skill> <how> <reflect> <correct>",
            ],
        )

    def test_companions_are_optional(self):
        calls, prompts = self.run_installer(b"n\nn\nn\n")
        self.assertIn("Instalar poteto/brainmaxxing? [s/N]", prompts)
        self.assertEqual(calls, [f"npx <skills@latest> <add> <{ROOT}>"])

    def test_brainmaxxing_can_be_installed_without_other_companions(self):
        calls, _ = self.run_installer(b"n\nn\ns\n")
        self.assertEqual(
            calls,
            [
                f"npx <skills@latest> <add> <{ROOT}>",
                "npx <skills@latest> <add> <poteto/brainmaxxing>",
            ],
        )

    def test_approved_companions_are_installed_in_order(self):
        calls, _ = self.run_installer(b"s\ns\ns\n")
        self.assertEqual(
            calls,
            [
                f"npx <skills@latest> <add> <{ROOT}>",
                "npx <skills@latest> <add> <mattpocock/skills>",
                "npx <skills@latest> <add> <https://github.com/cursor/plugins/tree/main/pstack/skills>"
                " <--skill> <how> <reflect> <correct>",
                "npx <skills@latest> <add> <poteto/brainmaxxing>",
            ],
        )


if __name__ == "__main__":
    unittest.main()
