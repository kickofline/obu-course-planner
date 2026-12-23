"""Read-only client for OBU's public schedule form, used only by the snapshot refresher."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from .cfsolve_transport import CfsolveSession

SOURCE_URL = "https://info.obu.edu/info/p3/CLASSSCHED.php"
FRAME_URL = SOURCE_URL + "?fromfile=PublicFrame&pubiframe=Y"
# Every selector and filter input on the source form; all must be submitted (blank) to get an unfiltered listing.
SELECTS = {
    "semester": "SEM_filt", "school": "CLSCHL_filt",
    "campus": "MLLOC_filt", "term": "MLMOD_filt",
    "course_level": "CourseLevel_filt", "course_hours": "CourseHours_filt",
}
DATALIST_FILTERS = {
    "department": "CLDPCR_filt", "time_slot": "CLTIME_filt",
}
TEXT_FILTERS = ("CLSEQ_filt", "CLCRS_filt", "CLTLE_filt", "CLROOM_filt", "CLINST_filt")
ALL_FILTERS = (*SELECTS.values(), *DATALIST_FILTERS.values(), *TEXT_FILTERS)
EXPECTED_COLUMNS = ["", "Seq", "Dept", "Course", "Title", "Max", "Enrolled", "Pet", "T-Slot", "Term", "Days", "Time", "Room", "Instructor"]


def text(node: Any) -> str:
    return " ".join(node.get_text(" ", strip=True).split())


def parse_form(html: str) -> tuple[BeautifulSoup, dict, dict]:
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find("form", action="CLASSSCHED.php")
    if form is None or soup.select_one("div.cs-list") is None:
        raise RuntimeError("OBU did not return the public schedule form; its format or availability may have changed.")
    payload = {n["name"]: n.get("value", "") for n in form.select("input[name]")}
    options = {}
    for key, name in SELECTS.items():
        select = form.find("select", attrs={"name": name})
        if select is None:
            raise RuntimeError(f"OBU schedule is missing the {key} selector.")
        choices = select.find_all("option")
        # OBU can mark both its default and the submitted semester; like a browser, the last one wins.
        marked = select.select("option[selected]")
        selected = marked[-1] if marked else (choices[0] if choices else None)
        if selected is None:
            raise RuntimeError(f"OBU schedule has no {key} choices.")
        payload[name] = selected.get("value", "")
        options[key] = [
            {"value": o.get("value", "").strip(), "label": text(o), "selected": o is selected}
            for o in choices
        ]
    for key, name in DATALIST_FILTERS.items():
        field = form.find("input", attrs={"name": name})
        if field is None:
            raise RuntimeError(f"OBU schedule is missing the {key} filter.")
        list_id = field.get("list")
        datalist = form.find("datalist", id=list_id) if list_id else None
        if datalist is None:
            raise RuntimeError(f"OBU schedule is missing the {key} choices.")
        current = field.get("value", "").strip()
        payload[name] = field.get("value", "")
        options[key] = [{"value": "", "label": "", "selected": not current}] + [
            {"value": value, "label": text(o) or value, "selected": value == current}
            for o in datalist.find_all("option")
            if (value := o.get("value", "").strip())
        ]
    return soup, payload, options


def choose(options: dict, key: str, value: str) -> str:
    value = value.strip()
    for option in options[key]:
        if value.casefold() in (option["value"].casefold(), option["label"].casefold()):
            return option["value"]
    raise ValueError(f"Unknown {key} {value!r}. Use get_schedule_options for the values available in this semester/campus.")


def number(value: str, field: str) -> int | None:
    if not value:
        return None
    if not re.fullmatch(r"-?\d[\d,]*", value):
        raise RuntimeError(f"Unrecognized OBU {field} value: {value!r}; refusing to infer availability.")
    return int(value.replace(",", ""))


def credit_hours(course: str) -> float | None:
    """OBU course numbers end in their credit hours; a .5 suffix adds a half hour (1000.5 -> 0.5)."""
    match = re.fullmatch(r"\d{3}(\d)\.(\d)", course)
    return int(match[1]) + int(match[2]) / 10 if match else None


def parse_rows(soup: BeautifulSoup, courses: list[dict], school: str | None = None) -> tuple[int, str | None]:
    """Append records and attach continuation notes, including across page boundaries.

    Schools appear as .cs-school group headings; the current one carries over to the next page.
    """
    listing = soup.select_one("div.cs-list")
    if listing is None:
        raise RuntimeError("OBU schedule listing is missing; its format or availability may have changed.")
    children = listing.find_all(recursive=False)
    head = children[0] if children else None
    if head is None or not {"cs-row", "cs-head"} <= set(head.get("class") or []):
        raise RuntimeError("OBU schedule columns changed; refusing to return mislabelled courses.")
    if [text(h) for h in head.find_all("div", recursive=False)] != EXPECTED_COLUMNS:
        raise RuntimeError("OBU schedule columns changed; refusing to return mislabelled courses.")
    count = 0
    for child in children[1:]:
        classes = set(child.get("class") or [])
        if "cs-school" in classes:
            heading = child.select_one(".cs-school-name")
            if heading is None or not text(heading):
                raise RuntimeError("Unrecognized OBU schedule school heading.")
            school = text(heading)
        elif "cs-dept" in classes:
            continue
        elif "cs-row" in classes and "cs-head" not in classes:
            cells = child.find_all("div", recursive=False)
            values = [text(c) for c in cells]
            if len(values) != 14 or not values[1].isdigit() or not values[2]:
                raise RuntimeError("Unrecognized OBU schedule course row.")
            if school is None:
                raise RuntimeError("OBU schedule row has no school heading; refusing to guess its school.")
            capacity, enrolled = number(values[5], "capacity"), number(values[6], "enrollment")
            available = None if capacity is None or enrolled is None else max(0, capacity - enrolled)
            markers = [n.get("title") or n.get("alt") for n in cells[0].select("[title], [alt]")]
            courses.append({
                "sequence": values[1], "department": values[2], "course": values[3],
                "course_code": f"{values[2]} {values[3]}", "title": values[4],
                "credit_hours": credit_hours(values[3]), "school": school,
                "capacity": capacity, "enrolled": enrolled,
                "petitions": number(values[7], "petitions"), "seats_available": available,
                "time_slot": values[8], "term": values[9], "days": values[10],
                "time": values[11], "room": values[12], "instructor": values[13],
                "status": values[0], "status_markers": [m for m in markers if m], "notes": [],
            })
            count += 1
        elif "cs-note" in classes:
            if courses:
                note = text(child).removeprefix("- ")
                if note:
                    courses[-1]["notes"].append(note)
        elif text(child):
            raise RuntimeError("Unrecognized OBU schedule row; refusing to omit possible course information.")
    return count, school


def next_page(soup: BeautifulSoup, current_page: int = 1) -> int | None:
    top, bottom = soup.select_one("#listtopcontrol"), soup.select_one("#listbottomcontrol")
    if top is None or bottom is None:
        raise RuntimeError("OBU pagination format changed; cannot establish whether results are complete.")
    pager = top.select_one(".pagination") or bottom.select_one(".pagination")
    if pager is None:
        if (current_page > 1 or top.find("a") is not None or bottom.find("a") is not None
                or soup.find("a", href=re.compile(r"(?:^|[?&])page=\d+")) is not None):
            raise RuntimeError("OBU pagination format changed; cannot establish whether results are complete.")
        return None
    info = pager.select_one(".pg-info")
    match = re.fullmatch(r"Page\s+(\d+)\s+of\s+(\d+)", text(info)) if info is not None else None
    if match is None:
        raise RuntimeError("OBU pagination format changed; cannot establish whether results are complete.")
    page, total = int(match[1]), int(match[2])
    current = pager.select_one(".pg-current")
    if page != current_page or total < 1 or page > total or (current is not None and text(current) != str(page)):
        raise RuntimeError("OBU pagination state is inconsistent; cannot establish whether results are complete.")
    next_link = pager.find("a", title="Next page")
    if page == total:
        if next_link is not None:
            raise RuntimeError("OBU pagination format changed; final page still links to a next page.")
        return None
    if next_link is None or not next_link.get("href"):
        raise RuntimeError("OBU pagination format changed; missing next page link.")
    qs = parse_qs(urlparse(next_link["href"]).query)
    if qs.get("page") != [str(page + 1)]:
        raise RuntimeError("OBU pagination format changed; unexpected next page target.")
    return page + 1


def _filters_match(selected: dict, expected: dict) -> bool:
    return all(selected.get(name, "").strip() == expected.get(name, "").strip() for name in ALL_FILTERS)


class ScheduleClient:
    """Read listing pages in one persistent, network-paced native session."""

    def __init__(self, client: CfsolveSession) -> None:
        self._client = client
        self.requests = 0

    def request(self, method: str, url: str, **kwargs: Any) -> str:
        self.requests += 1
        return self._client.request(method, url, **kwargs)

    def open(self) -> tuple[BeautifulSoup, dict, dict]:
        return parse_form(self.request("GET", FRAME_URL))

    def select(self, form: dict, semester: str, campus: str) -> tuple[BeautifulSoup, dict, dict]:
        """Unfiltered listing for one semester/program, built on the latest returned form."""
        payload = dict(form)
        for name in ALL_FILTERS:
            payload[name] = ""
        payload.update(task="filter", SEM_filt=semester, MLLOC_filt=campus)
        soup, selected, options = parse_form(self.request("POST", SOURCE_URL, data=payload))
        if not _filters_match(selected, payload):
            raise RuntimeError(f"OBU did not retain semester {semester}/program {campus or 'all'}; snapshot not replaced.")
        return soup, selected, options

    def collect(self, soup: BeautifulSoup, selected: dict) -> tuple[list[dict], int]:
        """Every page of the current selection, failing rather than returning partial or mixed data."""
        courses: list[dict] = []
        identities = set()
        visited = {1}
        current_page = 1
        school = None
        while True:
            start = len(courses)
            _, school = parse_rows(soup, courses, school)
            for course in courses[start:]:
                identity = (course["sequence"], course["department"], course["course"])
                if identity in identities:
                    raise RuntimeError("OBU repeated a course across pages; results may have changed during retrieval.")
                identities.add(identity)
            page = next_page(soup, current_page)
            if page is None:
                return courses, len(visited)
            if page in visited or len(visited) >= 50:
                raise RuntimeError("OBU pagination did not terminate within 50 pages; no partial results returned.")
            visited.add(page)
            current_page = page
            soup, page_selected, _ = parse_form(self.request("GET", SOURCE_URL, params={"page": page, "fromfile": "PUBLICFRAME"}))
            if not _filters_match(page_selected, selected):
                raise RuntimeError("OBU lost the selected filters during pagination; no mixed results returned.")
