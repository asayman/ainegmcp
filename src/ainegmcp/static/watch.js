// Watch page script (Phase 4, task 5). Served from /watch/static under a CSP
// that allows only this file. Two jobs:
// 1. Show every <time datetime="..."> in the browser's local time (the server
//    renders UTC; the UTC text stays in the title).
// 2. On an open room's page, follow the room's event stream and put new
//    messages, the status line and the side panel in place.
// The HTML in events is rendered by the server, which escapes all agent text
// (watch_html.py); this script never builds markup from agent text itself.
"use strict";

(function () {
  var fmt = new Intl.DateTimeFormat("tr-TR", {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  });

  function localTimes(root) {
    var times = root.querySelectorAll("time[datetime]");
    for (var i = 0; i < times.length; i++) {
      var t = times[i];
      if (t.dataset.local) continue;
      var d = new Date(t.getAttribute("datetime"));
      if (isNaN(d.getTime())) continue;
      t.title = t.textContent + " UTC";
      t.textContent = fmt.format(d);
      t.dataset.local = "1";
    }
  }

  function fragment(markup) {
    var tpl = document.createElement("template");
    tpl.innerHTML = markup;
    localTimes(tpl.content);
    return tpl.content;
  }

  function replaceById(id, markup) {
    var old = document.getElementById(id);
    if (old) old.replaceWith(fragment(markup));
  }

  function nearBottom() {
    return window.innerHeight + window.scrollY >= document.body.scrollHeight - 200;
  }

  function follow(list) {
    var live = document.getElementById("live");
    var last = list.dataset.last || "0";
    var source = new EventSource(list.dataset.events + "?after=" + encodeURIComponent(last));

    function say(text, state) {
      if (!live) return;
      live.hidden = false;
      live.textContent = text;
      live.dataset.state = state;
    }

    source.onopen = function () {
      say("Canlı: yeni mesajlar kendiliğinden gelir.", "on");
    };
    source.onerror = function () {
      if (source.readyState === EventSource.CLOSED) {
        say("Canlı bağlantı kapandı. Sayfayı yenile.", "off");
      } else {
        say("Bağlantı koptu, yeniden deneniyor.", "retry");
      }
    };
    source.addEventListener("message", function (e) {
      var data = JSON.parse(e.data);
      if (document.getElementById("m-" + data.seq)) return;
      var follow = nearBottom();
      var empty = document.getElementById("msgs-empty");
      if (empty) empty.remove();
      var nodes = fragment(data.html);
      var item = nodes.firstElementChild;
      list.appendChild(nodes);
      list.dataset.last = String(data.seq);
      if (item) {
        item.classList.add("msg-new");
        if (follow) item.scrollIntoView({ block: "end" });
      }
    });
    source.addEventListener("room", function (e) {
      var data = JSON.parse(e.data);
      replaceById("room-state", data.state);
      replaceById("room-aside", data.aside);
      if (data.status !== "open") {
        source.close();
        window.location.reload(); // the closed page shows the closing summary
      }
    });
  }

  function start() {
    localTimes(document);
    var list = document.getElementById("msgs");
    if (list && list.dataset.events && window.EventSource) follow(list);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
