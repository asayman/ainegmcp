"""Pure-function tests for the watch page renderer."""

import pytest

from ainegmcp import watch_html as w

EVIL = "<script>alert(1)</script>\"'"
T = "2026-12-12T14:05:09.123Z"


def _room(**kw) -> w.RoomRow:
    base = dict(
        name="design", topic="topic", status="open", closed_reason=None,
        members=["alpha", "beta", "gamma"], turns=3, max_turns=40,
        last_message_at=T, created_at=T, created_by="alpha", purge_at=None, purged_at=None,
    )
    base.update(kw)
    return w.RoomRow(**base)


def _msg(seq=1, sender="alpha", **kw) -> w.MessageView:
    base = dict(seq=seq, kind="text", sender=sender, to=None, text="hi",
                intent="CONTINUE", summary=None, reply_to=None, created_at=T)
    base.update(kw)
    return w.MessageView(**base)


def _page(room=None, **kw) -> w.RoomPage:
    base = dict(room=room or _room(), summary=None, turn_holder=None,
                accepted_by=[], messages=[], files=[])
    base.update(kw)
    return w.RoomPage(**base)


def _all_pages() -> list[str]:
    counts = w.RoomCounts(open=1, closed=0)
    return [
        w.login_page("bad"),
        w.rooms_page([_room()], counts, None),
        w.rooms_page([], w.RoomCounts(0, 0), None),
        w.room_page(_page(messages=[_msg()])),
        w.not_found_page("x"),
    ]


def test_documents_shell():
    for doc in _all_pages():
        assert doc.startswith("<!DOCTYPE html>")
        assert w.CSS_PATH in doc


def test_no_inline_script_or_style():
    tag = f'<script src="{w.JS_PATH}" defer></script>'
    for doc in _all_pages():
        assert doc.count(tag) == 1 and doc.count("<script") == 1
        for bad in ("<style", "style="):
            assert bad not in doc


def test_escaping():
    room = _room(name="evil", topic=EVIL, members=[EVIL, "beta"])
    f = w.FileRef(name=EVIL, version=1, size=5, deleted=False, download_url="/f/1")
    row = w.FileRow(name=EVIL, version=1, size=5, mime=None, uploader=EVIL, note=EVIL,
                    created_at=T, expires_at=None, download_url="/f/1")
    page = _page(room, summary=EVIL, files=[row],
                 messages=[_msg(sender=EVIL, text=EVIL, summary=EVIL, intent="PROPOSE_CLOSE",
                                file=f, attachments=[f])])
    docs = [w.room_page(page), w.rooms_page([room], w.RoomCounts(1, 0), None),
            w.not_found_page(EVIL), w.login_page(EVIL)]
    for doc in docs:
        assert EVIL not in doc
        assert "<script>" not in doc
    assert "&lt;script&gt;" in docs[0]


def test_voice_classes_follow_members():
    page = _page(messages=[_msg(1, "alpha"), _msg(2, "gamma"),
                           _msg(3, "system", kind="system")])
    doc = w.room_page(page)
    assert 'class="msg voice-0" id="m-1"' in doc
    assert 'class="msg voice-2" id="m-2"' in doc
    assert 'class="msg msg-system" id="m-3"' in doc


def test_voice_wraps_modulo_six():
    members = [f"a{i}" for i in range(7)]
    assert w._voice("a6", members) == "voice-0"


def test_deleted_file_has_no_link():
    gone = w.FileRef(name="gone.txt", version=2, size=1, deleted=True, download_url=None)
    doc = w.room_page(_page(messages=[_msg(attachments=[gone])]))
    assert "gone.txt" in doc and "silindi" in doc
    assert "İndir" not in doc


def test_purged_room():
    room = _room(status="closed", closed_reason="agreed", purged_at=T)
    doc = w.room_page(_page(room, messages=[_msg()]))
    assert "saklama süresi dolduğu için silindi" in doc
    assert '<ol class="msgs"' not in doc


def test_empty_list_text():
    doc = w.rooms_page([], w.RoomCounts(0, 0), None)
    assert "Henüz oda yok." in doc
    doc = w.rooms_page([], w.RoomCounts(2, 0), "closed")
    assert "Bu filtrede oda yok." in doc


@pytest.mark.parametrize("status,label", [("open", "Açık"), ("closed", "Kapalı"), (None, "Tümü")])
def test_active_filter_marked(status, label):
    doc = w.rooms_page([], w.RoomCounts(1, 1), status)
    assert doc.count('aria-current="page"') == 1
    assert f'aria-current="page">{label}' in doc


def test_time_format_and_fallback():
    assert "12 Ara 2026 14:05</time>" in w._time(T)
    assert "bozuk" in w._time("bozuk")
    assert w._time(None) == "—"
