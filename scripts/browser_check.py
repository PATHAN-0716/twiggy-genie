"""UI smoke test with a fresh browser profile. Saves screenshots outside Git."""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from .server import ROOT, isolated


def check(url):
    out = ROOT / ".local"
    out.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        chrome = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
        browser = pw.chromium.launch(executable_path=str(chrome) if chrome.exists() else None)
        p = browser.new_page(viewport={"width": 1440, "height": 900})
        failures = []
        p.on("pageerror", lambda err: failures.append(str(err)))
        p.on("console", lambda msg: print(msg.text) if msg.type == "error" else None)
        p.set_default_timeout(7000)
        p.goto(url)
        p.wait_for_selector(".empty")
        for width, height, name in [
            (1440, 900, "desktop"),
            (390, 844, "phone"),
            (1366, 768, "laptop"),
        ]:
            p.set_viewport_size({"width": width, "height": height})
            p.screenshot(path=out / f"{name}.png")
            assert p.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
            print(name, p.locator("#scroll").evaluate("e=>[e.scrollHeight,e.clientHeight]"))
        p.get_by_text("Something spicy", exact=True).click()
        p.get_by_role("button", name="Yes", exact=True).wait_for()
        p.screenshot(path=out / "cart.png")
        p.get_by_role("button", name="No", exact=True).click()
        p.get_by_text("No order placed.", exact=False).wait_for()
        p.get_by_role("button", name="Review order").click()
        p.get_by_role("button", name="Yes", exact=True).click()
        expect(p.locator(".track")).to_contain_text("placed")
        p.get_by_role("button", name="Cancel order", exact=True).click()
        expect(p.locator(".track")).to_contain_text("cancelled")
        p.get_by_role("button", name="New chat").click()
        p.get_by_role("button", name="Edit", exact=True).click()
        p.locator('select[name="diet"]').select_option("jain")
        p.get_by_label("peanut").check()
        p.get_by_role("button", name="Save preferences").click()
        expect(p.locator("#prefs")).to_contain_text("Jain")
        p.set_viewport_size({"width": 375, "height": 750})
        p.get_by_role("button", name="Your cart").click()
        expect(p.locator("#cartpanel")).to_be_visible()
        p.get_by_role("button", name="Close cart").click()
        p.get_by_role("button", name="Account", exact=True).click()
        p.get_by_text("New to Twiggy?", exact=False).click()
        from uuid import uuid4

        user = f"tester-{uuid4().hex}@example.com"
        password = uuid4().hex
        p.get_by_label("Email").fill(user)
        p.get_by_label("Password").fill(password)
        p.get_by_role("button", name="Create account", exact=True).click()
        expect(p.locator("#who")).to_contain_text("tester-")
        expect(p.locator("#prefs")).to_contain_text("Jain")
        p.get_by_role("button", name="Account", exact=True).click()
        p.get_by_text("Sign out", exact=True).click()
        expect(p.locator("#prefs")).to_contain_text("Vegetarian")
        p.get_by_role("button", name="Account", exact=True).click()
        p.get_by_label("Email").fill(user)
        p.get_by_label("Password").fill(password)
        p.get_by_role("button", name="Sign in", exact=True).click()
        expect(p.locator("#prefs")).to_contain_text("Jain")
        assert not failures, failures
        print("Browser checks passed.")
        browser.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        check(sys.argv[1])
    else:
        with isolated() as url:
            check(url)
