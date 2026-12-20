"""Manage one Rex profile, retaining the original file across updates."""

from hashlib import sha256
import os
import shutil
from pathlib import Path
import sys
import tempfile


def atomic_write(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        staged.write(content)
    os.replace(staged.name, path)


def install(source, target, action):
    state = target.with_name(f".{target.name}.dotfiles")
    marker = state / "rex-v1.sha256"
    original = state / "original"
    if target.is_symlink() or (target.exists() and not target.is_file()):
        sys.exit(f"Resolve non-regular profile first: {target}")
    if state.is_symlink() or (state.exists() and not state.is_dir()):
        sys.exit(f"Inspect existing backup path: {state}")

    if state.exists():
        expected = {marker}
        if original.exists():
            expected.add(original)
        if set(state.iterdir()) != expected or any(
            item.is_symlink() or not item.is_file() for item in expected
        ):
            sys.exit(f"Inspect existing backup directory: {state}")
        recorded = marker.read_text().split()
        flag = "restore" if original.exists() else "remove"
        if len(recorded) != 2 or recorded[0] != flag or len(recorded[1]) != 64:
            sys.exit(f"Invalid backup metadata: {marker}")
        unchanged = target.exists() and sha256(target.read_bytes()).hexdigest() == recorded[1]
        if action == "rollback":
            if target.exists() and not unchanged:
                with tempfile.NamedTemporaryFile(dir=target.parent, prefix="rex-edits-", delete=False) as edits:
                    target.replace(edits.name)
                    print(f"Saved edits: {edits.name}")
            if original.exists():
                original.replace(target)
            elif unchanged:
                target.unlink()
            marker.unlink()
            state.rmdir()
            return
        if not unchanged:
            sys.exit(f"Profile changed: {target}. Roll back before reinstalling.")
    elif action == "rollback":
        return
    elif target.exists() and action != "replace":
        sys.exit(f"Conflict: {target}. Review it before using --rex replace.")

    profile = source.read_bytes()
    if state.exists():
        if target.read_bytes() == profile:
            return
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        state.mkdir(mode=0o700)
        if target.exists():
            shutil.copy2(target, original)
    flag = "restore" if original.exists() else "remove"
    atomic_write(marker, f"{flag} {sha256(profile).hexdigest()}\n".encode())
    atomic_write(target, profile)


if __name__ == "__main__":
    install(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
