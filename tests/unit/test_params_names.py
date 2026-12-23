"""Names and specs (names.py), instances of variants (params.py), and a machine's root (machines.py, here only)."""

import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.support import Sandbox  # (puts src on sys.path)

from shipyard.config import Config
from shipyard.machines import Machine
from shipyard.names import (VARIANT_RE, base_of, dir_name, env_of, on_branch, parse_spec, ref_name, sh_path, spec_splits,
                            variant_dir)
from shipyard.params import (base_variant, instance_dir, instance_name, is_instance, recipe_id, split_instance,
                             value_text)

HASH = "0123456789ab"
SHA = "89abcdef0123456789abcdef0123456789abcdef"


def config(tmp: Path, text: str) -> Config:
  """A Config of one TOML file (text dedented) in tmp."""
  p = tmp / "shipyard.toml"
  p.write_text(textwrap.dedent(text))
  return Config(p)


# --- names.py ---------------------------------------------------------------------------------------------

class TargetNamesTest(unittest.TestCase):
  def test_base_and_env_of_a_target(self):
    self.assertEqual((base_of("daint%gnu"), env_of("daint%gnu")), ("daint", "gnu"))
    self.assertEqual((base_of("daint"), env_of("daint")), ("daint", None))
    self.assertEqual((base_of("daint%gnu:12"), env_of("daint%gnu:12")), ("daint", "gnu:12"))
    self.assertIsNone(env_of("daint%"))  # (an empty environment: none)

  def test_variant_names(self):
    for ok in ("default", "debug", "feature/new-dslash", "gnu:12", "v1.2", "_x", "-x", "a/b/c", "a.b:c-d"):
      with self.subTest(ok=ok):
        self.assertTrue(VARIANT_RE.fullmatch(ok))
    for bad in ("", ".x", ":x", "a/", "/a", "a//b", "a/.b", "a b", "a+b", "a=b", "default[]", "a#b", "a%b", "a@b"):
      with self.subTest(bad=bad):
        self.assertIsNone(VARIANT_RE.fullmatch(bad))

  def test_variant_dir_flat_and_reversible(self):
    for v in ("default", "feature/x", "gnu:12", "a/b:c/d", "x.y-z"):
      with self.subTest(v=v):
        d = variant_dir(v)
        self.assertNotIn("/", d)  # (a and a/b do not nest)
        self.assertNotIn(":", d)  # (git refuses : in refs; PATH splits at it)
        self.assertEqual(dir_name(d), v)
    self.assertNotEqual(variant_dir("a/b"), variant_dir("a:b"))
    self.assertFalse(variant_dir("a/b").startswith(variant_dir("a") + "/"))

  def test_ref_name_of_a_variant(self):
    self.assertEqual(ref_name("daint", "default"), "default")
    self.assertEqual(ref_name("daint%gnu", "default"), "default%gnu")
    self.assertEqual(ref_name("daint%gnu/12", "feature/x"), "feature+x%gnu+12")
    self.assertEqual(ref_name("daint%gnu:12", "a:b"), "a=b%gnu=12")

  def test_ref_name_of_an_instance(self):
    inst = f"feature/x[+{HASH}]#{SHA[:12]}"
    self.assertEqual(ref_name("daint%gnu", inst), f"params/feature+x/{instance_dir(inst)}%gnu")
    self.assertEqual(ref_name("daint", "default[]"), f"params/default/{instance_dir('default[]')}")
    # (instances of the same variant: refs of their own)
    self.assertNotEqual(ref_name("daint", "default[]"), ref_name("daint", f"default[+{HASH}]"))

  @unittest.skipIf(not shutil.which("git"), "git is not installed")
  def test_ref_names_are_valid_git_refs(self):
    cases = [("daint%gnu:12", "gnu:12"), ("daint%gnu/12", "feature/new-dslash"), ("daint", "a.b:c"),
             ("daint%gnu", f"feature/x[+{HASH}]#{SHA[:12]}"), ("daint%e:1", f"v:1[]#{SHA}"), ("m", "default")]
    for target, variant in cases:
      with self.subTest(target=target, variant=variant):
        ref = f"refs/shipyard/{ref_name(target, variant)}"
        r = subprocess.run(["git", "check-ref-format", ref], capture_output=True,
                           env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
        self.assertEqual(r.returncode, 0, ref)

  def test_on_branch(self):
    self.assertEqual(on_branch({"branch": "main", "sha": SHA}), " on main")
    self.assertEqual(on_branch({"branch": "main", "sha": None}), " on main")
    self.assertEqual(on_branch({"branch": SHA[:10], "sha": SHA}), "")  # (a commit: its branch is the hash)
    self.assertEqual(on_branch({"branch": None, "sha": SHA}), "")
    self.assertEqual(on_branch({}), "")


# a path and what Tab in bash types for it (measured: bash 5.2); the page's shPath has the same (test_page_logic.py)
SH_PATHS = [
  ("/s/2/runs/beverin@gpu+mi300+prgenv-gnu+25.07-6.3.3=v12/n=1/r3", "/s/2/runs/beverin\\@gpu+mi300+prgenv-gnu+25.07-6.3.3\\=v12/n\\=1/r3"),
  ("a b\tc", "a\\ b\\\tc"),
  ("""!"$&'()*:;<=>?@[\\`{|""", """\\!\\"\\$\\&\\'\\(\\)\\*\\:\\;\\<\\=\\>\\?\\@\\[\\\\\\`\\{\\|"""),
  ("%+,-./]^_}é", "%+,-./]^_}é"),  # (not these: Tab neither)
  ("~x/~y#z", "\\~x/~y#z"), ("#x", "\\#x"), ("a~#", "a~#"),  # (~ and # first only)
  ("a\nb'c\\d", "$'a\\nb\\'c\\\\d'"),  # (a newline: a backslash would lose it)
  ("", ""),
]


class ShPathTest(unittest.TestCase):
  def test_as_tab_types_it(self):
    for p, want in SH_PATHS:
      self.assertEqual(sh_path(p), want, p)

  def test_bash_gives_the_path_back(self):
    """Each ASCII character but NUL, alone, first, in the middle, last: bash makes of it the path again."""
    if not shutil.which("bash"):
      self.skipTest("no bash")
    paths = [x for c in map(chr, range(1, 128)) for x in (c, f"{c}a", f"a{c}b", f"a/{c}")] + [p for p, _ in SH_PATHS if p]
    script = "".join(f"printf '%s\\0' {sh_path(p)}\n" for p in paths)
    out = subprocess.run(["bash", "--norc", "--noprofile", "-c", script], capture_output=True, timeout=30, env={"PATH": os.environ["PATH"], "HOME": "/nonexistent"})
    self.assertEqual(out.returncode, 0, out.stderr)
    self.assertEqual(out.stdout.decode("utf-8").split("\0")[:-1], paths)


class SpecSplitsTest(unittest.TestCase):
  def test_parts_left_out(self):
    self.assertEqual(spec_splits(""), [(None, None, None)])
    self.assertEqual(spec_splits("demo"), [("demo", None, None)])
    self.assertEqual(spec_splits("@daint"), [(None, "daint", None)])
    self.assertEqual(spec_splits(":debug"), [(None, None, "debug")])
    self.assertEqual(spec_splits("demo:"), [("demo", None, None)])  # (an empty variant: any)
    self.assertEqual(spec_splits("  demo@daint  "), [("demo", "daint", None)])

  def test_code_variant_at_machine_has_one_reading(self):
    self.assertEqual(spec_splits("demo:debug@daint%gnu:12"), [("demo", "daint%gnu:12", "debug")])
    self.assertEqual(spec_splits("demo:gnu:12@daint"), [("demo", "daint", "gnu:12")])
    self.assertEqual(spec_splits(":debug@daint"), [(None, "daint", "debug")])

  def test_colons_after_the_machine_give_every_reading(self):
    self.assertEqual(spec_splits("demo@daint%gnu:12:debug"),
                     [("demo", "daint%gnu:12:debug", None), ("demo", "daint%gnu", "12:debug"),
                      ("demo", "daint%gnu:12", "debug")])
    self.assertEqual(spec_splits("demo@daint:"), [("demo", "daint:", None), ("demo", "daint", None)])
    self.assertEqual(spec_splits("@:debug"), [(None, ":debug", None), (None, None, "debug")])


class ParseSpecTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.tmp = Path(tempfile.mkdtemp(prefix="shipyard-names-"))
    # daint has environments gnu and gnu:12; demo has variants 12:debug and debug (every reading of
    # demo@daint%gnu:12:debug names something); other has only debug
    cls.cfg = config(cls.tmp, f"""\
      [machines.daint]
      host = "daint.invalid"
      [machines.daint.envs.gnu]
      [machines.daint.envs."gnu:12"]
      [machines.eiger]
      host = "eiger.invalid"
      [machines.eiger.envs.cray]

      [codes.demo]
      path = "{cls.tmp}/demo"
      [codes.demo.variants."12:debug"]
      [codes.demo.variants.debug]

      [codes.other]
      path = "{cls.tmp}/other"
      [codes.other.variants.debug]
      """)

  @classmethod
  def tearDownClass(cls):
    shutil.rmtree(cls.tmp, ignore_errors=True)

  def test_without_a_config_the_first_reading(self):
    self.assertEqual(parse_spec("demo@daint%gnu:debug"), ("demo", "daint%gnu:debug", None))
    self.assertEqual(parse_spec("demo:debug@daint%gnu"), ("demo", "daint%gnu", "debug"))
    self.assertEqual(parse_spec(""), (None, None, None))

  def test_rejects_what_is_not_a_spec(self):
    for bad in ("de mo@daint", "demo@da$int", "demo@daint:va riant", "d/emo", "demo:v@m@n", "demo@m:[x]"):
      with self.subTest(bad=bad), self.assertRaises(ValueError):
        parse_spec(bad, self.cfg)

  def test_the_machine_the_config_knows(self):
    # daint%gnu:debug: no machine daint%gnu:debug, so daint%gnu with variant debug
    self.assertEqual(parse_spec("demo@daint%gnu:debug", self.cfg), ("demo", "daint%gnu", "debug"))
    self.assertEqual(parse_spec("@eiger:debug", self.cfg), (None, "eiger", "debug"))
    self.assertEqual(parse_spec("demo@daint%gnu:12", self.cfg), ("demo", "daint%gnu:12", None))

  def test_the_variant_decides_between_known_machines(self):
    # daint%gnu (variant 12:debug) and daint%gnu:12 (variant debug): other has only debug
    self.assertEqual(parse_spec("other@daint%gnu:12:debug", self.cfg), ("other", "daint%gnu:12", "debug"))
    # a code the config does not know: the variants of any code (demo has both: ambiguous)
    with self.assertRaises(ValueError):
      parse_spec("@daint%gnu:12:debug", self.cfg)

  def test_ambiguous_spec_asks_for_code_variant_at_machine(self):
    with self.assertRaises(ValueError) as e:
      parse_spec("demo@daint%gnu:12:debug", self.cfg)
    self.assertIn("code:variant@machine", str(e.exception))
    # written so, it is not
    self.assertEqual(parse_spec("demo:12:debug@daint%gnu", self.cfg), ("demo", "daint%gnu", "12:debug"))
    self.assertEqual(parse_spec("demo:debug@daint%gnu:12", self.cfg), ("demo", "daint%gnu:12", "debug"))

  def test_unknown_machine_keeps_the_first_reading(self):
    self.assertEqual(parse_spec("demo@nowhere:debug", self.cfg), ("demo", "nowhere:debug", None))


class TitledSpecTest(unittest.TestCase):
  """A code or machine by its id or its title in a spec (parse_spec gives ids); specs printed by title paste back."""

  @classmethod
  def setUpClass(cls):
    cls.tmp = Path(tempfile.mkdtemp(prefix="shipyard-names-"))
    cls.cfg = config(cls.tmp, f"""\
      [machines.3]
      title = "Daint GPU"
      host = "daint.invalid"
      [machines.3.envs.gnu]
      [machines.3.envs."gnu:12"]
      [machines.local]
      title = "Box"
      [machines.local.envs.default]

      [codes.7]
      title = "QUDA"
      path = "{cls.tmp}/quda"
      [codes.7.variants.debug]
      [codes.demo]
      title = "Demo app"
      path = "{cls.tmp}/demo"
      """)

  @classmethod
  def tearDownClass(cls):
    shutil.rmtree(cls.tmp, ignore_errors=True)

  def test_titles_give_ids(self):
    self.assertEqual(parse_spec("QUDA@Daint GPU%gnu:debug", self.cfg), ("7", "3%gnu", "debug"))
    self.assertEqual(parse_spec("7@3%gnu:debug", self.cfg), ("7", "3%gnu", "debug"))
    self.assertEqual(parse_spec("Demo app@local", self.cfg), ("demo", "local", None))
    self.assertEqual(parse_spec("quda:debug@daint gpu", self.cfg), ("7", "3", "debug"))  # (without case: the one)
    self.assertEqual(parse_spec("@Box%default", self.cfg), (None, "local%default", None))

  def test_the_reading_whose_machine_resolves(self):
    # Daint GPU%gnu:debug is no target (and no name): only Daint GPU%gnu with variant debug is left
    self.assertEqual(parse_spec("Demo app@Daint GPU%gnu:debug", self.cfg), ("demo", "3%gnu", "debug"))
    self.assertEqual(parse_spec("QUDA@Daint GPU%gnu:12", self.cfg), ("7", "3%gnu:12", None))

  def test_what_names_nothing_is_no_spec(self):
    for bad in ("a b@!!", "no such@local", "demo@no such", "Demo app@Box:va riant"):
      with self.subTest(bad=bad), self.assertRaises(ValueError) as e:
        parse_spec(bad, self.cfg)
      self.assertIn("Not code@machine:variant", str(e.exception))
    self.assertEqual(parse_spec("nosuch@local", self.cfg), ("nosuch", "local", None))  # (expand says what there is)

  def test_spec_text_by_title_when_a_spec_can_have_it(self):
    from shipyard.cli.text import label, spec_text
    titles = {"machines": {"local": "Box"}, "codes": {"demo": "demo"}}
    self.assertEqual(spec_text(titles, "demo", "local%default", "default"), "demo@Box%default:default")
    self.assertEqual(spec_text({"machines": {"local": "My box"}, "codes": {}}, "demo", "local%default", "default"),
                     "demo@local%default:default")
    self.assertEqual(spec_text(titles, "gone", "old%x"), "gone@old%x")  # (removed: the ids)
    self.assertEqual(label(titles, "machines", "local"), "Box [local]")
    self.assertEqual(label(titles, "targets", "local%default"), "Box%default [local%default]")
    self.assertEqual(label(titles, "codes", "demo", ":debug"), "demo:debug")
    self.assertEqual(label(self.cfg.titles(), "codes", "demo", ":debug"), "Demo app:debug [demo:debug]")
    for code, target, variant in (("7", "3%gnu", "debug"), ("demo", "local%default", "default"), ("7", "3%gnu:12", "debug")):
      text = spec_text(self.cfg.titles(), code, target, variant)
      self.assertEqual(parse_spec(text, self.cfg), (code, target, variant), text)
    self.assertEqual(spec_text(self.cfg.titles(), "7", "3%gnu", "debug"), "QUDA@3%gnu:debug")

  def test_status_globs_match_ids_or_titles(self):
    from shipyard.cli.text import t_ok
    cell, titles = {"code": "7", "machine": "3%gnu", "variant": "default"}, self.cfg.titles()
    for t in ((None, "Daint*", None), ("QUDA", None, None), ("7", "3", None), (None, "Daint GPU%gnu", None), ("Q*", "*%gnu", None), (None, "Daint*gnu", None)):
      self.assertTrue(t_ok(t, cell, titles), t)
    for t in ((None, "Box", None), ("demo", None, None), (None, "Daint GPU%cray", None)):
      self.assertFalse(t_ok(t, cell, titles), t)

  def test_status_globs_titles_in_any_case(self):
    """A title in any case, as a spec's (find); ids, environments and variants as written."""
    from shipyard.cli.text import like, t_ok
    titles = {"machines": {"3": "Daint GPU", "local": "local"}, "codes": {"7": "QUDA", "demo": "demo"}}
    cell, own = {"code": "7", "machine": "3%gnu", "variant": "dbg"}, {"code": "demo", "machine": "local%gnu", "variant": "dbg"}
    for t in (("quda", None, None), ("qU*", None, None), (None, "daint*", None), (None, "daint gpu%gnu", None), (None, "*gpu%g*", "dbg")):
      self.assertTrue(t_ok(t, cell, titles), t)
    for pat in ("*daint*gnu", "DAINT*gnu", "daint gpu?g*", "*gpu[%]gnu", "*nu"):  # (into the environment, without a %)
      self.assertTrue(t_ok((None, pat, None), cell, titles), pat)
    for t in ((None, "*daint*GNU", None), (None, "*daint*cray", None), (None, "*daint*gnu", None, "3")):
      self.assertFalse(t_ok(t[:3], {**cell, "machine": t[3]} if t[3:] else cell, titles), t)
    for t in ((None, "daint gpu%GNU", None), (None, "3%GNU", None), ("quda", None, "DBG")):
      self.assertFalse(t_ok(t, cell, titles), t)
    for t in (("Demo", None, None), (None, "Local", None), (None, "LOCAL%gnu", None)):  # (no title: the id)
      self.assertFalse(t_ok(t, own, titles), t)
    self.assertEqual([like(titles, "codes", c, "QuDa") for c in ("7", "demo")], [True, False])  # (shipyard remote's)


# --- params.py --------------------------------------------------------------------------------------------

class InstanceTest(unittest.TestCase):
  def test_is_instance(self):
    self.assertTrue(is_instance("default[]"))
    self.assertTrue(is_instance(f"feature/x[+{HASH}]#{SHA[:12]}"))
    self.assertFalse(is_instance("default"))
    self.assertFalse(is_instance(""))
    self.assertFalse(is_instance(None))

  def test_split_a_variant(self):
    self.assertEqual(split_instance("feature/x"), ("feature/x", None, None))
    self.assertEqual(base_variant("gnu:12"), "gnu:12")
    self.assertIsNone(recipe_id("default"))

  def test_split_an_instance(self):
    self.assertEqual(split_instance("default[]"), ("default", {}, None))
    self.assertEqual(split_instance(f"default[]#{SHA[:7]}"), ("default", {}, SHA[:7]))
    self.assertEqual(split_instance(f"feature/x[+{HASH}]#{SHA}"), ("feature/x", {}, SHA))
    self.assertEqual(split_instance(f"a:b[+{HASH}]"), ("a:b", {}, None))
    self.assertEqual(base_variant(f"feature/x[+{HASH}]#{SHA[:12]}"), "feature/x")

  def test_recipe_id(self):
    self.assertEqual(recipe_id(f"default[+{HASH}]"), HASH)
    self.assertEqual(recipe_id(f"default[+{HASH}]#{SHA[:12]}"), HASH)
    self.assertIsNone(recipe_id(f"default[]#{SHA[:12]}"))
    self.assertIsNone(recipe_id("default[]"))

  def test_malformed_instances_are_refused(self):
    for bad in ("default[", "[]", "default[x]", "default[+0123]", f"default[+{HASH.upper()}]",
                f"default[{HASH}]", "default[]#xyz1234", f"default[]#{SHA[:6]}", f"default[]#{SHA}0",
                "default[]#", "default[][]", "a[b]c[]", f"default[+{HASH}x]"):
      with self.subTest(bad=bad), self.assertRaises(ValueError):
        split_instance(bad)
    with self.assertRaises(ValueError):
      base_variant("default[nope]")

  def test_instance_name_is_canonical(self):
    self.assertEqual(instance_name("default"), "default[]")
    self.assertEqual(instance_name("default", SHA), f"default[]#{SHA[:12]}")
    self.assertEqual(instance_name("feature/x", SHA, HASH), f"feature/x[+{HASH}]#{SHA[:12]}")
    self.assertEqual(instance_name("feature/x", None, HASH), f"feature/x[+{HASH}]")
    # the same commit, however long, gives the same instance
    self.assertEqual(instance_name("v", SHA, HASH), instance_name("v", SHA[:12], HASH))

  def test_instance_name_round_trip(self):
    for variant, commit, recipe in [("default", None, None), ("default", SHA, None), ("gnu:12", None, HASH),
                                    ("feature/x", SHA, HASH)]:
      with self.subTest(variant=variant, commit=commit, recipe=recipe):
        name = instance_name(variant, commit, recipe)
        self.assertTrue(is_instance(name))
        self.assertEqual(split_instance(name), (variant, {}, commit[:12] if commit else None))
        self.assertEqual(recipe_id(name), recipe)

  def test_instance_dir(self):
    d = instance_dir(f"default[+{HASH}]")
    self.assertRegex(d, r"^p-[0-9a-f]{12}$")
    self.assertEqual(d, instance_dir(f"default[+{HASH}]"))
    names = ["default[]", f"default[+{HASH}]", f"default[]#{SHA[:12]}", f"default[+{HASH}]#{SHA[:12]}", "debug[]"]
    self.assertEqual(len({instance_dir(n) for n in names}), len(names))


class ValueTextTest(unittest.TestCase):
  def test_values(self):
    self.assertEqual(value_text(True), "1")
    self.assertEqual(value_text(False), "0")
    self.assertEqual(value_text(4), "4")
    self.assertEqual(value_text(0.5), "0.5")
    self.assertEqual(value_text("cg"), "cg")
    self.assertEqual(value_text([4, 4, 4, 8]), "4x4x4x8")
    self.assertEqual(value_text((2, 3)), "2x3")
    self.assertEqual(value_text([True, False]), "1x0")
    self.assertEqual(value_text([]), "")
    self.assertEqual(value_text([[1, 2], (3,)]), "1x2x3")  # (nested lists: flat)


# --- config.py: names of variants and environments --------------------------------------------------------

class ConfigNamesTest(unittest.TestCase):
  def setUp(self):
    self.tmp = Path(tempfile.mkdtemp(prefix="shipyard-names-"))
    self.addCleanup(shutil.rmtree, self.tmp, True)

  def test_valid_names_load(self):
    cfg = config(self.tmp, f"""\
      [machines.m.envs."gnu:12"]
      [codes.c]
      path = "{self.tmp}"
      [codes.c.variants."feature/x"]
      """)
    self.assertEqual(cfg.variants("c"), ["default", "feature/x"])
    self.assertIn("m%gnu:12", cfg.targets)

  def test_bad_variant_name_refused(self):
    for bad in ("a b", ".x", "a//b", "x[]"):
      with self.subTest(bad=bad), self.assertRaises(ValueError) as e:
        config(self.tmp, f"""\
          [machines.m.envs.e]
          [codes.c]
          path = "{self.tmp}"
          [codes.c.variants."{bad}"]
          """)
      self.assertIn("codes.c.variants", str(e.exception))

  def test_bad_environment_name_refused(self):
    for bad in ("g nu", ":gnu", "gnu/"):
      with self.subTest(bad=bad), self.assertRaises(ValueError) as e:
        config(self.tmp, f'[machines.m.envs."{bad}"]\n')
      self.assertIn("machines.m.envs", str(e.exception))


# --- machines.py ------------------------------------------------------------------------------------------

class MachineTest(unittest.TestCase):
  def setUp(self):
    self.home = Path(tempfile.mkdtemp(prefix="shipyard-home-")).resolve()
    self.addCleanup(shutil.rmtree, self.home, True)
    old = os.environ.get("HOME")
    os.environ["HOME"] = str(self.home)
    self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old is not None else os.environ.pop("HOME", None))

  def local(self, root=None, **cfg):
    return Machine(None, "here", {**({"root": root} if root is not None else {}), **cfg})

  def test_settings(self):
    m = Machine(None, "m", {"host": "  "})
    self.assertTrue(m.local)
    self.assertEqual(m.root_expr, "~/shipyard")
    self.assertEqual(m.max_builds, 1)
    m = Machine(None, "m", {"host": " daint.invalid ", "root": "/scratch/x", "max_builds": "3"})
    self.assertFalse(m.local)
    self.assertEqual((m.host, m.root_expr, m.max_builds), ("daint.invalid", "/scratch/x", 3))
    self.assertEqual(Machine(None, "m", {"root": ""}).root_expr, "~/shipyard")  # (an empty root: the default)
    self.assertFalse(Machine(None, "m", {}).disconnected)

  def test_root_sh(self):
    self.assertEqual(self.local("~").root_sh(), '"$HOME"')
    self.assertEqual(self.local("~/sy").root_sh(), '"$HOME/sy"')
    self.assertEqual(self.local("/a/b").root_sh(), '"/a/b"')
    self.assertEqual(self.local("~other/x").root_sh(), '"~other/x"')  # (only ~ and ~/: $HOME)
    self.assertEqual(self.local('/a "b"').root_sh(), '"/a \\"b\\""')

  def test_resolve_root_under_home(self):
    self.assertEqual(self.local().resolve_root(), f"{self.home}/shipyard")
    self.assertEqual(self.local("~").resolve_root(), str(self.home))
    self.assertEqual(self.local("~/a/b/").resolve_root(), f"{self.home}/a/b")

  def test_resolve_root_relative_is_under_home(self):
    self.assertEqual(self.local("rel/dir/").resolve_root(), f"{self.home}/rel/dir")

  def test_resolve_root_absolute(self):
    self.assertEqual(self.local("/scratch/sy/").resolve_root(), "/scratch/sy")

  def test_resolve_root_expands_variables(self):
    os.environ["SHIPYARD_TEST_SCRATCH"] = "/scratch/someone"
    self.addCleanup(os.environ.pop, "SHIPYARD_TEST_SCRATCH", None)
    self.assertEqual(self.local("$SHIPYARD_TEST_SCRATCH/sy").resolve_root(), "/scratch/someone/sy")
    self.assertEqual(self.local("${SHIPYARD_TEST_SCRATCH}").resolve_root(), "/scratch/someone")

  def test_resolve_root_keeps_spaces_and_quotes(self):
    self.assertEqual(self.local('~/my "dir" x').resolve_root(), f'{self.home}/my "dir" x')
    self.assertEqual(self.local("~/a;b").resolve_root(), f"{self.home}/a;b")

  def test_resolve_root_keeps_backslashes_and_runs_nothing(self):
    # (a backslash is itself, also last or before a quote; ` and $( ) are text: only $VARIABLES are expanded)
    self.assertEqual(self.local("/tmp/a\\").root_sh(), '"/tmp/a\\\\"')
    self.assertEqual(self.local("/tmp/a\\").resolve_root(), "/tmp/a\\")
    self.assertEqual(self.local('/tmp/a\\"b').resolve_root(), '/tmp/a\\"b')
    self.assertEqual(self.local("/tmp/a\\$HOME").resolve_root(), f"/tmp/a\\{self.home}")
    self.assertEqual(self.local("/tmp/a`echo hi`b").resolve_root(), "/tmp/a`echo hi`b")
    self.assertEqual(self.local("/tmp/a$(echo hi)b").resolve_root(), "/tmp/a$(echo hi)b")
    self.assertEqual(self.local("~/x$((1+1))").resolve_root(), f"{self.home}/x$((1+1))")
    self.assertEqual(self.local("~/$HOME").resolve_root(), f"{self.home}/{self.home}")

  def test_a_disconnected_local_machine_still_runs(self):
    m = Machine(None, "here", {"root": "~/r"}, disconnected=True)
    self.assertEqual(m.resolve_root(), f"{self.home}/r")


class YardMachineTest(unittest.TestCase):
  """The sandbox's machine local (no host), as the yard gives it."""

  @classmethod
  def setUpClass(cls):
    # (class cleanups run in reverse and even when a later step here fails: the yard's database closed, the
    # environment restored, the sandbox removed)
    cls.sb = Sandbox(study=False)
    cls.addClassCleanup(cls.sb.close)
    env = cls.sb.patched_env()
    env.__enter__()
    cls.addClassCleanup(env.__exit__, None, None, None)
    cls.y = cls.sb.yard()
    cls.addClassCleanup(cls.y.db.close)

  def test_machine_of_a_target(self):
    m = self.y.machine("local%default")
    self.assertEqual(m.name, "local")
    self.assertTrue(m.local)
    self.assertEqual(self.y.machine("local").name, "local")
    for bad in ("local%nope", "nowhere", "nowhere%default"):
      with self.subTest(bad=bad), self.assertRaises(ValueError):
        self.y.machine(bad)

  def test_root_resolved_and_remembered(self):
    m = self.y.machine("local")
    self.assertEqual(self.y.root(m), str(self.sb.root))
    self.assertEqual(self.y.setting(f"root:local:{m.root_expr}"), str(self.sb.root))

  def test_root_asked_once_then_remembered(self):
    # (a root of its own, so no other test's resolving gets in the way)
    m = Machine(self.y, "local", {"root": "~/remembered"})
    self.assertIsNone(self.y.root(m, resolve=False))  # (not asked yet: nothing, nor asks)
    self.assertIsNone(self.y.setting("root:local:~/remembered"))
    self.y.set_setting("root:local:~/remembered", "/as/remembered")
    self.assertEqual(self.y.root(m), "/as/remembered")  # (not resolved again: what it remembered)
    # another root of the same machine: a setting of its own, resolved under the sandbox's HOME
    m2 = Machine(self.y, "local", {"root": "~/other"})
    self.assertEqual(self.y.root(m2), f"{self.sb.home}/other")
    self.assertEqual(self.y.setting("root:local:~/remembered"), "/as/remembered")

  def test_disconnected_setting(self):
    self.assertFalse(self.y.machine("local").disconnected)
    self.y.set_setting("disconnected:local", "1")
    self.addCleanup(self.y.set_setting, "disconnected:local", "0")
    self.assertTrue(self.y.machine("local%default").disconnected)

  def test_expand_a_spec(self):
    self.assertEqual(self.y.expand("demo@local"), [("demo", "local%default", "default")])
    self.assertEqual(self.y.expand("demo:default@local%default"), [("demo", "local%default", "default")])
    with self.assertRaises(ValueError):
      self.y.expand("demo@nowhere")
    with self.assertRaises(ValueError):
      self.y.expand("demo:nope@local")
    with self.assertRaises(ValueError):
      self.y.expand("nocode@local")

  def test_expand_parts_left_out(self):
    every = [("demo", "local%default", "default")]
    for spec in ("", "demo", "@local", "@local%default", ":default"):
      with self.subTest(spec=spec):
        self.assertEqual(self.y.expand(spec), every)


if __name__ == "__main__":
  unittest.main()
