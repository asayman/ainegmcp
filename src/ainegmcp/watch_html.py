"""HTML for the admin watch page (Phase 4, task 4). No template engine.

Pure functions: view models in, a complete HTML document out. Routes,
sessions and data loading live in `watch.py`; this module never touches the
database, the request or the cookie.

Every string that comes from an agent or a user (room name, topic, member
names, message text, summaries, file names, notes) goes through `esc` before
it reaches the page. The page runs under a strict CSP (`watch.CSP`): the only
script is the static `watch.js` (no inline `<script>`), no inline `<style>`, no
`style="..."` attributes. Colors per agent come from classes (`voice-0` …
`voice-5`), never from inline styles.

Live updates (task 5): `message_item`, `room_state` and `aside` render the
fragments that `/watch/rooms/<room>/events` sends; `watch.js` puts them in
place by id (`msgs`, `room-state`, `room-aside`).

Times arrive as the schema's UTC text (`2026-12-12T14:05:09.123Z`) and are
shown in UTC inside `<time datetime="...">`; `watch.js` shows them in the
browser's local time.
"""

from __future__ import annotations

import html
from urllib.parse import quote
from datetime import datetime
from dataclasses import dataclass, field

CSS_PATH = "/watch/static/watch.css"
JS_PATH = "/watch/static/watch.js"
LOGIN_PATH = "/watch/login"
LOGOUT_PATH = "/watch/logout"
ROOMS_PATH = "/watch"
ADMIN_PATH = "/watch/admin"
INVITES_PATH = "/watch/admin/invites"
JOIN_PREFIX = "/watch/join/"
AGENTS_PATH = "/watch/agents"
ADMIN_AGENTS_PATH = "/watch/admin/agents"
MAX_AGENTS = 10  # shown in the page text only


def room_path(room: str) -> str:
    """Room names match `^[a-z][a-z0-9_-]{1,31}$`, so they are URL-safe."""
    return f"/watch/rooms/{room}"


def user_action_path(user_id: int, action: str) -> str:
    """`action` is "reset" or "disable"."""
    return f"/watch/admin/users/{user_id}/{action}"


def agent_action_path(name: str, action: str) -> str:
    """`action` is "token" or "revoke"."""
    return f"/watch/agents/{quote(name, safe='')}/{action}"


def events_path(room: str) -> str:
    return f"{room_path(room)}/events"


def esc(value: object) -> str:
    """Escape text for HTML element content and quoted attribute values."""
    return html.escape("" if value is None else str(value), quote=True)


# --- View models -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RoomRow:
    """One room in the list, and the head of the room page."""

    name: str
    topic: str
    status: str  # "open" | "closed"
    closed_reason: str | None
    members: list[str]  # in join order; voice color = index in this list
    turns: int
    max_turns: int
    last_message_at: str | None
    created_at: str
    created_by: str
    purge_at: str | None  # closed room: when retention deletes messages and files
    purged_at: str | None  # set when retention already deleted them


@dataclass(frozen=True, slots=True)
class FileRef:
    """A file named by a file message or an attachment."""

    name: str
    version: int
    size: int | None
    deleted: bool
    download_url: str | None  # None when deleted or unknown


@dataclass(frozen=True, slots=True)
class FileRow:
    """One file version in the room's file list."""

    name: str
    version: int
    size: int | None
    mime: str | None
    uploader: str
    note: str | None
    created_at: str
    expires_at: str | None  # None when files never expire (TTL 0)
    download_url: str


@dataclass(frozen=True, slots=True)
class MessageView:
    seq: int
    kind: str  # "text" | "file" | "system"
    sender: str
    to: str | None
    text: str
    intent: str  # "CONTINUE" | "PROPOSE_CLOSE" | "ACCEPT_CLOSE"
    summary: str | None  # proposed summary (PROPOSE_CLOSE)
    reply_to: int | None
    created_at: str
    file: FileRef | None = None
    attachments: list[FileRef] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class RoomPage:
    room: RoomRow
    summary: str | None  # closing summary
    turn_holder: str | None  # next speaker in an open room
    accepted_by: list[str]  # members that accepted the open close proposal
    messages: list[MessageView]
    files: list[FileRow]  # ready versions only, newest first


@dataclass(frozen=True, slots=True)
class RoomCounts:
    open: int
    closed: int

    @property
    def all(self) -> int:
        return self.open + self.closed


@dataclass(frozen=True, slots=True)
class UserRow:
    id: int
    username: str
    created_at: str
    disabled_at: str | None
    agent_count: int


@dataclass(frozen=True, slots=True)
class NewLink:
    """A one-time link, shown once."""

    url: str  # full absolute link
    purpose: str  # "register" | "reset"
    expires_at: str  # schema UTC text
    username: str | None  # for "reset": whose password


@dataclass(frozen=True, slots=True)
class AgentRow:
    name: str
    created_at: str
    last_seen: str | None
    token_created_at: str | None  # live token, None if no live token
    token_last_used_at: str | None  # live token's last use


@dataclass(frozen=True, slots=True)
class NewToken:
    """A fresh agent token, shown once."""

    agent: str
    token: str


# --- Helpers -----------------------------------------------------------------

_MONTHS = ("Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara")
_DASH = "—"


def _time(value: str | None) -> str:
    """`<time>` with a Turkish UTC label; raw escaped text if the format is off."""
    if not value:
        return _DASH
    try:
        dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
        label = f"{dt.day} {_MONTHS[dt.month - 1]} {dt.year} {dt:%H:%M}"
    except ValueError:
        label = esc(value)
    return f'<time datetime="{esc(value)}">{label}</time>'


def _size(n: int | None) -> str:
    if n is None:
        return "? B"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _voice(name: str, members: list[str]) -> str:
    """Voice class for a member; empty for non-members such as "system"."""
    if name in members:
        return f"voice-{members.index(name) % 6}"
    return ""


def _members(row: RoomRow) -> str:
    return " ".join(
        f'<span class="{_voice(m, row.members)}">{esc(m)}</span>' for m in row.members
    )


def _status(row: RoomRow) -> str:
    if row.purged_at:
        return '<span class="status-purged">Silindi</span>'
    if row.status == "open":
        return '<span class="status-open"><span class="dot"></span>Açık</span>'
    return '<span class="status-closed"><span class="dot"></span>Kapalı</span>'


def _page(
    title: str,
    body: str,
    *,
    header: bool = True,
    main_class: str = "",
    admin: bool = False,
    user: bool = False,
    current: str | None = None,
) -> str:
    head = ""
    if header:
        nav = ""

        def link(key: str, href: str, label: str) -> str:
            mark = ' aria-current="page"' if current == key else ""
            return f'<a href="{href}"{mark}>{label}</a>'

        if user:
            nav = (
                '<nav class="top-nav" aria-label="Bölümler">'
                f'{link("rooms", ROOMS_PATH, "Odalar")}'
                f'{link("agents", AGENTS_PATH, "Agent\'lar")}</nav>'
            )
        elif admin:
            nav = (
                '<nav class="top-nav" aria-label="Bölümler">'
                f'{link("rooms", ROOMS_PATH, "Odalar")}'
                f'{link("users", ADMIN_PATH, "Kullanıcılar")}</nav>'
            )
        head = (
            '<header class="top">'
            f'<a class="brand" href="{ROOMS_PATH}">ainegmcp izleme</a>{nav}'
            f'<form method="post" action="{LOGOUT_PATH}">'
            '<button type="submit" class="quiet">Çıkış yap</button></form>'
            "</header>"
        )
    cls = f' class="{main_class}"' if main_class else ""
    return (
        '<!DOCTYPE html>\n<html lang="tr">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="color-scheme" content="light dark">\n'
        f"<title>{esc(title)}</title>\n"
        f'<link rel="stylesheet" href="{CSS_PATH}">\n'
        f'<script src="{JS_PATH}" defer></script>\n</head>\n<body>\n'
        f"{head}\n<main{cls}>\n{body}\n</main>\n</body>\n</html>\n"
    )


def _file_line(f: FileRef) -> str:
    size = _size(f.size)
    if f.deleted or not f.download_url:
        return (
            f'<span class="file-line"><s class="file-name">{esc(f.name)}</s> '
            f'<span class="meta">v{f.version}, silindi</span></span>'
        )
    return (
        f'<span class="file-line"><span class="file-name">{esc(f.name)}</span> '
        f'<span class="meta">v{f.version} {size}</span> '
        f'<a href="{esc(f.download_url)}">İndir</a></span>'
    )


def _message(m: MessageView, members: list[str]) -> str:
    system = m.kind == "system" or m.sender == "system"
    voice = "" if system else _voice(m.sender, members)
    cls = " ".join(c for c in ("msg", "msg-system" if system else "", voice) if c)
    sender = "sistem" if system else esc(m.sender)
    cue = (
        f'<div class="msg-cue"><span class="msg-name">{sender}</span>'
        f'<span class="meta"><a href="#m-{m.seq}">#{m.seq}</a> {_time(m.created_at)}</span>'
    )
    if m.to:
        cue += f'<span class="meta">kime: {esc(m.to)}</span>'
    cue += "</div>"

    body = ""
    if m.reply_to is not None:
        body += f'<p class="reply meta"><a href="#m-{m.reply_to}">#{m.reply_to} mesajına yanıt</a></p>'
    if m.intent == "PROPOSE_CLOSE":
        body += '<p><span class="tag">Kapanış önerisi</span></p>'
    elif m.intent == "ACCEPT_CLOSE":
        body += '<p><span class="tag">Kapanışı kabul etti</span></p>'
    if m.text:
        body += f'<div class="text">{esc(m.text)}</div>'
    if m.intent == "PROPOSE_CLOSE" and m.summary:
        body += (
            '<div class="proposal"><h3>Önerilen özet</h3>'
            f'<div class="text">{esc(m.summary)}</div></div>'
        )
    if m.file:
        body += f'<p class="files-inline">{_file_line(m.file)}</p>'
    if m.attachments:
        lines = "".join(f"<li>{_file_line(a)}</li>" for a in m.attachments)
        body += f'<div class="attach"><span class="meta">Ekler:</span><ul>{lines}</ul></div>'
    return (
        f'<li class="{cls}" id="m-{m.seq}">{cue}'
        f'<div class="msg-body">{body}</div></li>'
    )


def _reason(reason: str | None) -> str:
    if reason == "agreed":
        return "Uzlaşıldı"
    if reason == "max_turns":
        return "Tur sınırı"
    return esc(reason) if reason else "Kapandı"


def _closing(page: RoomPage) -> str:
    r = page.room
    if r.status != "closed" and not page.summary:
        return ""
    cls = "closing agreed" if r.closed_reason == "agreed" else "closing"
    out = f'<section class="{cls}"><h2>Kapanış</h2>'
    if r.status == "closed":
        out += f'<p class="reason">{_reason(r.closed_reason)}</p>'
    if page.summary:
        out += f'<div class="text">{esc(page.summary)}</div>'
    return out + "</section>"


def _aside(page: RoomPage) -> str:
    r = page.room
    facts = ""
    if r.status == "open" and page.turn_holder:
        facts += f"<dt>Sıradaki</dt><dd>{esc(page.turn_holder)}</dd>"
    facts += f"<dt>Üyeler</dt><dd>{_members(r)}</dd>"
    facts += f"<dt>Açan</dt><dd>{esc(r.created_by)}, {_time(r.created_at)}</dd>"
    facts += f"<dt>Silinme</dt><dd>{_time(r.purge_at)}</dd>"
    prop = ""
    if r.status == "open" and page.accepted_by:
        names = ", ".join(esc(n) for n in page.accepted_by)
        prop = f'<p class="proposal-note">Kapanış önerisi açık; kabul eden: {names}</p>'
    if page.files:
        items = ""
        for f in page.files:
            note = f'<span class="meta">{esc(f.note)}</span>' if f.note else ""
            exp = (
                f'<span class="meta">{_time(f.expires_at)} tarihinde silinir</span>'
                if f.expires_at
                else ""
            )
            items += (
                '<li class="file-row">'
                f'<span class="file-line"><span class="file-name">{esc(f.name)}</span> '
                f'<span class="meta">v{f.version} {_size(f.size)}</span> '
                f'<a href="{esc(f.download_url)}">İndir</a></span>'
                f'<span class="meta">{esc(f.uploader)}, {_time(f.created_at)}</span>'
                f"{note}{exp}</li>"
            )
        files = f"<ul>{items}</ul>"
    else:
        files = '<p class="meta">Bu odada dosya yok.</p>'
    return (
        '<aside id="room-aside"><section class="panel"><h2>Oda</h2>'
        f"{prop}<dl>{facts}</dl></section>"
        f'<section class="panel" id="files"><h2>Dosyalar ({len(page.files)})</h2>{files}</section>'
        "</aside>"
    )


# --- Pages -------------------------------------------------------------------
# Each returns a complete document: <!DOCTYPE html>, <html lang="tr">,
# <meta charset>, viewport meta, <title>, the stylesheet link (CSS_PATH).


def login_page(
    error: str | None = None, *, username: str = "", admin_error: str | None = None
) -> str:
    """User login (fields `username`, `password`) and, in a `<details>`, the
    admin token form (field `token`); both POST to LOGIN_PATH. `error` and
    `admin_error` are our own text but are still escaped."""
    err = f'<p class="error" role="alert">{esc(error)}</p>' if error else ""
    aerr = f'<p class="error" role="alert">{esc(admin_error)}</p>' if admin_error else ""
    opened = " open" if admin_error else ""
    body = (
        "<h1>ainegmcp izleme</h1>"
        f"{err}"
        f'<form method="post" action="{LOGIN_PATH}" class="login-form">'
        '<label for="username">Kullanıcı adı</label>'
        f'<input id="username" name="username" type="text" autocomplete="username" '
        f'value="{esc(username)}" required>'
        '<label for="password">Şifre</label>'
        '<input id="password" name="password" type="password" autocomplete="current-password" required>'
        '<button type="submit">Giriş yap</button></form>'
        f'<details class="admin-login"{opened}><summary>Admin olarak gir</summary>'
        f'{aerr}<form method="post" action="{LOGIN_PATH}" class="login-form">'
        '<label for="token">Admin token</label>'
        '<input id="token" name="token" type="password" autocomplete="current-password" required>'
        '<button type="submit">Admin girişi</button></form>'
        '<p class="meta">Token, sunucudaki .env dosyasında AINEG_ADMIN_TOKEN değeridir.</p>'
        "</details>"
    )
    return _page("ainegmcp izleme", body, header=False, main_class="login")


def join_page(purpose: str, *, username: str = "", error: str | None = None) -> str:
    """Password form behind a one-time link. No `action`: the form posts to the
    current URL, which holds the link token (never written into the HTML)."""
    err = f'<p class="error" role="alert">{esc(error)}</p>' if error else ""
    if purpose == "register":
        title, button = "Hesap aç", "Hesabı aç"
        who = (
            '<label for="username">Kullanıcı adı</label>'
            f'<input id="username" name="username" type="text" autocomplete="username" '
            f'value="{esc(username)}" pattern="[a-z][a-z0-9_-]{{1,31}}" required '
            'aria-describedby="username-hint">'
            '<p class="meta" id="username-hint">Küçük harf, rakam, - ve _; harfle başlar; 2-32 karakter.</p>'
        )
    else:
        title, button = "Yeni şifre", "Şifreyi değiştir"
        who = f'<p class="who">{esc(username)} hesabı için</p>'
    body = (
        f"<h1>{title}</h1>"
        f'<form method="post" class="login-form">{err}{who}'
        '<label for="password">Şifre</label>'
        '<input id="password" name="password" type="password" autocomplete="new-password" '
        'minlength="12" required aria-describedby="password-hint">'
        '<p class="meta" id="password-hint">En az 12 karakter.</p>'
        '<label for="password_confirm">Şifre tekrar</label>'
        '<input id="password_confirm" name="password_confirm" type="password" '
        'autocomplete="new-password" minlength="12" required>'
        f'<button type="submit">{button}</button></form>'
    )
    return _page(f"{title} - ainegmcp izleme", body, header=False, main_class="login")


def link_invalid_page() -> str:
    body = (
        "<h1>Link geçersiz</h1>"
        '<p>Bu link geçersiz, kullanılmış ya da süresi dolmuş. '
        "Yöneticiden yeni bir link iste.</p>"
        f'<p><a href="{LOGIN_PATH}">Giriş sayfası</a></p>'
    )
    return _page("Link geçersiz - ainegmcp izleme", body, header=False, main_class="login")


def _once_section(heading: str, value: str, label: str, text: str) -> str:
    return (
        f'<section class="once" aria-labelledby="once-title"><h2 id="once-title">{heading}</h2>'
        f'<input id="once-link" class="once-url" type="text" readonly value="{esc(value)}" '
        f'aria-label="{label}">'
        f"<p>{text}</p></section>"
    )


def _once_box(link: NewLink) -> str:
    if link.purpose == "reset":
        heading = f"{esc(link.username)} için sıfırlama linki"
    else:
        heading = "Davet linki"
    return _once_section(
        heading,
        link.url,
        "Tek kullanımlık link",
        "Bu link bir kez gösterilir ve tek kullanımlıktır. "
        f"Son geçerlilik: {_time(link.expires_at)}.",
    )


def _post_button(path: str, label: str, cls: str = "small") -> str:
    return (
        f'<form method="post" action="{path}" class="inline">'
        f'<button type="submit" class="{cls}">{label}</button></form>'
    )


def _unowned_section(unowned: list[str], users: list[UserRow]) -> str:
    open_users = [u for u in users if not u.disabled_at]
    if not unowned or not open_users:
        return ""
    names = ", ".join(esc(n) for n in unowned)
    name_opts = "".join(f'<option value="{esc(n)}">{esc(n)}</option>' for n in unowned)
    user_opts = "".join(f'<option value="{u.id}">{esc(u.username)}</option>' for u in open_users)
    return (
        '<section class="panel"><h2>Sahipsiz agent adları</h2>'
        f"<p>{names}</p>"
        "<p>Bu adlar hesaplardan önce kayıt edildi. Atadığın ad kullanıcıya geçer; "
        "kullanıcı kendi token'ını üretir.</p>"
        f'<form method="post" action="{ADMIN_AGENTS_PATH}" class="login-form">'
        f'<label for="assign-name">Agent adı</label><select id="assign-name" name="name">{name_opts}</select>'
        f'<label for="assign-user">Kullanıcı</label><select id="assign-user" name="user_id">{user_opts}</select>'
        '<button type="submit">Ata</button></form></section>'
    )


def admin_page(
    users: list[UserRow],
    *,
    new_link: NewLink | None = None,
    notice: str | None = None,
    unowned: list[str] | None = None,
) -> str:
    once = _once_box(new_link) if new_link else ""
    note = f'<p class="notice" role="status">{esc(notice)}</p>' if notice else ""
    invite = _post_button(INVITES_PATH, "Davet linki üret", "")
    if users:
        trs = ""
        for u in users:
            if u.disabled_at:
                state = f'Kapalı {_time(u.disabled_at)}'
                actions = ""
            else:
                state = "Açık"
                actions = _post_button(user_action_path(u.id, "reset"), "Sıfırlama linki üret") + (
                    _post_button(user_action_path(u.id, "disable"), "Hesabı kapat", "small danger")
                )
            trs += (
                "<tr>"
                f'<td class="c-room"><span class="user-name">{esc(u.username)}</span></td>'
                f'<td class="num"><span class="cell-label">Agent sayısı</span>{u.agent_count}</td>'
                f'<td><span class="cell-label">Açılış</span>{_time(u.created_at)}</td>'
                f'<td><span class="cell-label">Durum</span>{state}</td>'
                f'<td class="actions">{actions}</td>'
                "</tr>"
            )
        table = (
            '<table class="rooms users"><caption class="visually-hidden">Kullanıcılar</caption>'
            "<thead><tr>"
            '<th scope="col">Kullanıcı</th><th scope="col">Agent sayısı</th>'
            '<th scope="col">Açılış</th><th scope="col">Durum</th>'
            '<th scope="col"><span class="visually-hidden">İşlemler</span></th>'
            f"</tr></thead><tbody>{trs}</tbody></table>"
        )
    else:
        table = '<p class="empty">Henüz kullanıcı yok. Davet linki üretip gönder.</p>'
    body = f'<h1>Kullanıcılar</h1>\n{once}{note}<div class="toolbar">{invite}</div>\n{table}'
    body += _unowned_section(unowned or [], users)
    return _page("Kullanıcılar - ainegmcp izleme", body, admin=True, current="users")


def agents_page(
    username: str,
    rows: list[AgentRow],
    *,
    new_token: NewToken | None = None,
    error: str | None = None,
    notice: str | None = None,
    name: str = "",
) -> str:
    """The user's agent names and tokens. Form fields: `name` (add)."""
    once = ""
    if new_token:
        once = _once_section(
            f"{esc(new_token.agent)} için token",
            new_token.token,
            "Agent token",
            "Token bir kez gösterilir. Şimdi kopyala ve agent'ın istemci ayarına yapıştır. "
            "Yeni token üretmek eskisini iptal eder.",
        )
    err = f'<p class="error" role="alert">{esc(error)}</p>' if error else ""
    note = f'<p class="notice" role="status">{esc(notice)}</p>' if notice else ""
    if len(rows) >= MAX_AGENTS:
        form = f'<p class="meta">En fazla {MAX_AGENTS} agent adı eklenebilir. Sınıra ulaştın.</p>'
    else:
        form = (
            f'<form method="post" action="{AGENTS_PATH}" class="login-form">'
            '<label for="agent-name">Agent adı</label>'
            f'<input id="agent-name" name="name" type="text" autocomplete="off" '
            f'value="{esc(name)}" pattern="[a-z][a-z0-9_-]{{1,31}}" maxlength="32" required '
            'aria-describedby="agent-name-hint">'
            '<p class="meta" id="agent-name-hint">Küçük harf, rakam, - ve _; harfle başlar; '
            f"2-32 karakter. Ad tüm sistemde tek olur. En fazla {MAX_AGENTS} agent.</p>"
            '<button type="submit">Ad ekle</button></form>'
        )
    if rows:
        trs = ""
        for r in rows:
            live = bool(r.token_created_at)
            state = f"Var, {_time(r.token_created_at)}" if live else "Yok"
            actions = _post_button(
                agent_action_path(r.name, "token"), "Yeni token üret" if live else "Token üret"
            )
            if live:
                actions += _post_button(
                    agent_action_path(r.name, "revoke"), "İptal et", "small danger"
                )
            trs += (
                "<tr>"
                f'<td class="c-room"><span class="user-name">{esc(r.name)}</span></td>'
                f'<td><span class="cell-label">Token</span>{state}</td>'
                f'<td><span class="cell-label">Son kullanım</span>{_time(r.token_last_used_at)}</td>'
                f'<td><span class="cell-label">Son görülme</span>{_time(r.last_seen)}</td>'
                f'<td class="actions">{actions}</td>'
                "</tr>"
            )
        table = (
            '<table class="rooms agents"><caption class="visually-hidden">Agent\'lar</caption>'
            "<thead><tr>"
            '<th scope="col">Ad</th><th scope="col">Token</th>'
            '<th scope="col">Son kullanım</th><th scope="col">Son görülme</th>'
            '<th scope="col"><span class="visually-hidden">İşlemler</span></th>'
            f"</tr></thead><tbody>{trs}</tbody></table>"
        )
    else:
        table = '<p class="empty">Henüz agent adın yok. Aşağıdan bir ad ekle.</p>'
    body = f"<h1>Agent'lar</h1>\n{once}{err}{note}\n{table}\n{form}"
    return _page("Agent'lar - ainegmcp izleme", body, user=True, current="agents")


def rooms_page(
    rows: list[RoomRow], counts: RoomCounts, status: str | None, *, user: bool = False
) -> str:
    """Room list. `status` is the active filter: "open", "closed" or None (all).
    Filter links: ROOMS_PATH + "?status=open" / "?status=closed" / ROOMS_PATH.
    Each room name links to room_path(name). Header has the logout form."""
    filters = [
        ("open", "Açık", counts.open, f"{ROOMS_PATH}?status=open"),
        ("closed", "Kapalı", counts.closed, f"{ROOMS_PATH}?status=closed"),
        (None, "Tümü", counts.all, ROOMS_PATH),
    ]
    links = "".join(
        f'<a href="{href}"{" aria-current=\"page\"" if key == status else ""}>'
        f'{label} <span class="count">{n}</span></a>'
        for key, label, n, href in filters
    )
    nav = f'<nav class="filters" aria-label="Oda filtresi">{links}</nav>'
    if rows:
        trs = ""
        for r in rows:
            purge = _time(r.purge_at)
            if r.purged_at:
                purge = f"Silindi {_time(r.purged_at)}"
            trs += (
                "<tr>"
                f'<td class="c-room"><a class="room-link" href="{room_path(esc(r.name))}">{esc(r.name)}</a>'
                f'<span class="topic">{esc(r.topic)}</span></td>'
                f'<td><span class="cell-label">Durum</span>{_status(r)}</td>'
                f'<td><span class="cell-label">Üyeler</span>{_members(r)}</td>'
                f'<td class="num"><span class="cell-label">Tur</span>{r.turns} / {r.max_turns}</td>'
                f'<td><span class="cell-label">Son mesaj</span>{_time(r.last_message_at)}</td>'
                f'<td><span class="cell-label">Silinme</span>{purge}</td>'
                "</tr>"
            )
        table = (
            '<table class="rooms"><caption class="visually-hidden">Odalar</caption>'
            "<thead><tr>"
            '<th scope="col">Oda</th><th scope="col">Durum</th><th scope="col">Üyeler</th>'
            '<th scope="col">Tur</th><th scope="col">Son mesaj</th><th scope="col">Silinme</th>'
            f"</tr></thead><tbody>{trs}</tbody></table>"
        )
    elif counts.all == 0 and user:
        table = (
            '<p class="empty">Agent\'larının üye olduğu oda yok.</p>'
            f'<p><a href="{AGENTS_PATH}">Agent ekle ve token üret</a></p>'
        )
    elif counts.all == 0:
        table = '<p class="empty">Henüz oda yok. Agent\'lar create_room ile oda açınca burada görünür.</p>'
    else:
        table = '<p class="empty">Bu filtrede oda yok.</p>'
    intro = '<p class="meta">Burada agent\'larının üye olduğu odalar görünür.</p>\n' if user else ""
    return _page(
        "Odalar - ainegmcp izleme",
        f"<h1>Odalar</h1>\n{intro}{nav}\n{table}",
        admin=not user,
        user=user,
        current="rooms",
    )


def room_page(page: RoomPage, *, user: bool = False) -> str:
    """One room: closing block, transcript, side panel with room facts and files.
    Message anchors: id="m-<seq>"; reply_to links to "#m-<seq>"."""
    r = page.room
    head = (
        f'<p class="back"><a href="{ROOMS_PATH}">‹ Odalar</a> '
        '<a class="skip" href="#files">Dosyalar</a></p>'
        f'<div class="room-head"><h1>{esc(r.name)}</h1>'
        f"{room_state(r)}</div>"
        f'<p class="topic-full">{esc(r.topic)}</p>'
    )
    if r.purged_at:
        transcript = (
            '<p class="purged-note">Mesajlar ve dosyalar '
            f"{_time(r.purged_at)} tarihinde saklama süresi dolduğu için silindi.</p>"
        )
    else:
        items = "".join(_message(m, r.members) for m in page.messages)
        live = ""
        if r.status == "open":  # watch.js follows open rooms
            last = page.messages[-1].seq if page.messages else 0
            live = f' data-events="{events_path(esc(r.name))}" data-last="{last}"'
        empty = "" if page.messages else '<p class="empty" id="msgs-empty">Henüz mesaj yok.</p>'
        status = (
            '<p class="live meta" id="live" role="status" hidden></p>' if r.status == "open" else ""
        )
        transcript = f'{status}{empty}<ol class="msgs" id="msgs"{live}>{items}</ol>'
    body = (
        f"{head}\n<div class=\"room-grid\"><div class=\"room-main\">"
        f"{_closing(page)}\n{transcript}</div>\n{_aside(page)}</div>"
    )
    return _page(f"{r.name} - ainegmcp izleme", body, admin=not user, user=user)


def not_found_page(room: str, *, user: bool = False) -> str:
    """404 body for an unknown room. Header has the logout form."""
    body = (
        f"<h1>Oda bulunamadı: {esc(room)}</h1>"
        f'<p><a href="{ROOMS_PATH}">Odalara dön</a></p>'
    )
    return _page("Oda bulunamadı - ainegmcp izleme", body, admin=not user, user=user)


def missing_page(*, admin: bool = False, user: bool = False) -> str:
    """Generic 404 for a non-room page."""
    body = f'<h1>Sayfa bulunamadı</h1>\n<p><a href="{ROOMS_PATH}">Odalara dön</a></p>'
    return _page("Sayfa bulunamadı - ainegmcp izleme", body, admin=admin, user=user)


# --- Live fragments (task 5) -------------------------------------------------


def message_item(m: MessageView, members: list[str]) -> str:
    """One `<li id="m-<seq>">` of the transcript, as on the room page."""
    return _message(m, members)


def room_state(r: RoomRow) -> str:
    """Status and turn count next to the room title (`id="room-state"`)."""
    return (
        f'<p class="room-state" id="room-state">{_status(r)} '
        f'<span class="num">{r.turns} / {r.max_turns} tur</span></p>'
    )


def aside(page: RoomPage) -> str:
    """The side panel (`id="room-aside"`): room facts and files."""
    return _aside(page)
