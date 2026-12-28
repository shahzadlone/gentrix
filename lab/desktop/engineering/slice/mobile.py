"""Operate the review page through its visible controls, in a fresh TLS client."""

from contextlib import ExitStack
from io import BytesIO
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright


class Phone:
    def __init__(self, url: str, out: Path, cert: Path, key: Path):
        self.url = url.rstrip("/")
        self.images = out / "images"
        self.cert = cert.resolve()
        self.key = key.resolve()

    def __enter__(self):
        with ExitStack() as stack:
            # The driver inherits NODE_EXTRA_CA_CERTS from the isolated trial.
            pw = stack.enter_context(sync_playwright())
            browser = stack.enter_context(pw.chromium.launch(chromium_sandbox=True))
            context = stack.enter_context(
                browser.new_context(
                    viewport={"width": 390, "height": 844},
                    has_touch=True,
                    is_mobile=True,
                    client_certificates=[
                        dict(origin=self.url, certPath=self.cert, keyPath=self.key)
                    ],
                )
            )
            self.page = context.new_page()
            self.page.set_default_timeout(10_000)
            self._view = self.page.locator('main[aria-busy="false"]')
            self.page.goto(self.url)
            self._view.wait_for()
            self._stack = stack.pop_all()
        return self

    def __exit__(self, *exc):
        return self._stack.__exit__(*exc)

    def status(self) -> str:
        return self._view.get_attribute("data-status")

    def _tap(self, name):
        self.page.get_by_role("button", name=name, exact=True).tap()
        self._view.wait_for()

    def refresh(self):
        self._tap("Refresh")

    def inspect(self):
        self._tap("Inspect request")

    def decide(self, choice):
        self._tap({"deny": "Deny", "once": "Allow once"}[choice])

    def lookup(self):
        self._tap("Check receipt")

    def reload(self):
        self.page.reload()
        self._view.wait_for()

    def shot(self, name):
        self.images.mkdir(parents=True, exist_ok=True)
        with Image.open(BytesIO(self.page.screenshot())) as image:
            image.save(self.images / f"{name}.webp", lossless=True)
