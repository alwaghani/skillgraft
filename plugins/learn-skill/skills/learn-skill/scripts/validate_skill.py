#!/usr/bin/env python3
"""Validate Agent Skill folders against the Agent Skills spec and Claude Code rules.

Usage:
    python3 -I validate_skill.py <skill-dir> [<skill-dir> ...]
    python3 -I validate_skill.py                 # discover .claude/skills/*/SKILL.md

Exit code 0 when there are no errors (warnings allowed), 1 otherwise.
Standard library only. Run with -I so files in the target repository cannot
shadow imported modules.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_BODY_LINES = 500
TOC_LINES = 100          # official: reference files longer than 100 lines
MAX_REFERENCE_KB = 1024  # warn above 1 MiB of bundled reference material
RESERVED_NAME_WORDS = ("anthropic", "claude", "synced")
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
XML_TAG_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")
TODO_RE = re.compile(r"\b(TODO|FIXME|XXX|TBD)\b")
TOC_HEADING_RE = re.compile(r"^#{1,6}\s+(table of contents|contents)\s*$", re.I | re.M)
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
CODE_SPAN_RE = re.compile(r"`([^`\n]+)`")
REF_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.\\/-])"
    r"((?:~|/)?(?:(?:\.\.?)/)*(?:references|scripts|assets)[\\/]"
    r"[^\s)\]>`\"',;]+)"
)
TOP_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+):(.*)$")
REF_PREFIXES = ("references/", "scripts/", "assets/", "./references/", "./scripts/", "./assets/")
BLOCK_MARKERS = {"|", ">", "|-", ">-", "|+", ">+"}


# --------------------------------------------------------------------------- io


def read_text_file(path: Path) -> tuple[str, str | None]:
    """Read text, tolerating BOM and non-UTF8 files. Returns (text, warning)."""
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig"), None
    except UnicodeDecodeError:
        return data.decode("latin-1"), "not valid UTF-8; decoded as latin-1"


# ------------------------------------------------------------------ frontmatter


def _strip_inline_comment(value: str) -> str:
    """Drop a trailing # comment, respecting quoted strings."""
    out: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(value):
        ch = value[i]
        if quote:
            out.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < len(value):
                out.append(value[i + 1])
                i += 2
                continue
            if ch == quote:
                if quote == "'" and i + 1 < len(value) and value[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "#" and (i == 0 or value[i - 1] in " \t"):
            break
        out.append(ch)
        i += 1
    return "".join(out).rstrip()


def _unquote(value: str) -> tuple[str, bool]:
    value = value.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        try:
            return json.loads(value), True
        except json.JSONDecodeError:
            return value[1:-1], True
    if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
        return value[1:-1].replace("''", "'"), True
    return value, False


def _fold_block(lines: list[str], style: str) -> str:
    indents = [len(line) - len(line.lstrip()) for line in lines if line.strip()]
    indent = min(indents) if indents else 0
    content = [line[indent:] if line.strip() else "" for line in lines]
    if style == "|":
        return "\n".join(content).strip("\n")
    parts: list[str] = []
    buffer: list[str] = []
    for line in content:
        if line.strip():
            buffer.append(line.strip())
        else:
            if buffer:
                parts.append(" ".join(buffer))
                buffer = []
            parts.append("")
    if buffer:
        parts.append(" ".join(buffer))
    return "\n".join(parts).strip()


def parse_frontmatter(text: str):
    """Return (data, body, error, duplicates). Handles common YAML subset."""
    text = text.lstrip("﻿")
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != "---":
        return {}, text, "file does not start with YAML frontmatter (---)", []

    end = None
    for i in range(1, len(lines)):
        stripped = lines[i].rstrip()
        if stripped == "---" or stripped == "...":
            end = i
            break
    if end is None:
        return {}, text, "frontmatter is not closed with --- or ...", []

    data: dict[str, str | None] = {}
    duplicates: list[str] = []
    key: str | None = None
    i = 1
    while i < end:
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue

        if raw[0] in " \t":
            # Continuation of a plain scalar; YAML folds it with a space.
            if key is not None:
                part = raw.strip()
                current = data.get(key) or ""
                data[key] = f"{current} {part}".strip() if current else part
            i += 1
            continue

        match = TOP_KEY_RE.match(raw)
        if not match:
            i += 1
            continue

        key = match.group(1).strip()
        rest = match.group(2)
        if key in data:
            duplicates.append(key)

        marker = _strip_inline_comment(rest).strip()
        if marker in BLOCK_MARKERS:
            block: list[str] = []
            i += 1
            while i < end:
                line = lines[i]
                if line.strip() == "":
                    block.append("")
                    i += 1
                    continue
                if line[0] in " \t":
                    block.append(line)
                    i += 1
                    continue
                break
            data[key] = _fold_block(block, marker[0])
            continue

        value, quoted = _unquote(_strip_inline_comment(rest))
        data[key] = None if (not quoted and value.lower() in {"null", "~"}) else value
        i += 1

    return data, "\n".join(lines[end + 1:]), None, duplicates


# ------------------------------------------------------------------- references


def fenced_text(body: str) -> str:
    """Return only the contents of fenced code blocks."""
    out: list[str] = []
    fence: str | None = None
    for line in body.splitlines():
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
                continue
            if marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
                continue
        if fence is not None:
            out.append(line)
    return "\n".join(out)


def strip_code_and_comments(body: str) -> str:
    """Blank out fenced code and HTML comments so examples are not validated."""
    out: list[str] = []
    fence: str | None = None
    for line in body.splitlines():
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
                out.append("")
                continue
            if marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
                out.append("")
                continue
        out.append("" if fence is not None else line)
    text = "\n".join(out)
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def link_spans(text: str):
    """Yield (start, end, target) for inline markdown links.

    Handles angle-bracket destinations and balanced parentheses, so a filename
    such as references/a(b).md is not truncated at the first closing paren.
    """
    i = 0
    while True:
        idx = text.find("](", i)
        if idx == -1:
            return
        start = idx
        j = idx + 2
        while j < len(text) and text[j] in " \t":
            j += 1
        if j >= len(text):
            return

        if text[j] == "<":
            close_angle = text.find(">", j + 1)
            if close_angle == -1:
                i = j + 1
                continue
            end = text.find(")", close_angle + 1)
            if end == -1:
                i = close_angle + 1
                continue
            yield start, end + 1, text[j + 1:close_angle], True
            i = end + 1
            continue

        depth = 0
        k = j
        while k < len(text):
            ch = text[k]
            if ch == "\\":
                k += 2
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    break
                depth -= 1
            elif ch in " \t\n" and depth == 0:
                break
            k += 1
        if k >= len(text):
            return
        end = text.find(")", k)
        if end == -1:
            return
        target = text[j:k]
        valid = bool(target) and not any(char.isspace() for char in target)
        if valid and text[k] in " \t\n":
            # A space outside angle brackets is only legal before a quoted title.
            tail = text[k:end].strip()
            valid = (
                len(tail) >= 2
                and tail[0] == tail[-1]
                and tail[0] in "\"'"
            )
        yield start, end + 1, target, valid
        i = end + 1


def strip_links(text: str) -> str:
    """Remove inline link destinations, leaving the label and surrounding text."""
    spans = list(link_spans(text))
    if not spans:
        return text
    out: list[str] = []
    last = 0
    for start, end, _target, _valid in spans:
        out.append(text[last:start])
        out.append("]")
        last = end
    out.append(text[last:])
    return "".join(out)


def _clean_candidate(value: str) -> str:
    value = value.rstrip(".,;:)`'\"")
    return re.sub(r":\d+(?::\d+)?$", "", value)


def _normalize_embedded(token: str, preceding: str) -> str:
    """A slash inside a longer path is a separator, not an absolute root."""
    if token.startswith("/") and preceding and (
        preceding.isalnum() or preceding in "._-"
    ):
        return token.lstrip("/")
    return token


def scan_refs(text: str) -> set[str]:
    """Strong references: prose and markdown links outside inline code."""
    candidates: set[str] = set()

    for _start, _end, target, valid in link_spans(text):
        if not valid:
            continue
        target = target.strip().split("#", 1)[0].split("?", 1)[0]
        if target.replace("\\", "/").lstrip("./").startswith(REF_PREFIXES[0:3]):
            candidates.add(target)

    text_without_links = strip_links(text)
    # Inline code is handled as weak references by extract_code_span_refs.
    text_for_tokens = CODE_SPAN_RE.sub(" ", text_without_links)

    for match in REF_TOKEN_RE.finditer(text_for_tokens):
        prefix = text_for_tokens[max(0, match.start() - 12):match.start()]
        if "://" in prefix:
            continue
        if re.search(r"[?&][A-Za-z0-9_]+=$", prefix):
            continue
        token = match.group(1).split("#", 1)[0].split("?", 1)[0]
        token = re.sub(r":\d+(?::\d+)?$", "", token)
        if token.startswith("/") and match.start() > 0:
            token = _normalize_embedded(token, text_for_tokens[match.start() - 1])
        candidates.add(token)

    return {_clean_candidate(c) for c in candidates if c.strip()}


def extract_code_span_refs(body: str) -> set[str]:
    """Weak references inside inline code: spaced paths and command arguments.

    Counted only when they resolve locally, so examples such as
    scripts/a.py --flag never become missing-file errors.
    """
    text = strip_code_and_comments(body)
    refs: set[str] = set()
    for match in CODE_SPAN_RE.finditer(text):
        span = match.group(1).strip()
        norm = re.sub(r"^(?:\.{1,2}/)+", "", span.replace("\\", "/"))
        if norm.startswith(("references/", "scripts/", "assets/")):
            refs.add(_clean_candidate(span))
        for embedded in re.finditer(
            r"/((?:references|scripts|assets)/[^\s)\]>`\"',;]+)", span
        ):
            refs.add(_clean_candidate(embedded.group(1)))
        for token_match in REF_TOKEN_RE.finditer(span):
            token = token_match.group(1).split("#", 1)[0].split("?", 1)[0]
            token = _clean_candidate(token)
            if token.startswith("/") and token_match.start() > 0:
                token = _normalize_embedded(token, span[token_match.start() - 1])
            refs.add(token)
    return refs


def extract_references(body: str) -> set[str]:
    """Strong references: prose, links, code spans outside fences."""
    return scan_refs(strip_code_and_comments(body))


def extract_fenced_references(body: str) -> set[str]:
    """Weak references: commands in code fences. Counted when they exist, ignored when not."""
    text = fenced_text(body)
    refs = scan_refs(text)
    # Commands often embed a skill path after other path segments, e.g.
    # .../learn-skill/scripts/validate_skill.py; the token regex deliberately
    # ignores those in prose, but here they are safe to count when they exist.
    for match in re.finditer(
        r"/((?:references|scripts|assets)/[^\s)\]>`\"',;]+)", text
    ):
        refs.add(_clean_candidate(match.group(1)))
    return refs - extract_references(body)


def extract_embedded_references(body: str) -> set[str]:
    """Path segments embedded after other segments, e.g. .../skill/scripts/x.py."""
    refs: set[str] = set()
    for match in re.finditer(
        r"/((?:references|scripts|assets)/[^\s)\]>`\"',;]+)", body
    ):
        refs.add(_clean_candidate(match.group(1)))
    return refs


def is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def classify_ref(skill_dir: Path, project_root: Path | None, ref: str):
    """Return (kind, normalized): local | project | missing | escape | absolute."""
    norm = ref.replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    if norm.startswith(("/", "~")):
        return "absolute", norm
    if norm.startswith(("http://", "https://", "mailto:")):
        return "external", norm

    target = skill_dir / norm
    resolved = target.resolve()
    if not is_within(resolved, skill_dir):
        return "escape", norm
    if target.exists():
        return "local", norm
    if project_root is not None and (project_root / norm).exists():
        return "project", norm
    return "missing", norm


# ----------------------------------------------------------------- containment


def git_root_for(path: Path) -> Path | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        return Path(out) if out else None
    except (OSError, subprocess.CalledProcessError):
        return None


def find_project_root(skill_dir: Path) -> Path | None:
    """Find a git root without following a symlinked skill directory."""
    for ancestor in [skill_dir, *skill_dir.parents]:
        if not ancestor.is_dir() or ancestor.is_symlink():
            continue
        root = git_root_for(ancestor)
        if root:
            return root
    return None


def package_root(skill_dir: Path) -> Path | None:
    """The directory that owns the .claude/skills tree containing this skill.

    For a nested skill such as apps/web/.claude/skills/deploy this is apps/web,
    so its scripts/build.sh resolves against apps/web rather than the git root.
    """
    parent = skill_dir.parent
    if parent.name == "skills" and parent.parent.name == ".claude":
        return parent.parent.parent
    return find_project_root(skill_dir)


def config_root() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))


def containment_issues(skill_dir: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    real = skill_dir.resolve()

    if skill_dir.is_symlink():
        errors.append(
            f"{skill_dir.name}: skill directory is a symlink; edit the real path inside the repo"
        )

    project_root = find_project_root(skill_dir)
    if project_root is not None:
        if not is_within(real, project_root):
            errors.append(
                f"{skill_dir.name}: resolves outside the repository "
                f"({real} is not under {project_root.resolve()})"
            )
    elif not is_within(real, config_root()):
        # A project does not have to be a git repository. Symlinks are still
        # rejected above and every reference is checked below, so this is a
        # caveat rather than a failure.
        warnings.append(
            f"{skill_dir.name}: not inside a git repository; containment checked "
            "only for symlinks and references"
        )

    for sub in ("references", "scripts", "assets"):
        directory = skill_dir / sub
        if directory.is_symlink() and not is_within(directory.resolve(), skill_dir):
            errors.append(
                f"{skill_dir.name}: {sub}/ is a symlink that escapes the skill directory"
            )

    if is_within(real, config_root() / "plugins"):
        errors.append(
            f"{skill_dir.name}: points into the plugin cache, which is read-only"
        )
    return errors, warnings


# -------------------------------------------------------------------- validate


def validate(skill_dir: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    name = skill_dir.resolve().name

    if not skill_dir.is_dir():
        return [f"{skill_dir}: not a directory"], warnings
    containment_errors, containment_warnings = containment_issues(skill_dir)
    errors.extend(containment_errors)
    warnings.extend(containment_warnings)

    skill_file = skill_dir / "SKILL.md"
    if not skill_file.is_file():
        return errors + [f"{name}: missing SKILL.md"], warnings
    if skill_file.is_symlink() and not is_within(skill_file.resolve(), skill_dir):
        errors.append(f"{name}: SKILL.md is a symlink that escapes the skill directory")

    text, encoding_warning = read_text_file(skill_file)
    if encoding_warning:
        warnings.append(f"{name}: SKILL.md {encoding_warning}")

    data, body, error, duplicates = parse_frontmatter(text)
    if error:
        return errors + [f"{name}: {error}"], warnings
    for dup in sorted(set(duplicates)):
        warnings.append(f"{name}: duplicate frontmatter key '{dup}' (last one wins)")

    skill_name = data.get("name")
    description = data.get("description")

    if skill_name is None:
        warnings.append(
            f"{name}: frontmatter has no 'name'; Claude Code falls back to the "
            "directory name, but the Agent Skills spec requires it"
        )
    else:
        if not isinstance(skill_name, str) or not NAME_RE.match(skill_name):
            errors.append(f"{name}: name '{skill_name}' must be lowercase kebab-case")
        elif len(skill_name) > MAX_NAME:
            errors.append(f"{name}: name exceeds {MAX_NAME} characters")
        if skill_name != name:
            warnings.append(
                f"{name}: name '{skill_name}' does not match directory name"
            )
        lowered = str(skill_name).lower()
        if any(word in lowered for word in RESERVED_NAME_WORDS):
            warnings.append(
                f"{name}: name contains a reserved word ({', '.join(RESERVED_NAME_WORDS)})"
            )

    if description is None:
        errors.append(f"{name}: frontmatter is missing 'description'")
    else:
        desc = str(description)
        if not desc.strip():
            errors.append(f"{name}: description is empty")
        if len(desc) > MAX_DESCRIPTION:
            errors.append(
                f"{name}: description is {len(desc)} chars (max {MAX_DESCRIPTION})"
            )
        if XML_TAG_RE.search(desc):
            errors.append(f"{name}: description must not contain XML tags")
        if len(desc.strip()) < 40:
            warnings.append(
                f"{name}: description looks too short to guide triggering"
            )

    compatibility = data.get("compatibility")
    if compatibility is not None and len(str(compatibility)) > 500:
        errors.append(f"{name}: compatibility exceeds 500 characters")

    body_lines = len(body.strip().splitlines())
    if body_lines > MAX_BODY_LINES:
        warnings.append(
            f"{name}: body is {body_lines} lines; move detail into references/ "
            f"above {MAX_BODY_LINES}"
        )

    cleaned = strip_code_and_comments(body)
    if TODO_RE.search(cleaned):
        warnings.append(f"{name}: contains TODO/FIXME markers")

    project_root = package_root(skill_dir)
    referenced: set[str] = set()
    for ref in sorted(extract_references(body)):
        kind, norm = classify_ref(skill_dir, project_root, ref)
        if kind == "external":
            continue
        if kind == "absolute":
            errors.append(f"{name}: absolute path is not portable: {ref}")
            continue
        if kind == "escape":
            errors.append(f"{name}: reference escapes the skill directory: {ref}")
            continue
        if kind == "missing":
            errors.append(f"{name}: referenced file not found: {ref}")
            continue
        if kind == "project":
            if norm.startswith("references/"):
                warnings.append(
                    f"{name}: {ref} resolved at the project root, not inside the skill"
                )
            continue
        key = norm
        referenced.add(key)
        target = skill_dir / norm
        if target.is_dir():
            continue
        if target.is_symlink() and not is_within(target.resolve(), skill_dir):
            errors.append(f"{name}: reference is a symlink out of the skill: {ref}")
            continue
        if norm.startswith("references/") and "/" in norm[len("references/"):]:
            warnings.append(f"{name}: reference nested more than one level: {ref}")
        if target.suffix == ".md" and target.is_file():
            ref_text, ref_encoding = read_text_file(target)
            if ref_encoding:
                warnings.append(f"{name}: {ref} {ref_encoding}")
            ref_lines = len(ref_text.splitlines())
            if ref_lines > TOC_LINES and not TOC_HEADING_RE.search(ref_text):
                warnings.append(
                    f"{name}: {ref} is {ref_lines} lines; add a table of contents"
                )
            for nested in sorted(
                scan_refs(ref_text) | extract_code_span_refs(ref_text)
            ):
                nested_kind, nested_norm = classify_ref(
                    skill_dir, project_root, nested
                )
                if nested_kind == "local" and (skill_dir / nested_norm).is_file():
                    referenced.add(nested_norm)
                elif nested_kind == "missing" and nested_norm.startswith("references/"):
                    warnings.append(
                        f"{name}: {ref} points at missing file: {nested}"
                    )
        if target.is_file() and target.stat().st_size > MAX_REFERENCE_KB * 1024:
            warnings.append(f"{name}: {ref} is larger than {MAX_REFERENCE_KB} KiB")

    # Code spans and embedded paths are examples: count only local hits.
    for ref in sorted(
        extract_code_span_refs(body) | extract_embedded_references(body)
    ):
        kind, norm = classify_ref(skill_dir, project_root, ref)
        if kind == "local" and (
            (skill_dir / norm).is_file() or (skill_dir / norm).is_dir()
        ):
            referenced.add(norm)

    # Fenced references are examples first: count the ones that exist so real
    # scripts are not reported as orphans, but never fail on a missing example.
    for ref in sorted(extract_fenced_references(body)):
        kind, norm = classify_ref(skill_dir, project_root, ref)
        if kind != "local":
            continue
        target = skill_dir / norm
        if target.is_file() or target.is_dir():
            referenced.add(norm)
            if target.is_symlink() and not is_within(target.resolve(), skill_dir):
                errors.append(f"{name}: reference is a symlink out of the skill: {ref}")
            if target.suffix == ".md" and target.is_file():
                ref_text, ref_encoding = read_text_file(target)
                if ref_encoding:
                    warnings.append(f"{name}: {ref} {ref_encoding}")
                ref_lines = len(ref_text.splitlines())
                if ref_lines > TOC_LINES and not TOC_HEADING_RE.search(ref_text):
                    warnings.append(
                        f"{name}: {ref} is {ref_lines} lines; add a table of contents"
                    )

    # Bundled scripts often read assets or import sibling helpers by name.
    # Treat a basename mentioned in a script as referenced, so those files are
    # not reported as orphans.
    script_text = ""
    scripts_dir = skill_dir / "scripts"
    if scripts_dir.is_dir():
        for script in scripts_dir.rglob("*"):
            if script.is_file() and script.suffix.lower() in {
                ".py", ".sh", ".js", ".ts", ".mjs", ".rb", ".go", ".rs",
            }:
                script_body, _encoding = read_text_file(script)
                script_text += script_body + "\n"

    for sub in ("references", "scripts", "assets"):
        directory = skill_dir / sub
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(skill_dir).as_posix()
            if "__pycache__" in path.parts or path.name in {".DS_Store", "Thumbs.db"}:
                continue
            if rel not in referenced and path.name not in script_text and rel not in script_text:
                warnings.append(f"{name}: unreferenced bundled file: {rel}")

    return errors, warnings


# ------------------------------------------------------------------- discovery


def discover() -> list[Path]:
    start = Path.cwd()
    root = find_project_root(start)
    if root is None:
        root = next(
            (p for p in [start, *start.parents] if (p / ".claude/skills").is_dir()),
            start,
        )
    found: dict[str, Path] = {}
    for path in root.glob("**/.claude/skills/*/SKILL.md"):
        if any(
            part in {".git", "node_modules", ".learn-skill-backups"}
            for part in path.parts
        ):
            continue
        found.setdefault(str(path.parent.resolve()), path.parent)
    return [found[key] for key in sorted(found)]


def main(argv: list[str]) -> int:
    targets = [Path(arg) for arg in argv if not arg.startswith("-")]
    targets = targets or discover()
    if not targets:
        print("No skill directories found under .claude/skills.", file=sys.stderr)
        return 1

    total_errors = 0
    total_warnings = 0
    for skill_dir in targets:
        errors, warnings = validate(skill_dir)
        total_errors += len(errors)
        total_warnings += len(warnings)
        print(f"[{'FAIL' if errors else 'ok'}] {skill_dir}")
        for item in errors:
            print(f"  error:   {item}")
        for item in warnings:
            print(f"  warning: {item}")

    print(
        f"\n{len(targets)} skill(s), {total_errors} error(s), "
        f"{total_warnings} warning(s)"
    )
    return 1 if total_errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
