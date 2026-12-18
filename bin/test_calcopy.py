import base64
import json
import os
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
            result = "".join(
                response(path, f'<getetag>"v1"</getetag><c:calendar-data>{escape(data)}</c:calendar-data>')
                for path, data in state.events.items()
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
