#!/usr/bin/env python3
"""Self-test for validate_skill.py.

Creates fixtures under the system temp directory and checks the validator's
behavior. Run after changing the validator:

    python3 -I test_validate_skill.py

Exit code 0 when every case passes, 1 otherwise. Standard library only.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(tempfile.gettempdir()) / "learn-skill-tests"
REPO = BASE / "repo"
VALIDATOR = Path(__file__).resolve().with_name("validate_skill.py")
RESULTS: list[tuple[bool, str, list[str], str]] = []


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def skill(name: str) -> Path:
    return REPO / ".claude" / "skills" / name


def run(*args: str, cwd: Path | None = None) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(VALIDATOR), *map(str, args)],
            capture_output=True, text=True, timeout=30, cwd=cwd,
        )
        return proc.returncode, proc.stdout + proc.stderr
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT: validator did not finish within 30 seconds"


def check(
    label: str,
    args: tuple,
    want_code: int,
    must: tuple = (),
    must_not: tuple = (),
    cwd: Path | None = None,
) -> None:
    code, out = run(*args, cwd=cwd)
    problems = []
    if code != want_code:
        problems.append(f"exit {code}, want {want_code}")
    for needle in must:
        if needle not in out:
            problems.append(f"missing {needle!r}")
    for needle in must_not:
        if needle in out:
            problems.append(f"unexpected {needle!r}")
    RESULTS.append((not problems, label, problems, out))


def main() -> int:
    for path in (REPO, BASE / "outside", BASE / "nongit", BASE / "nested"):
        if path.exists():
            shutil.rmtree(path)

    REPO.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(REPO)], check=True)

    # 1. valid skill with a referenced reference file
    p = skill("valid-skill")
    write(p / "SKILL.md", """---
name: valid-skill
description: A valid demonstration skill used to exercise the structural validator checks.
---
# Valid
Read references/extra.md when you need the details.
""")
    write(p / "references" / "extra.md", "# Extra\n")
    check("valid skill", (p,), 0)

    # 2. description null
    p = skill("null-desc")
    write(p / "SKILL.md", "---\nname: null-desc\ndescription: null\n---\n# X\n")
    check("description null", (p,), 1, ("missing 'description'",))

    # 3. name null
    p = skill("null-name")
    write(p / "SKILL.md", "---\nname: null\ndescription: A skill whose name is null and should not pass silently.\n---\n# X\n")
    check("name null", (p,), 0, ("no 'name'",))

    # 4. symlinked skill directory escaping the repo
    outside = BASE / "outside" / "target"
    write(outside / "SKILL.md", "---\nname: target\ndescription: Escapes the repository through a symbolic link on purpose.\n---\n# X\n")
    p = skill("symlinked")
    p.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(outside, p)
    check("symlink dir escape", (p,), 1, ("symlink", "outside the repository"))

    # 5. symlinked SKILL.md escaping the skill dir
    p = skill("symlink-file")
    p.mkdir(parents=True)
    write(outside / "other.md", "---\nname: symlink-file\ndescription: Escaping file link for the validator test harness.\n---\n")
    os.symlink(outside / "other.md", p / "SKILL.md")
    check("symlink file escape", (p,), 1, ("escapes the skill directory",))

    # 6. non-UTF8 SKILL.md
    p = skill("nonutf8")
    p.mkdir(parents=True)
    write_bytes(p / "SKILL.md", b"---\nname: nonutf8\ndescription: Caf\xe9 skill that is encoded in latin-1 rather than UTF-8.\n---\n# X\n")
    check("non-UTF8", (p,), 0, ("not valid UTF-8",))

    # 7. BOM
    p = skill("bom-skill")
    p.mkdir(parents=True)
    write_bytes(p / "SKILL.md", b"\xef\xbb\xbf---\nname: bom-skill\ndescription: A skill file saved with a UTF-8 byte order mark at the start.\n---\n# X\n")
    check("BOM", (p,), 0)

    # 8. inline comments in frontmatter
    p = skill("inline-comment")
    write(p / "SKILL.md", """---
name: inline-comment  # the name
description: "A description with a # hash inside that is not a comment."  # trailing
---
# X
""")
    check("inline comments", (p,), 0)

    # 9. indented --- inside a block scalar must not terminate
    p = skill("indented-rule")
    write(p / "SKILL.md", """---
name: indented-rule
description: >
  A folded description that contains a line starting with dashes
  ---
  and must not be cut short by it at all.
---
# X
""")
    check("indented rule", (p,), 0)

    # 10. block scalar keeps hash lines
    p = skill("block-hash")
    write(p / "SKILL.md", """---
name: block-hash
description: |
  A literal block description.
  # this hash line is content, not a comment
  Still part of the description.
---
# X
""")
    check("block scalar hash", (p,), 0, must_not=("missing 'description'",))

    # 11. ... terminator
    p = skill("dots-terminator")
    write(p / "SKILL.md", "---\nname: dots-terminator\ndescription: A skill whose frontmatter ends with the YAML dots terminator.\n...\n# X\n")
    check("... terminator", (p,), 0)

    # 12. project-root script reference is allowed
    p = skill("project-script")
    write(p / "SKILL.md", "---\nname: project-script\ndescription: Refers to a build script at the repository root, not in the skill.\n---\nRun scripts/build.sh first.\n")
    write(REPO / "scripts" / "build.sh", "#!/bin/sh\n")
    check("project root script", (p,), 0)

    # 13. query-string reference is ignored
    p = skill("query-ref")
    write(p / "SKILL.md", "---\nname: query-ref\ndescription: Contains a URL query parameter that looks like a reference path.\n---\nSee https://example.com/?file=references/missing.md for details.\n")
    check("query ref ignored", (p,), 0, must_not=("referenced file not found",))

    # 14. fenced code reference is ignored
    p = skill("fenced-ref")
    write(p / "SKILL.md", "---\nname: fenced-ref\ndescription: Shows an example path inside a code fence that does not exist.\n---\n```bash\ncat references/missing.md\n```\n")
    check("fenced ref ignored", (p,), 0, must_not=("referenced file not found",))

    # 15. HTML comment reference is ignored
    p = skill("comment-ref")
    write(p / "SKILL.md", "---\nname: comment-ref\ndescription: Hides a path inside an HTML comment that should not be checked.\n---\n<!-- see references/missing.md -->\nDone.\n")
    check("html comment ref ignored", (p,), 0, must_not=("referenced file not found",))

    # 16. missing reference is an error
    p = skill("missing-ref")
    write(p / "SKILL.md", "---\nname: missing-ref\ndescription: Points at a reference file that does not exist on disk at all.\n---\nRead references/missing.md.\n")
    check("missing ref", (p,), 1, ("referenced file not found",))

    # 17. orphan bundled file warning
    p = skill("orphan-file")
    write(p / "SKILL.md", "---\nname: orphan-file\ndescription: Has a bundled reference that the body never points at anywhere.\n---\n# X\n")
    write(p / "references" / "orphan.md", "# Orphan\n")
    check("orphan file", (p,), 0, ("unreferenced bundled file",))

    # 18. nested reference warning
    p = skill("nested-ref")
    write(p / "SKILL.md", "---\nname: nested-ref\ndescription: Points two levels deep into a references subdirectory tree.\n---\nRead references/sub/deep.md.\n")
    write(p / "references" / "sub" / "deep.md", "# Deep\n")
    check("nested ref", (p,), 0, ("nested more than one level",))

    # 19. reserved word warning
    p = skill("claude-helper")
    write(p / "SKILL.md", "---\nname: claude-helper\ndescription: A helper skill whose name includes a reserved vendor word.\n---\n# X\n")
    check("reserved name", (p,), 0, ("reserved word",))

    # 20. long reference gets TOC warning
    p = skill("toc-ref")
    write(p / "SKILL.md", "---\nname: toc-ref\ndescription: Points at a long reference file that should carry a table of contents.\n---\nRead references/long.md.\n")
    write(p / "references" / "long.md", "\n".join(f"line {i}" for i in range(101)) + "\n")
    check("toc threshold", (p,), 0, ("add a table of contents",))

    # 21. duplicate key warning
    p = skill("dup-key")
    write(p / "SKILL.md", "---\nname: dup-key\nname: dup-key\ndescription: Declares the name key twice on purpose to exercise a warning.\n---\n# X\n")
    check("duplicate key", (p,), 0, ("duplicate frontmatter key",))

    # 22. absolute path error
    p = skill("absolute-ref")
    write(p / "SKILL.md", "---\nname: absolute-ref\ndescription: Uses an absolute reference path that is not portable across machines.\n---\nRead /references/extra.md for details.\n")
    check("absolute ref", (p,), 1, ("absolute path",))

    # 23. escaping reference error
    p = skill("escape-ref")
    write(p / "SKILL.md", "---\nname: escape-ref\ndescription: Tries to walk out of the skill directory with parent segments.\n---\nRead references/../../outside.md.\n")
    check("escape ref", (p,), 1, ("escapes the skill directory",))

    # 24. windows-style path normalizes
    p = skill("windows-ref")
    write(p / "SKILL.md", "---\nname: windows-ref\ndescription: Uses a backslash path that should normalize to forward slashes.\n---\nRead references\\extra.md.\n")
    write(p / "references" / "extra.md", "# Extra\n")
    check("windows ref", (p,), 0)

    # 25. description too long
    p = skill("long-desc")
    write(p / "SKILL.md", f"---\nname: long-desc\ndescription: {'x' * 1100}\n---\n# X\n")
    check("long description", (p,), 1, ("description is", "max 1024"))

    # 26. xml tag in description
    p = skill("xml-desc")
    write(p / "SKILL.md", "---\nname: xml-desc\ndescription: A description with an <tag> that the spec forbids entirely.\n---\n# X\n")
    check("xml description", (p,), 1, ("must not contain XML tags",))

    # 27. link with a space in the filename
    p = skill("link-space")
    write(p / "SKILL.md", "---\nname: link-space\ndescription: Links to a reference file whose name contains a space character.\n---\nSee [details](<references/my file.md>).\n")
    write(p / "references" / "my file.md", "# Details\n")
    check("link with space", (p,), 0)

    # 28. unicode filename
    p = skill("unicode-link")
    write(p / "SKILL.md", "---\nname: unicode-link\ndescription: Links to a reference file with a non-ASCII name in its path.\n---\nSee [details](references/café.md).\n")
    write(p / "references" / "café.md", "# Café\n")
    check("unicode ref", (p,), 0)

    # 29. parentheses in an angle-bracket link
    p = skill("link-paren")
    write(p / "SKILL.md", "---\nname: link-paren\ndescription: Links to a reference file whose name contains parentheses characters.\n---\nSee [details](<references/a(b).md>).\n")
    write(p / "references" / "a(b).md", "# Paren\n")
    check("paren ref", (p,), 0)

    # 30. anchor in a bare path
    p = skill("anchor-ref")
    write(p / "SKILL.md", "---\nname: anchor-ref\ndescription: Points at a section anchor inside an existing reference document.\n---\nRead references/extra.md#usage for details.\n")
    write(p / "references" / "extra.md", "# Extra\n")
    check("anchor ref", (p,), 0)

    # 31. long reference with a table of contents is not warned
    p = skill("toc-ok")
    write(p / "SKILL.md", "---\nname: toc-ok\ndescription: Points at a long reference file that already carries a table of contents.\n---\nRead references/long.md.\n")
    body = "## Contents\n\n- [A](#a)\n\n" + "\n".join(f"line {i}" for i in range(101)) + "\n"
    write(p / "references" / "long.md", body)
    check("toc present", (p,), 0, must_not=("add a table of contents",))

    # 32. non-git project skill is allowed with a warning
    p = BASE / "nongit" / ".claude" / "skills" / "ng-skill"
    write(p / "SKILL.md", "---\nname: ng-skill\ndescription: A project skill outside any git repository that should still validate.\n---\n# X\n")
    check("non-git project", (p,), 0, ("not inside a git repository",))

    # 33. nested project doc path is not treated as a skill reference
    p = skill("nested-doc")
    write(p / "SKILL.md", "---\nname: nested-doc\ndescription: Mentions a documentation path that merely contains a references segment.\n---\nSee docs/references/limits.md for details.\n")
    check("nested doc path", (p,), 0, must_not=("referenced file not found",))

    # 34. URL containing scripts/ is not a skill reference
    p = skill("url-scripts")
    write(p / "SKILL.md", "---\nname: url-scripts\ndescription: Contains an external URL whose path includes a scripts segment.\n---\nSee https://example.com/scripts/run.sh for details.\n")
    check("url scripts path", (p,), 0, must_not=("referenced file not found",))

    # 35. nested path inside a code span is not a skill reference
    p = skill("codespan-nested")
    write(p / "SKILL.md", "---\nname: codespan-nested\ndescription: Shows a documentation path inside inline code that is not a skill file.\n---\nUse `docs/references/limits.md` as the source.\n")
    check("codespan nested path", (p,), 0, must_not=("referenced file not found",))

    # 36. parent-relative reference escapes the skill directory
    p = skill("dotdot-ref")
    write(p / "SKILL.md", "---\nname: dotdot-ref\ndescription: Uses a parent-relative path that walks out of the skill directory.\n---\nRead ../references/outside.md.\n")
    check("dotdot ref", (p,), 1, ("escapes the skill directory",))

    # 37. line-number suffix is stripped
    p = skill("line-suffix")
    write(p / "SKILL.md", "---\nname: line-suffix\ndescription: Points at a reference file with a line number suffix attached.\n---\nRead references/extra.md:12.\n")
    write(p / "references" / "extra.md", "# Extra\n")
    check("line suffix", (p,), 0)

    # 38. CommonMark link with balanced parentheses
    p = skill("paren-bare")
    write(p / "SKILL.md", "---\nname: paren-bare\ndescription: Links to a file whose name contains parentheses without angle brackets.\n---\nSee [details](references/a(b).md).\n")
    write(p / "references" / "a(b).md", "# Paren\n")
    check("bare paren link", (p,), 0)

    # 39. Windows path with a missing target is detected
    p = skill("windows-missing")
    write(p / "SKILL.md", "---\nname: windows-missing\ndescription: Uses a backslash path pointing at a file that does not exist at all.\n---\nRead references\\missing.md.\n")
    check("windows missing", (p,), 1, ("referenced file not found",))

    # 40. a directory named plugins outside the Claude config is not the plugin cache
    p = REPO / "plugins" / ".claude" / "skills" / "pl-skill"
    write(p / "SKILL.md", "---\nname: pl-skill\ndescription: Lives under a directory named plugins but is not the plugin cache.\n---\n# X\n")
    check("plugins dir not cache", (p,), 0, must_not=("plugin cache",))

    # 41. invalid link with a space is skipped, not truncated into an error
    p = skill("space-bare")
    write(p / "SKILL.md", "---\nname: space-bare\ndescription: Contains a non-CommonMark link destination with an unescaped space.\n---\nSee [details](references/my file.md).\n")
    write(p / "references" / "my file.md", "# Details\n")
    check("bare space link", (p,), 0, must_not=("referenced file not found",))

    # 42. plain multi-line scalar description
    p = skill("plain-multiline")
    write(p / "SKILL.md", """---
name: plain-multiline
description:
  A plain scalar description split across two lines that YAML folds.
  This second line must be kept, not dropped.
---
# X
""")
    check("plain multiline description", (p,), 0)

    # 43. code span containing a command with arguments
    p = skill("codespan-args")
    write(p / "SKILL.md", "---\nname: codespan-args\ndescription: Shows commands inside inline code that must not become missing paths.\n---\nRun `scripts/a.py --flag` and `scripts/b.py x`.\n")
    write(p / "scripts" / "a.py", "# a\n")
    write(p / "scripts" / "b.py", "# b\n")
    check("codespan args", (p,), 0)

    # 44. autolink in the description is not an XML tag
    p = skill("autolink-desc")
    write(p / "SKILL.md", "---\nname: autolink-desc\ndescription: A description with an autolink <https://example.com> that is not an XML tag.\n---\n# X\n")
    check("autolink description", (p,), 0, must_not=("XML tags",))

    # 45. indented opening delimiter is rejected
    p = skill("indented-open")
    write(p / "SKILL.md", " ---\nname: indented-open\ndescription: The opening delimiter is indented, which Claude Code does not parse.\n---\n# X\n")
    check("indented opening", (p,), 1, ("frontmatter",))

    # 46. reserved name without a hyphen
    p = skill("synced")
    write(p / "SKILL.md", "---\nname: synced\ndescription: A skill whose name collides with a reserved Claude Code name.\n---\n# X\n")
    check("reserved synced", (p,), 0, ("reserved word",))

    # 47. compatibility over 500 characters
    p = skill("compat-long")
    write(p / "SKILL.md", f"---\nname: compat-long\ndescription: Declares a compatibility field that is far longer than the spec allows.\ncompatibility: {'x' * 501}\n---\n# X\n")
    check("compatibility too long", (p,), 1, ("compatibility exceeds 500",))

    # 48. weak (fenced) reference still gets a TOC warning
    p = skill("fenced-toc")
    write(p / "SKILL.md", "---\nname: fenced-toc\ndescription: Mentions a long reference only inside a code fence command example.\n---\n```bash\ncat references/long.md\n```\n")
    write(p / "references" / "long.md", "\n".join(f"line {i}" for i in range(101)) + "\n")
    check("fenced toc", (p,), 0, ("add a table of contents",))

    # 49. a symlinked references directory that escapes the skill
    p = skill("subdir-link")
    p.mkdir(parents=True)
    write(p / "SKILL.md", "---\nname: subdir-link\ndescription: Has a references directory symlinked outside the skill directory.\n---\n# X\n")
    outside_refs = BASE / "outside" / "refs"
    write(outside_refs / "x.md", "# X\n")
    os.symlink(outside_refs, p / "references")
    check("symlinked subdir", (p,), 1, ("symlink that escapes",))

    # 50. a FIFO reference must not hang the validator
    p = skill("fifo-ref")
    p.mkdir(parents=True)
    write(p / "SKILL.md", "---\nname: fifo-ref\ndescription: References a named pipe that must not block the validator forever.\n---\nRead references/pipe.md.\n")
    (p / "references").mkdir()
    os.mkfifo(p / "references" / "pipe.md")
    check("fifo reference", (p,), 0)

    # 51. a full command path is not treated as an absolute reference
    p = skill("embedded-path")
    write(p / "SKILL.md", "---\nname: embedded-path\ndescription: Runs an embedded script path that must count as a skill file.\n---\nRun `python3 \"${HOME}/demo/scripts/run.py\"`.\n")
    write(p / "scripts" / "run.py", "# run\n")
    check("embedded path", (p,), 0, must_not=("absolute path",))

    # 52. spaced filename in inline code that exists
    p = skill("spaced-code")
    write(p / "SKILL.md", "---\nname: spaced-code\ndescription: References a spaced filename inside inline code that exists on disk.\n---\nRead `references/my notes.md` now.\n")
    write(p / "references" / "my notes.md", "# Notes\n")
    check("spaced inline code", (p,), 0)

    # 53. genuine absolute path after a question mark in prose
    p = skill("abs-question")
    write(p / "SKILL.md", "---\nname: abs-question\ndescription: Uses an absolute path after a question mark that must still be rejected.\n---\nIs it ready? Read /references/x.md now.\n")
    write(p / "references" / "x.md", "# X\n")
    check("absolute after question", (p,), 1, ("absolute path",))

    # 54. absolute paths after =, :, and > boundaries
    p = skill("abs-boundaries")
    write(p / "SKILL.md", "---\nname: abs-boundaries\ndescription: Uses absolute paths after punctuation boundaries that must be rejected.\n---\n--config=/references/x.md and file:/references/x.md and >/references/x.md\n")
    write(p / "references" / "x.md", "# X\n")
    check("absolute boundaries", (p,), 1, ("absolute path",))

    # 55. embedded path in prose counts as a reference, not an orphan
    p = skill("embedded-prose")
    write(p / "SKILL.md", "---\nname: embedded-prose\ndescription: Runs a script through a long embedded path in prose that exists.\n---\nRun python3 /opt/demo/scripts/run.py now.\n")
    write(p / "scripts" / "run.py", "# run\n")
    check("embedded prose", (p,), 0, must_not=("unreferenced bundled file: scripts/run.py",))

    # 56. null followed by a continuation line is parsed as a scalar
    p = skill("null-continuation")
    write(p / "SKILL.md", "---\nname: null-continuation\ndescription: null\n  continued text that YAML folds into the scalar value\n---\n# X\n")
    check("null continuation", (p,), 0, must_not=("missing 'description'",))

    # 57. nested project skill discovery and package-root scripts
    nested = BASE / "nested" / "apps" / "web"
    p = nested / ".claude" / "skills" / "deploy"
    write(p / "SKILL.md", "---\nname: deploy\ndescription: A nested project skill that runs a script from its package root.\n---\nRun scripts/build.sh.\n")
    write(nested / "scripts" / "build.sh", "#!/bin/sh\n")
    check("nested discovery", (), 0, ("deploy",), cwd=nested)

    # 58. references path resolving at the project root gets a warning
    p = skill("project-mask")
    write(p / "SKILL.md", "---\nname: project-mask\ndescription: Refers to a references file that only exists at the project root.\n---\nRead references/guide.md.\n")
    write(REPO / "references" / "guide.md", "# Guide\n")
    check("project root references", (p,), 0, ("resolved at the project root",))

    # 59. broken link inside a reference file is reported
    p = skill("ref-broken")
    write(p / "SKILL.md", "---\nname: ref-broken\ndescription: Points at a reference file that itself points at a missing file.\n---\nRead references/a.md.\n")
    write(p / "references" / "a.md", "See references/missing.md.\n")
    check("broken nested reference", (p,), 0, ("points at missing file",))

    # 60. asset used only by a bundled script is not an orphan
    p = skill("asset-script")
    write(p / "SKILL.md", "---\nname: asset-script\ndescription: Uses an asset loaded by a bundled script rather than from the body.\n---\nRun scripts/render.py.\n")
    write(p / "scripts" / "render.py", "open('../assets/page.html').read()\n")
    write(p / "assets" / "page.html", "<p>hi</p>\n")
    check("asset used by script", (p,), 0, must_not=("unreferenced bundled file: assets/page.html",))

    # 61. command-like span pointing at a script that is not bundled
    p = skill("codespan-missing-command")
    write(p / "SKILL.md", "---\nname: codespan-missing-command\ndescription: Shows a command example whose script is not bundled with the skill.\n---\nRun `scripts/nope.py --dry-run` to check.\n")
    check("codespan missing command", (p,), 0, must_not=("referenced file not found",))

    failed = [r for r in RESULTS if not r[0]]
    for ok, label, problems, out in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        if not ok:
            for problem in problems:
                print(f"      {problem}")
            print("      --- output ---")
            for line in out.strip().splitlines():
                print(f"      {line}")
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
