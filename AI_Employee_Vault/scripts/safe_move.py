"""
safe_move.py — Safe file copy/move helper for Windows vault paths.

Use this instead of bash cp/mv when operating on vault folders.
MSYS2 Git bash maps D:/ paths to its own internal filesystem,
making files moved via bash cp/mv invisible to Python.

Usage:
  python scripts/safe_move.py copy "D:/AI_Employee_Vault/src/file.md" "D:/AI_Employee_Vault/dst/"
  python scripts/safe_move.py move "D:/AI_Employee_Vault/src/file.md" "D:/AI_Employee_Vault/dst/"
"""

import sys
import shutil
from pathlib import Path


def safe_copy(src: str, dst: str) -> None:
    src_path = Path(src)
    dst_path = Path(dst)
    if dst_path.is_dir():
        dst_path = dst_path / src_path.name
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_path, dst_path)
    print(f"Copied: {src_path.name} -> {dst_path}")


def safe_move(src: str, dst: str) -> None:
    src_path = Path(src)
    dst_path = Path(dst)
    if dst_path.is_dir():
        dst_path = dst_path / src_path.name
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src_path), str(dst_path))
    print(f"Moved: {src_path.name} -> {dst_path}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("Usage: python safe_move.py <copy|move> <src> <dst>")
        sys.exit(1)
    action, src, dst = sys.argv[1], sys.argv[2], sys.argv[3]
    if action == "copy":
        safe_copy(src, dst)
    elif action == "move":
        safe_move(src, dst)
    else:
        print(f"Unknown action: {action}. Use 'copy' or 'move'.")
        sys.exit(1)
