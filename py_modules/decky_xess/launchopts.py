"""Steam launch options: read the variables a game is started with and the wrappers it runs.

Everything here is a pure function of the string."""

import os
import re
from typing import Dict, List, NamedTuple, Optional, Tuple

COMMAND = "%command%"
WRAPPER_NAME = "decky-xess-run"
XMX_SCRIPTS = ("xmx-stock.sh", "xmx-launch.sh")
DRIVER_VARS = ("VK_DRIVER_FILES", "VK_ICD_FILENAMES")
STOCK_ICD = "XMX_STOCK_ICD"

_WS = " \t\n"
_ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=")
_OPERATORS = {";", "&&", "||", "|", "&"}


class Word(NamedTuple):
    start: int
    end: int
    text: str      # as written, with its quotes
    value: str     # after quote removal
    single: bool   # has single-quoted parts (no expansion there)


class Parsed(NamedTuple):
    raw: str
    words: List[Word]
    command: Optional[int]       # index of the %command% word
    assignments: Dict[str, int]  # variable -> index of the word that sets it before %command%
    problems: List[str]


def split_words(s: str) -> Tuple[List[Word], List[str]]:
    words: List[Word] = []
    problems: List[str] = []
    i, n = 0, len(s)
    while i < n:
        if s[i] in _WS:
            i += 1
            continue
        start, buf, single = i, [], False
        while i < n and s[i] not in _WS:
            c = s[i]
            if c == "'":
                single = True
                j = s.find("'", i + 1)
                if j < 0:
                    problems.append("unterminated ' quote")
                    buf.append(s[i + 1:])
                    i = n
                    break
                buf.append(s[i + 1:j])
                i = j + 1
            elif c == '"':
                i += 1
                while i < n and s[i] != '"':
                    if s[i] == "\\" and i + 1 < n and s[i + 1] in '"\\$`\n':
                        if s[i + 1] != "\n":
                            buf.append(s[i + 1])
                        i += 2
                    else:
                        buf.append(s[i])
                        i += 1
                if i >= n:
                    problems.append('unterminated " quote')
                    break
                i += 1
            elif c == "\\":
                if i + 1 < n and s[i + 1] != "\n":
                    buf.append(s[i + 1])
                i += 2
            else:
                buf.append(c)
                i += 1
        i = min(i, n)
        words.append(Word(start, i, s[start:i], "".join(buf), single))
    return words, problems


def parse(s: str) -> Parsed:
    words, problems = split_words(s)
    cmds = [i for i, w in enumerate(words) if w.text == COMMAND]
    if any(COMMAND in w.text and w.text != COMMAND for w in words):
        problems.append("%command% is part of a longer word")
    if len(cmds) > 1:
        problems.append("%command% appears more than once")
    command = cmds[0] if cmds else None
    assignments: Dict[str, int] = {}
    if command is not None:
        position = True   # a word here starts a command: assignments are the environment
        after_env = skip = False
        for i in range(command):
            w = words[i]
            if skip:
                skip = False
                continue
            if w.text in _OPERATORS:
                position, after_env = True, False
                continue
            m = _ASSIGN.match(w.text)
            if position and m:
                assignments[m.group(1)] = i
                continue
            if position and w.value == "env":
                after_env = True
                continue
            if after_env and w.text.startswith("-"):
                skip = w.text in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string")
                continue
            position = after_env = False
    return Parsed(s, words, command, assignments, problems)


def _expand(value: str, home: str, single: bool) -> str:
    if single or not home:
        return value
    value = re.sub(r"\$\{HOME\}|\$HOME(?![A-Za-z0-9_])", home, value)
    parts = value.split(":")
    return ":".join(home + p[1:] if p == "~" or p.startswith("~/") else p for p in parts)


def environment(s: str, home: str = "") -> Dict[str, str]:
    """The variables the launch options set for the game (those before %command%, in command position)."""
    p = parse(s)
    out = {}
    for name, i in p.assignments.items():
        w = p.words[i]
        out[name] = _expand(w.value[len(name) + 1:], home, w.single)
    return out


def programs(s: str) -> List[str]:
    """The words before %command% that are not variables: wrappers and their arguments."""
    p = parse(s)
    if p.command is None:
        return []
    skip = set(p.assignments.values())
    return [w.value for i, w in enumerate(p.words[:p.command]) if i not in skip and w.text not in _OPERATORS]


def find_xmx_script(s: str) -> Optional[str]:
    """xess-xmx-linux's own wrapper when the launch options run it directly (a hand-made route)."""
    for v in programs(s):
        if os.path.basename(v) in XMX_SCRIPTS:
            return v
    return None


def has_wrapper(s: str) -> bool:
    return any(os.path.basename(v) == WRAPPER_NAME for v in programs(s))
