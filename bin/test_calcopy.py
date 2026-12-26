import base64
import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

USER = "fixture-user"
PASSWORD = f"fixture # {uuid.uuid4()}"
AUTH = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
EVENT = {
    "cal": "chores",
    "title": "Tea, time",
    "start": "2027-06-15T10:00:00Z",
    "end": "2027-06-15T10:30:00Z",
}
MOVE = {"newStart": "2027-06-15T11:00:00Z", "newEnd": "2027-06-15T11:30:00Z"}
ICAL = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:fixture
DTSTAMP:20270101T000000Z
SUMMARY:Tea\\,
\t time
DTSTART;TZID="Europe/Berlin":20270615T120000
DTEND;TZID=Europe/Berlin:20270615T123000
DESCRIPTION:keep
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER:-PT15M
DESCRIPTION:reminder
END:VALARM
END:VEVENT
END:VCALENDAR
"""

# Weekly at 12:00 Berlin across the autumn clock change on 2027-10-31, with the 2 November day moved.
SERIES = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:fixture
DTSTAMP:20270101T000000Z
SUMMARY:Tea\\, time
LOCATION:Hall
DTSTART;TZID=Europe/Berlin:20271019T120000
DTEND;TZID=Europe/Berlin:20271019T123000
RRULE:FREQ=WEEKLY;COUNT=6
EXDATE;TZID=Europe/Berlin:20271109T120000,20271116T120000
DESCRIPTION:keep
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER:-PT15M
DESCRIPTION:reminder
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:fixture
RECURRENCE-ID;TZID=Europe/Berlin:20271102T120000
DTSTAMP:20270102T000000Z
SUMMARY:Tea\\, time
LOCATION:Garden
DTSTART;TZID=Europe/Berlin:20271102T150000
DTEND;TZID=Europe/Berlin:20271102T153000
END:VEVENT
END:VCALENDAR
"""
# Original start -> current start and end, as the server expands SERIES.
SLOTS = {
    "20271019T100000Z": ("20271019T100000Z", "20271019T103000Z"),
    "20271026T100000Z": ("20271026T100000Z", "20271026T103000Z"),
    "20271102T110000Z": ("20271102T140000Z", "20271102T143000Z"),
    "20271123T110000Z": ("20271123T110000Z", "20271123T113000Z"),
}
PLAIN = {
    "cal": "chores",
    "title": "Tea, time",
    "instance": "2027-10-26T10:00:00Z",
    "start": "2027-10-26T10:00:00Z",
    "end": "2027-10-26T10:30:00Z",
}
MOVED = PLAIN | {
    "instance": "2027-11-02T11:00:00Z",
    "start": "2027-11-02T14:00:00Z",
    "end": "2027-11-02T14:30:00Z",
}


def expanded(slots, unnamed, start, end):
    events = "".join(
        f"BEGIN:VEVENT\nUID:fixture\n{'' if slot in unnamed else f'RECURRENCE-ID:{slot}'}\nSUMMARY:Tea\\, time\n"
        f"DTSTART:{first}\nDTEND:{last}\nEND:VEVENT\n"
        for slot, (first, last) in slots.items()
        if first < end and last > start
    )
    return f"BEGIN:VCALENDAR\n{events}END:VCALENDAR\n" if events else None


def response(href, props):
    return f"""<response><href>{href}</href><propstat><prop>{props}</prop>
    <status>HTTP/1.1 200 OK</status></propstat></response>"""


class DAV(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def request_dav(self):
        state = self.server
        method = self.command
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        state.requests.append((method, self.path, self.headers, body))
        if self.headers.get("Authorization") != AUTH:
            self.send_error(401, USER + PASSWORD)
            return
        if self.path in state.redirects:
            code, location = state.redirects[self.path]
            self.send_response(code)
            self.send_header("Location", location)
            self.end_headers()
            return
        if method in ("PUT", "DELETE"):
            if state.conflict:
                self.send_error(412, USER + PASSWORD)
                return
            state.events = {self.path: body.decode()} if method == "PUT" else {}
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/":
            result = response("/", "<current-user-principal><href>/me/</href></current-user-principal>")
        elif self.path == "/me/":
            result = response("/me/", "<c:calendar-home-set><href>/home/</href></c:calendar-home-set>")
        elif self.path == "/home/":
            result = response("/home/", "<resourcetype><collection/></resourcetype>")
            for path, name, kind in state.calendars:
                result += response(
                    path,
                    f"""<displayname>{name}</displayname>
                <resourcetype><collection/><c:calendar/></resourcetype>
                <c:supported-calendar-component-set><c:comp name="{kind}"/></c:supported-calendar-component-set>""",
                )
        elif method == "REPORT" and self.path == "/home/tasks/":
            expand = ET.fromstring(body).find(".//{*}expand")
            events = state.events
            if expand is not None and state.slots is not None:
                data = expanded(state.slots, state.unnamed, **expand.attrib)
                events = {path: data for path in events if data}
            etag = state.etag if expand is None else state.expand_etag
            etag = f"<getetag>{etag}</getetag>" if etag else ""
            result = "".join(
                response(path, f"{etag}<c:calendar-data>{escape(data)}</c:calendar-data>")
                for path, data in events.items()
            )
        else:
            self.send_error(400)
            return
        self.send_response(207)
        self.end_headers()
        self.wfile.write(
            f'<multistatus xmlns="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">{result}</multistatus>'.encode()
        )

    do_PROPFIND = do_REPORT = do_PUT = do_DELETE = request_dav


class Calcopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dav = HTTPServer(("127.0.0.1", 0), DAV)
        thread = threading.Thread(target=cls.dav.serve_forever)
        thread.start()
        cls.addClassCleanup(cls.dav.server_close)
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.dav.shutdown)

    def setUp(self):
        self.dav.requests = []
        self.dav.calendars = [
            ("/home/tasks/", "chores", "VEVENT"),
            ("/home/f/", "FaMiLy", "VEVENT"),
            ("/home/t/", "todos", "VTODO"),
        ]
        self.dav.events = {}
        self.dav.redirects = {}
        self.dav.conflict = False
        self.dav.slots = SLOTS
        self.dav.unnamed = ()
        self.dav.etag = self.dav.expand_etag = '"v1"'
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cli = self.root / "bin/calcopy"
        self.cli.parent.mkdir()
        shutil.copy(Path(__file__).with_name("calcopy"), self.cli)
        self.env = {
            "PATH": os.environ["PATH"],
            "ICLOUD_CALDAV_USER": USER,
            "ICLOUD_CALDAV_PASSWORD": PASSWORD,
            "ICLOUD_CALDAV_URL": f"http://127.0.0.1:{self.dav.server_port}/",
        }

    def invoke(self, command, code=0):
        if not isinstance(command, str):
            ops = self.root / "ops.json"
            ops.write_text(json.dumps(command))
            command = str(ops)
        result = subprocess.run(
            [self.cli, command], check=False, env=self.env, timeout=8, text=True, capture_output=True
        )
        output = result.stdout + result.stderr
        for private in (USER, PASSWORD, AUTH, "Traceback"):
            self.assertNotIn(private, output)
        self.assertEqual(result.returncode, code, output)
        return output

    def test_discovery(self):
        out = self.invoke("status")
        self.assertIn("chores", out)
        self.assertNotRegex(out.lower(), "family|todos")
        self.assertEqual(
            [(m, p, h["Depth"]) for m, p, h, _ in self.dav.requests],
            [("PROPFIND", "/", "0"), ("PROPFIND", "/me/", "0"), ("PROPFIND", "/home/", "1")],
        )
        for request, name in zip(
            self.dav.requests, ("current-user-principal", "calendar-home-set", "displayname")
        ):
            self.assertIsNotNone(ET.fromstring(request[3]).find(".//{*}" + name))

    def test_ask_file_and_override(self):
        del self.env["ICLOUD_CALDAV_PASSWORD"]
        (self.root / "secrets.zsh").write_text(
            f"touch {self.root}/ran\nexport ICLOUD_CALDAV_USER=wrong\nexport ICLOUD_CALDAV_PASSWORD='{PASSWORD}' # comment\n"
        )
        out = self.invoke("ask")
        for value in ("secrets.zsh", "ICLOUD_CALDAV_USER", "ICLOUD_CALDAV_PASSWORD", "chores"):
            self.assertIn(value, out)
        self.assertFalse((self.root / "ran").exists())

    def test_missing_and_invalid_credentials(self):
        del self.env["ICLOUD_CALDAV_USER"]
        self.assertIn("STOP", self.invoke("status", 1))
        self.assertFalse(self.dav.requests)
        self.env["ICLOUD_CALDAV_USER"] = "wrong"
        self.assertIn("401", self.invoke("status", 1))

    def test_redirects(self):
        self.dav.redirects = {
            f"/r{i}": (code, f"/r{i + 1}" if i < 3 else "/") for i, code in enumerate((301, 302, 307, 308))
        }
        self.env["ICLOUD_CALDAV_URL"] += "r0"
        self.assertIn("chores", self.invoke("status"))
        self.assertEqual(len(self.dav.requests), 7)
        self.dav.redirects["/r0"] = (302, f"http://localhost:{self.dav.server_port}/")
        self.assertIn("STOP", self.invoke("status", 1))
        self.assertEqual(len(self.dav.requests), 8)

    def test_validate_entire_batch(self):
        first = dict(EVENT, op="create")
        for bad in (
            {"start": "2027-6-15T10:00:00Z"},
            {"end": EVENT["start"]},
            {"op": "bogus"},
            {"op": "move"},
            {"op": "move", "newStart": MOVE["newEnd"], "newEnd": MOVE["newStart"]},
            {"end": "2027-06-15T12:30:00+02:00"},
            {"loc": 42},
            {"instance": EVENT["start"]},
            {"op": "show", "instance": None},
            {"op": "delete", "instance": "2027-06-15"},
        ):
            with self.subTest(bad=bad):
                self.assertIn("ERROR", self.invoke([first, first | bad], 1))
        self.assertIn(
            "STOP the Family calendar is excluded", self.invoke([first, first | {"cal": "FAMILY"}], 1)
        )
        self.assertFalse(self.dav.requests)

    def test_unique_calendar(self):
        op = dict(EVENT, op="create")
        self.dav.calendars.append(("/other/", "chores", "VEVENT"))
        for name, count in (("chores", 2), ("todos", 0)):
            self.assertIn(
                f"STOP expected one iCloud CalDAV calendar named {name}, found {count}",
                self.invoke([op | {"cal": name}], 1),
            )
        self.assertFalse(self.dav.events)

    def test_create_and_duplicate(self):
        op = dict(EVENT, op="create", title="ü" * 50 + ";tea,\\time\nline", loc="Hall; 1, 2")
        out = self.invoke([op, op | {"op": "show"}])
        self.assertIn("created ", out)
        self.assertIn("show ", out)
        report, put, again = self.dav.requests[-3:]
        self.assertEqual([report[0], put[0], again[0]], ["REPORT", "PUT", "REPORT"])
        self.assertEqual(report[2]["Depth"], "1")
        query = ET.fromstring(report[3])
        self.assertTrue(query.tag.endswith("calendar-query"))
        self.assertEqual(
            query.find(".//{*}time-range").attrib, {"start": "20270615T100000Z", "end": "20270615T103000Z"}
        )
        self.assertEqual(put[2]["If-None-Match"], "*")
        self.assertTrue(put[1].startswith("/home/tasks/"))
        self.assertLessEqual(max(map(len, put[3].split(b"\r\n"))), 75)
        data = put[3].decode().replace("\r\n ", "")
        for field in (
            "UID:",
            "DTSTAMP:",
            "DTSTART:20270615T100000Z",
            "DTEND:20270615T103000Z",
            r"\;tea\,\\time\nline",
            r"LOCATION:Hall\; 1\, 2",
        ):
            self.assertIn(field, data)
        self.assertIn("STOP event already exists:", self.invoke([op], 1))
        self.assertEqual(self.dav.requests[-1][0], "REPORT")

    def test_move_delete(self):
        self.dav.events["/home/tasks/a.ics"] = ICAL
        moved = EVENT | {"start": MOVE["newStart"], "end": MOVE["newEnd"]}
        out = self.invoke([dict(EVENT, op="move", **MOVE), dict(moved, op="delete")])
        for label in ("move before ", "move after ", "deleted "):
            self.assertIn(label, out)
        writes = [r for r in self.dav.requests if r[0] in ("PUT", "DELETE")]
        self.assertEqual(
            [(m, p, h["If-Match"]) for m, p, h, _ in writes],
            [(m, "/home/tasks/a.ics", '"v1"') for m in ("PUT", "DELETE")],
        )
        data = writes[0][3].decode()
        self.assertNotIn("20270101T000000Z", data)
        for field in ("DESCRIPTION:keep", "UID:fixture", "TRIGGER:-PT15M", "DTSTART:20270615T110000Z"):
            self.assertIn(field, data)
        self.assertFalse(self.dav.events)
        self.assertIn(
            "STOP expected one match for Tea, time, found 0", self.invoke([dict(moved, op="show")], 1)
        )

    def test_exact_or_ambiguous(self):
        self.dav.events = {
            f"/home/tasks/{i}.ics": data
            for i, data in enumerate(
                [
                    ICAL.replace("Tea", "Coffee"),
                    ICAL.replace("123000", "123001"),
                    ICAL.replace("120000", "120001"),
                    ICAL.replace(';TZID="Europe/Berlin"', ""),
                    ICAL.replace(';TZID="Europe/Berlin":20270615T120000', ";VALUE=DATE:20270615"),
                ]
            )
        }
        op = dict(EVENT, op="delete")
        self.assertIn("found 0", self.invoke([op], 1))
        self.dav.events.update({"/home/tasks/a.ics": ICAL, "/home/tasks/b.ics": ICAL})
        self.assertIn("found 2", self.invoke([op], 1))
        self.assertTrue(all(r[0] in ("PROPFIND", "REPORT") for r in self.dav.requests))

    def test_no_series_or_foreign_resource_write(self):
        for path, data in (
            ("/home/tasks/series.ics", ICAL.replace("UID:", "RRULE:FREQ=DAILY\nUID:")),
            ("/home/f/a.ics", ICAL),
        ):
            self.dav.events = {path: data}
            self.assertIn("STOP", self.invoke([dict(EVENT, op="delete")], 1))
            self.assertEqual(self.dav.requests[-1][0], "REPORT")

    def write_series(self, op, data=SERIES):
        """Run one operation on a series and return its output and the lines it removed and added."""
        self.dav.events = {"/home/tasks/a.ics": data}
        self.dav.requests = []
        out = self.invoke([op])
        [(method, path, headers, body)] = [r for r in self.dav.requests if r[0] in ("PUT", "DELETE")]
        self.assertEqual((method, path, headers["If-Match"]), ("PUT", "/home/tasks/a.ics", '"v1"'))
        new = re.sub(r"DTSTAMP:(?!2027010)\d{8}T\d{6}Z", "DTSTAMP:now", body.decode().replace("\r\n ", ""))
        diff = list(difflib.ndiff(data.splitlines(), new.splitlines()))
        return out, [x[2:] for x in diff if x[0] == "-"], [x[2:] for x in diff if x[0] == "+"]

    def refuse_series(self, op, message, data=SERIES):
        self.dav.events = {"/home/tasks/a.ics": data}
        self.dav.requests = []
        self.assertIn(message, self.invoke([op], 1))
        self.assertFalse([r for r in self.dav.requests if r[0] in ("PUT", "DELETE")])

    def test_series_still_stops_without_instance(self):
        for op in (PLAIN | {"start": "2027-10-19T10:00:00Z", "end": "2027-10-19T10:30:00Z"}, MOVED):
            op = {key: value for key, value in op.items() if key != "instance"}
            for action in ({"op": "delete"}, {"op": "move", **MOVE}):
                self.refuse_series(op | action, "STOP cannot change a series or a multi-event resource")

    def test_move_overridden_day(self):
        op = dict(MOVED, op="move", newStart="2027-11-03T08:00:00Z", newEnd="2027-11-03T09:00:00Z")
        out, removed, added = self.write_series(op)
        self.assertIn("move after iCloud/chores | Tea, time | 2027-11-03T08:00:00Z", out)
        self.assertIn("loc Garden", out)
        self.assertEqual(
            removed,
            [
                "DTSTAMP:20270102T000000Z",
                "DTSTART;TZID=Europe/Berlin:20271102T150000",
                "DTEND;TZID=Europe/Berlin:20271102T153000",
            ],
        )
        self.assertEqual(
            added,
            [
                "DTSTAMP:now",
                "DTSTART;TZID=Europe/Berlin:20271103T090000",
                "DTEND;TZID=Europe/Berlin:20271103T100000",
            ],
        )

    def test_move_plain_day_across_clock_change(self):
        # 10:00Z is 12:00 in summer time; the new day is in winter time, where 11:00Z is 12:00.
        op = dict(PLAIN, op="move", newStart="2027-11-01T11:00:00Z", newEnd="2027-11-01T11:30:00Z")
        out, removed, _ = self.write_series(op)
        self.assertIn("loc Hall", out)
        self.assertEqual(removed, [])
        new = next(iter(self.dav.events.values())).replace("\r\n ", "").replace("\r\n", "\n")
        head, tail = SERIES.split("BEGIN:VEVENT\nUID:fixture\nRECURRENCE-ID")
        self.assertTrue(new.startswith(head))
        self.assertTrue(new.endswith("BEGIN:VEVENT\nUID:fixture\nRECURRENCE-ID" + tail))
        event = new[len(head) : new.index("END:VEVENT\n", len(head)) + len("END:VEVENT\n")]
        self.assertEqual(
            re.sub(r"DTSTAMP:\d+T\d+Z", "DTSTAMP:now", event),
            """BEGIN:VEVENT
RECURRENCE-ID;TZID=Europe/Berlin:20271026T120000
UID:fixture
DTSTAMP:now
SUMMARY:Tea\\, time
LOCATION:Hall
DTSTART;TZID=Europe/Berlin:20271101T120000
DTEND;TZID=Europe/Berlin:20271101T123000
DESCRIPTION:keep
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER:-PT15M
DESCRIPTION:reminder
END:VALARM
END:VEVENT
""",
        )

    def test_delete_day(self):
        out, removed, added = self.write_series(dict(PLAIN, op="delete"))
        self.assertIn("deleted ", out)
        self.assertEqual((removed, added), ([], ["EXDATE;TZID=Europe/Berlin:20271026T120000"]))
        # The original slot is excluded, not the time the day was moved to, wherever the override stands.
        head, series, override, tail = re.split(r"(?=BEGIN:VEVENT|END:VCALENDAR)", SERIES)
        zone = "BEGIN:VTIMEZONE\nTZID:Europe/Berlin\nEND:VTIMEZONE\n"
        excluded = series.replace("DTSTART", "EXDATE;TZID=Europe/Berlin:20271102T120000\nDTSTART")
        for before, after in (
            (series + zone + override, excluded + zone),
            (override + zone + series, zone + excluded),
        ):
            self.write_series(dict(MOVED, op="delete"), head + before + tail)
            [new] = self.dav.events.values()
            self.assertEqual(new.replace("\r\n ", "").replace("\r\n", "\n"), head + after + tail)

    def test_utc_series_keeps_utc(self):
        data = re.sub(r"TART;TZID=Europe/Berlin:20271019T120000", "TART:20271019T100000Z", SERIES)
        _, _, added = self.write_series(dict(PLAIN, op="delete"), data)
        self.assertEqual(added, ["EXDATE:20271026T100000Z"])

    def test_show_day(self):
        self.dav.events = {"/home/tasks/a.ics": SERIES}
        out = self.invoke([dict(PLAIN, op="show"), dict(MOVED, op="show")])
        self.assertIn("2027-10-26T10:00:00Z -> 2027-10-26T10:30:00Z | loc Hall", out)
        self.assertIn("2027-11-02T14:00:00Z -> 2027-11-02T14:30:00Z | loc Garden", out)
        query = ET.fromstring(self.dav.requests[-1][3])
        self.assertEqual(
            query.find(".//{*}calendar-data/{*}expand").attrib,
            {"start": "20271102T140000Z", "end": "20271102T143000Z"},
        )

    def test_refuse_unproven_instance(self):
        for change in (
            {"title": "Coffee"},
            {"start": "2027-10-26T10:15:00Z"},
            {"end": "2027-10-26T10:15:00Z"},
            {"instance": "2027-10-26T11:00:00Z"},
            {"instance": "2027-10-27T10:00:00Z", "start": "2027-10-27T10:00:00Z", "end": "2027-10-27T10:30:00Z"},
            {"instance": "2027-11-09T11:00:00Z", "start": "2027-11-09T11:00:00Z", "end": "2027-11-09T11:30:00Z"},
        ):
            for action in ({"op": "show"}, {"op": "delete"}, {"op": "move", **MOVE}):
                with self.subTest(change=change, action=action["op"]):
                    self.refuse_series(PLAIN | change | action, "found 0")

    def test_refuse_unsafe_series_write(self):
        delete = dict(PLAIN, op="delete")
        excluded = SERIES.replace("20271109T120000,", "20271109T120000,20271026T120000,")
        self.refuse_series(delete, "STOP instance is already excluded", excluded)
        ranged = SERIES.replace("RECURRENCE-ID;", "RECURRENCE-ID;RANGE=THISANDFUTURE;")
        self.refuse_series(dict(MOVED, op="delete"), "STOP cannot isolate the instance", ranged)
        # 01:30Z is the second 02:30 of that night in Berlin.
        late = {"newStart": "2027-10-31T01:30:00Z", "newEnd": "2027-10-31T03:00:00Z"}
        self.refuse_series(dict(PLAIN, op="move", **late), "is ambiguous in Europe/Berlin")
        self.dav.etag = self.dav.expand_etag = None
        self.refuse_series(delete, "STOP server sent no etag")
        self.dav.etag = '"v1"'
        for self.dav.expand_etag in ('"v2"', None):
            self.refuse_series(delete, "STOP the series changed while it was read")
        self.dav.expand_etag = '"v1"'
        self.dav.slots = None
        self.refuse_series(delete, "STOP server did not expand the series")

    def test_refuse_cancelled_day(self):
        cancelled = SERIES.replace("LOCATION:Garden", "STATUS:CANCELLED")
        for action in ({"op": "show"}, {"op": "delete"}, {"op": "move", **MOVE}):
            self.refuse_series(MOVED | action, "STOP instance is cancelled", cancelled)

    def test_first_day_without_recurrence_id(self):
        first = PLAIN | {"instance": "2027-10-19T10:00:00Z", "op": "delete"}
        times = {"start": "2027-10-19T10:00:00Z", "end": "2027-10-19T10:30:00Z"}
        self.dav.unnamed = SLOTS
        _, removed, added = self.write_series(first | times)
        self.assertEqual((removed, added), ([], ["EXDATE;TZID=Europe/Berlin:20271019T120000"]))
        # Another day's times, and any later day, stay unproven.
        self.refuse_series(first, "found 0")
        self.refuse_series(dict(PLAIN, op="delete"), "found 0")
        override = SERIES.replace("RECURRENCE-ID;TZID=Europe/Berlin:20271102", "RECURRENCE-ID;TZID=Europe/Berlin:20271019")
        self.refuse_series(first | times, "found 0", override)

    def test_redirected_write_stops(self):
        for code in (301, 302, 307, 308):
            self.dav.redirects = {"/home/tasks/a.ics": (code, "/home/other/a.ics")}
            for data, op in ((ICAL, EVENT), (SERIES, PLAIN)):
                for action in ({"op": "delete"}, {"op": "move", **MOVE}):
                    self.dav.events = {"/home/tasks/a.ics": data}
                    self.assertIn("STOP server redirected the ", self.invoke([op | action], 1))
                    self.assertEqual(self.dav.requests[-1][1], "/home/tasks/a.ics")
                    self.assertEqual(self.dav.events, {"/home/tasks/a.ics": data})

    def test_incomplete_report_is_not_an_empty_calendar(self):
        self.dav.events["/home/tasks/a.ics"] = "not a calendar"
        self.assertIn("ERROR", self.invoke([dict(EVENT, op="create")], 1))
        self.assertEqual(self.dav.requests[-1][0], "REPORT")

    def test_invalid_operation_file(self):
        bad = self.root / "invalid.json"
        bad.write_text("[" + PASSWORD)
        self.assertIn("ERROR invalid JSON", self.invoke(str(bad), 1))
        self.assertFalse(self.dav.requests)

    def test_credential_redaction(self):
        self.dav.calendars.append(("/home/private/", USER + PASSWORD, "VEVENT"))
        self.assertIn("[redacted]", self.invoke("status"))
        self.assertIn("STOP", self.invoke([dict(EVENT, op="show", title=PASSWORD)], 1))

    def test_precondition_failure(self):
        self.dav.events["/home/tasks/a.ics"] = ICAL
        self.dav.conflict = True
        self.assertIn("412", self.invoke([dict(EVENT, op="delete")], 1))
        self.assertTrue(self.dav.events)


if __name__ == "__main__":
    unittest.main()
