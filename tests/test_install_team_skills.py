import os
from pathlib import Path
import pty
import runpy
import subprocess
import sys
import tempfile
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
