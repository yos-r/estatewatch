#!/usr/bin/env python3
"""Animate the live dashboard in an isolated browser and encode an MP4."""
import argparse
import math
import shlex
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUTPUT = ROOT / "var/dashboard-demo/estatewatch.mp4"
WIDTH, HEIGHT = 1600, 900
CHAPTERS = 9


class Tour:
    def __init__(self, page: Page, pace: float):
        self.page = page
        self.pace = pace
        self.chapter = 0

    def wait(self, seconds: float):
        self.page.wait_for_timeout(seconds * self.pace * 1000)

    def heading(self, name: str):
        return self.page.get_by_role("heading", name=name, exact=True)

    def ready(self, heading: str, panel: str):
        self.heading(heading).wait_for()
        self.heading(panel).wait_for()
        self.page.locator("main .notice-error").first.wait_for(state="hidden")
        self.page.get_by_text("Loading operational data…", exact=True).first.wait_for(state="hidden")

    def cover(self, title: str, summary: str):
        self.page.evaluate("""([title, summary]) => {
            const root = document.querySelector('#estatewatch-tour').shadowRoot;
            root.querySelector('.cover h1').textContent = title;
            root.querySelector('.cover p').textContent = summary;
            root.querySelector('.cover').classList.remove('off');
        }""", [title, summary])

    def caption(self, title: str, summary: str):
        self.page.evaluate("""([chapter, count, title, summary]) => {
            const root = document.querySelector('#estatewatch-tour').shadowRoot;
            root.querySelector('.cover').classList.add('off');
            const caption = root.querySelector('.caption');
            caption.querySelector('.eyebrow').textContent = `EstateWatch / ${chapter} of ${count}`;
            caption.querySelector('.module').textContent = title;
            caption.querySelector('.summary').textContent = summary;
            caption.querySelector('.progress').style.width = `${100 * chapter / count}%`;
            caption.classList.remove('flash');
            void caption.offsetWidth;
            caption.classList.add('flash');
        }""", [self.chapter, CHAPTERS, title, summary])

    def move_to(self, locator):
        locator.wait_for()
        locator.evaluate("""element => {
            const rect = element.getBoundingClientRect();
            if (rect.top < 80 || rect.bottom > window.innerHeight - 160) {
                window.scrollTo({top: window.scrollY + rect.top - window.innerHeight * .30, behavior: 'smooth'});
            }
        }""")
        self.wait(0.5)
        x, y = locator.evaluate("""element => {
            const rect = element.getBoundingClientRect();
            return [Math.min(innerWidth - 18, rect.left + Math.min(rect.width / 2, 105)),
                    Math.max(14, Math.min(innerHeight - 14, rect.top + rect.height / 2))];
        }""")
        self.page.evaluate("""([x, y]) => {
            const dot = document.querySelector('#estatewatch-tour').shadowRoot.querySelector('.pointer');
            dot.style.left = `${x}px`;
            dot.style.top = `${y}px`;
        }""", [x, y])
        self.page.mouse.move(x, y, steps=12)
        self.wait(0.36)

    def click(self, locator):
        self.move_to(locator)
        self.page.evaluate("""() => {
            const dot = document.querySelector('#estatewatch-tour').shadowRoot.querySelector('.pointer');
            dot.classList.remove('tap');
            void dot.offsetWidth;
            dot.classList.add('tap');
        }""")
        locator.click()

    def navigate(self, name: str):
        self.click(self.page.get_by_role("navigation").get_by_role("link", name=name, exact=True))
        self.heading(name).wait_for()

    def chapter_start(self, name: str, summary: str):
        self.chapter += 1
        print(f"{self.chapter}/{CHAPTERS} {name}", flush=True)
        self.caption(name, summary)

    def point_to(self, name: str, hold: float = 2.0):
        self.move_to(self.heading(name))
        self.wait(hold)


def walkthrough(tour: Tour):
    page = tour.page
    tour.ready("Overview", "Source health")
    tour.cover("EstateWatch Operations", "Follow a listing from collection and queue execution to its stored record and diagnostics.")
    tour.wait(3.0)

    tour.chapter_start("Overview", "Compare new and updated listings, collection activity and run outcomes over a chosen time range.")
    time_range = page.get_by_label("Global time range")
    tour.move_to(time_range)
    time_range.select_option("24")
    tour.ready("Overview", "Collection activity")
    tour.point_to("Collection activity")
    tour.caption("Source health", "Check each source’s latest result, recent runtimes and last successful collection.")
    tour.point_to("Source health", 2.2)

    tour.navigate("Sources")
    tour.ready("Sources", "Source registry")
    tour.chapter_start("Source management", "Review the source scope, worker technology and verified collection strategy.")
    tour.point_to("Source registry", 1.1)
    tour.caption("Bounded collection", "A manual run publishes a bounded command to RabbitMQ for the appropriate worker.")
    tour.point_to("Bounded collection", 1.0)
    pool = page.get_by_role("combobox", name="Proxy pool", exact=True)
    eligible_pools = pool.locator("option:not([disabled])").evaluate_all(
        "options => options.map(option => option.value).filter(Boolean)"
    )
    if eligible_pools:
        pool.select_option(eligible_pools[0])
        fault = page.get_by_role("combobox", name="Toxiproxy fault", exact=True)
        fault.wait_for(state="visible")
        if page.locator("option[value=latency]:not([disabled])").count():
            fault.select_option("latency")
        tour.caption("Manual fault injection", "Pair a proxy pool with an optional latency, bandwidth, or connection reset preset.")
        tour.move_to(pool)
        tour.wait(0.6)
        tour.move_to(fault)
        tour.wait(2.0)

    tour.navigate("Listings")
    tour.ready("Listings", "Collected listings")
    tour.chapter_start("Listing explorer", "Search the stored inventory and export the filtered records as CSV or JSON.")
    listing = page.locator(".listing-name").first
    if listing.count():
        source = listing.locator("xpath=ancestor::tr/td[2]").inner_text().strip()
        sources = page.get_by_label("Source", exact=True)
        tour.move_to(sources)
        sources.select_option(label=source)
        tour.click(page.get_by_role("button", name="Apply filters", exact=True))
        tour.ready("Listings", "Collected listings")
        tour.wait(1.4)
        tour.click(listing)
        tour.heading("Historical snapshots").wait_for()
        tour.caption("Historical listing detail", "Inspect source images, normalized fields, price observations and stored snapshots.")
        tour.point_to("Images", 2.5)
        tour.point_to("Historical snapshots", 1.8)
        tour.click(page.get_by_text("Expand canonical JSON", exact=True))
        tour.move_to(page.locator(".json").last)
        tour.wait(1.3)
    else:
        tour.point_to("Collected listings", 2.3)

    tour.navigate("Jobs")
    tour.ready("Jobs", "Job history")
    page.get_by_label("Global time range").select_option("0")
    tour.ready("Jobs", "Job history")
    tour.chapter_start("Job history", "Compare publication, execution state, queue wait and retry timing.")
    rows = page.get_by_role("table").first.locator("tbody tr")
    row = rows.filter(has_text="dead lettered").first
    if not row.count():
        row = rows.first
    if row.count():
        tour.click(row.get_by_role("link").first)
        tour.heading("Job details").wait_for()
        page.get_by_text("Execution state", exact=True).wait_for()
        tour.caption("Attempts and replay", "Open a job to inspect its execution attempts and see whether a verified fix can be replayed.")
        tour.point_to("Job details", 1.5)
        details = page.get_by_text("Run details", exact=True).first
        if details.count():
            tour.click(details)
            tour.wait(2.0)

    tour.navigate("Scheduler")
    tour.ready("Scheduler", "Source schedules")
    tour.chapter_start("Scheduler", "See cron expressions, next configured slots and previous execution timestamps.")
    schedule = page.get_by_role("table").first.locator("tbody").get_by_role("link").first
    tour.wait(1.5)
    if schedule.count():
        delegate = schedule.inner_text().strip()
        tour.click(schedule)
        tour.caption("Schedule controls", "Review the schedule, timezone and collection limits for an individual source.")
        tour.point_to(f"Edit {delegate} schedule", 2.1)

    tour.navigate("Workers & queues")
    tour.ready("Workers & queues", "RabbitMQ management")
    tour.chapter_start("Workers and queues", "Inspect PHP and Python consumer subscriptions, ready work and unacknowledged messages.")
    tour.point_to("Worker queues", 2.0)
    tour.caption("Retry and dead-letter queues", "Watch broker message depth alongside the execution history in MySQL.")
    tour.point_to("Dead-letter queues", 2.0)

    tour.navigate("Proxies")
    tour.ready("Proxies", "Local proxy routes")
    tour.chapter_start("Local proxy routes", "Inspect route health, authentication and measured latency from playground connectivity checks.")
    tour.point_to("Local proxy routes", 2.8)

    tour.navigate("Logs")
    tour.ready("Logs", "Persisted execution events")
    tour.chapter_start("Execution diagnostics", "Filter stored execution events by severity, source, job or correlation ID.")
    severity = page.locator('select[name="severity"]')
    tour.move_to(severity)
    severity.select_option("error")
    tour.click(page.get_by_role("button", name="Apply filters", exact=True))
    tour.ready("Logs", "Persisted execution events")
    details = page.get_by_role("button", name="JSON", exact=False).first
    if details.count():
        tour.click(details)
        tour.move_to(page.locator(".json").first)
    tour.wait(2.7)

    tour.navigate("Data quality")
    tour.ready("Data quality", "Field completeness")
    tour.chapter_start("Data quality", "Compare rejected records, abnormal runs, price changes and missing fields across sources.")
    tour.point_to("Collection quality", 1.6)
    tour.point_to("Field completeness", 2.6)

    tour.navigate("Overview")
    tour.ready("Overview", "Source health")
    tour.cover("From queue to listing", "Collection, execution and data quality in one operations console.")
    tour.wait(3.0)


def record(origin: str, work: Path, pace: float):
    overlay = Path(__file__).with_name("overlay.html").read_text(encoding="utf-8")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            record_video_dir=work,
            record_video_size={"width": WIDTH, "height": HEIGHT},
            reduced_motion="reduce",
            service_workers="block",
        )

        def read_only(route):
            request = route.request
            url = urlsplit(request.url)
            same_origin = f"{url.scheme}://{url.netloc}" == origin
            if request.method in {"GET", "HEAD"} and (same_origin or request.resource_type == "image"):
                route.continue_()
            else:
                route.abort()

        context.route("**/*", read_only)
        page = context.new_page()
        page.set_default_timeout(8000)
        try:
            page.goto(origin, wait_until="domcontentloaded")
            page.evaluate("""template => {
                const overlay = document.createElement('div');
                overlay.id = 'estatewatch-tour';
                overlay.setAttribute('aria-hidden', 'true');
                overlay.attachShadow({mode: 'open'}).innerHTML = template;
                const cover = overlay.shadowRoot.querySelector('.cover');
                cover.querySelector('h1').textContent = 'EstateWatch Operations';
                cover.querySelector('p').textContent = 'Collection, execution and data quality';
                document.body.append(overlay);
            }""", overlay)
            walkthrough(Tour(page, pace))
        finally:
            context.close()
            browser.close()
        return page.video.path()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8088", help="local dashboard origin")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="output MP4")
    parser.add_argument("--pace", type=float, default=1, help="scene timing multiplier from 0.25 to 3")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing output")
    args = parser.parse_args()
    url = urlsplit(args.url)
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost"}
            or url.path not in {"", "/"} or url.username or url.password or url.query or url.fragment):
        parser.error("--url must be the dashboard's local HTTP origin")
    if not math.isfinite(args.pace) or not 0.25 <= args.pace <= 3:
        parser.error("--pace must be between 0.25 and 3")
    output = args.output.expanduser().resolve()
    if output.suffix.lower() != ".mp4":
        parser.error("--output must end with .mp4")
    if output.exists() and not args.overwrite:
        parser.error(f"{output} exists. Pass --overwrite or choose another file.")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        parser.error("FFmpeg is required on PATH")
    output.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=".estatewatch-record-", dir=output.parent) as temp:
        work = Path(temp)
        video = record(f"{url.scheme}://{url.netloc}", work, args.pace)
        rendered = work / "render.mp4"
        subprocess.run([
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", video,
            "-an", "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", rendered,
        ], check=True)
        rendered.replace(output)

    print(f"Saved {shlex.quote(str(output))}")


if __name__ == "__main__":
    main()
