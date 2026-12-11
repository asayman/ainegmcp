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
        w.rooms_page([], w.RoomCounts(0, 0), None, user=True),
        w.room_page(_page(messages=[_msg()]), user=True),
        w.not_found_page("x", user=True),
        w.missing_page(),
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
        w.not_found_page(EVIL, user=True),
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
    home = w.rooms_page([], w.RoomCounts(0, 0), None, user=True)
    assert w.ADMIN_PATH not in home and "Kullanıcılar" not in home and w.LOGOUT_PATH in home
    assert f'href="{w.AGENTS_PATH}"' in home and 'aria-current="page">Odalar' in home


def test_user_pages_nav():
    docs = [
        w.room_page(_page(messages=[_msg()]), user=True),
        w.not_found_page("x", user=True),
        w.missing_page(user=True),
    ]
    for doc in docs:
        assert f'href="{w.AGENTS_PATH}"' in doc and w.ADMIN_PATH not in doc
        assert "Kullanıcılar" not in doc
    for doc in (w.room_page(_page(messages=[_msg()])), w.not_found_page("x"), w.missing_page(admin=True)):
        assert f'href="{w.ADMIN_PATH}"' in doc


def test_user_rooms_empty_state():
    doc = w.rooms_page([], w.RoomCounts(0, 0), None, user=True)
    assert "üye olduğu oda yok" in doc and f'href="{w.AGENTS_PATH}"' in doc
    assert "Agent ekle ve token üret" in doc


def test_missing_page():
    for kw in ({"admin": True}, {"user": True}, {}):
        doc = w.missing_page(**kw)
        assert "<h1>Sayfa bulunamadı</h1>" in doc
        assert f'href="{w.ROOMS_PATH}">Odalara dön' in doc
        assert "<title>Sayfa bulunamadı - ainegmcp izleme</title>" in doc
    assert "top-nav" not in w.missing_page()


def _agent(**kw) -> w.AgentRow:
    base = dict(name="alpha", created_at=T, last_seen=None,
                token_created_at=None, token_last_used_at=None)
    base.update(kw)
    return w.AgentRow(**base)


def test_agent_action_path_quotes_name():
    assert w.agent_action_path("a-b", "token") == "/watch/agents/a-b/token"
    assert w.agent_action_path("a/b c", "revoke") == "/watch/agents/a%2Fb%20c/revoke"


def test_agents_page_escapes_and_token_once():
    doc = w.agents_page(EVIL, [_agent(name=EVIL)], error=EVIL, notice=EVIL, name=EVIL)
    assert "<script>alert(1)" not in doc
    assert 'class="once"' not in doc
    doc = w.agents_page("bob", [], new_token=w.NewToken(agent="alpha", token=EVIL))
    assert 'class="once"' in doc and "alpha için token" in doc and "readonly" in doc
    assert "<script>alert(1)" not in doc


def test_agents_page_form_and_limit():
    doc = w.agents_page("bob", [_agent(name=f"a{i}") for i in range(9)])
    assert f'action="{w.AGENTS_PATH}"' in doc and 'name="name"' in doc and "Ad ekle" in doc
    doc = w.agents_page("bob", [_agent(name=f"a{i}") for i in range(w.MAX_AGENTS)])
    assert 'name="name"' not in doc and "Ad ekle" not in doc and "Sınıra ulaştın" in doc


def test_agents_page_token_actions():
    doc = w.agents_page("bob", [_agent(name="idle"), _agent(name="live", token_created_at=T)])
    assert "Yeni token üret" in doc and doc.count("İptal et") == 1
    assert w.agent_action_path("live", "revoke") in doc
    assert w.agent_action_path("idle", "revoke") not in doc
    assert w.agent_action_path("idle", "token") in doc
    assert "Yok" in doc and "Var, " in doc


def test_agents_page_empty_and_nav():
    doc = w.agents_page("bob", [])
    assert 'class="empty"' in doc
    assert 'aria-current="page">Agent' in doc and "Kullanıcılar" not in doc
    assert f'href="{w.ROOMS_PATH}">Odalar' in doc


def test_admin_unowned_assignment():
    doc = w.admin_page([_user(id=3), _user(id=4, username="gone", disabled_at=T)],
                       unowned=["old-one", EVIL])
    assert f'action="{w.ADMIN_AGENTS_PATH}"' in doc
    assert 'select id="assign-name" name="name"' in doc and 'name="user_id"' in doc
    assert 'value="3"' in doc and 'value="4"' not in doc
    assert "Sahipsiz agent adları" in doc and "<script>alert(1)" not in doc
    assert w.ADMIN_AGENTS_PATH not in w.admin_page([_user()])
    assert w.ADMIN_AGENTS_PATH not in w.admin_page([_user()], unowned=[])
    assert w.ADMIN_AGENTS_PATH not in w.admin_page([_user(disabled_at=T)], unowned=["x"])
