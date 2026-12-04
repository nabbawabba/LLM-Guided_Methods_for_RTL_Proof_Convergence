"""Remove // and /* */ comments from SystemVerilog, leaving strings intact."""
import re


def strip_comments(src: str) -> str:
    """Remove // and /* */ comments, leaving string literals intact."""
    out, i, n = [], 0, len(src)
    while i < n:
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif src[i] == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1])
            i = j + 1
        else:
            out.append(src[i])
            i += 1
    text = "".join(out)
    text = re.sub(r"[ \t]+\n", "\n", text)          # trailing spaces left by comments
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
