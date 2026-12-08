import json
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright
from playwright.sync_api import Error as PlaywrightError

# ================= CONFIGURATION =================

BASE = Path(__file__).resolve().parent
ROOT = BASE / "transcripts"
PROFILE = BASE / "browser_profile"

ROOT.mkdir(exist_ok=True)

LEGACY_COURSE_URL_FILE = BASE / "legacy_course_url.txt"

PANEL = "#transcriptTabPane .event-tab-list"
CAPTIONS = PANEL + " .index-event"

MAX_ATTEMPTS = 3

# ================= UTILITIES =================

def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    return name.strip(" .")[:120] or "Untitled"


def read_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8-sig"))
    return default


def save_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )
    temporary.replace(path)


def get_id(url):
    return parse_qs(urlparse(url).query).get("id", [""])[0]


def classify(title):
    if "tutorial" in title.lower():
        return "Tutorials"
    if "_LT" in title.upper() or "lecture" in title.lower():
        return "Lectures"
    return "Unclassified"


def open_page(page, url):
    try:
        page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=60000
        )
    except PlaywrightError:
        # SSO redirects may interrupt navigation.
        page.wait_for_timeout(2000)


# ================= RECORDING DISCOVERY =================

def discover_recordings(page):

    show_all = page.get_by_text(
        re.compile(r"^\s*\[?\s*Show all\s*\]?\s*$", re.I)
    )

    for button in show_all.all():
        if button.is_visible():
            button.click()
            page.wait_for_timeout(2000)
            break

    page.locator(
        "a[href*='panopto.com']"
    ).first.wait_for(state="attached", timeout=30000)

    links = page.evaluate("""
        () => [...document.querySelectorAll("a[href]")]
            .map(a => ({
                title: (
                    a.innerText ||
                    a.textContent ||
                    a.title ||
                    ""
                ).trim(),
                url: a.href
            }))
    """)

    recordings = {}

    for item in links:
        parsed = urlparse(item["url"])

        if parsed.hostname != "taylors.ap.panopto.com":
            continue

        if not parsed.path.lower().endswith("/viewer.aspx"):
            continue

        recording_id = get_id(item["url"])

        if not recording_id:
            continue

        existing = recordings.get(recording_id)

        if not existing or (
            not existing["title"] and item["title"]
        ):
            recordings[recording_id] = item

    return list(recordings.values())


# ================= EXTRACT CAPTIONS =================

def extract_recording(page, recording):

    page.goto(
        recording["url"],
        wait_until="domcontentloaded",
        timeout=60000
    )

    page.get_by_text(
        "Captions", exact=True
    ).first.click(timeout=30000)

    page.locator(CAPTIONS).first.wait_for(
        state="attached",
        timeout=30000
    )

    previous = -1
    stable = 0

    for _ in range(20):
        count = page.locator(CAPTIONS).count()

        if count == previous and count > 0:
            stable += 1
        else:
            stable = 0

        if stable >= 3:
            break

        previous = count
        page.wait_for_timeout(1000)

    if stable < 3:
        raise ValueError("Caption list did not stabilize")

    page.evaluate("""
        document.querySelectorAll("video")
            .forEach(v => v.pause())
    """)

    transcript = page.locator(PANEL).inner_text().strip()
    title = page.title().strip() or recording["title"]

    if not transcript:
        raise ValueError("Empty transcript")

    return title, transcript, count


# ================= MODULE PROCESSING =================

def process_module(context, course_url, legacy_course_id):

    parsed = urlparse(course_url)
    course_id = get_id(course_url)

    if parsed.hostname != "mytimes.taylors.edu.my" or not course_id:
        print("Invalid myTIMeS course URL.")
        return

    course_page = context.new_page()
    open_page(course_page, course_url)

    print("\nComplete Taylor's login if required.")
    print("Ensure the course and Panopto sidebar are visible.")
    input("Press ENTER when the course is fully loaded: ")

    module_name = course_page.title()

    for heading in course_page.locator("h1").all():
        if heading.is_visible():
            text = heading.inner_text().strip()
            if text:
                module_name = text
                break

    # Keep the same folder even if the module title changes.
    existing_folders = sorted(ROOT.glob(f"{course_id} - *"))

    if existing_folders:
        module_folder = existing_folders[0]
    else:
        module_folder = ROOT / (
            f"{course_id} - {safe_name(module_name)}"
        )

    module_folder.mkdir(exist_ok=True)

    for category in ["Lectures", "Tutorials", "Unclassified"]:
        (module_folder / category).mkdir(exist_ok=True)

    recordings = discover_recordings(course_page)

    # Preserve recording links from the earlier single-module extractor.
    if course_id == legacy_course_id:
        old_recordings = read_json(BASE / "recordings.json", [])
        known = {get_id(r["url"]) for r in recordings}

        for recording in old_recordings:
            if get_id(recording["url"]) not in known:
                recordings.append(recording)
                known.add(get_id(recording["url"]))

    if not recordings:
        print("No recordings discovered. Check the Panopto sidebar.")
        course_page.close()
        return

    save_json(module_folder / "recordings.json", recordings)

    save_json(module_folder / "module_info.json", {
        "course_id": course_id,
        "module": module_name,
        "course_url": course_url
    })

    print("\n" + "=" * 60)
    print("MODULE:", module_name)
    print("RECORDINGS FOUND:", len(recordings))
    print("OUTPUT:", module_folder)
    print("=" * 60)

    report_path = module_folder / "extraction_report.json"

    report = {
        get_id(r["url"]): r
        for r in read_json(report_path, [])
    }

    # Migrate successful transcripts for the configured legacy module.
    if course_id == legacy_course_id:
        legacy = read_json(ROOT / "extraction_report.json", [])

        known_ids = {get_id(r["url"]) for r in recordings}

        for entry in legacy:

            recording_id = get_id(entry["url"])

            if recording_id not in known_ids:
                continue

            if entry.get("status") != "success":
                continue

            if recording_id in report:
                continue

            relative_file = entry.get("file")

            if not relative_file:
                continue

            source = ROOT / relative_file
            destination = module_folder / relative_file

            if source.is_file():
                destination.parent.mkdir(
                    parents=True, exist_ok=True
                )

                shutil.copy2(source, destination)
                report[recording_id] = entry

                print("MIGRATED:", destination.name)

    save_json(report_path, list(report.values()))

    def already_downloaded(recording):
        entry = report.get(get_id(recording["url"]), {})
        filename = entry.get("file", "")

        return (
            entry.get("status") == "success"
            and filename
            and (module_folder / filename).is_file()
            and (module_folder / filename).stat().st_size > 0
        )

    pending = [
        r for r in recordings
        if not already_downloaded(r)
    ]

    print("Already downloaded:", len(recordings) - len(pending))
    print("Remaining:", len(pending))

    player = context.new_page()

    # Complete Panopto SSO before automated extraction.
    if pending:
        open_page(player, pending[0]["url"])

        print("\nComplete Panopto login if required.")
        print("Wait until the actual recording player is visible.")
        input("Press ENTER when Panopto is ready: ")

    for index, recording in enumerate(recordings, 1):

        recording_id = get_id(recording["url"])

        print(f"\n[{index}/{len(recordings)}]")

        if already_downloaded(recording):
            print("SKIPPED: Already downloaded")
            continue

        for attempt in range(1, MAX_ATTEMPTS + 1):

            try:
                title, transcript, count = extract_recording(
                    player, recording
                )

                category = classify(title)

                filename = (
                    f"{safe_name(title)}"
                    f"_{recording_id[:8]}.txt"
                )

                relative_path = f"{category}/{filename}"

                content = (
                    f"Module: {module_name}\n"
                    f"Title: {title}\n"
                    f"Source: {recording['url']}\n"
                    f"Caption entries: {count}\n\n"
                    f"{transcript}"
                )

                (module_folder / relative_path).write_text(
                    content, encoding="utf-8"
                )

                report[recording_id] = {
                    "title": title,
                    "url": recording["url"],
                    "category": category,
                    "captions": count,
                    "characters": len(transcript),
                    "status": "success",
                    "file": relative_path
                }

                print("SUCCESS:", title)
                print("Captions:", count)
                print("Characters:", len(transcript))

                break

            except Exception as error:

                # Avoid printing authentication redirect tokens.
                reason = type(error).__name__

                print(
                    f"Attempt {attempt}/{MAX_ATTEMPTS} failed:",
                    reason
                )

                report[recording_id] = {
                    "url": recording["url"],
                    "status": "failed",
                    "error": reason
                }

                if attempt < MAX_ATTEMPTS:
                    host = urlparse(player.url).hostname or ""

                    if (
                        "microsoft" in host
                        or host == "mytimes.taylors.edu.my"
                    ):
                        input(
                            "Complete login, then press ENTER: "
                        )

                    player.wait_for_timeout(3000)

        save_json(report_path, list(report.values()))
        time.sleep(2)

    # Rebuild the consolidated transcript without duplicates.
    combined = []

    for recording in recordings:
        if already_downloaded(recording):
            entry = report[get_id(recording["url"])]
            path = module_folder / entry["file"]

            combined.append(
                path.read_text(encoding="utf-8")
            )

    (module_folder / "All_Transcripts.txt").write_text(
        ("\n\n" + "=" * 80 + "\n\n").join(combined),
        encoding="utf-8"
    )

    success = len(combined)
    failed = len(recordings) - success

    print("\n" + "=" * 60)
    print("MODULE COMPLETE:", module_name)
    print(f"Successful: {success}/{len(recordings)}")
    print(f"Remaining or failed: {failed}")
    print("Saved to:", module_folder)
    print("=" * 60)

    player.close()
    course_page.close()


# ================= MAIN =================

try:
    default_url = LEGACY_COURSE_URL_FILE.read_text(encoding="utf-8-sig").strip()
except FileNotFoundError:
    default_url = ""

legacy_course_id = get_id(default_url)

with sync_playwright() as p:

    context = p.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE),
        headless=False,
        viewport={"width": 1600, "height": 900}
    )

    try:

        while True:

            print("\n" + "=" * 60)
            print("PANOPTO MULTI-MODULE EXTRACTOR V2.0")
            print("=" * 60)
            print("Paste a myTIMeS module URL.")
            if default_url:
                print("Press ENTER for your saved module.")
            print("Type exit to quit.")

            course_url = input("\nCourse URL: ").strip()

            if course_url.lower() == "exit":
                break

            course_url = course_url or default_url
            if not course_url:
                continue

            try:
                process_module(context, course_url, legacy_course_id)
            except Exception as error:
                print("Module processing failed:", type(error).__name__)

            print("\nYou may now extract another module.")

    finally:
        context.close()
