"""PreToolUse hook for Bash commands (best effort, INV-001, INV-006, INV-015).

For every role except owner it blocks: git push, history rewrites (reset --hard, rebase,
commit --amend, filter-branch, update-ref), skipping hooks (--no-verify, -n, core.hooksPath),
commits carrying a Harness-Lock trailer, network fetch tools (curl, wget), privilege tools
(sudo), starting Claude Code (claude, --dangerously-skip-permissions), setting HARNESS_ROLE,
owner-only harness operations (integrity.py lock, change.py approve, ...), package installs,
`rm` outside the repository, and shell writes onto paths the role may not write (redirects,
tee, cp, mv, ln, install, sed -i, perl -i, touch, truncate, dd of=, python -c or heredoc
code that writes a protected path, git checkout/restore/rm/mv of protected paths).

This is a heuristic parser, not a sandbox: the integrity lock, the Stop hook and CI are the
real guarantee (docs/harness.md, honest limits).
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import _hooklib
from _hooklib import Block, common

SEPARATORS = {";", "&&", "||", "|", "&", "|&", ";;", "(", ")", "{", "}"}
REDIRECTS = {">", ">>", ">|", "&>", "&>>", "1>", "2>", "1>>", "2>>"}
SAFE_TARGETS = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"}
WRAPPERS = {"command", "builtin", "nohup", "time", "nice", "exec", "noglob", "stdbuf"}
NETWORK = {"curl", "wget", "nc", "ncat", "telnet", "ftp", "scp", "sftp", "ssh"}
PRIVILEGE = {"sudo", "su", "doas"}
INPLACE = {"sed", "gsed", "perl"}
PYTHONS = re.compile(r"^(?:.*/)?(?:py|python(?:3(?:\.\d+)?)?)$")  # py: harness/bin/py
OWNER_ONLY_SCRIPTS = ("run_agent_loop.py", "plan.py", "launch.py")
OWNER_SCRIPTS = (
    ("integrity.py", {"lock"}),
    ("change.py", {"approve", "mark-merged", "reject", "withdraw", "new", "close"}),
    ("gen_docs.py", {"--write"}),
    ("flow.py", {"answer"}),
)
INSTALLERS: tuple[tuple[str, set[str]], ...] = (
    ("pip", {"install", "uninstall"}),
    ("pip3", {"install", "uninstall"}),
    ("uv", {"add", "remove", "pip", "tool"}),
    ("brew", {"install", "uninstall", "reinstall", "upgrade"}),
    ("npm", {"install", "i", "add", "uninstall"}),
    ("pnpm", {"install", "i", "add"}),
    ("yarn", {"add", "install"}),
    ("pipx", {"install"}),
    ("poetry", {"add", "install"}),
)
PY_WRITE = re.compile(
    r"open\([^)]*['\"][wax+]|write_text|write_bytes|\.write\(|shutil\.(copy|move|rmtree)|"
    r"os\.(remove|unlink|rename|replace)|\.unlink\(|\.rename\(|\.replace\(|\.touch\("
)
STRING_LITERAL = re.compile(r"""(['"])((?:(?!\1).){1,300})\1""")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1")


class Context:
    def __init__(self, root: Path, cwd: str | None) -> None:
        self.root = root
        self.cwd = cwd or str(root)
        self.role = common.current_role()

    def check_path(self, raw: str) -> None:
        if not raw or raw in SAFE_TARGETS or raw.startswith("&") or raw.startswith("-"):
            return
        _hooklib.check_write(self.root, raw, self.cwd)

    def check_dest(self, sources: list[str], dest: str) -> None:
        self.check_path(dest)
        rel, resolved = _hooklib.relative_to_root(self.root, dest, self.cwd)
        if resolved.is_dir() and rel is not None:
            for source in sources:
                self.check_path(str(resolved / Path(source).name))


def split_lines(command: str) -> tuple[list[str], list[str]]:
    """Separate command lines from heredoc bodies (returned as data)."""
    lines = command.splitlines()
    commands: list[str] = []
    bodies: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        commands.append(line)
        terminators = [m.group(2) for m in HEREDOC.finditer(line)]
        i += 1
        for terminator in terminators:
            body: list[str] = []
            while i < len(lines) and lines[i].strip() != terminator:
                body.append(lines[i])
                i += 1
            i += 1
            bodies.append("\n".join(body))
    return commands, bodies


def tokenize(line: str) -> list[str]:
    lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    lexer.commenters = "#"
    try:
        return list(lexer)
    except ValueError:
        return line.split()


def segments(tokens: list[str]) -> Iterator[list[str]]:
    current: list[str] = []
    for token in tokens:
        if token in SEPARATORS:
            if current:
                yield current
            current = []
        else:
            current.append(token)
    if current:
        yield current


def substitutions(command: str) -> list[str]:
    found = re.findall(r"\$\(([^()]*)\)", command)
    found += re.findall(r"`([^`]*)`", command)
    return found


def strip_prefix(ctx: Context, words: list[str]) -> list[str]:
    """Drop leading assignments and harmless wrappers; block HARNESS_ROLE assignments."""
    i = 0
    while i < len(words):
        word = words[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", word):
            if word.startswith("HARNESS_ROLE="):
                raise Block("INV-015", "agents never set HARNESS_ROLE.", word)
            if word.split("=")[0] in ("CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION") or word.startswith(
                "GITHUB_"
            ):
                raise Block(
                    "INV-015",
                    "agents never change the Claude Code session markers or CI variables.",
                    word,
                )
            i += 1
        elif word == "env":
            i += 1
            while i < len(words) and words[i].startswith("-"):
                if words[i] in ("-u", "--unset") or words[i].startswith(("-u", "--unset=")):
                    raise Block(
                        "INV-015", "agents never unset environment variables with env -u.", words[i]
                    )
                i += 1
        elif word in WRAPPERS:
            i += 1
        elif word == "timeout":
            i += 1
            while i < len(words) and (words[i].startswith("-") or re.match(r"^\d", words[i])):
                i += 1
        elif word == "xargs":
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 1
        else:
            break
    return words[i:]


def handle_redirects(ctx: Context, words: list[str]) -> list[str]:
    rest: list[str] = []
    i = 0
    while i < len(words):
        word = words[i]
        if word in REDIRECTS or re.fullmatch(r"\d*>>?\|?", word) or word in ("&>", "&>>"):
            if i + 1 < len(words):
                ctx.check_path(words[i + 1])
            i += 2
            continue
        if word == "<" or word.startswith("<"):
            i += 2 if word == "<" else 1
            continue
        rest.append(word)
        i += 1
    return rest


def non_flags(args: list[str]) -> list[str]:
    return [a for a in args if not a.startswith("-")]


COMMIT_VALUE_SHORT = set("mFCct")
COMMIT_VALUE_LONG = {
    "--message",
    "--file",
    "--reuse-message",
    "--reedit-message",
    "--author",
    "--date",
    "--template",
    "--fixup",
    "--squash",
    "--trailer",
    "--cleanup",
    "--pathspec-from-file",
}


def commit_skips_hooks(args: list[str]) -> bool:
    """True if `git commit` args contain the short flag -n (alone or in a cluster such as -an).

    Values of options are skipped, so `git commit -m "-n"` or `-mn` (message "n") is fine.
    `-n` means --no-verify only for git commit; other tools (head -n, grep -n) never reach here.
    """
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg == "--":
            return False
        if arg.startswith("--"):
            skip = arg in COMMIT_VALUE_LONG
            continue
        if arg.startswith("-") and len(arg) > 1:
            for index, char in enumerate(arg[1:]):
                if char == "n":
                    return True
                if char in COMMIT_VALUE_SHORT:
                    skip = index == len(arg) - 2  # value is the next argument
                    break
    return False


def check_git(ctx: Context, args: list[str]) -> None:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
            if args[i] == "-c" and i + 1 < len(args) and "hookspath" in args[i + 1].lower():
                raise Block("INV-015", "agents never change core.hooksPath.", args[i + 1])
            i += 2
        else:
            i += 1
    if i >= len(args):
        return
    sub, rest = args[i], args[i + 1 :]
    if sub == "push":
        raise Block("INV-015", "agents never push; the owner pushes after review.", "git push")
    if sub in ("rebase", "filter-branch", "filter-repo", "update-ref", "replace"):
        raise Block("INV-015", f"agents never rewrite history (git {sub}).", f"git {sub}")
    if sub == "reset" and "--hard" in rest:
        raise Block("INV-015", "agents never run git reset --hard.", "git reset --hard")
    if sub == "config" and any("hookspath" in a.lower() for a in rest):
        raise Block("INV-015", "agents never change core.hooksPath.", "git config")
    if sub in ("apply", "am"):
        raise Block(
            "INV-015",
            f"git {sub} is not available to agents; edit files with the edit tools.",
            f"git {sub}",
        )
    if "--no-verify" in rest:
        raise Block(
            "INV-015", f"agents never skip hooks (git {sub} --no-verify).", f"git {sub} --no-verify"
        )
    if sub == "commit":
        if commit_skips_hooks(rest):
            raise Block("INV-015", "agents never skip hooks (git commit -n).", "git commit -n")
        if "--amend" in rest:
            raise Block(
                "INV-015", "agents never amend commits; make a new commit.", "git commit --amend"
            )
        if any("harness-lock" in a.lower() for a in rest):
            raise Block(
                "INV-015", "only the owner writes the Harness-Lock trailer.", "Harness-Lock"
            )
    if any(a == "--output" or a.startswith("--output=") for a in rest):
        raise Block(
            "INV-015",
            f"git {sub} --output writes files; read the output instead.",
            f"git {sub} --output",
        )
    if sub == "branch" and any(a in BRANCH_REF_CHANGES for a in rest):
        raise Block("INV-015", "agents never move, rename, copy or delete branches.", "git branch")
    if sub in ("checkout", "restore"):
        paths = (
            rest[rest.index("--") + 1 :]
            if "--" in rest
            else ([] if sub == "checkout" else non_flags(rest))
        )
        for path in paths:
            ctx.check_path(path)
    if sub in ("rm", "mv"):
        for path in non_flags(rest):
            ctx.check_path(path)


def check_python_code(ctx: Context, code: str) -> None:
    if not PY_WRITE.search(code):
        return
    for match in STRING_LITERAL.finditer(code):
        literal = match.group(2).strip()
        # prose (inner whitespace) is never a path, even when it names one (change 0004);
        # surrounding whitespace is stripped first, so " INVARIANTS.md" is still checked
        looks_like_path = not re.search(r"\s", literal) and (
            "/" in literal or re.search(r"^[^\s]+\.[A-Za-z0-9]{1,5}$", literal)
        )
        if looks_like_path:
            rel, resolved = _hooklib.relative_to_root(ctx.root, literal, ctx.cwd)
            if rel is not None or not _hooklib.is_temp_path(resolved):
                try:
                    ctx.check_path(literal)
                except Block as block:
                    raise Block(
                        block.rule,
                        "code that writes files names a path this role may not write: "
                        + block.message,
                        block.target,
                    ) from None


UV_RUN_VALUE_OPTIONS = {
    "--python",
    "-p",
    "--directory",
    "--project",
    "--package",
    "--env-file",
    "--group",
    "--extra",
}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
FIND_ACTIONS = (
    "-exec",
    "-execdir",
    "-ok",
    "-okdir",
    "-delete",
    "-fprint",
    "-fprint0",
    "-fprintf",
    "-fls",
)
BRANCH_REF_CHANGES = {
    "-d",
    "-D",
    "--delete",
    "-m",
    "-M",
    "--move",
    "-c",
    "-C",
    "--copy",
    "-f",
    "--force",
}


def check_uv_run(ctx: Context, args: list[str]) -> None:
    """`uv run <program>` runs <program>: check that program like any other command (change 0003)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        option = args[i].split("=", 1)[0]
        if option in ("--with", "--with-requirements", "--with-editable"):
            raise Block(
                "INV-016",
                "uv run --with installs packages; that is owner only. Write a question.",
                args[i],
            )
        i += 2 if option in UV_RUN_VALUE_OPTIONS and "=" not in args[i] else 1
    if i < len(args):
        check_command(ctx, args[i:])


def check_command(ctx: Context, words: list[str]) -> None:
    words = strip_prefix(ctx, words)
    words = handle_redirects(ctx, words)
    if not words:
        return
    if any(w.startswith("--dangerously-skip-permissions") for w in words):
        raise Block(
            "INV-015",
            "--dangerously-skip-permissions is owner only.",
            "--dangerously-skip-permissions",
        )
    prog = Path(words[0]).name
    args = words[1:]
    if prog == "uv" and args and args[0] == "run":
        check_uv_run(ctx, args[1:])
        return
    if prog in PRIVILEGE:
        raise Block("INV-015", f"{prog} is not available to agents.", prog)
    if prog in NETWORK:
        raise Block(
            "INV-006",
            f"{prog} is not available to agents (no network access from the shell).",
            prog,
        )
    if prog == "claude":
        raise Block(
            "INV-015", "agents never start Claude Code sessions (including --bare).", "claude"
        )
    if prog in ("export", "unset", "declare", "typeset", "readonly", "local") and any(
        a.split("=")[0] in ("HARNESS_ROLE", "CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION")
        or a.startswith("GITHUB_")
        for a in args
    ):
        raise Block(
            "INV-015",
            "agents never set or unset HARNESS_ROLE or the Claude Code session markers.",
            "HARNESS_ROLE",
        )
    for name, subs in INSTALLERS:
        if prog == name and args and args[0] in subs:
            raise Block(
                "INV-016",
                f"installing packages ({prog} {args[0]}) is owner only; write a question.",
                prog,
            )
    if PYTHONS.match(prog) and len(args) >= 2 and args[0] == "-m" and args[1] == "pip":
        raise Block("INV-016", "installing packages is owner only; write a question.", "pip")
    for arg in words:
        if any(arg.endswith(script) for script in OWNER_ONLY_SCRIPTS):
            raise Block(
                "INV-015", f"{Path(arg).name} is started only by the owner from a terminal.", arg
            )
    for script, subs in OWNER_SCRIPTS:
        for index, arg in enumerate(words):
            matched = (
                next((a for a in words[index + 1 :] if a in subs), None)
                if arg.endswith(script)
                else None
            )
            if matched:
                raise Block("INV-015", f"{script} {matched} is owner only.", script)
    if prog in SHELLS and "-c" in args:
        index = args.index("-c")
        if index + 1 < len(args):
            for nested in segments(tokenize(args[index + 1])):
                check_command(ctx, nested)
        return
    if prog == "find":
        action = next((a for a in args if a in FIND_ACTIONS), None)
        if action:
            raise Block(
                "INV-015",
                f"find {action} runs commands or writes files; use the edit tools or a listed command.",
                action,
            )
    if prog == "git":
        check_git(ctx, args)
    elif prog == "rm":
        for target in non_flags(args):
            rel, _ = _hooklib.relative_to_root(ctx.root, target, ctx.cwd)
            if rel == ".":
                raise Block("INV-015", "rm of the repository root is not allowed.", target)
            ctx.check_path(target)
    elif prog == "tee":
        for target in non_flags(args):
            ctx.check_path(target)
    elif prog in ("cp", "mv", "install", "ln", "rsync"):
        operands = non_flags(args)
        if len(operands) >= 2:
            ctx.check_dest(operands[:-1], operands[-1])
            if prog == "mv":
                for source in operands[:-1]:
                    ctx.check_path(source)
    elif prog in INPLACE and any(
        a == "-i"
        or a.startswith(("-i", "--in-place"))
        or (prog == "perl" and "i" in a.lstrip("-") and a.startswith("-"))
        for a in args
    ):
        for arg in non_flags(args):
            if (Path(ctx.cwd) / arg).exists() or Path(arg).exists():
                ctx.check_path(arg)
    elif prog in ("touch", "truncate", "chmod", "chown"):
        for target in non_flags(args):
            if not re.fullmatch(r"[0-7]{3,4}|[ugoa]*[+-=][rwxX]+", target):
                ctx.check_path(target)
    elif prog == "dd":
        for arg in args:
            if arg.startswith("of="):
                ctx.check_path(arg[3:])
    elif PYTHONS.match(prog) and "-c" in args:
        index = args.index("-c")
        if index + 1 < len(args):
            check_python_code(ctx, args[index + 1])


def handler(root: Path, data: dict[str, Any]) -> None:
    if common.current_role() == "owner":
        return
    tool_input = data.get("tool_input") or {}
    command = tool_input.get("command")
    if not isinstance(command, str):
        raise Block("INV-015", "cannot read the Bash command; blocked (fail closed).")
    if re.search(r"harness-lock", command, re.I) and re.search(
        r"\bgit\b.*\bcommit\b", command, re.S
    ):
        raise Block("INV-015", "only the owner writes the Harness-Lock trailer.", "Harness-Lock")
    ctx = Context(root, data.get("cwd"))
    lines, bodies = split_lines(command)
    pieces = list(lines)
    for line in lines:
        pieces.extend(substitutions(line))
    for piece in pieces:
        for words in segments(tokenize(piece)):
            check_command(ctx, words)
    for body in bodies:
        check_python_code(ctx, body)


if __name__ == "__main__":
    _hooklib.run("guard_bash", handler)
