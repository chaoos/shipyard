"""Plots of a study's results ([[plot]]): their check and their form."""

from __future__ import annotations
import ast
import re

from .selection import is_spec, parse_selection
from .values import number


# [[plot]]: a plot of the study's results (tab Plot): drawn by the page, downloaded on request
PLOT_SCALES = ("linear", "log", "symlog", "logit", "asinh")  # (an axis: as matplotlib's scales)
# x_base, y_base: of log and symlog (none: 10; x: 2 where the x are powers of 2); x_linthresh, y_linthresh: the linear
# range around 0 of symlog (linthresh, none: 2) and asinh (linear_width, none: 1)
PLOT_NUMS = ("x_base", "y_base", "x_linthresh", "y_linthresh")
PLOT_CHOICES = {"as": ("value", "speedup", "efficiency", "per_x"), "scaling": ("strong", "weak"),
                "stat": ("mean", "median", "min"), "error": ("std", "sem", "ci95", "minmax", "none"),
                "legend": ("top right", "top left", "bottom right", "bottom left", "outside right", "outside left", "outside above", "outside below", "none"),
                "template": ("strong", "weak", "throughput", "free"),
                "x_scale": PLOT_SCALES, "y_scale": PLOT_SCALES}
PLOT_TEXT = ("name", "x", "title", "xlabel", "ylabel", "label", "panel_title", "data")  # (title, labels: {NAME} of the values filled in)
PLOT_NAMES = ("series", "panels")  # (a line, a plot per value of a name; of several names: per combination of theirs there is)
# data: the runs it takes: a selection (selection.py), or the name of a saved one; none: current
PLOT_FLAGS = ("ideal", "lines", "markers", "share_x", "share_y")
PLOT_PANEL = ("columns", "share_x", "share_y", "panel_title")  # (a plot series: a plot per value of panels, side by side; columns per row)
PLOT_KEYS = set(PLOT_CHOICES) | set(PLOT_TEXT) | set(PLOT_NAMES) | set(PLOT_FLAGS) | set(PLOT_NUMS) | {"y", "fixed", "colors", "labels", "offsets", "columns",
                                                                                 "line_styles", "marker_styles", "functions", "x_also", "x_also_labels", "baseline", "hidden"}
# baseline: the x whose value is t₀ (speedup, efficiency, ideal line); the plot from this x on (none: each line from its smallest)
# x_also: further rows of labels under the x-axis, another value (or number) of the same points each; x_also_labels: {NAME:
# a row's own name} (none: the value with its unit)
# line_styles, marker_styles: {line: style}: how a line is drawn (over lines, markers of the plot); functions: lines
# y = f(x) drawn into the plot, each [[plot.functions]] {expr, label, color, line_style, marker, from, to (its x range)}
LINE_STYLES = ("solid", "dashed", "dotted", "dashdot", "none")
MARKER_STYLES = ("circle", "square", "triangle", "diamond", "down", "cross", "none")
FUNC_KEYS = ("expr", "label", "color", "line_style", "marker", "from", "to")
PLOT_FUNCS = ("sqrt", "exp", "log", "log2", "log10", "abs", "sin", "cos", "tan", "min", "max", "pow")  # (and x, pi, e)
# hidden: [lines] not drawn (their boxes not ticked): the plot as if they were not there, the others' colours as with them
# offsets: {line: pixels}: a line's markers moved sideways by hand (points on top of each other), its values as they are


SHOW_REPEATS = ("repeats", "warmup", "both")  # (show_repeats: the default first)


def plot_expr(text) -> str:
  """A function of a plot, y = f(x) (as the page reads it: y = and f(x) = before it left out, 2x for 2*x, ^ for **,
  x, pi, e, PLOT_FUNCS): as Python (math's names), or ValueError."""
  s = re.sub(r"^\s*(y\s*=\s*)?(f\s*\(\s*x\s*\)\s*=\s*)?", "", str(text or ""))
  toks = re.findall(r"\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|[A-Za-z_]\w*|\*\*|[-+*/^(),]|\S", s)
  if not toks:
    raise ValueError("a function of x, e.g. 2*x + 1")
  out, prev = [], None
  for k in toks:
    kind = "num" if re.match(r"[\d.]", k) else "name" if re.match(r"[A-Za-z_]", k) else k
    if kind == "name" and k not in ("x", "pi", "e") + PLOT_FUNCS:
      raise ValueError(f"{k}: unknown (x, pi, e, {', '.join(PLOT_FUNCS)})")
    if kind not in ("num", "name") and k not in ("+", "-", "*", "/", "^", "**", "(", ")", ","):
      raise ValueError(f"{k}: not allowed in a function (numbers, x, + - * / ^, ( ), {', '.join(PLOT_FUNCS)})")
    if prev in ("num", ")", "var") and (kind in ("num", "name") or k == "("):  # (2x, 2(x+1), (x+1)(x-1), x pi)
      out.append("*")
    out.append("**" if k == "^" else k)
    prev = "var" if kind == "name" and k not in PLOT_FUNCS else "func" if kind == "name" else kind
  py = " ".join(out)
  try:
    tree = ast.parse(py, mode="eval")
  except SyntaxError:
    raise ValueError(f"{s.strip()}: not a formula (e.g. 2*x + 1, x^2, 3*log(x))") from None
  ok = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Constant, ast.Load, ast.Add, ast.Sub, ast.Mult,
        ast.Div, ast.Pow, ast.USub, ast.UAdd)
  for n in ast.walk(tree):
    if not isinstance(n, ok) or (isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in PLOT_FUNCS)) \
       or (isinstance(n, ast.Name) and n.id in PLOT_FUNCS and not any(isinstance(c, ast.Call) and c.func is n for c in ast.walk(tree))):
      raise ValueError(f"{s.strip()}: not a formula (e.g. 2*x + 1, x^2, 3*log(x))")
    if isinstance(n, ast.Call):
      want = 2 if n.func.id == "pow" else 0 if n.func.id in ("min", "max") else 1
      if (want and len(n.args) != want) or not n.args:
        raise ValueError(f"{n.func.id}( ): {want or 'one or more'} value{'s' if want != 1 else ''}")
  return py


def plot_names(v) -> list[str]:
  """The names of a plot's series or panels: a text (one) or a list of them; none: []."""
  return [v] if isinstance(v, str) and v.strip() else [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def check_plots(rows, where: str) -> list[dict]:
  """[[plot]]: the study's plots (tab Plot): a name, x, y (one or more), and how they look (PLOT_KEYS); a plot written
  by the page, kept as it is (only what would not draw is wrong)."""
  if not isinstance(rows, list):
    raise ValueError(f"{where}: [[plot]] tables (name, x, y, …)")
  out, names = [], set()
  for p in rows:
    if not isinstance(p, dict):
      raise ValueError(f"{where}: [[plot]]: a table, not {p!r}")
    n = str(p.get("name") or "").strip()
    w = f"{where}: plot {n!r}"
    if not n:
      raise ValueError(f"{where}: each plot needs a name")
    if n in names:
      raise ValueError(f"{where}: plot {n} twice")
    names.add(n)
    old = sorted(k for k in p if k in ("x_log", "y_log"))
    if old:  # (their old names)
      new = " and ".join(k[0] + '_scale = "log"' for k in old)
      raise ValueError(f"{w}: {', '.join(old)}: write {new} instead (false: leave it out, linear)")
    unknown = set(p) - PLOT_KEYS
    if unknown:
      raise ValueError(f"{w}: unknown key(s) {', '.join(sorted(unknown))} (allowed: {', '.join(sorted(PLOT_KEYS))})")
    for k in PLOT_TEXT:
      if k in p and not isinstance(p[k], str):
        raise ValueError(f"{w}: {k} = a text")
    for k, each in (("series", "a line"), ("panels", "a plot")):
      v = p.get(k)
      if k in p and not (isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v) and len(set(v)) == len(v))):
        raise ValueError(f"{w}: {k} = the value (or [values]) {each} each")
    for k in PLOT_FLAGS:
      if k in p and not isinstance(p[k], bool):
        raise ValueError(f"{w}: {k} = true or false")
    for k, ok in PLOT_CHOICES.items():
      if k in p and p[k] not in ok:
        raise ValueError(f"{w}: {k} = one of {', '.join(ok)}")
    for k in PLOT_NUMS:
      v = p.get(k)
      if k in p and (isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 or (k.endswith("_base") and v <= 1)):
        raise ValueError(f"{w}: {k} = a number" + (" above 1 (e.g. 2, 10, 2.718281828459045)" if k.endswith("_base") else " above 0"))
    b = p.get("baseline")
    if "baseline" in p and (isinstance(b, bool) or not isinstance(b, (int, float)) or not 0 < b < float("inf")):
      raise ValueError(f"{w}: baseline = a number above 0 (the x whose value the speedup, the efficiency and the ideal line start from)")
    c = p.get("columns")
    if "columns" in p and not (isinstance(c, str) and c in plot_names(p.get("panels"))) and (isinstance(c, bool) or not isinstance(c, int) or c < 1):
      raise ValueError(f"{w}: columns = a whole number, 1 or more (the plots in a row), or one of the names of panels (a column per value of it)")
    if is_spec(p.get("data") or ""):  # (else a saved one's name: shipyard's state has those)
      try:
        parse_selection(p["data"])
      except ValueError as e:
        raise ValueError(f"{w}: data = {e}") from None
    if not str(p.get("x") or "").strip():
      raise ValueError(f"{w}: x = the value along the x-axis")
    if set(plot_names(p.get("panels"))) & {p.get("x"), *plot_names(p.get("series"))}:
      raise ValueError(f"{w}: panels = a value that is not x or series (a plot per value of it)")
    xa = p.get("x_also")  # (a text: a list of one)
    xa = [xa] if isinstance(xa, str) else xa if isinstance(xa, list) else None
    if "x_also" in p and (xa is None or not all(isinstance(v, str) and v.strip() for v in xa) or len(set(xa)) != len(xa) or p.get("x") in xa):
      raise ValueError(f"{w}: x_also = [values shown under the x-axis, each once, not x]")
    if "x_also_labels" in p and (not isinstance(p["x_also_labels"], dict) or not all(isinstance(v, str) for v in p["x_also_labels"].values())):
      raise ValueError(f"{w}: x_also_labels = {{ NAME = its row's name (a text), … }}")
    y = p.get("y")
    if not isinstance(y, list) or not y or not all(isinstance(v, str) and v.strip() for v in y):
      raise ValueError(f"{w}: y = [the numbers plotted, one or more]")
    for k in ("fixed", "colors", "labels", "offsets"):
      if k in p and (not isinstance(p[k], dict) or not all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in p[k].values())):
        raise ValueError(f"{w}: {k} = {{ NAME = value, … }}")
    h = p.get("hidden", [])
    if not isinstance(h, list) or not all(isinstance(v, str) and v for v in h):
      raise ValueError(f"{w}: hidden = [the lines not drawn, by their names as in colors, labels]")
    if any(not isinstance(v, str) for v in p.get("labels", {}).values()):
      raise ValueError(f"{w}: labels: each a text (a line's label in the legend)")
    if any(isinstance(v, str) or abs(v) > 200 for v in p.get("offsets", {}).values()):
      raise ValueError(f"{w}: offsets: each a number of pixels (-200 to 200)")
    if any(not re.fullmatch(r"#[0-9a-fA-F]{6}", str(c)) for c in p.get("colors", {}).values()):
      raise ValueError(f"{w}: colors: each #rrggbb")
    for k, ok in (("line_styles", LINE_STYLES), ("marker_styles", MARKER_STYLES)):
      if k in p and (not isinstance(p[k], dict) or any(v not in ok for v in p[k].values())):
        raise ValueError(f"{w}: {k} = {{ LINE = one of {', '.join(ok)}, … }}")
    fs = p.get("functions", [])
    if not isinstance(fs, list) or not all(isinstance(f, dict) for f in fs):
      raise ValueError(f"{w}: functions: [[plot.functions]] tables (expr, label, color, line_style, marker, from, to)")
    for j, f in enumerate(fs):
      fw = f"{w}: function {j + 1}"
      if set(f) - set(FUNC_KEYS):
        raise ValueError(f"{fw}: unknown key(s) {', '.join(sorted(set(f) - set(FUNC_KEYS)))} (allowed: {', '.join(FUNC_KEYS)})")
      try:
        plot_expr(f.get("expr"))
      except ValueError as e:
        raise ValueError(f"{fw}: {e}") from None
      if "label" in f and not isinstance(f["label"], str):
        raise ValueError(f"{fw}: label = a text")
      if "color" in f and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(f["color"])):
        raise ValueError(f"{fw}: color = #rrggbb")
      if f.get("line_style", "solid") not in LINE_STYLES or f.get("marker", "none") not in MARKER_STYLES:
        raise ValueError(f"{fw}: line_style = one of {', '.join(LINE_STYLES)}; marker = one of {', '.join(MARKER_STYLES)}")
      for k in ("from", "to"):
        if k in f and (isinstance(f[k], bool) or not isinstance(f[k], (int, float))):
          raise ValueError(f"{fw}: {k} = a number (its x range; none: the plot's)")
    out.append(dict(p, name=n))
  return out


def plot_form(p: dict) -> dict:
  """A [[plot]] as the page has it."""
  return dict(p)


def plots_from_form(rows) -> list[dict]:
  """The [[plot]] tables of the page's plots (empty texts left out: their defaults)."""
  out = []
  for p in rows or []:
    if not isinstance(p, dict):
      continue
    d = {k: p[k] for k in sorted(PLOT_KEYS, key=lambda k: (k not in ("name", "template", "x", "y"), k)) if k in p}
    for k in PLOT_TEXT:
      if k in d:
        d[k] = str(d[k] or "").strip()
        if not d[k] and k != "name":
          del d[k]
    for k in PLOT_NAMES:  # (one name: a text, as before; several: a list, in their order)
      if k in d:
        ns = list(dict.fromkeys(str(v).strip() for v in (d[k] if isinstance(d[k], list) else [d[k]]) if v is not None and str(v).strip()))
        if len(ns) > 1:
          d[k] = ns
        elif ns:
          d[k] = ns[0]
        else:
          del d[k]
    if "x_also" in d:  # (a list, in the order ticked; the rows' own names: of those in it, not empty)
      d["x_also"] = list(dict.fromkeys(str(v).strip() for v in (d["x_also"] if isinstance(d["x_also"], list) else [d["x_also"]]) if v is not None and str(v).strip()))
      if not d["x_also"]:
        del d["x_also"]
    if "x_also_labels" in d:
      d["x_also_labels"] = {str(k): str(v).strip() for k, v in (d["x_also_labels"] if isinstance(d["x_also_labels"], dict) else {}).items() if str(k) in d.get("x_also", []) and str(v or "").strip()}
      if not d["x_also_labels"]:
        del d["x_also_labels"]
    for k in PLOT_FLAGS:
      if k in d:
        d[k] = bool(d[k])
    for ax in ("x", "y"):  # (the scale; the base and linear range only where the scale has them)
      sc = d.get(f"{ax}_scale") or "linear"
      if sc == "linear":
        d.pop(f"{ax}_scale", None)
      for k, on in ((f"{ax}_base", ("log", "symlog")), (f"{ax}_linthresh", ("symlog", "asinh"))):
        if k in d and (sc not in on or d[k] in ("", None)):
          del d[k]
        elif k in d:
          try:
            d[k] = number(d[k], f"plot {d.get('name')}: {k}")
          except ValueError as e:
            raise ValueError(str(e)) from None
    if "baseline" in d:
      if d["baseline"] in ("", None):
        del d["baseline"]
      else:
        d["baseline"] = number(d["baseline"], f"plot {d.get('name')}: baseline")
    if not d.get("panels"):  # (a plot series' columns, shared axes: only with one)
      for k in PLOT_PANEL:
        d.pop(k, None)
    if "columns" in d:
      try:  # (a number, or a name of the plot series: a column per value of it)
        d["columns"] = c if (c := str(d["columns"]).strip()) in plot_names(d.get("panels")) else int(c)
      except ValueError:
        del d["columns"]
    for k in ("share_x", "share_y"):
      if k in d and not d[k]:
        del d[k]
    d["y"] = [str(v).strip() for v in d.get("y") or [] if str(v).strip()]
    for k in ("fixed", "colors", "labels", "offsets", "line_styles", "marker_styles"):
      if k in d:
        d[k] = {str(a): v for a, v in (d[k] or {}).items() if v not in (None, "")}
        if not d[k]:
          del d[k]
    if "hidden" in d:
      d["hidden"] = list(dict.fromkeys(str(v) for v in d["hidden"] or [] if v))
      if not d["hidden"]:
        del d["hidden"]
    if "functions" in d:  # (each with what it has; from, to: numbers; one without a formula: away)
      fs = []
      for f in d["functions"] or []:
        if not isinstance(f, dict) or not str(f.get("expr") or "").strip():
          continue
        g = {k: (str(f[k]).strip() if k in ("expr", "label") else f[k]) for k in FUNC_KEYS if k in f and f[k] not in (None, "")}
        for k in ("from", "to"):
          if k in g:
            try:
              g[k] = number(g[k], f"plot {d.get('name')}: function {g['expr']}: {k}")
            except ValueError as e:
              raise ValueError(str(e)) from None
        if g.get("line_style") == "solid":
          del g["line_style"]
        if g.get("marker") == "none":
          del g["marker"]
        fs.append(g)
      d["functions"] = fs
      if not fs:
        del d["functions"]
    out.append(d)
  return check_plots(out, "plots")
