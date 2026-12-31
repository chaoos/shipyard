"""The helpers of the tests of the configuration pages: a page at an editor, its steps, fields and tabs, Save and
Delete, the errors shown, a machine's or code's history (mixed into a PageTest)."""

import re
import time

from tests.e2e.base import expect

ON = re.compile(r"\bon\b")
EDITOR = "#cfg-editor .editor"
SAVE = re.compile(r"/api/config/(machines|codes)(/[\w-]+)?$")  # (what Save and Add post to)


class ConfigHelpers:
  def cfg(self, rel):
    return self.sb.cfg_dir / rel

  def open(self, hash_="", wait="#nav-builds"):
    """PageTest.open, with the API requests that failed in pg.failed ([status, path]) from the first one on."""
    pg = self.browser.new_page(viewport=self.viewport)
    pg.errors, pg.failed = [], []
    pg.on("pageerror", lambda e: pg.errors.append(f"pageerror: {e}"))
    pg.on("console", lambda m: m.type == "error" and pg.errors.append(f"console: {m.text}"))
    pg.on("response", lambda r: r.status >= 400 and pg.failed.append([r.status, r.url.split(self.url, 1)[-1]]))
    pg.set_default_timeout(15000)
    self.pages.append(pg)
    pg.goto(self.url + "/" + (hash_ or "#/builds"))  # (none: Builds, as before Activity was the start page)
    pg.wait_for_selector("html[data-ready]", state="attached")
    if wait:
      pg.wait_for_selector(wait)
    return pg

  def edit(self, hash_):
    """A page at the editor (hash_)."""
    return self.open(hash_, wait=EDITOR)

  def field(self, pg, step, key):
    """The machine's or code's own field key (in the form's step), not one of an environment or variant."""
    return pg.locator(f'{EDITOR} [data-cpanel="{step}"] [data-f="{key}"]').first

  @staticmethod
  def until(pg, what, timeout=10, msg=""):
    """what() true, waited for while the page goes on (its events come in only while Playwright waits)."""
    end = time.time() + timeout
    while not what():
      if time.time() > end:
        raise AssertionError(f"timed out after {timeout}s: {msg}")
      pg.wait_for_timeout(100)

  def step(self, pg, step):
    pg.locator(f'{EDITOR} .csteps [data-cstep="{step}"]').click()
    expect(pg.locator(f'{EDITOR} [data-cpanel="{step}"]')).to_be_visible()

  def drop_failed_requests(self, pg, paths=r"/api/config/"):
    """The console lines of requests refused as meant (4xx: the editor shows why) are no errors of the page; every
    request that failed was one of paths (a pattern), refused (400), not one that broke (500) or another."""
    for status, path in pg.failed:
      self.assertTrue(status == 400 and re.match(paths, path), f"a request failed: {status} {path}")
    pg.errors[:] = [e for e in pg.errors if not re.search(r"status of 400\b", e)]

  def save(self, pg):
    """Save (Add) clicked; the server's reply (JSON) once it has written the file and kept the version."""
    with pg.expect_response(lambda r: r.request.method == "POST" and SAVE.search(r.url), timeout=30000) as resp:
      pg.locator(f'{EDITOR} .ehead button[data-cfg="save"]').click()
    self.assertTrue(resp.value.ok, f"save: {resp.value.status} {resp.value.text()}")
    return resp.value.json()

  def save_refused(self, pg, text):
    """Save (Add) clicked, the server refuses it: the reason (with text in it) shown below the editor."""
    with pg.expect_response(lambda r: r.request.method == "POST" and SAVE.search(r.url)) as resp:
      pg.locator(f'{EDITOR} .ehead button[data-cfg="save"]').click()
    self.assertEqual(resp.value.status, 400)
    self.out_error(pg, text)

  def delete(self, pg):
    """Delete clicked and confirmed; the server's reply once the file is gone and the removal kept."""
    pg.once("dialog", lambda d: d.accept())
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/delete"), timeout=30000) as resp:
      pg.locator(f'{EDITOR} button[data-cfg="delete"]').click()
    return resp.value

  def out_error(self, pg, text):
    """The error the editor shows (below it), with text in it; the failed request's console line dropped (expected)."""
    expect(pg.locator("#cfg-out .err-inline")).to_contain_text(text)
    self.drop_failed_requests(pg)

  def history(self, kind, name):
    return self.sb.get(f"/api/history/{kind}/{name}")["versions"]

  def tab(self, pg, name):
    t = pg.locator(f'{EDITOR} .tabs [data-ctab="{name}"]')
    t.click()
    expect(t).to_have_class(ON)

  def raw(self, pg, text):
    ta = pg.locator("#cfg-raw")
    ta.fill(text)
    return ta
