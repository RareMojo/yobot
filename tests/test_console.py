"""The console copy behind the admin page's read-only Server Console."""
from test_admin import admin, as_admin, get  # noqa: F401  (admin is a fixture)
from test_web import env  # noqa: F401  (env is a fixture)
from utils.console import CONSOLE, ConsoleBuffer

ESC = "\x1b"


async def test_the_server_console_is_owner_only_and_pages(admin):
    _, start = CONSOLE.after(0)
    CONSOLE.feed("stdout", f"{ESC}[32mINFO{ESC}[0m hello\nhalf")
    body = await (await get(admin, f"/api/admin/console?after={start}")).json()
    assert [line["text"] for line in body["lines"]] == ["INFO hello"]
    CONSOLE.feed("stdout", " a line\n")
    body = await (await get(admin, f"/api/admin/console?after={body['last']}")).json()
    assert [line["text"] for line in body["lines"]] == ["half a line"]
    ann = await as_admin(admin)
    assert (await get(admin, "/api/admin/console", ann)).status == 403


def test_the_console_copy_keeps_the_newest_lines():
    buf = ConsoleBuffer(max_lines=3)
    buf.feed("stderr", "".join(f"line {i}\n" for i in range(5)))
    lines, last = buf.after(0)
    assert [t for _, t in lines] == ["line 2", "line 3", "line 4"] and last == 5
    buf.feed("stdout", "50%\r100%\n")
    assert buf.after(last)[0] == [(6, "100%")]
