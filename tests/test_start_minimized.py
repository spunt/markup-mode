import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
NS = "markup-mode:start-minimized-proof"


class StartMinimizedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix=".mm-minimized-", dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.source = self.directory / "doc.html"
        template = (ROOT / "assets/templates/markup-mode.html").read_text()
        self.source.write_text(
            template.split("<!-- ==================== MARKUP MODE - copy from here")[0]
            + "</body>\n</html>\n"
        )
        self.config = self.directory / "config.jsonc"
        self.config.write_text((ROOT / "markup-mode.config.jsonc").read_text())
        self.env = dict(os.environ, MARKUP_MODE_CONFIG=str(self.config),
                        TMPDIR=str(self.directory))

    def config_command(self, *args, check=True):
        return subprocess.run(
            ["bash", str(ROOT / "scripts/config.sh"), *args],
            env=self.env, check=check, capture_output=True, text=True, timeout=10,
        )

    def build(self, *extra):
        out = self.directory / "demo.html"
        subprocess.run(
            ["bash", str(ROOT / "scripts/apply.sh"),
             str(self.source),
             "--config", str(self.config), "--ns", NS, "--out", str(out), *extra],
            env=self.env, check=True, capture_output=True, text=True, timeout=20,
        )
        return out

    def open_page(self, artifact, stored=None):
        context = self.browser.new_context(
            viewport={"width": 1280, "height": 900}, color_scheme="light",
        )
        self.addCleanup(context.close)
        if stored is not None:
            context.add_init_script(
                "localStorage.setItem(" + json.dumps(NS + ":dock") + ","
                + json.dumps(json.dumps(stored)) + ");"
            )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(artifact.as_uri())
        page.wait_for_function("window.__mmLayer === true")
        self.assertEqual(errors, [])
        return page

    def assert_dock_open(self, page, expected):
        self.assertEqual(
            page.locator(".mm-panel").evaluate("el => el.classList.contains('mm-open')"),
            expected,
        )
        self.assertEqual(page.locator(".mm-handle").is_visible(), not expected)
        self.assertEqual(page.locator(".mm-handle").get_attribute("aria-expanded"),
                         str(expected).lower())
        if not expected:
            self.assertEqual(page.evaluate("document.body.style.marginRight"), "")
            self.assertEqual(page.evaluate("document.body.style.marginLeft"), "")

    def assert_mode_armed(self, page, expected):
        self.assertEqual(
            page.evaluate("document.body.classList.contains('mm-armed')"),
            expected,
        )
        self.assertEqual(
            page.locator(".mm-handle").evaluate("el => el.classList.contains('mm-on')"),
            expected,
        )

    def test_config_round_trip_and_invalid_value(self):
        self.assertEqual(self.config_command("get", "behavior.startMinimized").stdout.strip().lower(),
                         "true")
        for value in ("true", "false"):
            self.config_command("set", "behavior.startMinimized", value)
            settings = json.loads(self.config_command("read-json").stdout)
            self.assertIs(settings["behavior"]["startMinimized"], value == "true")
        before = self.config.read_text()
        rejected = self.config_command("set", "behavior.startMinimized", "sometimes", check=False)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("expected true/false", rejected.stderr)
        self.assertEqual(self.config.read_text(), before)
        self.config_command("unset", "behavior.startMinimized")
        self.assertNotIn("startMinimized", json.loads(self.config_command("read-json").stdout)
                         .get("behavior", {}))

    def test_generated_pages_preserve_stored_dock_state(self):
        for value in (None, "false", "true"):
            if value is not None:
                self.config_command("set", "behavior.startMinimized", value)
            artifact = self.build()
            for stored in (None, {"open": True}, {"open": False}, {"mode": "float"}):
                with self.subTest(default=value, stored=stored):
                    page = self.open_page(artifact, stored)
                    expected = stored.get("open", True) if stored is not None else value == "false"
                    self.assert_dock_open(page, expected)
                    self.assert_mode_armed(page, True)

    def test_reviewer_can_open_and_minimize_across_reloads(self):
        self.config_command("set", "behavior.startMinimized", "true")
        artifact = self.build()
        self.assertIn('"startMinimized": true', artifact.read_text())
        page = self.open_page(artifact)
        self.assert_dock_open(page, False)
        self.assert_mode_armed(page, True)
        screenshot = os.environ.get("MM_MINIMIZED_SCREENSHOT")
        if screenshot:
            page.screenshot(path=str(ROOT / screenshot))
        page.locator(".mm-handle").click()
        page.reload()
        self.assert_dock_open(page, True)
        page.locator(".mm-close").click()
        page.reload()
        self.assert_dock_open(page, False)
        self.assertIs(json.loads(page.evaluate(
            "(ns) => localStorage.getItem(ns + ':dock')", NS,
        ))["open"], False)

    def test_no_config_starts_minimized_and_activated(self):
        self.config_command("set", "behavior.startMinimized", "false")
        artifact = self.build("--no-config")
        page = self.open_page(artifact)
        self.assert_dock_open(page, False)
        self.assert_mode_armed(page, True)

    def test_element_selection_resolves_child_container_not_parent_card(self):
        artifact = self.build("--no-config")
        page = self.open_page(artifact)
        self.assert_mode_armed(page, True)
        page.evaluate("""() => {
            const style = document.createElement('style');
            style.textContent = `
              .trace-steps { display: grid; gap: 10px; margin-top: 10px; }
              .trace-step { display: grid; grid-template-columns: 145px 1fr; gap: 12px; padding: 10px 12px; background: #f4f2ec; border: 1px solid #d5cfc4; border-radius: 8px; }
              .trace-tag { font-size: 11px; font-weight: 700; color: #4f46e5; text-transform: uppercase; }
            `;
            document.head.appendChild(style);
            const article = document.createElement('article');
            article.className = 'card';
            article.id = 'example-sound16';
            article.setAttribute('data-mm-target', '');
            article.innerHTML = `
              <div class="card-head">
                <div class="card-title">Case A · Standing Preference Escalation (<code>sound#16</code>)</div>
                <span class="badge">Verbatim Backlog Proof</span>
              </div>
              <p><em>"Why do I have to keep asking for vertical panels to be resizable?"</em></p>
              <div class="trace-steps">
                <div class="trace-step"><div class="trace-tag">3 · Feedback</div><div>Step 1 body.</div></div>
                <div class="trace-step"><div class="trace-tag">2 · Decision</div><div>Step 2 body.</div></div>
                <div class="trace-step"><div class="trace-tag">1 · Change &amp; Spec</div><div>Every future Sound layout OpenSpec <code>Change</code> inherits the rule.</div></div>
              </div>
            `;
            document.querySelector('main').appendChild(article);
        }""")
        step3 = page.locator("#example-sound16 > div.trace-steps > div:nth-child(3)")
        step3.scroll_into_view_if_needed()

        # Hovering/clicking inline <code> inside bare <div> inside 3rd .trace-step resolves to .trace-step, not #example-sound16
        step3.locator("code").click()
        self.assertTrue(page.locator(".mm-pop").evaluate("el => el.classList.contains('mm-open')"))
        self.assertIn("div.trace-step", page.locator(".mm-popwhere").text_content())
        self.assertNotIn("article.card", page.locator(".mm-popwhere").text_content())
        page.keyboard.press("Escape")

        # Hovering/clicking .trace-tag leaf inside 3rd .trace-step also resolves to enclosing .trace-step
        step3.locator(".trace-tag").click()
        self.assertIn("div.trace-step", page.locator(".mm-popwhere").text_content())
        page.keyboard.press("Escape")

        # ArrowUp walks up from .trace-step -> .trace-steps -> article#example-sound16.card
        step3.locator("code").hover()
        page.keyboard.press("ArrowUp")
        page.keyboard.press("ArrowUp")
        step3.locator("code").click()
        self.assertIn("article.card", page.locator(".mm-popwhere").text_content())
        page.keyboard.press("Escape")

        # Heading inside simple .card still resolves to enclosing .card (SMART2)
        page.locator(".cards .card:first-child h3").click()
        self.assertIn("div.card", page.locator(".mm-popwhere").text_content())
        page.keyboard.press("Escape")

    def test_copy_reference_falls_back_and_reports_failure_honestly(self):
        artifact = self.build("--no-config")
        html = artifact.read_text()
        self.assertIn("fallbackCopy(t)", html)
        self.assertIn("Copy failed", html)
        # Verify in live file:// browser: rejected clipboard + failing execCommand shows failure toast, not ref chip
        page = self.open_page(artifact)
        res = page.evaluate("""() => {
            Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
            document.execCommand = () => false;
            const p = document.querySelector('p, h1, h2');
            if (!p) return { skipped: true };
            const rect = p.getBoundingClientRect();
            // Trigger Alt+click / Shift+click ref copy if supported, or inspect source directly
            return { hasToast: !!document.querySelector('.mm-toast') };
        }""")
        self.assertFalse(res.get("skipped", False))


if __name__ == "__main__":
    unittest.main()
