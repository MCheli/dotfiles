#!/usr/bin/env python3
"""Claude Code PreToolUse hook: approve reviewed Bash command shapes.

Reads the hook input JSON on stdin. For a Bash call whose every segment
(split on &&, ||, ;, | and newlines) matches an allow rule in the policy
file, it prints a PreToolUse "allow" decision naming the matched rules.
In every other case it prints nothing and exits 0, so Claude Code's normal
permission handling applies (in dontAsk mode: denied as before).

It never denies and never asks. Deny and ask rules in settings still win
over its "allow" (Claude Code evaluates them regardless of hook output).

Policy file: --policy PATH, else $CLAUDE_COMMAND_POLICY, else
../command-policy.json next to this script.

Standard library only; runs on macOS /usr/bin/python3 (3.9).
"""

import json
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_POLICY = os.path.join(os.path.dirname(HERE), "command-policy.json")

# Commands that run other commands, change identity or reach secrets. No
# policy file can approve a segment that starts with one of these.
HARD_NEVER = {
    "sudo", "su", "doas", "eval", "exec", "source", ".", "command", "builtin",
    "sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh",
    "env", "xargs", "nohup", "nice", "time", "timeout", "watch", "script",
    "security", "op", "agent-op", "osascript", "open",
    "trap", "alias", "function",
}

# Whole-command patterns that mean "no decision" before any parsing.
RAW_NEVER = [
    (re.compile(r"(^|[^\w-])sudo([^\w-]|$)"), "sudo"),
    (re.compile(r"(^|[^\w-])eval([^\w-]|$)"), "eval"),
]

SAFE_WORD = re.compile(r"^[\w@%+=:,./~-]+$")
GLOB_CHARS = set("*?[")


class NoDecision(Exception):
    """Leave the call to Claude Code's normal permission handling."""


class Word(object):
    __slots__ = ("value", "glob", "tilde")

    def __init__(self, value, glob, tilde):
        self.value = value
        self.glob = glob    # unquoted * ? [ present
        self.tilde = tilde  # starts with an unquoted ~


class Op(object):
    __slots__ = ("op",)

    def __init__(self, op):
        self.op = op


class Redir(object):
    __slots__ = ("op",)

    def __init__(self, op):
        self.op = op


# ---------------------------------------------------------------- lexing

def lex(s):
    """Split a shell command into Words, Ops and Redirs, honouring quotes.

    shlex's punctuation mode can't tell a quoted ';' from an operator, so
    this is a small quote-aware lexer; anything it doesn't fully understand
    (expansions, subshells, heredocs, background jobs) raises NoDecision.
    """
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", s):
        # bash treats CR and other control characters as ordinary word text
        raise NoDecision("control character in command")
    tokens = []
    buf = []
    st = {"in": False, "glob": False, "tilde": False, "quoted": False}

    def end_word():
        if st["in"]:
            tokens.append(Word("".join(buf), st["glob"], st["tilde"]))
        del buf[:]
        st.update({"in": False, "glob": False, "tilde": False, "quoted": False})

    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "'":
            j = s.find("'", i + 1)
            if j < 0:
                raise NoDecision("unterminated quote")
            buf.append(s[i + 1:j])
            st["in"] = st["quoted"] = True
            i = j + 1
            continue
        if c == '"':
            st["in"] = st["quoted"] = True
            i += 1
            while True:
                if i >= n:
                    raise NoDecision("unterminated quote")
                c = s[i]
                if c == '"':
                    i += 1
                    break
                if c in "$`":
                    raise NoDecision("expansion inside double quotes")
                if c == "\\" and i + 1 < n and s[i + 1] in '"\\$`\n':
                    if s[i + 1] != "\n":
                        buf.append(s[i + 1])
                    i += 2
                    continue
                buf.append(c)
                i += 1
            continue
        if c == "\\":
            if i + 1 >= n:
                raise NoDecision("trailing backslash")
            if s[i + 1] == "\n":
                i += 2
                continue
            buf.append(s[i + 1])
            st["in"] = st["quoted"] = True
            i += 2
            continue
        if c in "$`":
            raise NoDecision("variable, command or arithmetic expansion")
        if c in "(){}":
            raise NoDecision("subshell, group, brace or process substitution")
        if c in " \t":
            end_word()
            i += 1
            continue
        if c == "\n":
            end_word()
            tokens.append(Op("\n"))
            i += 1
            continue
        if c == "#" and not st["in"]:
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == ";":
            end_word()
            if s.startswith(";;", i) or s.startswith(";&", i):
                raise NoDecision("case terminator")
            tokens.append(Op(";"))
            i += 1
            continue
        if c == "&":
            end_word()
            if s.startswith("&&", i):
                tokens.append(Op("&&"))
                i += 2
                continue
            if s.startswith("&>>", i):
                tokens.append(Redir(">>"))
                i += 3
                continue
            if s.startswith("&>", i):
                tokens.append(Redir(">"))
                i += 2
                continue
            raise NoDecision("background job")
        if c == "|":
            end_word()
            if s.startswith("||", i):
                tokens.append(Op("||"))
                i += 2
                continue
            if s.startswith("|&", i):
                raise NoDecision("|&")
            tokens.append(Op("|"))
            i += 1
            continue
        if c in "<>":
            word = "".join(buf)
            if st["in"] and not st["quoted"] and word.isdigit():
                # "2>" : the digits are a file descriptor, not a word.
                del buf[:]
                st.update({"in": False, "glob": False, "tilde": False})
            else:
                end_word()
            if c == "<":
                raise NoDecision("input redirection, heredoc or here-string")
            if s.startswith(">&", i):
                m = re.match(r"(\d+|-)(?=[\s;&|]|$)", s[i + 2:])
                if not m:
                    raise NoDecision("unsupported >& form")
                i += 2 + len(m.group(1))
                continue  # fd duplication (2>&1) writes no file
            if s.startswith(">>", i):
                tokens.append(Redir(">>"))
                i += 2
            elif s.startswith(">|", i):
                tokens.append(Redir(">"))
                i += 2
            else:
                tokens.append(Redir(">"))
                i += 1
            continue
        if c == "~" and not st["in"]:
            st["tilde"] = True
        if c in GLOB_CHARS:
            st["glob"] = True
        buf.append(c)
        st["in"] = True
        i += 1
    end_word()
    return tokens


class Segment(object):
    def __init__(self):
        self.words = []
        self.redirects = []  # list of (op, Word)
        self.before = None   # operator before this segment
        self.after = None    # operator after this segment


def split_segments(tokens):
    segs = []
    cur = Segment()
    it = iter(range(len(tokens)))
    for idx in it:
        t = tokens[idx]
        if isinstance(t, Op):
            if cur.words or cur.redirects:
                cur.after = t.op
                segs.append(cur)
                cur = Segment()
                cur.before = t.op
            elif t.op != "\n":
                # "; ls", "a && && b", "a\n&& b": not something to approve.
                raise NoDecision("empty segment before %r" % t.op)
            continue
        if isinstance(t, Redir):
            nxt = tokens[idx + 1] if idx + 1 < len(tokens) else None
            if not isinstance(nxt, Word):
                raise NoDecision("redirection without a target")
            cur.redirects.append((t.op, nxt))
            next(it)
            continue
        cur.words.append(t)
    if cur.words or cur.redirects:
        segs.append(cur)
    if not segs:
        raise NoDecision("empty command")
    if segs[-1].after in ("&&", "||", "|"):
        raise NoDecision("dangling operator")
    for s in segs:
        if not s.words:
            raise NoDecision("redirection without a command")
    return segs


# ---------------------------------------------------------------- paths

def home():
    return os.path.expanduser("~")


def word_path(word, cwd):
    """Absolute, normalised path for a path argument, or NoDecision."""
    v = word.value
    if not v:
        raise NoDecision("empty path")
    if word.tilde:
        if v == "~" or v.startswith("~/"):
            v = home() + v[1:]
        else:
            raise NoDecision("~user path")
    if not v.startswith("/"):
        if not cwd or not cwd.startswith("/"):
            raise NoDecision("relative path with no known cwd")
        v = os.path.join(cwd, v)
    return os.path.normpath(v)


def expand_root(root):
    if root == "~" or root.startswith("~/"):
        root = home() + root[1:]
    return os.path.normpath(root)


def _within(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


def _depth_below(path, root):
    if not _within(path, root):
        return -1
    rest = path[len(root.rstrip("/")):].strip("/")
    return len(rest.split("/")) if rest else 0


class Policy(object):
    def __init__(self, data, policy_path):
        self.macros = data.get("macros", {})
        self.write_roots = [(expand_root(r["path"]), int(r.get("min_depth", 0)))
                            for r in data.get("write_roots", [])]
        self.delete_roots = [(expand_root(r["path"]), int(r.get("min_depth", 1)))
                             for r in data.get("delete_roots", [])]
        never = [expand_root(p) for p in data.get("never_paths", [])]
        # The policy and this hook must never approve edits to themselves.
        never.append(os.path.dirname(os.path.abspath(policy_path)))
        never.append(HERE)
        self.never_paths = never
        self.never_components = set(data.get("never_components", [".git"]))
        self.extra_write_files = [os.path.normpath(p)
                                  for p in data.get("extra_write_files", [])]
        self.rules = []
        for r in data.get("rules", []):
            self.rules.append({
                "name": r["name"],
                "regex": re.compile(self.expand(r["regex"])),
                "forbid": re.compile(self.expand(r["forbid"])) if r.get("forbid") else None,
                "checks": ([r["check"]] if isinstance(r.get("check"), str)
                           else list(r.get("check") or [])),
                "file_opts": list(r.get("file_opts", [])),
                "globs": bool(r.get("globs", False)),
                "abbrev": bool(r.get("abbrev_long_opts", False)),
            })

    def expand(self, pattern):
        # {NAME} -> macro text; macros may refer to earlier macros.
        for _ in range(5):
            new = re.sub(r"\{([A-Z][A-Z0-9_]*)\}",
                         lambda m: self.macros.get(m.group(1), m.group(0)), pattern)
            if new == pattern:
                break
            pattern = new
        left = re.search(r"\{[A-Z][A-Z0-9_]*\}", pattern)
        if left:
            raise ValueError("unknown macro %s" % left.group(0))
        return pattern

    def _real_variants(self, path):
        real = os.path.realpath(path)
        return [path] if real == path else [path, real]

    def _never(self, path):
        # macOS file systems ignore case, so compare casefolded.
        low = path.casefold()
        comps = set(low.strip("/").split("/"))
        if comps & {c.casefold() for c in self.never_components}:
            return True
        for p in self.never_paths:
            for variant in (p, os.path.realpath(p)):
                if _within(low, variant.casefold()):
                    return True
        return low in (home().casefold(), os.path.realpath(home()).casefold(), "/")

    def never_below(self, parent):
        """True if a never-path is parent itself or lies anywhere below it."""
        low = parent.casefold()
        for p in self.never_paths:
            for variant in (p, os.path.realpath(p)):
                if _within(variant.casefold(), low) or _within(low, variant.casefold()):
                    return True
        return False

    def readable(self, path):
        """Paths a read command may name: the write roots, minus never-paths."""
        return self.writable(path) or path == "/dev/null"

    def _under(self, path, roots):
        for root, min_depth in roots:
            for r in (root, os.path.realpath(root)):
                if _depth_below(path, r) >= min_depth:
                    return True
        return False

    def writable(self, path):
        if path in self.extra_write_files:
            return True
        for p in self._real_variants(path):
            if self._never(p) or not self._under(p, self.write_roots):
                return False
        return True

    def deletable(self, path):
        for p in self._real_variants(path):
            if self._never(p) or not self._under(p, self.delete_roots):
                return False
        return True


def check_glob_path(word, cwd, ok, policy):
    """A glob is allowed only in the last component, never matching dotfiles."""
    if ".." in word.value.split("/"):
        raise NoDecision(".. in a glob")
    path = word_path(word, cwd)
    parent, last = os.path.split(path)
    if any(ch in parent for ch in GLOB_CHARS) or last.startswith((".", "[")):
        raise NoDecision("glob outside the last path component")
    if not ok(os.path.join(parent, "x-glob-child")):
        raise NoDecision("glob under a path that isn't allowed")
    if policy.never_below(parent):
        raise NoDecision("glob could match a protected path")


# ---------------------------------------------------------------- checks

def _path_args(words):
    """Non-option arguments after the command word (stops options at --)."""
    out = []
    opts_done = False
    for w in words[1:]:
        if not opts_done and w.value == "--":
            opts_done = True
            continue
        if not opts_done and w.value.startswith("-") and len(w.value) > 1:
            continue
        out.append(w)
    return out


def check_write_paths(seg, cwd, policy):
    args = _path_args(seg.words)
    if not args:
        raise NoDecision("no path given")
    for w in args:
        if w.glob:
            raise NoDecision("glob in a created path")
        if not policy.writable(word_path(w, cwd)):
            raise NoDecision("path outside the write roots: %s" % w.value)


def check_delete_paths(seg, cwd, policy):
    args = _path_args(seg.words)
    if not args:
        raise NoDecision("no path given")
    for w in args:
        if w.glob:
            check_glob_path(w, cwd, policy.deletable, policy)
        elif not policy.deletable(word_path(w, cwd)):
            raise NoDecision("path outside the delete roots: %s" % w.value)


def check_cwd_in_repo(seg, cwd, policy):
    repos = expand_root("~/repos")
    for r in (repos, os.path.realpath(repos)):
        if cwd and _depth_below(os.path.normpath(cwd), r) >= 1:
            return
    raise NoDecision("not inside ~/repos/<repo>")


def check_cd(seg, cwd, policy):
    if len(seg.words) != 2:
        raise NoDecision("cd needs exactly one path")
    w = seg.words[1]
    if not (w.value.startswith("/") or (w.tilde and w.value.startswith("~/"))):
        raise NoDecision("cd only to an absolute or ~/ path (no -, no CDPATH)")
    target = word_path(w, cwd)
    if seg.words[1].glob or not policy.writable(target):
        raise NoDecision("cd outside the allowed roots")


CURL_FLAGS_NOARG = {
    "-s", "-S", "-sS", "-Ss", "-f", "-fsS", "-fSs", "-sSf", "-sf", "-fs", "-sSL",
    "-fsSL", "-L", "-I", "--head", "-k", "--insecure", "-v", "-i", "--silent",
    "--show-error", "--fail", "--location", "--compressed", "-4", "-6",
    "--http1.1", "--http2", "-G", "--get", "--fail-with-body", "--include",
    "--verbose", "--no-progress-meter",
}
CURL_FLAGS_ARG = {
    "-m", "--max-time", "--connect-timeout", "-w", "--write-out", "-H",
    "--header", "-A", "--user-agent", "--retry", "--retry-delay", "-r",
    "--range", "-e", "--referer",
}
CURL_OUT_FLAGS = {"-o", "--output", "-D", "--dump-header"}


def check_curl_get(seg, cwd, policy):
    url_re = re.compile(policy.expand(r"^https?://(?:{LAN_IP}|{MC_HOST})(?::\d+)?(?:[/?#][^\s]*)?$"))
    args = seg.words[1:]
    urls = 0
    i = 0
    while i < len(args):
        a = args[i]
        v = a.value
        if v in CURL_FLAGS_NOARG:
            i += 1
            continue
        if v in CURL_FLAGS_ARG and i + 1 < len(args):
            val = args[i + 1].value
            if val.startswith("@") or "%output" in val:
                raise NoDecision("curl option value reads or writes a file")
            i += 2
            continue
        if v in CURL_OUT_FLAGS and i + 1 < len(args):
            target = args[i + 1]
            if target.glob or not (word_path(target, cwd).startswith("/tmp/")
                                   or os.path.realpath(word_path(target, cwd)).startswith("/private/tmp/")):
                raise NoDecision("curl output outside /tmp")
            i += 2
            continue
        if v.startswith("-"):
            raise NoDecision("curl option not on the GET list: %s" % v)
        if a.glob or not url_re.match(v):
            raise NoDecision("curl URL not on the LAN or markcheli.com")
        urls += 1
        i += 1
    if urls == 0:
        raise NoDecision("curl without a URL")


GIT_DANGEROUS_LONG = (
    "upload-pack", "receive-pack", "exec", "exec-path", "output", "ext-diff",
    "config-env", "open-files-in-pager", "discard-changes", "force",
    "force-with-lease", "force-if-includes", "mirror", "delete", "textconv",
)


def _looks_bare(d):
    return all(os.path.exists(os.path.join(d, n)) for n in ("HEAD", "objects", "refs"))


def check_git_discovery(gitdir):
    """Walk up as git does: a real .git must be found, and no folder on the
    way may look like a bare repository (HEAD + objects + refs), whose config
    git would obey (e.g. remote.*.uploadpack runs a command)."""
    d = os.path.realpath(gitdir)
    if not os.path.isdir(d):
        raise NoDecision("git folder doesn't exist yet")
    repos = os.path.realpath(expand_root("~/repos"))
    while _within(d, repos) and d != repos:
        if os.path.lexists(os.path.join(d, ".git")):
            return
        if _looks_bare(d):
            raise NoDecision("bare-repository-shaped folder: %s" % d)
        d = os.path.dirname(d)
    raise NoDecision("no .git found below ~/repos")


def check_git(seg, cwd, policy):
    """git runs only in ~/repos/<repo>, without dangerous (even abbreviated) options."""
    words = seg.words
    gitdir = cwd
    if len(words) > 2 and words[1].value == "-C":
        gitdir = word_path(words[2], cwd)
    check_cwd_in_repo(seg, gitdir, policy)
    check_git_discovery(gitdir)
    for w in words[1:]:
        v = w.value
        if v.startswith("--") and len(v) > 2:
            name = v[2:].split("=", 1)[0]
            if any(d.startswith(name) for d in GIT_DANGEROUS_LONG):
                raise NoDecision("git option %s" % v)
        elif re.match(r"^-[A-Za-z]*O", v):
            raise NoDecision("git -O runs a pager command")


def check_file_opts(seg, cwd, policy, opts, abbrev=False):
    """Options that read a file (e.g. --body-file) must name a readable path.
    abbrev: the tool accepts unambiguous prefixes of long options (git)."""
    longs = [o[2:] for o in opts if o.startswith("--")]
    shorts = "".join(o[1:] for o in opts if not o.startswith("--") and len(o) == 2)
    words = seg.words
    for i, w in enumerate(words[1:], 1):
        v = w.value
        val = None
        if v.startswith("--") and len(v) > 2:
            name, eq, rest = v[2:].partition("=")
            if name in longs or (abbrev and any(l.startswith(name) for l in longs)):
                target = Word(rest, w.glob, False) if eq else (words[i + 1] if i + 1 < len(words) else None)
            else:
                continue
        elif v.startswith("-") and len(v) > 1 and shorts:
            pos = next((k for k, ch in enumerate(v[1:], 1) if ch in shorts), None)
            if pos is None:
                continue
            rest = v[pos + 1:]
            target = Word(rest, w.glob, False) if rest else (words[i + 1] if i + 1 < len(words) else None)
        else:
            continue
        if target is None:
            raise NoDecision("file option without a value")
        if target.value == "-":
            continue  # stdin
        if target.glob or not policy.readable(word_path(target, cwd)):
            raise NoDecision("file option outside the allowed paths: %s" % v)


def check_read_paths(seg, cwd, policy):
    """Every non-option argument (after the pattern for grep) is a readable path."""
    args = _path_args(seg.words)
    first = seg.words[0].value
    grep_e = first == "grep" and any(
        re.match(r"^-[A-Za-z]*e", w.value) or w.value.startswith("--regexp")
        for w in seg.words[1:])
    if first == "sed" or (first == "grep" and not grep_e):
        args = args[1:]  # the pattern or script; with -e every word is a path
    if first in ("grep", "sed", "cat", "head", "tail", "wc") and not args:
        raise NoDecision("%s needs a file here (no cwd-wide or stdin reads)" % first)
    for w in args:
        if w.glob:
            check_glob_path(w, cwd, policy.readable, policy)
        elif not policy.readable(word_path(w, cwd)):
            raise NoDecision("read outside the allowed paths: %s" % w.value)


CHECKS = {
    "git": check_git,
    "read_paths": check_read_paths,
    "write_paths": check_write_paths,
    "delete_paths": check_delete_paths,
    "cwd_in_repo": check_cwd_in_repo,
    "cd": check_cd,
    "curl_get": check_curl_get,
}


# ---------------------------------------------------------------- decide

def render(words):
    out = []
    for w in words:
        out.append(w.value if SAFE_WORD.match(w.value) else shlex.quote(w.value))
    return " ".join(out)


def match_segment(seg, cwd, policy):
    words = seg.words
    first = words[0].value
    if first in HARD_NEVER or os.path.basename(first) in HARD_NEVER:
        raise NoDecision("command never approved: %s" % first)
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", first):
        raise NoDecision("environment assignment prefix")
    text = render(words)
    has_glob = any(w.glob for w in words)
    for rule in policy.rules:
        if has_glob and not rule["globs"]:
            continue
        if not rule["regex"].fullmatch(text):
            continue
        if rule["forbid"] and rule["forbid"].search(text):
            continue
        try:
            for name in rule["checks"]:
                CHECKS[name](seg, cwd, policy)
            if rule["file_opts"]:
                check_file_opts(seg, cwd, policy, rule["file_opts"], rule["abbrev"])
        except NoDecision:
            continue
        return rule["name"]
    raise NoDecision("no rule matches: %s" % text)


def decide(payload, policy):
    """Return the hook output dict, or None for no decision."""
    if payload.get("tool_name") != "Bash":
        return None
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or not command.strip():
        return None
    for pat, _why in RAW_NEVER:
        if pat.search(command):
            return None
    cwd = payload.get("cwd") or ""
    try:
        segs = split_segments(lex(command))
        if any(sg.words[0].value == "git" for sg in segs):
            # Don't let one command both shape files and run git on them.
            repos = expand_root("~/repos")
            for sg in segs:
                if sg.words[0].value in ("mkdir", "touch"):
                    raise NoDecision("git together with mkdir/touch")
                for _op, target in sg.redirects:
                    t = word_path(target, cwd)
                    if _within(t.casefold(), repos.casefold()) or _within(
                            os.path.realpath(t).casefold(),
                            os.path.realpath(repos).casefold()):
                        raise NoDecision("git together with a write into ~/repos")
        names = []
        for idx, seg in enumerate(segs):
            for _op, target in seg.redirects:
                if target.glob or not policy.writable(word_path(target, cwd)):
                    raise NoDecision("redirect outside the write roots")
            is_cd = seg.words[0].value == "cd"
            if is_cd and (idx != 0 or seg.after not in (None, "&&")):
                raise NoDecision("cd only as the first step, followed by &&")
            names.append(match_segment(seg, cwd, policy))
            if is_cd:
                cwd = word_path(seg.words[1], cwd)
    except NoDecision:
        return None
    uniq = []
    for n in names:
        if n not in uniq:
            uniq.append(n)
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": "command-policy: matched " + ", ".join(uniq),
        }
    }


def load_policy(path):
    with open(path) as f:
        return Policy(json.load(f), path)


def policy_path_from(argv):
    if len(argv) >= 3 and argv[1] == "--policy":
        return argv[2]
    return os.environ.get("CLAUDE_COMMAND_POLICY") or DEFAULT_POLICY


def main(argv):
    try:
        policy = load_policy(policy_path_from(argv))
        payload = json.loads(sys.stdin.read())
        out = decide(payload, policy)
        if out is not None:
            sys.stdout.write(json.dumps(out))
    except Exception:  # fail safe: no decision
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
