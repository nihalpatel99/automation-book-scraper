"""Collect GOV.UK foreign travel advice with Playwright."""
import os
import time
from datetime import datetime
from urllib.robotparser import RobotFileParser

from playwright.sync_api import sync_playwright

START_URL = os.getenv("START_URL", "https://www.gov.uk/foreign-travel-advice")
USER_AGENT = os.getenv("USER_AGENT", "travel-advice-portfolio-project/1.0")
DELAY_SECONDS = float(os.getenv("DELAY_SECONDS", "1"))
LIMIT = int(os.getenv("LIMIT", "0"))  # 0 = all countries; a small number for testing

INDEX_JS = "links => links.map(a => ({url: a.href, country: a.textContent}))"

# Runs in the browser. Reads the label/value list by its labels, not its position.
DETAIL_JS = """() => {
    const facts = {};
    document.querySelectorAll('main dt').forEach(dt => {
        const value = dt.nextElementSibling;
        if (value) facts[dt.textContent.trim().replace(/:$/, '')] = value.textContent;
    });
    const warnings = [...document.querySelectorAll('main .govuk-warning-text__text')].map(el => {
        const copy = el.cloneNode(true);
        copy.querySelectorAll('.govuk-visually-hidden').forEach(hidden => hidden.remove());
        return copy.textContent;
    });
    return {updated: facts['Updated'], latest_update: facts['Latest update'] || '', warnings};
}"""


def clean(text: str) -> str:
    return " ".join(text.split())


def parse_advice(raw: dict) -> dict:
    """Turn raw strings into typed values. Raises if the page layout changed."""
    return {
        "source_id": raw["url"].rstrip("/").split("/")[-1],
        "country": clean(raw["country"]),
        "updated_on": datetime.strptime(clean(raw["updated"]), "%d %B %Y").date(),
        "latest_update": clean(raw["latest_update"]),
        "warnings": " | ".join(clean(w) for w in raw["warnings"]),
    }


def check_robots(page, url: str) -> None:
    """Stop if robots.txt disallows the URL. A missing robots.txt allows it."""
    root = "/".join(url.split("/")[:3])
    response = page.request.get(f"{root}/robots.txt")
    if response.status == 404:
        return
    if not response.ok:
        raise RuntimeError(f"robots.txt returned HTTP {response.status}")
    rules = RobotFileParser()
    rules.parse(response.text().splitlines())
    if not rules.can_fetch(USER_AGENT, url):
        raise PermissionError(f"robots.txt disallows {url}")


def open_page(page, url: str, selector: str, attempts: int = 3) -> None:
    """Load a page, retrying with a growing wait."""
    for attempt in range(1, attempts + 1):
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            if not response.ok:
                raise RuntimeError(f"HTTP {response.status} for {url}")
            page.wait_for_selector(selector, state="attached", timeout=10_000)
            return
        except Exception:
            if attempt == attempts:
                raise
            time.sleep(5 * attempt)


def scrape(start_url: str = START_URL, limit: int = LIMIT) -> list[dict]:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_context(user_agent=USER_AGENT).new_page()
            # Only the HTML is needed, so skip everything else.
            page.route(
                "**/*",
                lambda route: route.continue_()
                if route.request.resource_type == "document"
                else route.abort(),
            )
            check_robots(page, start_url)
            open_page(page, start_url, "a.countries-list__link")
            countries = page.eval_on_selector_all("a.countries-list__link", INDEX_JS)
            if limit:
                countries = countries[:limit]

            advice = {}
            for number, item in enumerate(countries, start=1):
                time.sleep(DELAY_SECONDS)
                open_page(page, item["url"], "main dt")
                try:
                    row = parse_advice({**item, **page.evaluate(DETAIL_JS)})
                except Exception as exc:
                    raise ValueError(f"Could not parse {item['url']}: {exc}") from exc
                advice[row["source_id"]] = row
                if number % 25 == 0:
                    print(f"{number}/{len(countries)} pages", flush=True)
        finally:
            browser.close()
    return list(advice.values())


if __name__ == "__main__":
    rows = scrape()
    for row in rows[:5]:
        print(row)
    print(f"{len(rows)} countries")
