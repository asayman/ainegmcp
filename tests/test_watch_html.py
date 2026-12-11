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


def _user(**kw) -> w.UserRow:
    base = dict(id=1, username="bob", created_at=T, disabled_at=None, agent_count=2)
    base.update(kw)
    return w.UserRow(**base)


def _link(**kw) -> w.NewLink:
    base = dict(url="https://x.test/watch/join/abc", purpose="register", expires_at=T, username=None)
    base.update(kw)
    return w.NewLink(**base)


def _all_pages() -> list[str]:
    counts = w.RoomCounts(open=1, closed=0)
    return [
        w.login_page("bad"),
        w.rooms_page([_room()], counts, None),
        w.rooms_page([], w.RoomCounts(0, 0), None),
        w.room_page(_page(messages=[_msg()])),
        w.not_found_page("x"),
        w.login_page(admin_error="bad", username="u"),
        w.join_page("register"),
        w.join_page("reset", username="bob", error="bad"),
        w.link_invalid_page(),
        w.admin_page([]),
        w.admin_page([_user(), _user(id=2, disabled_at=T)], new_link=_link(), notice="ok"),
        w.user_home_page("bob"),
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
    filters = doc[doc.index('<nav class="filters"'):]
    assert filters.count('aria-current="page"') == 1
    assert f'aria-current="page">{label}' in filters


def test_time_format_and_fallback():
    assert "12 Ara 2026 14:05</time>" in w._time(T)
    assert "bozuk" in w._time("bozuk")
    assert w._time(None) == "—"


def test_account_pages_escape():
    link = _link(url=f"https://x.test/{EVIL}", purpose="reset", username=EVIL)
    docs = [
        w.admin_page([_user(username=EVIL)], new_link=link, notice=EVIL),
        w.join_page("reset", username=EVIL, error=EVIL),
        w.join_page("register", username=EVIL),
        w.user_home_page(EVIL),
        w.login_page(EVIL, username=EVIL, admin_error=EVIL),
    ]
    for doc in docs:
        assert EVIL not in doc and "<script>" not in doc


def test_join_page_forms():
    for purpose in ("register", "reset"):
        doc = w.join_page(purpose, username="bob")
        form = doc[doc.index("<form"):doc.index("</form>")]
        assert 'method="post"' in form and "action=" not in form
        assert 'name="password"' in form and 'name="password_confirm"' in form
    assert 'name="username"' in w.join_page("register")
    reset = w.join_page("reset", username="bob")
    assert 'name="username"' not in reset and "bob hesabı için" in reset
    assert "Hesabı aç" in w.join_page("register") and "Şifreyi değiştir" in reset


def test_login_page_layout():
    doc = w.login_page()
    assert 'name="username"' in doc and 'name="password"' in doc and 'name="token"' in doc
    assert doc.count(f'action="{w.LOGIN_PATH}"') == 2
    assert "<details" in doc and "<details class=\"admin-login\" open" not in doc
    assert " open>" in w.login_page(admin_error="x")


def test_once_box_only_with_new_link():
    assert 'class="once"' not in w.admin_page([_user()])
    doc = w.admin_page([_user()], new_link=_link())
    assert 'class="once"' in doc and 'id="once-link"' in doc and "readonly" in doc
    assert "Davet linki</h2>" in doc
    reset = w.admin_page([], new_link=_link(purpose="reset", username="bob"))
    assert "bob için sıfırlama linki" in reset


def test_disabled_user_has_no_actions():
    doc = w.admin_page([_user(id=7, disabled_at=T)])
    assert "/users/7/" not in doc and "Kapalı" in doc
    doc = w.admin_page([_user(id=7)])
    assert w.user_action_path(7, "reset") in doc and w.user_action_path(7, "disable") in doc


def test_admin_nav():
    rooms = w.rooms_page([], w.RoomCounts(0, 0), None)
    assert f'href="{w.ADMIN_PATH}"' in rooms and 'aria-current="page">Odalar' in rooms
    users = w.admin_page([])
    assert 'aria-current="page">Kullanıcılar' in users
    home = w.user_home_page("bob")
    assert w.ADMIN_PATH not in home and "top-nav" not in home and w.LOGOUT_PATH in home
