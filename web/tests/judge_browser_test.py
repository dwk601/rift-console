import os
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


VIEWPORTS = {"desktop": {"width": 1440, "height": 900}, "mobile": {"width": 390, "height": 844}}
DEEP_LINK = "/?browser=synthetic%20fixture#/scouting?teamKey=fixture-team"
SCREENS = (
    ("draft", "Draft Room", "No series saved yet."),
    ("brief", "Player Brief", "No series selected"),
    ("scouting", "Scouting", "No games match these filters."),
    ("compare", "Head to Head", "Not enough LCK teams to compare"),
    ("plans", "Plans & Pools", "No working series selected."),
    ("league", "League Overview", "No games match these filters."),
    ("features", "Feature Map", "A guided tour of Rift Console."),
)


def screenshot_dir():
    value = os.getenv("C9_JUDGE_BROWSER_SCREENSHOTS")
    if not value:
        return None
    path = Path(value)
    target = path.resolve()
    repo = Path(__file__).resolve().parents[2]
    if (not path.is_absolute() or not target.is_dir()
            or repo in (target, *target.parents) or any(target.iterdir())):
        raise ValueError("C9_JUDGE_BROWSER_SCREENSHOTS must be a fresh empty absolute scratch directory outside the checkout")
    return target


def open_context(browser, origin, viewport):
    mobile = viewport == VIEWPORTS["mobile"]
    context = browser.new_context(
        viewport=viewport, is_mobile=mobile, has_touch=mobile,
        ignore_https_errors=True, service_workers="block",
    )
    context.set_default_timeout(6000)
    external = []

    def local_only(route):
        url = route.request.url
        if url.startswith(origin + "/"):
            route.continue_()
        else:
            external.append(url)
            route.abort()

    context.route("**/*", local_only)
    return context, external


def login_controls(page):
    form = page.locator('form[action="/auth/login"]')
    expect(form.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
    return (
        form,
        form.get_by_label(re.compile(r"^username$", re.I)),
        form.get_by_label(re.compile(r"^password$", re.I)),
        form.locator('button[type="submit"]'),
    )


def protected_without_session(context, origin, assets):
    for path in ["/api/v1/session", "/api/v1/catalog", "/api/v1/health"]:
        response = context.request.get(origin + path, max_redirects=0)
        assert response.status == 401, (path, response.status)
        assert response.headers["content-type"].startswith("application/json"), path
        assert "www-authenticate" not in response.headers, path
        assert response.json()["error"]["code"] == "authentication_required", path
    index = context.request.get(origin + "/index.html", max_redirects=0)
    assert index.status == 200 and index.headers.get("cache-control") == "no-store"
    html = index.text()
    assert 'action="/auth/login"' in html and not any(path in html for path in assets)
    for path in assets:
        response = context.request.get(origin + path, max_redirects=0)
        assert response.status == 401, (path, response.status)
        assert "www-authenticate" not in response.headers, path
        assert response.headers.get("cache-control") == "no-store", path


def login_response(response):
    return urlsplit(response.url).path == "/auth/login" and response.request.method == "POST"


def enter_wrong_password(page, username, password):
    username.fill(os.environ["C9_JUDGE_FIXTURE_USER"])
    password.fill("incorrect synthetic password")
    with page.expect_response(login_response) as pending:
        password.press("Enter")
    return pending.value


def verify_layout_and_keyboard(page, username, password, submit, viewport):
    assert page.evaluate("[innerWidth, innerHeight]") == [viewport["width"], viewport["height"]]
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth"), "login overflows horizontally"
    for control in (username, password, submit):
        box = control.bounding_box()
        assert box and 0 <= box["x"] < box["x"] + box["width"] <= viewport["width"], box
        assert 0 <= box["y"] < box["y"] + box["height"] <= viewport["height"], box

    page.keyboard.press("Tab")
    expect(username).to_be_focused()
    page.keyboard.press("Tab")
    expect(password).to_be_focused()
    page.keyboard.press("Tab")
    show = page.get_by_role("button", name="Show password", exact=True)
    expect(show).to_be_focused()
    assert show.evaluate("el => el.matches(':focus-visible')"), "password toggle lost keyboard focus-visible"
    expect(password).to_have_attribute("type", "password")
    password.fill("synthetic toggle text")
    password.press("Tab")
    page.keyboard.press("Space")
    hide = page.get_by_role("button", name="Hide password", exact=True)
    expect(hide).to_be_focused()
    expect(password).to_have_attribute("type", "text")
    expect(password).to_have_value("synthetic toggle text")
    page.keyboard.press("Space")
    expect(show).to_be_focused()
    expect(password).to_have_attribute("type", "password")
    expect(password).to_have_value("synthetic toggle text")
    page.keyboard.press("Tab")
    expect(submit).to_be_focused()


def verify_flow(browser, origin, assets, screenshots, label, viewport):
    context, external = open_context(browser, origin, viewport)
    try:
        page = context.new_page()
        requests, errors = [], []
        page.on("request", lambda request: requests.append(urlsplit(request.url).path))
        page.on("pageerror", lambda error: errors.append(str(error)))
        target = origin + DEEP_LINK
        response = page.goto(target)
        assert response.status == 200 and "www-authenticate" not in response.headers, response.status
        assert response.headers.get("cache-control") == "no-store"
        expect(page).to_have_url(target)
        form, username, password, submit = login_controls(page)
        expect(page.get_by_role("navigation", name="Screens")).to_have_count(0)
        assert not set(assets).intersection(requests), "anonymous document requested protected SPA assets"
        assert not any(path.startswith("/api/") for path in requests), "anonymous document requested app API"
        protected_without_session(context, origin, assets)
        if screenshots:
            expect(username).to_have_value("")
            expect(password).to_have_value("")
            page.evaluate("document.fonts.ready.then(() => true)")
            output = screenshots / f"judge-login-{label}.png"
            with output.open("xb") as file:
                file.write(page.screenshot(animations="disabled"))

        verify_layout_and_keyboard(page, username, password, submit, viewport)
        wrong = enter_wrong_password(page, username, password)
        assert wrong.status == 401 and "www-authenticate" not in wrong.headers
        expect(form.get_by_role("alert")).to_contain_text(re.compile(r"incorrect|invalid|didn.t match", re.I))
        expect(page).to_have_url(target)
        expect(password).to_have_value("")
        expect(password).to_be_focused()
        expect(submit).to_be_enabled()
        expect(page.get_by_role("navigation", name="Screens")).to_have_count(0)

        waiting = []
        login_url = origin + "/auth/login"
        page.route(login_url, lambda route: waiting.append(route))
        username.fill(os.environ["C9_JUDGE_FIXTURE_USER"])
        password.fill(os.environ["C9_JUDGE_FIXTURE_PASSWORD"])
        with page.expect_request(lambda req: req.method == "POST" and req.url == login_url):
            password.press("Enter")
        expect(submit).to_be_disabled()
        expect(form.get_by_role("status")).to_contain_text(re.compile(r"signing in", re.I))
        password.press("Enter")
        assert len(waiting) == 1, "additional Enter submitted during loading"
        with page.expect_response(login_response) as completion:
            waiting.pop().continue_()
        assert completion.value.ok, completion.value.status
        page.unroute(login_url)

        expect(page).to_have_url(target)
        expect(form).to_have_count(0)
        main = page.get_by_role("main")
        expect(main.get_by_role("heading", name="Scouting", level=1)).to_be_visible()
        expect(main.get_by_text("No games match these filters.", exact=False)).to_be_visible()
        session = context.request.get(origin + "/api/v1/session", max_redirects=0)
        assert session.status == 200 and session.headers["content-type"].startswith("application/json")
        assert session.headers.get("cache-control") == "no-store"
        state = session.json()
        assert set(state) == {"hosted", "csrf"} and state["hosted"] is True, state
        assert isinstance(state["csrf"], str) and state["csrf"].strip()

        nav = page.get_by_role("navigation", name="Screens")
        expect(nav.locator('a[href^="#/"]')).to_have_count(len(SCREENS))
        for path, title, ready in SCREENS:
            link = nav.locator(f'a[href="#/{path}"]')
            link.click()
            expect(main.get_by_role("heading", name=title, level=1)).to_be_visible()
            expect(main.get_by_text(ready, exact=False)).to_be_visible()
            expect(link).to_have_attribute("aria-current", "page")
            expect(main).to_be_focused()
            expect(main.get_by_role("alert")).to_have_count(0)

        with page.expect_response(lambda res: urlsplit(res.url).path == "/auth/logout") as pending:
            page.get_by_role("button", name="Log out", exact=True).click()
        logout = pending.value
        assert logout.ok and logout.headers["content-type"].startswith("application/json")
        # The SPA parses the JSON before reloading; Chromium can discard the body on navigation.
        assert logout.request.method == "POST"
        assert logout.request.headers["content-type"].startswith("application/x-www-form-urlencoded")
        assert parse_qs(logout.request.post_data) == {"csrf": [state["csrf"]]}
        login_controls(page)
        expect(page).to_have_url(origin + "/?browser=synthetic%20fixture#/features")
        expect(nav).to_have_count(0)
        protected_without_session(context, origin, assets)
        page.goto(target)
        assert page.reload().status == 200
        login_controls(page)
        expect(main.get_by_role("heading", name="Scouting", level=1)).to_have_count(0)
        assert not errors, errors
        assert not external, external
        print(f"{label} {viewport['width']}x{viewport['height']}: login, keyboard, loading, all seven routes, logout", flush=True)
    finally:
        context.close()


def verify_throttle(browser, origin):
    context, external = open_context(browser, origin, VIEWPORTS["desktop"])
    try:
        page = context.new_page()
        page.goto(origin + DEEP_LINK)
        form, username, password, submit = login_controls(page)
        for _ in range(12):
            response = enter_wrong_password(page, username, password)
            if response.status == 429:
                assert int(response.headers["retry-after"]) > 0
                break
            assert response.status == 401, response.status
            expect(submit).to_be_enabled()
        else:
            raise AssertionError("hosted login did not throttle repeated invalid submissions")
        expect(form.get_by_role("alert")).to_contain_text(re.compile(r"too many|wait|try again later", re.I))
        expect(page).to_have_url(origin + DEEP_LINK)
        expect(page.get_by_role("navigation", name="Screens")).to_have_count(0)
        assert context.request.get(origin + "/api/v1/session", max_redirects=0).status == 401
        assert not external, external
        print("throttle: HTTP 429, positive Retry-After, visible error and no session", flush=True)
    finally:
        context.close()


def main():
    origin, *paths = sys.argv[1:]
    address = urlsplit(origin)
    assert address.scheme == "https" and address.hostname == "127.0.0.1" and address.port
    screenshots = screenshot_dir()
    assets = ["/" + path for path in paths]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for label, viewport in VIEWPORTS.items():
                verify_flow(browser, origin, assets, screenshots, label, viewport)
            verify_throttle(browser, origin)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
