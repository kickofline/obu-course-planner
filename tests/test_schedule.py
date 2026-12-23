from html import escape
from urllib.parse import parse_qs

import httpx
import pytest

from obu_course_planner import schedule as mod

HEADERS = ["", "Seq", "Dept", "Course", "Title", "Max", "Enrolled", "Pet", "T-Slot", "Term", "Days", "Time", "Room", "Instructor"]
CHOICES = {
    "SEM_filt": ["126", "227"], "MLLOC_filt": ["RES", ""],
    "CLSCHL_filt": [" ", "I"], "MLMOD_filt": ["", "A"],
    "CourseLevel_filt": ["", "3"], "CourseHours_filt": ["", "30"],
}
DATALISTS = {
    "CLDPCR_filt": [("CYBR", "CYBR - Cybersecurity"), ("CHAP", "CHAP - Chapel")],
    "CLTIME_filt": [("G", "G - 11:00 MWF")],
}
TEXT_INPUTS = ("CLSEQ_filt", "CLCRS_filt", "CLTLE_filt", "CLROOM_filt", "CLINST_filt")
LABELS: dict[str, str] = {}


def course(seq, dept="CYBR", enrolled="2", capacity="16", number="3023.0", slot="G", days="MWF", time="11:00 - 11:50", note_star=False):
    star = ' <image src="/icons2/Full_Star_Yellow16.png" alt="Note Included" title="Note Included">' if note_star else ""
    return (
        '<div class="cs-row">'
        '<div class="cs-actions"></div>'
        f"<div>{escape(str(seq))}</div>"
        f"<div>{escape(dept)}</div>"
        f"<div>{escape(number)}</div>"
        f'<div class="cs-title">FORENSICS{star}</div>'
        f'<div class="cs-num">{escape(capacity)}</div>'
        f'<div class="cs-seats" title="{escape(enrolled)} of {escape(capacity)} seats filled">'
        f'<span class="cs-seat-count">{escape(enrolled)}</span>'
        '<span class="cs-bar"><span style="width: 12%;"></span></span></div>'
        '<div class="cs-num"></div>'
        f"<div>{escape(slot)}</div>"
        "<div>Spring Semester</div>"
        f"<div>{escape(days)}</div>"
        f'<div class="cs-nowrap">{escape(time)}</div>'
        "<div>JSC343</div>"
        "<div>Anderson, Scott</div>"
        "</div>"
    )


def school(name):
    return (
        '<div class="cs-school">'
        f'<span class="cs-school-name">{escape(name)}</span>'
        '<span class="cs-school-staff">Dean: X</span>'
        '<span class="cs-school-staff">Administrative Assistant: Y</span>'
        "</div>"
        '<div class="cs-dept">Department</div>'
    )


def pagination(current: int, total: int, next_number: int | None = None) -> str:
    if total <= 1:
        return ""
    nxt = current + 1 if next_number is None else next_number
    next_html = (
        f'<a href="CLASSSCHED.php?fromfile=PUBLICFRAME&amp;page={nxt}" title="Next page">&rsaquo;</a>'
        f'<a href="CLASSSCHED.php?fromfile=PUBLICFRAME&amp;page={total}" title="Last page">&raquo;</a>'
        if current < total
        else '<span class="pg-disabled">&rsaquo;</span><span class="pg-disabled">&raquo;</span>'
    )
    return (
        '<div class="pagination">'
        f'<span class="pg-current">{current}</span>'
        f"{next_html}"
        f'<span class="pg-info">Page {current} of {total}</span>'
        "</div>"
    )


def page(fields=None, rows="", count=0, next_number=2, page_number=1, total_pages=None, heading="Patterson School of Natural Sciences"):
    fields = fields or {}
    if total_pages is None:
        total_pages = 2 if count == 100 or page_number > 1 else 1
    selects = "".join(
        f'<select name="{name}">' + "".join(
            f'<option value="{value}" {"selected" if value.strip() == fields.get(name, choices[0]).strip() else ""}>{LABELS.get(value, value)}</option>'
            for value in choices
        ) + "</select>" for name, choices in CHOICES.items()
    )
    datalists = "".join(
        f'<input type="text" name="{name}" list="{name}-list" value="{escape(fields.get(name, ""))}">'
        f'<datalist id="{name}-list">'
        + "".join(f'<option value="{escape(val)}">{escape(lbl)}</option>' for val, lbl in items)
        + "</datalist>"
        for name, items in DATALISTS.items()
    )
    text_inputs = "".join(
        f'<input type="text" name="{name}" value="{escape(fields.get(name, ""))}">'
        for name in TEXT_INPUTS
    )
    pager = pagination(page_number, total_pages, next_number if page_number < total_pages else None)
    head = '<div class="cs-row cs-head">' + "".join(
        f'<div><a href="CLASSSCHED.php?ordby=X">{escape(h)}</a></div>' if h else "<div></div>"
        for h in HEADERS
    ) + "</div>"
    return (
        '<form class="cf-panel text-xs" action="CLASSSCHED.php" method="POST">'
        '<input type="hidden" name="task" value="filter">'
        f'<input type="hidden" name="oldSEM" value="{escape(fields.get("SEM_filt", "126"))}">'
        f'<input type="hidden" name="oldSchool" value="">'
        '<input type="hidden" name="fromfile" value="PUBLICFRAME">'
        f"{selects}{datalists}{text_inputs}</form>"
        f'<div id="listtopcontrol">{pager}<span class="cs-enroll-count" id="cs-enroll-count-top"></span></div>'
        f'<div class="cs-list text-xs">{head}'
        + (school(heading) if heading and rows else "") + rows + "</div>"
        f'<div id="listbottomcontrol">{pager}</div>'
    )


class FakeSession:
    """In-memory upstream for parser/capture tests; native HTTP pacing has Rust tests."""

    def __init__(self, handler):
        self._http = httpx.Client(transport=httpx.MockTransport(handler))
        self.requests = 0

    def request(self, method, url, **kwargs):
        self.requests += 1
        response = self._http.request(method, url, **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"OBU schedule request failed (HTTP {response.status_code})")
        return response.text

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._http.close()


def client_for(handler):
    return mod.ScheduleClient(FakeSession(handler))


def test_the_last_marked_semester_wins_like_in_a_browser():
    html = page({"SEM_filt": "227"})
    marked = html.replace('<option value="126"', '<option value="126" selected', 1)
    assert marked != html
    _, selected, options = mod.parse_form(marked)
    assert selected["SEM_filt"] == "227"
    assert [o["value"] for o in options["semester"] if o["selected"]] == ["227"]


def test_school_heading_and_derived_hours_carry_across_pages():
    second = page(rows=course(2, number="1000.5"), count=1, page_number=2, total_pages=2, heading=None)
    source = client_for(lambda request: httpx.Response(200, text=second))
    soup, selected, options = mod.parse_form(page(rows=course(1, note_star=True), count=100, page_number=1, total_pages=2))
    rows, pages = source.collect(soup, selected)
    assert pages == 2 and source.requests == 1
    assert [(r["school"], r["credit_hours"], r["title"]) for r in rows] == [
        ("Patterson School of Natural Sciences", 3.0, "FORENSICS"),
        ("Patterson School of Natural Sciences", 0.5, "FORENSICS"),
    ]
    assert [o["value"] for o in options["department"]] == ["", "CYBR", "CHAP"]
    assert [o["value"] for o in options["time_slot"]] == ["", "G"]


def test_full_and_zero_capacity_sections_are_kept_with_computed_seats():
    soup, selected, _ = mod.parse_form(page(rows=course(1, enrolled="2") + course(2, enrolled="19") + course(3, enrolled="0", capacity="0"), count=3))
    rows, _ = client_for(lambda request: httpx.Response(500)).collect(soup, selected)
    assert [r["seats_available"] for r in rows] == [14, 0, 0]


def test_select_clears_stale_filters_and_requires_retained_semester():
    seen = {}
    def handler(request):
        seen.update({k: v[0] for k, v in parse_qs(request.content.decode(), keep_blank_values=True).items()})
        return httpx.Response(200, text=page(seen, course(1), count=1))
    _, form, _ = mod.parse_form(page({"CLDPCR_filt": "CYBR", "CLCRS_filt": "3023", "CLTLE_filt": "FOR"}))
    _, selected, _ = client_for(handler).select(form, "227", "RES")
    assert selected["SEM_filt"] == "227" and seen["CLDPCR_filt"] == "" and seen["CLCRS_filt"] == "" and seen["CLTLE_filt"] == ""
    ignored = client_for(lambda request: httpx.Response(200, text=page(rows=course(1), count=1)))
    with pytest.raises(RuntimeError, match="did not retain"):
        ignored.select(form, "227", "RES")


def test_notes_attach_and_unknown_petitions_stay_unknown():
    rows = []
    soup, _, _ = mod.parse_form(page(rows=course(993), count=1))
    _, current = mod.parse_rows(soup, rows)
    note = '<div class="cs-note"> - Permission&nbsp;required</div><div class="cs-note">Lab fee $25</div>'
    mod.parse_rows(mod.parse_form(page(rows=note, heading=None))[0], rows, current)
    assert rows[0]["notes"] == ["Permission required", "Lab fee $25"] and rows[0]["petitions"] is None


def test_row_without_school_heading_is_error_not_guess():
    with pytest.raises(RuntimeError, match="school heading"):
        mod.parse_rows(mod.parse_form(page(rows=course(1), heading=None))[0], [])


@pytest.mark.parametrize("number,hours", [("3023.0", 3.0), ("1000.5", 0.5), ("4990.0", 0.0), (".0", None)])
def test_credit_hours_from_course_number(number, hours):
    assert mod.credit_hours(number) == hours


def test_repeated_or_mixed_pages_are_errors_not_partial_success():
    soup, selected, _ = mod.parse_form(page(rows=course(1), count=100, page_number=1, total_pages=2))
    with pytest.raises(RuntimeError, match="repeated a course"):
        client_for(lambda request: httpx.Response(200, text=page(rows=course(1), count=1, page_number=2, total_pages=2))).collect(soup, selected)
    with pytest.raises(RuntimeError, match="lost the selected filters"):
        client_for(lambda request: httpx.Response(200, text=page({"SEM_filt": "227"}, course(2), count=1, page_number=2, total_pages=2))).collect(soup, selected)


def test_pagination_anomalies_fail_closed():
    single = mod.parse_form(page(rows=course(1), count=1))[0]
    assert mod.next_page(single, 1) is None
    with pytest.raises(RuntimeError, match="pagination"):
        mod.next_page(single, 2)
    # Renamed pagination links inside controls or elsewhere on the page must not look like a single page.
    renamed = mod.parse_form(page(rows=course(1), count=1).replace(
        '<div id="listbottomcontrol"></div>',
        '<div id="listbottomcontrol"><a href="CLASSSCHED.php?page=2">Next</a></div>',
    ))[0]
    with pytest.raises(RuntimeError, match="pagination"):
        mod.next_page(renamed, 1)
    # Truncated response missing #listbottomcontrol must fail rather than return partial results.
    truncated = mod.parse_form(page(rows=course(1), count=1).replace('<div id="listbottomcontrol"></div>', ""))[0]
    with pytest.raises(RuntimeError, match="pagination"):
        mod.next_page(truncated, 1)
    # Wrong next-page link target must fail.
    bad_next = mod.parse_form(page(rows=course(1), count=100, page_number=1, total_pages=3, next_number=3))[0]
    with pytest.raises(RuntimeError, match="unexpected next page"):
        mod.next_page(bad_next, 1)


def test_blocked_or_unknown_layout_fails_instead_of_claiming_no_classes():
    with pytest.raises(RuntimeError, match="HTTP 403"):
        client_for(lambda request: httpx.Response(403)).open()
    with pytest.raises(RuntimeError, match="public schedule form"):
        mod.parse_form("<h1>Maintenance</h1>")
    with pytest.raises(RuntimeError, match="Unrecognized OBU schedule row"):
        mod.parse_rows(mod.parse_form(page(rows='<div class="cs-unknown">Surprise</div>', count=1))[0], [])
