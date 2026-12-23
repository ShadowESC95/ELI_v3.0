"""Centralised shell-command safety gate, in a small protected module (``self_improvement.apply_code_patch``
never edits it).

  - ELI Full Control (the GUI toggle, default off) lifts the hard safety floor.
  - Otherwise the line is read as the shell reads it (``read_line``): every command in it and every
    file a ``>`` writes. It is refused when a destructive pattern matches, when any command is a
    denylisted executable, when it writes a file, or when any command is not one that only reads
    (``only_reads``) and is not allowed by name in ELI_ALLOWED_CMDS (``eli.runtime.security``).

Local, deterministic, never raises. ``check_command`` returns a block-result dict (the caller adds
``action``) when the command must be refused, else ``None``.
"""
from __future__ import annotations

import glob
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple, Union

# Destructive / dangerous command patterns: blocked outright
_BLOCKED_PATTERNS = [
    r"\brm\s+(-[rf]+\s+)?/(?!tmp)",            # rm -rf / (except /tmp)
    r"\bmkfs\b",                                # format filesystem
    r"\bdd\s+.*of=/dev/",                       # dd to raw device
    r"\bchmod\s+777\s+/",                       # chmod 777 on root
    r"\b:\(\)\s*\{.*\}",                        # fork bomb
    r"\bshutdown\b|\breboot\b|\bpoweroff\b",    # system power control
    r"\bcurl\b.*\|\s*(?:ba)?sh\b",              # curl | bash (remote exec)
    r"\bwget\b.*\|\s*(?:ba)?sh\b",              # wget | bash
    r"\b/dev/sd[a-z]\b",                        # raw disk device access
    r"\biptables\s+-F\b",                       # flush firewall rules
    r"\bmv\s+/\S",                              # mv files from root
    r"\b(?:bash|sh|zsh|ksh|fish|dash)\s+-c\b",  # shell -c arbitrary exec
    r"\bpython\d*\s+-c\b",                      # python -c arbitrary exec
    r"\bperl\s+-e\b",                           # perl -e arbitrary exec
    r"\bruby\s+-e\b",                           # ruby -e arbitrary exec
    r"\bnc\b.*-e\b",                            # netcat reverse shell
    r"\b(?:ncat|netcat)\b.*-e\b",               # netcat variants
    r">\s*/etc/",                               # redirect to system config
    r">\s*/boot/",                              # redirect to boot partition
    r"\bchpasswd\b|\bpasswd\b\s+\w",           # password change
    r"\bvisudo\b|\bsudoers\b",                  # sudoers modification
    r"\bcrontab\s+-[re]\b",                     # crontab modification
    # Windows
    r"\b(?:del|erase)\b.*\s/s\b",                # recursive delete
    r"\b(?:rd|rmdir)\b.*\s/s\b",                 # recursive directory removal
    r"\bformat(?:\.com)?\s+[a-z]:",              # format a drive
    r"\bremove-item\b.*-recurse\b",              # PowerShell recursive delete
    r"\breg(?:\.exe)?\s+delete\b",               # registry deletion
    r"\bvssadmin\b.*\bdelete\b",                # shadow copies (backups) deleted
    r"\bwbadmin\b.*\bdelete\b",                 # backups deleted
    r"\bbcdedit\b",                              # boot configuration
    r"\bcipher(?:\.exe)?\s+/w\b",                # wipe free space
    r"\b(?:invoke-expression|iex)\b",            # PowerShell arbitrary exec
    r"\b(?:cmd|powershell|pwsh)(?:\.exe)?\s+(?:/[ck]\b|-c(?:ommand)?\b|-enc)",  # shell -c arbitrary exec
    r">\s*[a-z]:\\windows\\",                     # redirect into the Windows folder
    # macOS
    r"\bdiskutil\s+(?:erase|zerodisk|secureerase|partitiondisk|reformat)",  # erase a disk
    r"\bcsrutil\s+disable\b",                    # system integrity protection off
    r"\bspctl\s+--master-disable\b",             # Gatekeeper off
]

# Denylisted executable names as argv[0]
_DENIED_EXECUTABLES = {
    "bash", "sh", "zsh", "ksh", "fish", "dash",  # shell interpreters
    "python", "python3", "python2",              # scripting engines
    "perl", "ruby", "node", "nodejs",            # more scripting engines
    "nc", "ncat", "netcat",                      # network tools
    "dd", "mkfs", "fdisk", "parted",             # disk tools
    "rm", "shred", "wipe",                       # destructive file ops
    "iptables", "ip6tables", "nftables",         # firewall manipulation
    # Windows
    "cmd", "powershell", "pwsh",                 # shell interpreters
    "cscript", "wscript", "mshta",               # scripting engines
    "diskpart", "format",                        # disk tools
    "bcdedit", "vssadmin", "wbadmin",            # boot config, backups
    # macOS
    "osascript",                                 # scripting engine
}

# ── Commands that only read ──
# The one table of what runs without Full Control or the owner's allowlist. A command not named here changes something,
# or might. Each entry says how the command is read (``_rule``):
#   acting   options that make it change something (``-x`` / ``--long`` / ``--long=value``)
#   operands "any", or "none": an operand makes it act (``hostname box``, ``git branch new``); or "sql": the first
#            is a database and every other is what is run on it, each of which must only read (``_sql_reads``)
#   listing  options under which operands are only patterns to list (``git branch --list 'f*'``)
#   needs    it reads only with one of these (``git config --get``, ``dpkg -l``)
#   options  options whose value is the next word (so the value is not taken for an operand)
#   sub      subcommands that only read, each a rule of its own; any other subcommand acts
#   bare     with ``sub``: whether the command with no subcommand only reads
#   order    with ``sub``: the program's own list it matches an abbreviation against, first match
#            wins (``ip a`` is ``ip address``, ``nmcli d`` is ``nmcli device``)
#   takes    short options that take their value attached (``-Iseconds``): in a cluster of short
#            options, the letters after one of these are its value, not options
#   long1    the program spells long options with one dash (``-name``, ``-brief``): no clusters
def _rule(acting=(), operands="any", listing=(), needs=(), options=(), sub=None, bare=True,
          order=(), takes="", long1=False, changes="") -> Dict[str, Any]:
    return {"acting": frozenset(acting), "operands": operands, "listing": frozenset(listing),
            "needs": frozenset(needs), "options": frozenset(options), "sub": dict(sub or {}),
            "bare": bool(bare), "order": tuple(order), "takes": frozenset(takes), "long1": bool(long1), "changes": changes}


_LEAF = _rule()
_SHOW_VERBS = {"show": _LEAF, "list": _LEAF, "lst": _LEAF, "ls": _LEAF}

_GIT = _rule(
    # -c and friends set config for this run (core.pager, alias.x=!cmd...): any command at all
    acting={"-c", "--config-env", "--exec-path"},
    options={"-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix"},
    sub={
        **{name: _LEAF for name in (
            "status", "rev-parse", "ls-files", "ls-tree", "blame", "annotate", "shortlog",
            "describe", "cat-file", "rev-list", "whatchanged", "ls-remote", "count-objects",
            "show-ref", "for-each-ref", "name-rev", "merge-base", "var", "help", "version",
            "check-ignore", "check-attr", "cherry", "range-diff")},
        "log": _rule(acting={"--output"}),
        "diff": _rule(acting={"--output"}),
        "show": _rule(acting={"--output"}),
        "grep": _rule(acting={"-O", "--open-files-in-pager"}),
        "branch": _rule(
            acting={"-d", "-D", "--delete", "-m", "-M", "--move", "-c", "-C", "--copy", "-f",
                    "--force", "-u", "--set-upstream-to", "--unset-upstream", "--edit-description",
                    "-t", "--track", "--no-track", "--create-reflog", "--recurse-submodules"},
            operands="none", listing={"-l", "--list"},
            options={"--contains", "--no-contains", "--merged", "--no-merged", "--points-at",
                     "--sort", "--format"}),
        "tag": _rule(
            acting={"-a", "--annotate", "-s", "--sign", "-u", "--local-user", "-d", "--delete",
                    "-f", "--force", "-m", "--message", "-F", "--file", "-e", "--edit"},
            operands="none", listing={"-l", "--list", "-v", "--verify"},
            options={"--contains", "--no-contains", "--merged", "--no-merged", "--points-at",
                     "--sort", "--format", "-n"}),
        "config": _rule(
            acting={"--add", "--unset", "--unset-all", "--replace-all", "--rename-section",
                    "--remove-section", "-e", "--edit"},
            needs={"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color",
                   "--get-colorbool", "-l", "--list"}),
        "remote": _rule(sub={"show": _LEAF, "get-url": _LEAF}),
        "stash": _rule(sub={"list": _LEAF, "show": _LEAF}, bare=False),
        "reflog": _rule(sub={"show": _LEAF}),
        "worktree": _rule(sub={"list": _LEAF}, bare=False),
        "submodule": _rule(sub={"status": _LEAF, "summary": _LEAF}),
        "notes": _rule(sub={"list": _LEAF, "show": _LEAF}),
    })

_SYSTEMCTL = _rule(
    options={"-H", "--host", "-M", "--machine", "-t", "--type", "--state", "-p", "--property",
             "-n", "--lines", "-o", "--output", "--root"},
    sub={name: _LEAF for name in (
        "status", "show", "cat", "is-active", "is-enabled", "is-failed", "is-system-running",
        "list-units", "list-unit-files", "list-sockets", "list-timers", "list-jobs",
        "list-dependencies", "list-machines", "list-automounts", "list-paths", "show-environment",
        "get-default", "help")})

_LISTS = {"ls": _LEAF, "list": _LEAF, "inspect": _LEAF}
_CONTAINERS = _rule(
    # these pick the programs a container engine runs
    acting={"--runtime", "--conmon", "--network-cmd-path", "--hooks-dir"},
    options={"-c", "--context", "--connection", "-H", "--host", "--url", "--identity", "--config",
             "-l", "--log-level", "--root", "--runroot", "--storage-driver", "--tlscacert",
             "--tlscert", "--tlskey"},
    sub={
        **{name: _LEAF for name in (
            "ps", "images", "inspect", "logs", "version", "info", "stats", "top", "port", "diff",
            "history", "events", "search", "help")},
        "container": _rule(sub={**_LISTS, **{n: _LEAF for n in ("ps", "logs", "top", "port", "diff", "stats")}},
                           bare=False),
        "image": _rule(sub={**_LISTS, "history": _LEAF}, bare=False),
        "network": _rule(sub=_LISTS, bare=False),
        "volume": _rule(sub=_LISTS, bare=False),
        "pod": _rule(sub={**_LISTS, "ps": _LEAF, "top": _LEAF, "stats": _LEAF}, bare=False),
        "system": _rule(sub={"df": _LEAF, "info": _LEAF, "events": _LEAF}, bare=False),
        "compose": _rule(sub={n: _LEAF for n in ("ps", "ls", "logs", "config", "images", "top",
                                                 "version", "events")}, bare=False),
    })

# -o / -c hand apt a configuration of the caller's choosing (hooks among it)
_APT_ACTING = {"-o", "--option", "-c", "--config-file"}
_APT = _rule(acting=_APT_ACTING, sub={n: _LEAF for n in (
    "list", "show", "search", "policy", "depends", "rdepends", "showsrc", "changelog", "help")})
_APT_CACHE = _rule(acting=_APT_ACTING, sub={n: _LEAF for n in (
    "policy", "show", "search", "depends", "rdepends", "showpkg", "stats", "madison", "pkgnames",
    "showsrc", "unmet", "dotty", "xvcg")})
_DPKG = _rule(
    acting={"-i", "--install", "-r", "--remove", "-P", "--purge", "--configure", "--unpack",
            "--set-selections", "--clear-selections", "--clear-avail", "--forget-old-unavail",
            "--update-avail", "--merge-avail", "-A", "--record-avail", "--add-architecture",
            "--remove-architecture", "--triggers-only"},
    needs={"-l", "--list", "-L", "--listfiles", "-s", "--status", "-S", "--search", "-p",
           "--print-avail", "--get-selections", "--print-architecture",
           "--print-foreign-architectures", "-c", "--contents", "-I", "--info",
            "--compare-versions", "-C", "--audit", "-V", "--verify", "--version", "--help"},
    options={"--admindir", "--root", "--instdir"})

_PIP = _rule(
    # --python runs another interpreter, --log writes a file
    acting={"--python", "--log", "--log-file"},
    options={"--cache-dir", "--proxy", "--retries", "--timeout", "--exists-action",
             "--trusted-host", "--cert", "--client-cert", "--use-feature", "--use-deprecated"},
    sub={
        **{n: _LEAF for n in ("list", "show", "freeze", "check", "inspect", "debug", "help")},
        "index": _rule(sub={"versions": _LEAF}, bare=False),
        "config": _rule(sub={"list": _LEAF, "get": _LEAF, "debug": _LEAF}, bare=False),
        "cache": _rule(sub={"dir": _LEAF, "info": _LEAF, "list": _LEAF}, bare=False),
    })

_NPM = _rule(
    options={"--prefix", "--userconfig", "--globalconfig", "-w", "--workspace", "--registry",
             "--cache", "--loglevel"},
    sub={
        **{n: _LEAF for n in ("ls", "list", "ll", "la", "view", "v", "info", "show", "outdated",
                              "search", "find", "s", "se", "explain", "why", "help", "root",
                              "prefix", "query", "fund")},
        "config": _rule(sub={"get": _LEAF, "list": _LEAF, "ls": _LEAF}, bare=False),
        "audit": _rule(sub={"signatures": _LEAF}),
    })

_FLATPAK = _rule(sub={n: _LEAF for n in (
    "list", "info", "search", "remotes", "remote-ls", "remote-info", "history", "ps", "documents",
    "permissions", "help")})
_SNAP = _rule(sub={n: _LEAF for n in (
    "list", "info", "find", "search", "version", "services", "changes", "change", "tasks",
    "connections", "interfaces", "known", "model", "aliases", "warnings", "logs", "get", "help")})

_NMCLI = _rule(
    options={"-f", "--fields", "-g", "--get-values", "-e", "--escape", "-c", "--colors", "-m",
             "--mode", "-w", "--wait"},
    order=("general", "networking", "radio", "connection", "device", "agent", "monitor", "help"),
    sub={
        "general": _rule(sub={"status": _LEAF, "permissions": _LEAF,
                              "hostname": _rule(operands="none"), "logging": _rule(operands="none")}),
        "networking": _rule(sub={"connectivity": _LEAF}),
        "radio": _rule(sub={n: _rule(operands="none") for n in ("all", "wifi", "wwan")}),
        "connection": _rule(sub={"show": _LEAF}),
        "device": _rule(sub={"status": _LEAF, "show": _LEAF,
                             "wifi": _rule(sub={"list": _LEAF}), "lldp": _rule(sub={"list": _LEAF})}),
        "monitor": _LEAF,
        "help": _LEAF,
    })

_IP_SHOW = _rule(sub=_SHOW_VERBS)
_IP_SHOW_GET = _rule(sub={**_SHOW_VERBS, "get": _LEAF})
_IP = _rule(
    acting={"-b", "-ba", "-bat", "-batc", "-batch", "-force"},
    options={"-n", "-netns", "-f", "-family", "-l", "-loops", "-rc", "-rcvbuf"},
    long1=True,
    # iproute2's own object table, in its order: an abbreviation is the first it begins
    order=("address", "addrlabel", "maddress", "route", "rule", "neighbor", "neighbour", "ntable",
           "ntbl", "link", "l2tp", "fou", "ila", "macsec", "tunnel", "tunl", "tuntap", "tap",
           "token", "tcpmetrics", "tcp_metrics", "monitor", "xfrm", "mroute", "mrule", "netns",
           "netconf", "vrf", "sr", "nexthop", "mptcp", "ioam", "help", "stats"),
    sub={"address": _IP_SHOW, "maddress": _IP_SHOW, "route": _IP_SHOW_GET, "rule": _IP_SHOW,
         "neighbor": _IP_SHOW_GET, "neighbour": _IP_SHOW_GET, "link": _IP_SHOW,
         "netconf": _IP_SHOW, "monitor": _LEAF, "help": _LEAF})

_READ_ONLY_COMMANDS: Dict[str, Dict[str, Any]] = {
    name: _LEAF for name in (
        "cat", "head", "tail", "grep", "wc", "ls", "pwd", "stat", "echo", "uname", "uptime",
        "whoami", "id", "df", "du", "free", "diff", "which", "file", "nproc", "lscpu", "lsblk",
        "ps", "basename", "dirname", "realpath", "readlink", "test", "[", "true", "false", "printf",
        "dpkg-query", "cut", "tr", "nl", "tac", "rev", "fold", "paste", "column", "comm", "cmp", "join", "seq", "od",
        "hexdump", "strings", "jq", "zcat", "md5sum", "sha1sum", "sha256sum", "sha512sum", "cksum", "shasum", "groups",
        "who", "w", "vmstat", "iostat", "lsusb", "arch", "sw_vers", "vm_stat",
        # Windows' own read-only commands
        "dir", "type", "where", "findstr", "ver", "systeminfo", "tasklist",
    )
}
_READ_ONLY_COMMANDS.update({
    "date": _rule(acting={"-s", "--set"}, takes="dfIr"),
    # -o writes a file, and a compress program is any program at all
    "sort": _rule(acting={"-o", "--output", "--compress-program"}, takes="kStT"),
    "uniq": _rule(operands="none", options={"-f", "-s", "-w"}),      # its second file is written
    "tree": _rule(acting={"-o", "--output", "-R"}, options={"-L", "-P", "-I"}),
    "rg": _rule(acting={"--pre", "--hostname-bin"}),
    "fd": _rule(acting={"-x", "--exec", "-X", "--exec-batch"}, takes="edtEcjS"),
    "lspci": _rule(acting={"-q", "-Q"}),                              # they ask a server by DNS
    "ifconfig": _rule(operands="none"),
    "netstat": _LEAF,
    # -cmd and -init run what they are given before the rest; the rest is read by _sql_reads
    "sqlite3": _rule(acting={"-cmd", "-init", "-A", "-archive", "-append", "-zip", "-deserialize"},
                     options={"-separator", "-newline", "-nullvalue", "-vfs", "-maxsize", "-mmap", "-lookaside",
                              "-pagecache", "-heap", "-memtrace"}, operands="sql", long1=True),
    "find": _rule(acting={"-delete", "-exec", "-execdir", "-ok", "-okdir",
                          "-fprint", "-fprint0", "-fprintf", "-fls"}, long1=True),
    # ``hostname box`` renames the machine
    "hostname": _rule(acting={"-F", "--file", "-b", "--boot"}, operands="none"),
    "timedatectl": _rule(options={"-H", "--host", "-M", "--machine", "-p", "--property"},
                         sub={n: _LEAF for n in ("status", "show", "list-timezones",
                                                 "timesync-status", "show-timesync")}),
    "journalctl": _rule(acting={"--vacuum-size", "--vacuum-time", "--vacuum-files", "--rotate",
                                "--flush", "--sync", "--relinquish-var", "--smart-relinquish-var",
                                "--setup-keys", "--update-catalog"}),
    # -K kills the sockets it lists, -D writes a dump file
    "ss": _rule(acting={"-K", "--kill", "-D", "--diag"}, takes="fAFDN"),
    "git": _GIT,
    "systemctl": _SYSTEMCTL,
    "docker": _CONTAINERS,
    "podman": _CONTAINERS,
    "apt": _APT,
    "apt-cache": _APT_CACHE,
    "dpkg": _DPKG,
    "pip": _PIP,
    "pip3": _PIP,
    "npm": _NPM,
    "flatpak": _FLATPAK,
    "snap": _SNAP,
    "nmcli": _NMCLI,
    "ip": _IP,
})

# ── Commands whose change can be put back ──
# The second table, read by the same rules (``_rule``): what each of these does is undone by an ordinary
# command, or by ELI, which keeps what is there first (eli/runtime/undo.py). ELI shows one and runs it on the
# owner's yes. A command in neither table destroys something, reaches another machine, or is one ELI cannot read
# ahead of time: it is confirmed by name (``classify``).
#   acting   options that make it do what nothing puts back
#   changes  which of the paths named it changes (``changes``): each is "made", written "over" or "gone"; "into",
#            each copied to the last one, or in it when that is a folder; "moves", the same and gone from where it was
_GONE = _rule(changes="gone")
_INTO = {"-t", "--target-directory"}
_UNDOABLE_COMMANDS: Dict[str, Dict[str, Any]] = {
    "cd": _LEAF, "chdir": _LEAF,
    **dict.fromkeys(("mkdir", "md"), _rule(options={"-m", "--mode"}, changes="made")),
    "touch": _rule(options={"-d", "--date", "-r", "--reference", "-t"}, changes="made"),
    **dict.fromkeys(("rm", "rmdir", "rd", "del", "erase", "unlink"), _GONE),
    "truncate": _rule(options={"-s", "--size", "-r", "--reference"}, changes="over"),
    "tee": _rule(changes="over"),
    **dict.fromkeys(("cp", "copy", "ln"), _rule(options=_INTO | {"-S", "--suffix"}, changes="into")),
    **dict.fromkeys(("mv", "move"), _rule(options=_INTO | {"-S", "--suffix"}, changes="moves")),
    "git": _rule(
        acting=_GIT["acting"], options=_GIT["options"], bare=False,
        sub={
            "add": _rule(acting={"-f", "--force"}),
            "commit": _rule(acting={"--amend"}),
            "fetch": _rule(acting={"-f", "--force", "-p", "--prune", "-P", "--prune-tags", "--upload-pack"}),
            "init": _LEAF,
            "mv": _rule(acting={"-f", "--force"}),
            "branch": _rule(acting={"-d", "-D", "--delete", "-m", "-M", "--move", "-C", "-f", "--force"}),
            "tag": _rule(acting={"-d", "--delete", "-f", "--force"}),
            "switch": _rule(acting={"-C", "--force-create", "-f", "--force", "--discard-changes"}),
            "checkout": _rule(acting={"-B", "-f", "--force", "--"}, needs={"-b"}),
            "restore": _rule(acting={"-W", "--worktree"}, needs={"-S", "--staged"}),
            "stash": _rule(sub={"push": _LEAF, "save": _LEAF, "apply": _LEAF}),
        }),
    # the project's own checks: they run its code, and change none of it
    "pytest": _LEAF, "mypy": _LEAF, "flake8": _LEAF,
    "ruff": _rule(sub={"check": _rule(acting={"--fix", "--unsafe-fixes", "--fix-only"})}, bare=False),
    "cargo": _rule(sub={n: _LEAF for n in ("build", "check", "clippy", "test")}, bare=False),
    "go": _rule(sub={n: _LEAF for n in ("build", "test", "vet")}, bare=False),
}

# Why a command in neither table asks to be confirmed, by what it is.
_DELETES = "it deletes, and nothing puts that back"
_STOPS = "it stops something that is running"
_REACHES_OUT = "it sends to or fetches from another machine"
_AS_ADMIN = "it runs with administrator rights"
_RUNS_CODE = "it runs a program ELI can't read ahead of time"
_SETS_WHAT_RUNS = "it sets a variable that can change what the command runs"
_NO_UNDO = "ELI knows no way to undo it"
_WHY_IT_ASKS: Dict[str, str] = {
    **dict.fromkeys(("shred", "wipe", "trash"), _DELETES),
    **dict.fromkeys(("kill", "pkill", "killall", "taskkill", "xkill"), _STOPS),
    **dict.fromkeys(("curl", "wget", "ssh", "scp", "sftp", "rsync", "ftp", "telnet"), _REACHES_OUT),
    **dict.fromkeys(("sudo", "doas", "su", "pkexec", "runas"), _AS_ADMIN),
    **dict.fromkeys(("bash", "sh", "zsh", "ksh", "fish", "dash", "python", "python3", "perl", "ruby", "node",
                     "make", "cmd", "powershell", "pwsh"), _RUNS_CODE),
    **dict.fromkeys(("awk", "gawk", "mawk", "sed", "xargs", "parallel"), _RUNS_CODE),
    **dict.fromkeys(("export", "set", "setx", "env"), _SETS_WHAT_RUNS),
}

# Words that run the rest of their command as a command of its own (``env rm ...``, ``sudo rm ...``).
_RUNS_ANOTHER = frozenset({
    "env", "sudo", "doas", "su", "runuser", "pkexec", "nohup", "nice", "ionice", "time", "timeout",
    "command", "builtin", "exec", "eval", "xargs", "stdbuf", "setsid", "chrt", "taskset", "watch",
    "strace", "ltrace", "unbuffer", "flock", "chroot", "start", "call",
})

# Reserved words that open or close a compound command; the command is what follows them.
_SHELL_KEYWORDS = frozenset({"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done",
                             "while", "until", "esac"})
# A loop or case header runs nothing itself (its words are a variable and a list).
_SHELL_HEADERS = frozenset({"for", "select", "case", "function"})

# Where a redirection may send output without writing anything.
_DISCARD_TARGETS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr", "nul"})

# Stands in for what a substitution or expansion produces: no command is named by it.
_UNKNOWN = "\x00"

_ASSIGNMENT_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\+?=")
# Variables that change only how a command's output is written, and a line's own (lower case). Any other can
# change what runs: "GIT_EXTERNAL_DIFF=x git diff" runs x, "PATH=/x; ls" runs the ls in /x.
_HARMLESS_VARIABLE = re.compile(r"LANG|LANGUAGE|LC_[A-Z]+|TZ|TERM|COLUMNS|LINES|NO_COLOR|CLICOLOR|[a-z_][a-z0-9_]*")


def read_line(line: str, posix: Optional[bool] = None) -> Optional[Tuple[List[List[str]], List[str]]]:
    """The commands a shell line runs, each as its words, and the files it writes by redirection.

    Commands joined by ``;`` ``&`` ``&&`` ``||`` ``|`` or a newline, inside ``( )`` and inside
    ``$( )``, backticks, ``<( )`` and ``>( )``, each come out as a command of their own; a
    substitution inside a word leaves ``_UNKNOWN`` in its place. Compound-command keywords are not
    the command, nor is a leading ``NAME=value``, which comes out as a command of its own (``export
    NAME=value``) when the variable can change what runs. The lines of a here-document (``<<WORD``)
    are text handed to the command, not commands: a Python script given to ``python3 - <<'PY'`` was
    read as shell, and its ``if n >5:`` as a write over a file called ``5:``. With the word unquoted
    its ``$( )`` and backticks still run, and are read. None when the line cannot be read: an open
    quote or an unclosed bracket.

    ``posix`` is the shell's own quoting (default: this OS's). cmd.exe has no single quotes, its
    backslash is a path separator, and its escape is ``^``.
    """
    posix = (os.name != "nt") if posix is None else bool(posix)
    commands: List[List[str]] = []
    writes: List[str] = []
    heredocs: List[Tuple[str, bool, bool]] = []    # (closing word, quoted, leading tabs stripped), in order
    s = str(line or "")
    n = len(s)

    def substitutions(i: int, end: int) -> bool:
        # the $( ) and backticks in the text of a here-document whose word is not quoted: they run
        while i < end:
            if s[i] == "\\":
                i += 2
            elif s.startswith("$(", i) or s[i] == "`":
                k = read(i + 2, ")") if s[i] == "$" else read(i + 1, "`")
                if k is None:
                    return False
                i = k
            else:
                i += 1
        return True

    def past_heredocs(i: int) -> Optional[int]:
        # where the line goes on after the here-documents that begin at `i`, each up to its closing word
        while heredocs:
            word, quoted, tabs = heredocs.pop(0)
            start, end = i, n
            while i < n:
                eol = s.find("\n", i)
                eol = n if eol < 0 else eol
                if (s[i:eol].lstrip("\t") if tabs else s[i:eol]) == word:
                    end, i = i, min(eol + 1, n)
                    break
                i = eol + 1
            i = min(i, n)
            if not quoted and not substitutions(start, end):
                return None
        return i

    def read(i: int, closer: Optional[str]) -> Optional[int]:
        words: List[str] = []
        word: Optional[List[str]] = None
        redirect: List[Optional[str]] = [None]   # "write" | "read" for the word that follows

        def end_word() -> None:
            nonlocal word
            if word is None:
                return
            w = "".join(word)
            word = None
            kind, redirect[0] = redirect[0], None
            if kind == "write":
                writes.append(w)
            elif kind is None:
                words.append(w)

        def end_command() -> None:
            end_word()
            argv = list(words)
            words.clear()
            while argv and argv[0] in _SHELL_KEYWORDS:
                argv.pop(0)
            if argv and argv[0] in _SHELL_HEADERS:
                return
            while argv and _ASSIGNMENT_RE.match(argv[0]):
                assigned = argv.pop(0)
                if not _HARMLESS_VARIABLE.fullmatch(_ASSIGNMENT_RE.match(assigned).group(1)):
                    commands.append(["export", assigned])
            if argv:
                commands.append(argv)

        def add(text: str) -> None:
            nonlocal word
            if word is None:
                word = []
            word.append(text)

        def sub(j: int, close: str) -> Optional[int]:
            # a substitution: its commands are commands of the line; the word gets _UNKNOWN
            k = read(j, close)
            if k is None:
                return None
            add(_UNKNOWN)
            return k

        while i < n:
            c = s[i]
            if closer is not None and c == closer:
                end_command()
                return i + 1
            if c in " \t":
                end_word()
                i += 1
            elif c == "#" and word is None:
                while i < n and s[i] != "\n":
                    i += 1
            elif c == ("\\" if posix else "^"):
                if i + 1 < n and s[i + 1] != "\n":
                    add(s[i + 1])
                i += 2
            elif c == "'" and posix:
                k = s.find("'", i + 1)
                if k < 0:
                    return None
                add(s[i + 1:k])
                i = k + 1
            elif c == '"':
                i += 1
                add("")
                while True:
                    if i >= n:
                        return None
                    d = s[i]
                    if d == '"':
                        i += 1
                        break
                    if d == "\\" and posix and i + 1 < n:
                        add(s[i + 1])
                        i += 2
                    elif d == "$" and i + 1 < n and s[i + 1] == "(":
                        k = sub(i + 2, ")")
                        if k is None:
                            return None
                        i = k
                    elif d == "$":
                        # quoted, a variable is no more known: rm "$FOUND" was put back as a file called $FOUND
                        add(_UNKNOWN)
                        add(d)
                        i += 1
                    elif d == "`":
                        k = sub(i + 1, "`")
                        if k is None:
                            return None
                        i = k
                    else:
                        add(d)
                        i += 1
            elif c == "`":
                k = sub(i + 1, "`")
                if k is None:
                    return None
                i = k
            elif c == "$" and i + 1 < n and s[i + 1] == "(":
                k = sub(i + 2, ")")
                if k is None:
                    return None
                i = k
            elif c == "$":
                add(_UNKNOWN)   # $NAME / ${NAME}: what it expands to is not known here
                add(c)
                i += 1
            elif c in "<>" and i + 1 < n and s[i + 1] == "(":
                k = sub(i + 2, ")")
                if k is None:
                    return None
                i = k
            elif c == "(":
                end_command()
                k = read(i + 1, ")")
                if k is None:
                    return None
                i = k
            elif c == ")":
                end_command()       # a stray one (a case pattern): the command before it ends
                i += 1
            elif c == "\n" and heredocs:
                end_command()
                k = past_heredocs(i + 1)
                if k is None:
                    return None
                i = k
            elif c in ";\n|":
                end_command()
                i += 1
            elif c == "&" and not (i + 1 < n and s[i + 1] == ">"):
                end_command()
                i += 1
            elif c in "<>&":
                # an fd number right before the operator (2>) is not a word of the command
                if word is not None and "".join(word).isdigit():
                    word = None
                end_word()
                op = c
                i += 1
                while i < n and s[i] in "<>&|":
                    op += s[i]
                    i += 1
                if op.endswith("&") or (op.startswith(">&") or op.startswith("<&")):
                    # >&2, 2>&1, <&0: a copy of a descriptor, no file; >&file is a write
                    j = i
                    while j < n and s[j] in " \t":
                        j += 1
                    if j < n and (s[j].isdigit() or s[j] == "-"):
                        while j < n and (s[j].isdigit() or s[j] == "-"):
                            j += 1
                        i = j
                        continue
                if op == "<<" and posix:
                    # a here-document: its closing word, and its lines come after this line's newline
                    tabs = i < n and s[i] == "-"
                    j = i = i + tabs
                    while j < n and s[j] in " \t":
                        j += 1
                    start = j
                    while j < n and s[j] not in " \t\n;|&<>()":
                        if s[j] in "'\"":
                            k = s.find(s[j], j + 1)
                            if k < 0:
                                return None
                            j = k + 1
                        else:
                            j += 1
                    raw = s[start:j]
                    if raw:
                        closing = re.sub(r"[\"'\\\\]", "", raw)
                        heredocs.append((closing, closing != raw, tabs))
                        i = j
                        continue
                if op in ("<", "<<", "<<<"):
                    redirect[0] = "read"
                else:
                    redirect[0] = "write"
            else:
                add(c)
                i += 1
        if closer is not None:
            return None
        end_command()
        return i

    if read(0, None) is None:
        return None
    return commands, writes


def _command_name(word: str) -> str:
    """The bare name a command word runs: no directory, no Windows suffix, lower case."""
    base = re.split(r"[\\/]", str(word or ""))[-1].lower()
    return re.sub(r"\.(?:exe|com|bat|cmd)$", "", base)


def _acts(rule: Dict[str, Any], word: str) -> bool:
    """Whether this option, as written, is one that makes the command change something."""
    name = word.split("=", 1)[0]
    if name in rule["acting"]:
        return True
    # programs take a long option cut short: "sort --compress-prog=sh" is --compress-program
    if name.startswith("--") and len(name) > 2 and any(flag.startswith(name) for flag in rule["acting"]):
        return True
    if not rule["long1"] and word.startswith("-") and not word.startswith("--") and len(word) > 2:
        for letter in word[1:]:            # a cluster of short options: -tK, -us
            if "-" + letter in rule["acting"]:
                return True
            if letter in rule["takes"]:     # the rest is that option's value
                break
    return False


def _named(rule: Dict[str, Any], word: str) -> str:
    """The subcommand a word names: itself, or for a program that takes abbreviations, the first
    name in its own list the word begins (what the program itself would run)."""
    if not rule["order"]:
        return word
    return next((name for name in rule["order"] if name.startswith(word)), "")


# What sqlite3 is given that only reads: its own commands that show the database, and queries.
_SQL_SHOWS = frozenset((".tables", ".schema", ".fullschema", ".dump", ".indexes", ".indices", ".databases", ".dbinfo",
                        ".headers", ".header", ".mode", ".show", ".width", ".separator", ".nullvalue", ".print", ".help"))
_SQL_QUERY = re.compile(r"^\s*(?:select|with|explain|values)\b", re.I)
# A word that makes a query write, reach another file or run something: the statements that change a database, and
# the shell's own functions that write a file or open an editor. One inside a quoted string counts too: it waits.
_SQL_CHANGES = re.compile(r"\b(?:insert|update|delete|replace|upsert|create|drop|alter|attach|detach|vacuum|reindex|"
                          r"analyze|into|writefile|edit|load_extension|fts3_tokenizer)\b", re.I)


def _sql_reads(text: str) -> bool:
    """Whether what sqlite3 is told to run only reads: each line one of its commands that shows something, or else
    queries and nothing that writes ("sqlite3 db .tables", "sqlite3 db 'SELECT id FROM t'")."""
    if _UNKNOWN in text or not text.strip():
        return False
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if any(line.startswith(".") and line.split()[0].lower() not in _SQL_SHOWS for line in lines):
        return False
    query = " ".join(line for line in lines if not line.startswith("."))
    statements = [s for s in query.split(";") if s.strip()]
    return not _SQL_CHANGES.search(query) and all(_SQL_QUERY.match(s) for s in statements)


def _a_database_there(name: str) -> bool:
    """Whether sqlite3 opens a database that is there: it makes an empty one for a name that is not. A name the line
    sets itself (a loop's "$db") is taken as found, though a loop over a pattern that finds nothing hands on the
    pattern; a relative name is not known here, where the folder it runs in is not."""
    if _UNKNOWN in name or name == ":memory:":
        return True
    path = os.path.expanduser(name)
    found = glob.glob(path) if re.search(r"[*?[]", path) else [path]
    return os.path.isabs(path) and bool(found) and all(os.path.isfile(p) for p in found)


def _reads(rule: Dict[str, Any], words: Sequence[str]) -> bool:
    flags: List[str] = []
    operands: List[str] = []
    i = 0
    while i < len(words):
        w = str(words[i])
        if w == "--":
            operands.extend(str(x) for x in words[i + 1:])
            break
        if w.startswith("-") and w != "-":
            if _acts(rule, w):
                return False
            flags.append(w.split("=", 1)[0])
            i += 2 if w in rule["options"] else 1
            continue
        if rule["sub"]:
            sub = rule["sub"].get(_named(rule, w)) if _UNKNOWN not in w else None
            return sub is not None and _reads(sub, words[i + 1:])
        operands.append(w)
        i += 1
    if rule["sub"] and not rule["bare"]:
        return False
    if rule["needs"] and not any(f in rule["needs"] for f in flags):
        return False
    if operands and rule["operands"] == "none" and not any(f in rule["listing"] for f in flags):
        return False
    if rule["operands"] == "sql":           # with nothing to run it waits for typing; that is not a read
        return len(operands) >= 2 and _a_database_there(operands[0]) and all(_sql_reads(op) for op in operands[1:])
    return True


def only_reads(argv: Sequence[str]) -> bool:
    """True when this one command, as written, only reads: the command is in the table of those
    that only read (``_READ_ONLY_COMMANDS``), and its subcommand, options and operands are ones
    that only read (``git status`` and ``systemctl status`` do, ``git push`` and ``systemctl
    restart`` do not)."""
    if not argv:
        return False
    rule = _READ_ONLY_COMMANDS.get(_command_name(argv[0]))
    if rule is None or _UNKNOWN in argv[0]:
        return False
    return _reads(rule, [str(w) for w in argv[1:]])


# What a line is, for whoever proposes it (``classify``).
READS = "reads"          # only reads: ELI runs it
UNDOABLE = "undoable"    # changes something an ordinary command puts back: shown, and run on a yes
CONFIRM = "confirm"      # destroys, reaches out, or can't be read ahead: run only when confirmed by that word
REFUSED = "refused"      # not run even on a yes, while Full Control is off


def _undoable(argv: Sequence[str]) -> bool:
    words = [str(w) for w in argv]
    if len(words) > 2 and re.fullmatch(r"python[\d.]*|py", _command_name(words[0])) and words[1] == "-m":
        words = words[2:]          # "python3 -m pytest" is pytest
    rule = _UNDOABLE_COMMANDS.get(_command_name(words[0])) if _UNKNOWN not in words[0] else None
    if rule is None or (rule["changes"] and any(_UNKNOWN in w for w in words)):
        return False               # what it changes has to be known for it to be kept
    return _reads(rule, words[1:])


def changes(line: Union[str, Sequence[str]], folder: str) -> List[Tuple[str, bool]]:
    """What a command line (or one command's own argv), run in ``folder``, is about to change on disk, as its
    table entry says: each path, and whether it is taken away as it is rather than written into."""
    commands, writes = (read_line(line) or ([], [])) if isinstance(line, str) else ([list(line)], [])
    found: List[Tuple[str, bool]] = []

    def where(word: str) -> str:
        return os.path.normpath(os.path.join(folder, os.path.expanduser(word)))

    # One command alone takes a file away as it is; after another, the next may write into what was moved.
    alone = sum(bool((_UNDOABLE_COMMANDS.get(_command_name(a[0])) or _LEAF)["changes"]) for a in commands if a) == 1
    for argv in commands:
        name = _command_name(argv[0]) if argv else ""
        if name == "cd" and len(argv) > 1:
            folder = where(argv[-1])
        rule = _UNDOABLE_COMMANDS.get(name) or _LEAF
        if not rule["changes"]:
            continue
        paths: List[str] = []
        into, value_of = "", ""
        for at, word in enumerate(argv[1:], 1):
            if value_of:
                into, value_of = (word if value_of in _INTO else into), ""
            elif word.startswith("-") and len(word) > 1 and "--" not in argv[1:at]:
                option, given, value = word.partition("=")
                if given and option in _INTO:
                    into = value
                value_of = word if word in rule["options"] else ""
            else:
                paths.extend(sorted(glob.glob(where(word))) or [where(word)])
        if rule["changes"] not in ("into", "moves"):
            found.extend((p, alone and rule["changes"] == "gone") for p in paths
                         if rule["changes"] != "made" or not os.path.lexists(p))
            continue
        last = where(into) if into else paths.pop() if len(paths) > 1 else folder
        taken = rule["changes"] == "moves"
        for path in paths:
            if taken:
                found.append((path, alone))
            found.append((os.path.join(last, os.path.basename(path)) if os.path.isdir(last) else last, taken and alone))
    return found + [(where(w), False) for w in writes if w.strip().lower() not in _DISCARD_TARGETS]


def changes_nothing(argv: Sequence[str]) -> bool:
    return only_reads(argv) or _command_name(argv[0]) in ("cd", "chdir")


def _why_it_asks(argv: Sequence[str]) -> str:
    name = _command_name(argv[0])
    if name == "git" and any(w in ("push", "pull", "clone") for w in argv[1:]):
        return _REACHES_OUT
    if name == "systemctl" and any(w in ("stop", "restart", "kill", "disable", "mask") for w in argv[1:]):
        return _STOPS
    return _WHY_IT_ASKS.get(name, _NO_UNDO)


def classify(line: str) -> Tuple[str, str]:
    """(class, why) of a command line: the class of its most serious command, and for one that is not
    read-only what makes it so, in words the owner reads before saying yes."""
    read = read_line(line)
    if read is None or not read[0]:
        return REFUSED, str((check_command(line) or {}).get("response") or "there is no command in it")
    commands, writes = read
    refused = check_command(line, approved=str(line))
    if refused is not None:
        return REFUSED, str(refused.get("response") or "")
    into = [w for w in writes if w.strip().lower() not in _DISCARD_TARGETS]
    if into:                                   # Full Control: the gate let the write through
        return CONFIRM, f"it writes over {into[0]}"
    asks = [argv for argv in commands if not only_reads(argv)]
    if not asks:
        return READS, ""
    serious = next((argv for argv in asks if not _undoable(argv)), None)
    if serious is None:
        return UNDOABLE, "it changes something that can be put back"
    return CONFIRM, _why_it_asks(serious)


# Commands that only read and still ask another machine.
_ASKS_ELSEWHERE = re.compile(
    r"^(?:git\s+(?:.*\s)?(?:ls-remote|remote\s+show)|npm\s+(?:view|v|info|show|outdated|search|find|s|se|audit)"
    r"|pip3?\s+index|(?:docker|podman)\s+search|snap\s+(?:find|search|info)|flatpak\s+(?:search|remote-))\b")


def runs_unasked(line: str) -> bool:
    """Whether ELI may run a line of its own accord, in answer to the owner: it only reads, every word of it
    is known before it runs (no variable or substitution), it asks no other machine, and it names no file that
    holds a secret. A line the owner typed or said yes to is held to the gate alone."""
    if classify(line)[0] != READS:
        return False
    from eli.memory.document_index import private_path
    for argv in (read_line(line) or ([], []))[0]:
        words = [str(w) for w in argv]
        if _ASKS_ELSEWHERE.match(" ".join([_command_name(words[0]), *words[1:]])):
            return False
        if any(_UNKNOWN in w or "://" in w or private_path(w) for w in words):
            return False
    return True


# Programs that run the file they are handed; what follows -c, -m or -e is code or a module, not a file.
_INTERPRETER = re.compile(r"(?:ba|z|k|da|fi)?sh|python[\d.]*|pypy[\d.]*|perl|ruby|node|deno|php|lua|pwsh|powershell")
_GIVES_CODE = frozenset(("-c", "-m", "-e", "--eval", "--command", "-command"))
_WRAPPER_VALUE = re.compile(r"-.*|\d+(?:\.\d+)?[smhd]?")


def runs_files(line: str, scripts: bool = True) -> List[str]:
    """The files a shell line runs, as written: each command's program, past what runs the rest of its command
    (``sudo``, ``nice -n 10``, ``timeout 5s``), and the script an interpreter is handed (``python3 cost.py``,
    ``bash ./fix.sh``). ``chmod +x cost.py`` runs chmod: a program a line only names is not run by it. With
    ``scripts`` False, only each command's program."""
    out: List[str] = []
    for argv in (read_line(line) or ([], []))[0]:
        words = [str(w) for w in argv]
        at = 0
        while at < len(words) and _command_name(words[at]) in _RUNS_ANOTHER:
            at += 1
            while at < len(words) and (_WRAPPER_VALUE.fullmatch(words[at]) or _ASSIGNMENT_RE.match(words[at])):
                at += 1
        if at >= len(words):
            continue
        out.append(words[at])
        if scripts and _INTERPRETER.fullmatch(_command_name(words[at])):
            given = next((w for w in words[at + 1:] if w.lower() in _GIVES_CODE or not w.startswith("-")), "")
            if given and given.lower() not in _GIVES_CODE:
                out.append(given)
    return out


# The line the owner's yes is for, while it runs (``consent``). Never read from an action's arguments: those
# can come from a model, a page or another app.
_CONSENT: ContextVar[Optional[str]] = ContextVar("eli_shell_consent", default=None)


@contextmanager
def consent(line: str) -> Iterator[None]:
    """Inside, the owner has said yes to this one line; any other line is held to the gate as before."""
    token = _CONSENT.set(str(line))
    try:
        yield
    finally:
        _CONSENT.reset(token)


def consented() -> Optional[str]:
    return _CONSENT.get()


def written_for_the_shell(line: str) -> bool:
    """Whether a line is written in the shell's own syntax rather than as words to ELI.

    A stored line is one or the other: a habit's "open the editor" or "firefox" is a sentence ELI
    reads (the engine routes it and its actions keep their own rules), while "rm -rf ~/x",
    "ls ~/docs | wc -l" or "./backup.sh" is a line a shell would run. A line is the shell's when, as
    ``read_line`` reads it, it joins commands with ``;`` ``|`` ``&&`` or ``||``, writes a file by
    redirection, holds a substitution, passes an option word (``-x``, ``--x``), runs a program by
    its path, or its program is one of the denylisted executables. Ordinary words whose spelling
    is also a command ("watch the news", "start the music", "find my keys") stay ELI's. A line the
    shell could not read (an open quote, as in "what's on") is not one it would run."""
    text = str(line or "").strip()
    read = read_line(text) if text else None
    if read is None:
        return False
    commands, writes = read
    if writes or not commands:
        return bool(writes)
    if len(commands) > 1 and re.search(r"[;|]|&&", text):
        return True
    for argv in commands:
        if any(_UNKNOWN in w for w in argv):
            return True
        if re.search(r"[\\/]", argv[0]) or _command_name(argv[0]) in _DENIED_EXECUTABLES:
            return True
        if any(re.match(r"--?[A-Za-z0-9]", w) for w in argv[1:]):
            return True
    return False


def _owner_allows(argv0: str) -> bool:
    """The owner's own allowlist (ELI_ALLOWED_CMDS) through the security manager every
    effector's subprocess already answers to; fail-closed when neither can be read."""
    try:
        from eli.execution.effectors._base import _get_security_manager, _shell_command_allowed_fallback
        sm = _get_security_manager()
        if sm is not None:
            return bool(sm.is_command_allowed(argv0))
        return bool(_shell_command_allowed_fallback(argv0))
    except Exception:
        return False


def _full_control() -> bool:
    try:
        from eli.core.full_control import is_full_control
        return bool(is_full_control())
    except Exception:
        return False


def _blocked_result(msg: str) -> Dict[str, Any]:
    return {"ok": False, "error": "security_blocked",
            "content": msg, "response": msg, "blocked": True}


def _same_command(cmd: Union[str, Sequence[Any]], approved: Any) -> bool:
    """Whether ``approved`` is this very command: the same text (outer spaces aside), or the same
    argv. Anything else, a line with one more command in it included, is another command."""
    if approved is None:
        return False
    if isinstance(cmd, (list, tuple)):
        return (isinstance(approved, (list, tuple)) and bool(cmd)
                and [str(x) for x in cmd] == [str(x) for x in approved])
    text = str(cmd).strip()
    return bool(text) and isinstance(approved, str) and text == approved.strip()


def check_command(cmd: Union[str, Sequence[Any]],
                  full_control: Optional[bool] = None,
                  approved: Optional[Union[str, Sequence[Any]]] = None) -> Optional[Dict[str, Any]]:
    """Evaluate a command line against the safety floor.

    Returns a block-result dict (caller should set ``["action"]``) when the command
    must be refused, otherwise ``None``. ``full_control=None`` queries the live toggle.
    A list is one command's own argv (no shell reads it); a string is read as the shell
    reads it, every command in it checked.

    ``approved`` is the exact command the owner said yes to, passed by the in-process caller
    that asked him (a confirmed repair, say). It is never taken from an action's arguments.
    When it is this very command, his yes stands for this one command in place of Full Control
    and ELI_ALLOWED_CMDS: the executable denylist and the only-reads rule step aside (a
    confirmed ``python3 -m pip install x`` runs). The destructive patterns, a line that cannot
    be read and a file written by redirection are refused all the same.
    """
    # A list cmd is joined for pattern matching, so ["bash", "-c", "..."] cannot slip past as a repr.
    if isinstance(cmd, (list, tuple)):
        cmd_str = " ".join(str(x) for x in cmd)
    else:
        cmd_str = str(cmd)
    cmd_low = cmd_str.lower().strip()

    fc = _full_control() if full_control is None else bool(full_control)
    if fc:
        return None  # Full Control lifts the hard safety floor
    consented = _same_command(cmd, approved)

    for pat in _BLOCKED_PATTERNS:
        if re.search(pat, cmd_low):
            return _blocked_result(f"Blocked dangerous command: {cmd_str[:60]}")

    if isinstance(cmd, (list, tuple)):
        argv = [str(x) for x in cmd if str(x).strip() != ""]
        commands, writes = ([argv] if argv else []), []
    else:
        read = read_line(cmd_str)
        if read is None:
            return _blocked_result(
                f"Not run: the line could not be read the way the shell reads it "
                f"(an open quote or bracket): {cmd_str[:60]}")
        commands, writes = read

    if not consented:
        for argv in commands:
            name = _command_name(argv[0])
            named = [name] + ([_command_name(w) for w in argv[1:]] if name in _RUNS_ANOTHER else [])
            denied = next((w for w in named if w in _DENIED_EXECUTABLES), "")
            if denied:
                return _blocked_result(
                    f"Execution of '{denied}' is not permitted via RUN_CMD for security reasons.")

    for target in writes:
        if target.strip().lower() not in _DISCARD_TARGETS:
            return _blocked_result(
                f"Not run: it writes to {target[:60]} and Full Control is off, so commands "
                f"may not write files.")

    if consented:
        return None

    for argv in commands:
        if only_reads(argv) or (_UNKNOWN not in argv[0] and _owner_allows(argv[0])):
            continue
        name = _command_name(argv[0]).replace(_UNKNOWN, "") or argv[0].replace(_UNKNOWN, "$")
        return _blocked_result(
            f"Not run: '{name}' is not a command that only reads, Full Control is off and "
            f"ELI_ALLOWED_CMDS does not list it.")

    return None
