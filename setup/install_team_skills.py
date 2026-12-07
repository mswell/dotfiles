#!/usr/bin/env python3
"""Link the team's skills from this checkout into Codex and pi."""

import argparse
import os
from pathlib import Path
import sys


SKILLS_DIR = Path(__file__).resolve().parents[1] / ".agents" / "skills"


def install_links(skills, names, global_install):
    if global_install:
        shared = Path.home() / ".agents" / "skills"
        pi_dir = os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent"
        pi_skills = Path(pi_dir).expanduser().absolute() / "skills"
    else:
        shared = Path.cwd() / ".agents" / "skills"
        pi_skills = shared

    links = {}
    for name in sorted(names):
        source = skills[name]
        shared_entry = shared / name
        links[shared_entry] = source
        if pi_skills != shared:
            links[pi_skills / name] = shared_entry

    pending = []
    conflicts = []
    for target, source in links.items():
        if target == source:
            continue
        if target.is_symlink():
            linked_path = (target.parent / os.readlink(target)).absolute()
            if linked_path == source or (
                target.exists() and target.resolve() == links.get(source, source).resolve()
            ):
                continue
        if os.path.lexists(target):
            conflicts.append(target)
        else:
            pending.append((target, source))

    if conflicts:
        raise FileExistsError("Já existe uma instalação neste caminho:\n" + "\n".join(map(str, conflicts)))

    for target, source in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        relative_source = os.path.relpath(source, target.parent.resolve())
        try:
            target.symlink_to(relative_source, target_is_directory=True)
        except FileExistsError:
            if not target.is_symlink() or target.resolve() != source.resolve():
                raise
        print(f"{target} -> {relative_source}")

    if not pending:
        print("As skills selecionadas já estão disponíveis.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-g", "--global", dest="global_install", action="store_true", help="Install for all projects")
    parser.add_argument("--skill", action="append", metavar="NAME", help="Select a skill. Repeat to select more.")
    parser.add_argument("--list", action="store_true", help="List available skills")
    args = parser.parse_args(argv)
    skills = {path.parent.name: path.parent for path in SKILLS_DIR.glob("*/SKILL.md")}
    if args.list:
        print(*sorted(skills), sep="\n")
        return 0

    selected = set(args.skill or skills)
    unknown = selected - skills.keys()
    if unknown:
        parser.error(f"Skills desconhecidas: {', '.join(sorted(unknown))}. Use --list para ver as opções.")

    try:
        install_links(skills, selected, args.global_install)
    except OSError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
