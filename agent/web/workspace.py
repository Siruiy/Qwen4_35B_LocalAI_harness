# -*- coding: utf-8 -*-
"""Safe file access for the Workspace panel.

Every path that arrives from the browser is treated as untrusted:

* absolute paths, UNC paths and drive letters are rejected outright;
* ``..`` segments are rejected before resolution;
* the final resolved path must stay inside the Workspace root, which also
  rejects symlinks and junctions that point elsewhere;
* writes are atomic and detect edits made by someone else in the meantime.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from agent.core import IGNORED_DIRS, validate_component

MAX_FILE_BYTES = 512_000
MAX_SAVE_BYTES = 2_000_000
MAX_TREE_ENTRIES = 500
BINARY_SNIFF_BYTES = 8_000
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class WorkspaceError(Exception):
    """An expected, user-facing workspace error carrying an HTTP status."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def normalise_relative(raw: Any) -> str:
    """Return a clean relative POSIX path, or raise ``WorkspaceError``."""
    if raw is None:
        return "."
    text = str(raw).strip()
    if not text:
        return "."
    if "\x00" in text:
        raise WorkspaceError("路径包含非法字符。", 400)
    text = text.replace("\\", "/")
    if text.startswith("//") or text.startswith("/"):
        raise WorkspaceError("不接受绝对路径，请使用 Workspace 内的相对路径。", 400)
    if _DRIVE_RE.match(text):
        raise WorkspaceError("不接受绝对路径，请使用 Workspace 内的相对路径。", 400)
    parts: list[str] = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise WorkspaceError("路径不允许包含 '..'（路径穿越被拒绝）。", 400)
        try:
            validate_component(part)
        except ValueError as exc:
            raise WorkspaceError(f"非法路径组件 {part!r}：{exc}", 400) from exc
        parts.append(part)
    return "/".join(parts) or "."


def resolve(root: Path, raw: Any) -> Path:
    """Resolve a browser-supplied relative path inside ``root``."""
    rel = normalise_relative(raw)
    root_resolved = root.resolve()
    target = (root_resolved / rel).resolve() if rel != "." else root_resolved
    if target != root_resolved and root_resolved not in target.parents:
        raise WorkspaceError("路径超出了 Workspace 范围，访问被拒绝。", 400)
    return target


def relative_to(root: Path, target: Path) -> str:
    return target.relative_to(root.resolve()).as_posix() or "."


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sniff_binary(raw: bytes) -> bool:
    if b"\x00" in raw[:BINARY_SNIFF_BYTES]:
        return True
    sample = raw[:BINARY_SNIFF_BYTES]
    if not sample:
        return False
    control = sum(1 for byte in sample if byte < 9 or (13 < byte < 32))
    return control / len(sample) > 0.15


def _decode(raw: bytes) -> tuple[str, str] | None:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return None


def list_directory(root: Path, raw_path: Any = ".") -> dict[str, Any]:
    target = resolve(root, raw_path)
    if not target.exists():
        raise WorkspaceError("目录不存在。", 404)
    if not target.is_dir():
        raise WorkspaceError("该路径不是目录。", 400)
    entries: list[dict[str, Any]] = []
    truncated = False
    try:
        children = sorted(target.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
    except OSError as exc:
        raise WorkspaceError(f"无法读取目录：{exc}", 500) from exc
    for child in children:
        if child.name in IGNORED_DIRS:
            continue
        try:
            is_dir = child.is_dir()
            stat = child.stat()
        except OSError:
            continue
        try:
            rel = relative_to(root, child)
        except ValueError:
            continue
        entries.append({
            "name": child.name,
            "path": rel,
            "type": "dir" if is_dir else "file",
            "size": None if is_dir else stat.st_size,
            "modified": stat.st_mtime,
        })
        if len(entries) >= MAX_TREE_ENTRIES:
            truncated = True
            break
    return {
        "path": relative_to(root, target),
        "entries": entries,
        "truncated": truncated,
    }


def read_text_file(root: Path, raw_path: Any) -> dict[str, Any]:
    target = resolve(root, raw_path)
    if not target.exists():
        raise WorkspaceError("文件不存在。", 404)
    if not target.is_file():
        raise WorkspaceError("该路径不是文件。", 400)
    try:
        size = target.stat().st_size
        with target.open("rb") as handle:
            raw = handle.read(MAX_FILE_BYTES)
    except OSError as exc:
        raise WorkspaceError(f"无法读取文件：{exc}", 500) from exc
    rel = relative_to(root, target)
    if _sniff_binary(raw):
        return {
            "path": rel,
            "binary": True,
            "size": size,
            "sha256": None,
            "content": None,
            "encoding": None,
            "truncated": False,
            "message": "这是一个二进制文件，无法以文本方式预览。",
        }
    decoded = _decode(raw)
    if decoded is None:
        return {
            "path": rel,
            "binary": True,
            "size": size,
            "sha256": None,
            "content": None,
            "encoding": None,
            "truncated": False,
            "message": "无法将该文件识别为 UTF-8 或 GB18030 文本，已按二进制处理。",
        }
    content, encoding = decoded
    return {
        "path": rel,
        "binary": False,
        "size": size,
        "sha256": _hash_bytes(raw),
        "content": content,
        "encoding": encoding,
        "truncated": size > len(raw),
    }


def save_text_file(root: Path, raw_path: Any, content: str, expected_sha256: str | None) -> dict[str, Any]:
    target = resolve(root, raw_path)
    if target.exists() and not target.is_file():
        raise WorkspaceError("该路径不是文件，无法保存。", 400)
    data = content.encode("utf-8")
    if len(data) > MAX_SAVE_BYTES:
        raise WorkspaceError("内容过大（上限 2 MB）。", 413)

    existed = target.exists()
    current_hash: str | None = None
    if existed:
        try:
            with target.open("rb") as handle:
                current_hash = _hash_bytes(handle.read(MAX_SAVE_BYTES + 1))
        except OSError as exc:
            raise WorkspaceError(f"无法读取当前文件：{exc}", 500) from exc
        if not expected_sha256:
            raise WorkspaceError("保存前必须提供服务端返回的文件校验值。", 400)
        if expected_sha256 != current_hash:
            raise WorkspaceError("文件在编辑期间已被外部修改，已拒绝覆盖。请重新加载后再保存。", 409)
    elif expected_sha256:
        raise WorkspaceError("文件已不存在（可能被外部删除），已拒绝写入。", 409)

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle_fd, temp_name = tempfile.mkstemp(prefix=".dsh-save-", dir=str(target.parent))
        try:
            with os.fdopen(handle_fd, "wb") as handle:
                handle.write(data)
            os.replace(temp_name, target)
        except BaseException:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise WorkspaceError(f"保存失败：{exc}", 500) from exc

    return {
        "path": relative_to(root, target),
        "size": len(data),
        "sha256": _hash_bytes(data),
        "created": not existed,
    }
