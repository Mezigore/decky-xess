"""A small reader for Valve's text KeyValues format (appmanifest_*.acf, libraryfolders.vdf, config.vdf)."""

from typing import Any, Dict, List, Optional, Tuple

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


class VdfError(ValueError):
    pass


def _tokens(text: str) -> List[Tuple[str, str]]:
    """("str", value) and ("{", "") / ("}", "") tokens; comments and [$CONDITION] tags are dropped."""
    out: List[Tuple[str, str]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n\ufeff":
            i += 1
        elif c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif c in "{}":
            out.append((c, ""))
            i += 1
        elif c == '"':
            buf = []
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    buf.append(_ESCAPES.get(text[i + 1], "\\" + text[i + 1]))
                    i += 2
                else:
                    buf.append(text[i])
                    i += 1
            if i >= n:
                raise VdfError("unterminated string")
            i += 1
            out.append(("str", "".join(buf)))
        else:
            j = i
            while j < n and text[j] not in ' \t\r\n{}"':
                j += 1
            word = text[i:j]
            i = j
            if word.startswith("[") and word.endswith("]"):
                continue
            out.append(("str", word))
    return out


def loads(text: str) -> Dict[str, Any]:
    toks = _tokens(text)
    root: Dict[str, Any] = {}
    stack = [root]
    i = 0
    while i < len(toks):
        kind, val = toks[i]
        if kind == "}":
            if len(stack) == 1:
                raise VdfError("unbalanced '}'")
            stack.pop()
            i += 1
            continue
        if kind != "str":
            raise VdfError("key expected")
        if i + 1 >= len(toks):
            raise VdfError("value expected after %r" % val)
        nkind, nval = toks[i + 1]
        if nkind == "{":
            child: Dict[str, Any] = {}
            stack[-1][val] = child
            stack.append(child)
        elif nkind == "str":
            stack[-1][val] = nval
        else:
            raise VdfError("value expected after %r" % val)
        i += 2
    return root


def load_file(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return loads(f.read())
    except (OSError, VdfError):
        return None


def get(d: Any, *keys: str) -> Any:
    """Case-insensitive lookup along a path of keys; None when any step is missing."""
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return None
        if k in cur:
            cur = cur[k]
            continue
        lk = k.lower()
        for ck, cv in cur.items():
            if ck.lower() == lk:
                cur = cv
                break
        else:
            return None
    return cur
