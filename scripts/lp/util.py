"""Small shared helpers: time math and a tiny YAML-frontmatter parser (stdlib only)."""
import re

DAY = 1440


def parse_time(s):
    """'HH:MM' -> minutes since midnight. '24:00' is allowed (end of day)."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(s))
    if not m:
        raise ValueError(f"bad time: {s!r}")
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 24 or mi > 59 or (h == 24 and mi):
        raise ValueError(f"bad time: {s!r}")
    return h * 60 + mi


def fmt_time(m):
    m = int(m)
    return f"{m // 60:02d}:{m % 60:02d}"


def round_up(m, step=5):
    return -(-int(m) // step) * step


def _strip_comment(v):
    v = v.strip()
    m = re.match(r"""^("[^"]*"|'[^']*')\s*(?:#.*)?$""", v)
    if m:
        return m.group(1)
    return re.sub(r"\s+#.*$", "", v)


def _scalar(v):
    v = _strip_comment(v)
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v):
        return float(v)
    if v in ("", "~", "null"):
        return ""
    return v


def _inline_list(v):
    inner = v.strip()[1:-1]
    return [_scalar(x) for x in inner.split(",") if x.strip()]


def parse_yaml(text):
    """Parse the small YAML subset we use: scalars, inline lists, block lists,
    and one level of nested maps."""
    out = {}
    cur = None  # key currently collecting a block
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()
        if indent == 0:
            m = re.match(r"([^:]+?):\s*(.*)$", line)
            if not m:
                continue
            key, val = m.group(1).strip(), m.group(2)
            if val == "":
                out[key] = None
                cur = key
            elif val.startswith("["):
                out[key] = _inline_list(_strip_comment(val))
                cur = None
            else:
                out[key] = _scalar(val)
                cur = None
        elif cur is not None:
            if line.startswith("- "):
                if not isinstance(out[cur], list):
                    out[cur] = []
                out[cur].append(_scalar(line[2:]))
            else:
                m = re.match(r"([^:]+?):\s*(.*)$", line)
                if m:
                    if not isinstance(out[cur], dict):
                        out[cur] = {}
                    out[cur][m.group(1).strip()] = _scalar(m.group(2))
    for k, v in list(out.items()):
        if v is None:
            out[k] = ""
    return out


def split_frontmatter(text):
    """Return (frontmatter_dict, body_text)."""
    if text.startswith("---\n") or text.startswith("---\r\n"):
        t = text.replace("\r\n", "\n")
        end = t.find("\n---", 4)
        if end != -1:
            fm = parse_yaml(t[4:end])
            body = t[end + 4:].lstrip("\n")
            return fm, body
    return {}, text


def is_todo(v):
    return isinstance(v, str) and v.strip().upper().startswith("TODO")
