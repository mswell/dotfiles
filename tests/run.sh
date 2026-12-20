#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." &>/dev/null && pwd)
cd "$ROOT"

bash tests/test_shell_modules.sh
if command -v zsh >/dev/null; then
    bash tests/test_rex_theme.sh
    python3 -c 'import subprocess; subprocess.run(["zsh", "-f", "tests/test_zsh_sessionizer.zsh"], check=True, timeout=30)'
else
    echo "Skipping Ctrl+f tests (requires zsh)"
fi
bash tests/test_rex_install.sh
python3 -B -m unittest discover -s tests -p 'test_rex*.py'
if command -v nvim >/dev/null && nvim --version | grep -E '^NVIM v(0\.([1-9][0-9]+)|[1-9][0-9]*\.)' >/dev/null; then
    nvim --clean -i NONE -n -l tests/test_rex_nvim.lua
else
    echo "Skipping Rex navigation test (requires Neovim 0.10+)"
fi
bash tests/test_recon_pipeline.sh
python3 -m unittest tests/test_mongodb_core.py
python3 tests/test_install_team_skills.py
python3 tests/test_frame_coverage.py
python3 tests/test_prepare_issue_map.py
python3 tests/test_deliver_issue_brief.py
python3 tests/test_team_code_review.py
python3 tests/test_verify_pr.py
python3 tests/test_deliver_spec_dossier.py
python3 tests/test_deliver_spec_learning_routing.py
python3 tests/test_deliver_spec_metrics.py
python3 tests/test_deliver_spec_queue_planner.py
python3 tests/test_deliver_spec_transversal_acceptance.py
python3 tests/test_verify_spec.py
python3 tests/test_team_skills_e2e.py
