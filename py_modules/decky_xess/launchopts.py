"""Steam launch options: read the variables a game is started with, add and remove this plugin's parts.

Everything here is a pure function of the string. Edits keep every other byte of the user's string as it was."""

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
_SAFE = re.compile(r"^[A-Za-z0-9_@%+=:,./-]+$")


class EditError(ValueError):
    pass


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
    order: List[Tuple[str, int]] = []   # every such assignment in order, repeats included


class Edit(NamedTuple):
    options: str
    added: List[str]   # the words this edit put in, as written
    had_command: bool  # whether the original string had %command%
    changed: bool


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
    order: List[Tuple[str, int]] = []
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
                order.append((m.group(1), i))
                continue
            if position and w.value == "env":
                after_env = True
                continue
            if after_env and w.text.startswith("-"):
                skip = w.text in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string")
                continue
            position = after_env = False
    return Parsed(s, words, command, assignments, problems, order)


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


def quote(s: str) -> str:
    if s and _SAFE.match(s):
        return s
    return "'" + s.replace("'", "'\"'\"'") + "'"


def apply(options: str, wrapper: str, stock_icd: Optional[str] = None, add_stock_icd: bool = True) -> Edit:
    """The options with this plugin's wrapper in front of %command%, and XMX_STOCK_ICD next to a
    VK_DRIVER_FILES (or VK_ICD_FILENAMES) of the game's (both kept: with XMX_STOCK_ICD alone xess-xmx-linux's
    wrapper would add the system's Intel driver to the list as well). stock_icd: the value for XMX_STOCK_ICD when
    it must differ from the driver variable's (only the Intel ICDs of a longer list); default: the same text.
    add_stock_icd=False: the wrapper alone (the session's layer serves the game; xmx-stock.sh is not used)."""
    p = parse(options)
    if p.problems:
        raise EditError("launch options not understood: " + "; ".join(p.problems))
    wtok = quote(wrapper)
    if p.command is None:
        if any(os.path.basename(w.value) == WRAPPER_NAME for w in p.words):
            raise EditError("the launch options name %s without %%command%%" % WRAPPER_NAME)
        # Steam adds options without %command% to the game's command line: the same as "%command% <options>"
        head = wtok + " " + COMMAND
        return Edit(head + (" " + options if options else ""), [wtok], False, True)
    before = p.words[:p.command]
    if any(os.path.basename(w.value) == WRAPPER_NAME for w in before):
        return Edit(options, [], True, False)
    for w in before:
        if os.path.basename(w.value) in XMX_SCRIPTS:
            raise EditError("the launch options already run xess-xmx-linux's %s directly; remove it first"
                            % os.path.basename(w.value))
    inserts: List[Tuple[int, str]] = []
    added: List[str] = []
    if add_stock_icd and STOCK_ICD not in p.assignments:
        src = next((v for v in DRIVER_VARS if v in p.assignments), None)
        if src:
            w = p.words[p.assignments[src]]
            raw = w.text[len(src) + 1:]
            val = quote(stock_icd) if stock_icd else raw
            if val and val not in ("''", '""'):
                tok = STOCK_ICD + "=" + val
                inserts.append((w.end, " " + tok))
                added.append(tok)
    inserts.append((p.words[p.command].start, wtok + " "))
    added.append(wtok)
    new = options
    for pos, text in sorted(inserts, key=lambda t: t[0], reverse=True):
        new = new[:pos] + text + new[pos:]
    return Edit(new, added, True, True)


def _span(s: str, w: Word, space_after: bool) -> Tuple[int, int]:
    """The word with the one space that was put in with it."""
    if space_after and w.end < len(s) and s[w.end] == " ":
        return w.start, w.end + 1
    if w.start > 0 and s[w.start - 1] == " ":
        return w.start - 1, w.end
    if w.end < len(s) and s[w.end] == " ":
        return w.start, w.end + 1
    return w.start, w.end


def remove(options: str, added: Optional[List[str]] = None, had_command: bool = True) -> str:
    """The options without this plugin's parts, also after the user edited the string: the wrapper, and an
    XMX_STOCK_ICD the plugin added (from added; without that record: one equal to the game's driver variable)."""
    p = parse(options)
    if p.problems:
        raise EditError("launch options not understood: " + "; ".join(p.problems))
    limit = p.command if p.command is not None else len(p.words)
    spans: List[Tuple[int, int]] = []
    wrapper = False
    for w in p.words[:limit]:
        if os.path.basename(w.value) == WRAPPER_NAME and (added is None or w.text in added):
            spans.append(_span(options, w, True))
            wrapper = True
    idx = p.assignments.get(STOCK_ICD)
    if idx is not None:
        w = p.words[idx]
        if added is not None:
            ours = w.text in added
        else:
            src = next((p.words[p.assignments[v]] for v in DRIVER_VARS if v in p.assignments), None)
            ours = wrapper and src is not None and \
                w.value[len(STOCK_ICD) + 1:] == src.value[src.value.index("=") + 1:]
        if ours:
            spans.append(_span(options, w, False))
    new = options
    for a, b in sorted(spans, reverse=True):
        new = new[:a] + new[b:]
    if wrapper and not had_command:
        q = parse(new)
        if q.command == 0 and not new[:q.words[0].start].strip():
            rest = new[q.words[0].end:]
            new = rest[1:] if rest.startswith(" ") else rest
    return new


def restore(current: str, applied: Optional[str], original: Optional[str], added: Optional[List[str]],
            had_command: bool = True) -> str:
    """Undo: the original string when the options are still the ones the plugin wrote, else remove()."""
    if applied is not None and original is not None and current == applied:
        return original
    return remove(current, added, had_command)
