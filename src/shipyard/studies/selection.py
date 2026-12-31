"""Which runs of a study its results, plots and Post-process take: a selection, as text (the command line, the URL, a
plot's data in study.toml) and as {use, batches | collects | versions, where} (JSON): one parser, one printer.

  current                        what the study is now (the default)
  latest                         of each point on each machine the newest completed run, of any version
  all                            every run that ended
  batches:12,14                  those of these Tries and Runs
  collects:105,108 (runs:105,108) those of these Runs (a study of data points: its attempts; batches: the same)
  versions:3-5,7                 those the study ran with these of its versions
  … where state=completed machine=beverin|daint current="files missing"
                                 of those the runs with these values (a column of the results, or a value of the study;
                                 several: any of them; none: empty)

Any other text is the name of a saved one."""

from __future__ import annotations
import re

USES = ("current", "latest", "all", "batches", "collects", "versions")
NUMBERED = ("batches", "collects")  # (of batches: Tries, Runs, Runs)
HELP = 'current, latest, all, batches:12,14, collects:105 or versions:3-5,7, each also with where NAME=VALUE|VALUE …, "…" around a value with spaces'
SPEC = re.compile(r"(current|latest|all)(\s+where(?!\S)|$)|(batches|collects|runs|versions)\s*:", re.I)
COND = re.compile(r"""\s*([A-Za-z_]\w*)=((?:"(?:[^"\\]|\\.)*"|[^\s|"])*(?:\|(?:"(?:[^"\\]|\\.)*"|[^\s|"])*)*)(?=\s|$)""")
PART = re.compile(r'("(?:[^"\\]|\\.)*"|[^|"])*')
CURRENT = {"use": "current"}


def is_spec(text) -> bool:
  """Whether a text is a selection itself, not the name of a saved one."""
  return bool(SPEC.match(str(text).strip()))


def parse_selection(text) -> dict:
  """A selection of its text (empty: current); a ValueError says what is wrong."""
  text = str(text or "").strip()
  if not text:
    return dict(CURRENT)
  if not is_spec(text):
    raise ValueError(f"{text}: not a selection of runs ({HELP})")
  head, where, tail = re.match(r"(.*?)(?:\s+(where)(?:\s+(.*))?)?$", text, re.S | re.I).groups()
  use, _, rest = head.partition(":")
  out = {"use": {"runs": "collects"}.get(use.strip().lower(), use.strip().lower())}  # (runs:105: the Runs of a study of data points)
  bad = lambda why: ValueError(f"{text}: {why} ({HELP})")  # noqa: E731
  xs = [x.strip() for x in rest.split(",") if x.strip()]
  if out["use"] in (*NUMBERED, "versions") and not xs:
    raise bad(f"which {out['use']}?")
  if out["use"] in NUMBERED:
    if odd := [x for x in xs if not re.fullmatch(r"#?\d+", x)]:
      raise bad(f"{odd[0]} is no number of a {'Run' if out['use'] == 'collects' else 'Try or Run'}")
    out[out["use"]] = [int(x.lstrip("#")) for x in xs]
  elif out["use"] == "versions":
    ms = [re.fullmatch(r"v?(\d+)(?:\s*-\s*v?(\d+))?", x) for x in xs]
    if None in ms:
      raise bad(f"{xs[ms.index(None)]} is no version, nor a range of them")
    out["versions"] = [[int(m[1]), int(m[2] or m[1])] for m in ms]
  if where:
    out["where"], pos, tail = {}, 0, (tail or "").strip()
    if not tail:
      raise bad("where what?")
    while pos < len(tail):
      m = COND.match(tail, pos)
      if not m:
        raise bad(f"{tail[pos:].strip()} is no NAME=VALUE")
      out["where"].setdefault(m[1], []).extend(values_of(m[2]))
      pos = m.end()
  return clean(out)


def values_of(text: str) -> list[str]:
  """The values of a condition (a|"b c"|d)."""
  out, pos = [], 0
  while True:
    m = PART.match(text, pos)
    out.append(re.sub(r'"((?:[^"\\]|\\.)*)"', lambda q: re.sub(r"\\(.)", r"\1", q[1]), m[0]))
    if m.end() >= len(text):
      return out
    pos = m.end() + 1


def clean(sel) -> dict:
  """A selection as JSON, checked, each thing once, the numbers in their order."""
  if not isinstance(sel, dict) or sel.get("use") not in USES or set(sel) - {"use", "where", *([sel["use"]] if sel["use"] in (*NUMBERED, "versions") else [])}:
    raise ValueError(f"a selection: {{use: {' | '.join(USES)}, batches: [ids] or versions: [[from, to]], where: {{NAME: [values]}}}}, not {sel!r}")
  out, num = {"use": sel["use"]}, lambda x: isinstance(x, int) and not isinstance(x, bool) and x >= 0
  xs = sel.get(sel["use"])
  if sel["use"] in NUMBERED:
    if not isinstance(xs, list) or not xs or not all(map(num, xs)):
      raise ValueError(f"{sel['use']}: [the numbers of {'Runs' if sel['use'] == 'collects' else 'Tries and Runs'}]")
    out[sel["use"]] = sorted(set(xs))
  elif sel["use"] == "versions":
    if not isinstance(xs, list) or not xs or not all(isinstance(x, (list, tuple)) and len(x) == 2 and all(map(num, x)) for x in xs):
      raise ValueError("versions: [[from, to] …]")
    out["versions"] = [list(x) for x in sorted({(min(x), max(x)) for x in xs})]
  where = sel.get("where") or {}
  if not isinstance(where, dict) or not all(isinstance(k, str) and re.fullmatch(r"[A-Za-z_]\w*", k) and isinstance(v, list) and v
                                            and all(isinstance(x, str) for x in v) for k, v in where.items()):
    raise ValueError("where: {NAME: [values as text]}")
  if where:
    out["where"] = {k: list(dict.fromkeys(v)) for k, v in where.items()}
  return out


def selection_text(sel: dict) -> str:
  """A selection as text (parse_selection reads it back)."""
  quoted = lambda v: '"' + re.sub(r'(["\\])', r"\\\1", v) + '"' if not v or re.search(r'[\s|"\\]', v) else v  # noqa: E731
  out = sel["use"]
  if out in NUMBERED:
    out += ":" + ",".join(map(str, sel[out]))
  elif out == "versions":
    out += ":" + ",".join(str(a) if a == b else f"{a}-{b}" for a, b in sel["versions"])
  if sel.get("where"):
    out += " where " + " ".join(f"{k}={'|'.join(map(quoted, vs))}" for k, vs in sel["where"].items())
  return out
