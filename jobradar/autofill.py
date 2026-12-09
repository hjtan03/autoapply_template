"""Open top unapplied matches in a dedicated Chrome profile and press Simplify's
"Autofill this page" on each tab. You review, answer custom questions, and submit.

  pip install playwright                      # uses your installed Chrome; no browser download
  python -m jobradar.autofill --setup         # once: install Simplify Copilot + sign in, then close
  python -m jobradar.autofill --min 75 --n 8  # daily

If Simplify keeps logging you out (session cookies), keep one Chrome open and attach to it:
  open -na "Google Chrome" --args --user-data-dir="$HOME/.jobradar-chrome" --remote-debugging-port=9222
  python -m jobradar.autofill --attach --n 8
"""
import argparse
import csv
import re
import time
from pathlib import Path

from playwright.sync_api import Error as PWError
from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

PROFILE = Path.home() / ".jobradar-chrome"   # separate profile: Chrome blocks automation of your main one
SIMPLIFY_STORE = "https://chromewebstore.google.com/detail/simplify-copilot-autofill/pbanhockgagggenencehbnadejlgchfc"
STATUS_FILE = Path("tracker/status.csv")

AUTOFILL = re.compile(r"autofill( this page)?", re.I)
APPLY = re.compile(r"^\s*(apply|apply now|apply for this job|i'?m interested)\s*$", re.I)


def application_url(url):
    """Jump straight to the form where the ATS has a separate application page."""
    if "jobs.lever.co/" in url and not url.rstrip("/").endswith("/apply"):
        return url.rstrip("/") + "/apply"
    if "jobs.ashbyhq.com/" in url and not url.rstrip("/").endswith("/application"):
        return url.rstrip("/") + "/application"
    return url


def launch(p, attach=False):
    if attach:  # reuse a Chrome you opened with --remote-debugging-port=9222 (keeps logins alive)
        return p.chromium.connect_over_cdp("http://localhost:9222").contexts[0]
    return p.chromium.launch_persistent_context(
        str(PROFILE), channel="chrome", headless=False, no_viewport=True,
        # Playwright disables extensions by default; keep Simplify enabled.
        ignore_default_args=["--disable-extensions", "--enable-automation"],
    )


def click_first(page, locators, timeout):
    for loc in locators:
        try:
            el = loc.first
            el.wait_for(state="visible", timeout=timeout)
            el.click()
            return True
        except (PWTimeout, PWError):
            continue
    return False


def autofill(page):
    """Returns a short status string. Never raises: a stuck tab just stays open for you."""
    try:
        page.wait_for_load_state("domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)  # let the ATS render and Simplify inject its panel
        # Some pages show a description first; open the form if there's an Apply button.
        if not page.get_by_text(AUTOFILL).first.is_visible():
            click_first(page, [page.get_by_role("link", name=APPLY), page.get_by_role("button", name=APPLY)], 1500)
            page.wait_for_timeout(2500)
        # Simplify's in-page panel: button may be visible already, or behind its edge tab.
        if click_first(page, [page.get_by_role("button", name=AUTOFILL), page.get_by_text(AUTOFILL)], 4000):
            return "autofilled"
        click_first(page, [page.locator("[id*='simplify' i], [class*='simplify' i]")], 2000)
        if click_first(page, [page.get_by_role("button", name=AUTOFILL), page.get_by_text(AUTOFILL)], 4000):
            return "autofilled"
        return "no Simplify button found; click Autofill manually"
    except Exception as e:  # noqa: BLE001
        return f"error: {e.__class__.__name__}; tab left open"

def wait_until_closed(ctx):
    """Block until every tab is closed (macOS keeps Chrome alive with zero windows), or Ctrl-C."""
    try:
        while True:
            pages = ctx.pages
            if not pages:
                break
            try:
                pages[0].wait_for_timeout(500)  # pumps Playwright's event loop so closed tabs register
            except PWError:
                continue  # that tab closed mid-wait; re-check
    except KeyboardInterrupt:
        pass
    finally:
        try:
            ctx.close()
        except Exception:  # noqa: BLE001
            pass
        
def pick_jobs(min_score, n):
    from .store import Store
    done = set()
    if STATUS_FILE.exists():
        done = {r["key"] for r in csv.DictReader(STATUS_FILE.open())}
    rows = Store("jobs.db").db.execute(
        "SELECT key, company, title, url, score FROM jobs WHERE stage IN ('alerted','scored') AND score >= ? "
        "ORDER BY score DESC, posted_at DESC", (min_score,)).fetchall()
    return [r for r in rows if r["key"] not in done][:n]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--min", type=int, default=75)
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--attach", action="store_true",
                    help="use the Chrome already open on port 9222 instead of launching one")
    a = ap.parse_args()

    with sync_playwright() as p:
        ctx = launch(p, a.attach)
        if a.setup:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(SIMPLIFY_STORE)
            print("Install Simplify Copilot, pin it, sign in to Simplify, then close the browser window.")
            wait_until_closed(ctx)
            return

        jobs = pick_jobs(a.min, a.n)
        if not jobs:
            print("nothing unapplied at that score")
            if not a.attach:
                ctx.close()
            return
        for i, j in enumerate(jobs):
            page = ctx.pages[0] if i == 0 and ctx.pages else ctx.new_page()
            try:
                page.goto(application_url(j["url"]), wait_until="domcontentloaded", timeout=45000)
            except (PWTimeout, PWError) as e:
                print(f"{j['score']:>3}  {j['company'][:22]:<22} load failed ({e.__class__.__name__})  {j['key']}")
                continue
            print(f"{j['score']:>3}  {j['company'][:22]:<22} {autofill(page):<45} {j['key']}", flush=True)
            time.sleep(1)
        ctx.pages[0].bring_to_front()
        print("\nReview each tab, answer the custom questions, submit, then:"
              "\n  python -m jobradar mark <key> applied"
              + ("" if a.attach else "\nClose the browser window when done."))
        if a.attach:
            return  # leave your browser and tabs open; the script just disconnects
        wait_until_closed(ctx)


if __name__ == "__main__":
    main()
