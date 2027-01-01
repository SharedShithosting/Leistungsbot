// The owner console. Nothing is loaded before the server knows who it is for.
import { action, ask, call, h, toast } from "./common.js";

const view = document.getElementById("view");
const top = document.getElementById("top");
let csrf = "";

const api = async (method, path, body) => {
  try {
    return await call(method, `/api/owner${path}`, body, csrf ? { "X-CSRF-Token": csrf } : {});
  } catch (error) {
    // the session is over, or the bot has been restarted
    if (error.status === 401 && csrf) {
      csrf = "";
      showLogin(error.message);
    }
    throw error;
  }
};

const moment = new Intl.DateTimeFormat("de-AT", { dateStyle: "medium", timeStyle: "short" });
const showTime = (iso) => (iso ? moment.format(new Date(iso)) : "–");

const card = (...children) => h("section", { className: "card" }, children);
const field = (label, input) => h("label", {}, label, input);
const tag = (text, bad) => h("span", { className: bad ? "tag bad" : "tag" }, text);

/** @param columns pairs of a title and what makes a cell of a row */
function table(columns, rows, rowClass = () => "") {
  const number = (kind) => (kind === "number" ? "number" : "");
  return h(
    "table",
    {},
    h("thead", {}, h("tr", {}, columns.map(([title, , kind]) => h("th", { scope: "col", className: number(kind) }, title)))),
    h(
      "tbody",
      {},
      rows.map((row) =>
        h(
          "tr",
          { className: rowClass(row) },
          columns.map(([title, cell, kind]) =>
            h("td", { className: number(kind), "data-label": kind === "title" ? null : title }, cell(row)),
          ),
        ),
      ),
    ),
  );
}

// ───────────────────────────────── people ─────────────────────────────────

const DECISIONS = { telegram: "wia in Telegram", grant: "imma Admin", revoke: "nia Admin" };

function accessOf(person) {
  const now = person.decided === null ? "telegram" : person.decided ? "grant" : "revoke";
  const choice = h(
    "select",
    { ariaLabel: `Zugriff vo ${person.name}` },
    Object.entries(DECISIONS).map(([value, label]) => h("option", { value, selected: value === now }, label)),
  );
  choice.addEventListener("change", async () => {
    const decision = choice.value;
    choice.disabled = true;
    try {
      const sure = await ask(
        `${person.name}: ${DECISIONS[decision]}?`,
        h("p", {}, "Des güt fia de Befehle, de Knöpf und de App. In Telegram sölba ändert si nix."),
        [["yes", "Passt"]],
      );
      if (!sure) {
        choice.value = now;
        return;
      }
      toast((await api("POST", `/people/${person.user_id}/access`, { admin: decision })).done);
      await open("people");
    } catch (error) {
      choice.value = now;
      toast(error.message, true);
    } finally {
      choice.disabled = false;
    }
  });
  return choice;
}

async function people() {
  const everybody = await api("GET", "/people");
  const unknown = everybody.some((person) => person.chat_admin === null);
  const search = h("input", { type: "search", placeholder: "Name", ariaLabel: "Noch an Namen suachn" });
  const list = h("div", {});
  const draw = () => {
    const wanted = search.value.trim().toLowerCase();
    const shown = everybody.filter((person) => person.name.toLowerCase().includes(wanted));
    list.replaceChildren(
      shown.length
        ? table(
            [
              [
                "Name",
                (person) => [
                  h("strong", {}, person.name),
                  h(
                    "span",
                    {},
                    person.owner ? tag("Owner") : null,
                    person.chat_admin ? tag("Admin im Leistungschat") : null,
                    (person.roles || []).map((role) => tag(role)),
                  ),
                ],
                "title",
              ],
              ["Dabei seit", (person) => (person.joined ? showTime(person.joined) : "–")],
              ["Gaunga", (person) => (person.left ? showTime(person.left) : "")],
              ["Zletzt gsehn", (person) => showTime(person.last_seen)],
              ["Stimmen", (person) => String(person.votes ?? 0), "number"],
              ["Bewertungen", (person) => String(person.ratings ?? 0), "number"],
              ["Zugriff", accessOf],
            ],
            shown,
            (person) => (person.left ? "past" : ""),
          )
        : h("p", { className: "hint" }, "Den kenn i ned."),
    );
  };
  search.addEventListener("input", draw);
  draw();
  return [
    h("h1", {}, "Leit"),
    unknown ? h("p", { className: "hint" }, "Telegram sogt grod ned, wer im Leistungschat Admin is.") : null,
    card(search, list),
  ];
}

// ───────────────────────────────── groups ─────────────────────────────────

const MODES = {
  whitelist: "I bleib nur in Gruppn, de erlaubt san. Aus olle aundan geh i glei wieda.",
  blacklist: "I bleib in jeda Gruppn, außa sie is gsperrt.",
};

async function decideGroup(chatId, title, allowed) {
  if (!allowed) {
    const text = "Wauni drin bin, geh i. Und wer mi wieda dazuatuat, schaut a durch d'Finga.";
    if (!(await ask(`„${title}“ sperrn?`, h("p", {}, text), [["yes", "Sperrn", "bad"]]))) return;
  }
  toast((await api("POST", "/groups", { chat_id: chatId, allowed })).done);
  await open("groups");
}

async function groups() {
  const { mode, groups: all } = await api("GET", "/groups");
  const id = h("input", { inputMode: "numeric", placeholder: "-1001234567890" });
  const wanted = () => {
    if (!/^-\d+$/.test(id.value.trim())) throw new Error("De Id vo ana Gruppn is a negative Zoih.");
    return +id.value;
  };
  return [
    h("h1", {}, "Gruppn"),
    h("p", { className: "hint" }, `${MODES[mode]} Wos du sölba dazuatuast, is glei erlaubt.`),
    card(
      table(
        [
          ["Gruppn", (one) => [h("strong", {}, one.title), h("span", { className: "hint" }, one.chat_id)], "title"],
          ["Bin i drin?", (one) => (one.present ? "jo" : "na")],
          [
            "Status",
            (one) =>
              one.purpose
                ? tag(`${one.purpose}, aus da Konfiguration`)
                : one.allowed === null
                  ? tag("nix ausgmocht")
                  : tag(one.allowed ? "erlaubt" : "gsperrt", !one.allowed),
          ],
          [
            "",
            (one) =>
              one.purpose
                ? null
                : h(
                    "span",
                    { className: "row" },
                    one.allowed === true ? null : action("Erlaubn", () => decideGroup(+one.chat_id, one.title, true), "quiet"),
                    one.allowed === false && !one.present ? null : action("Sperrn", () => decideGroup(+one.chat_id, one.title, false), "bad"),
                  ),
          ],
        ],
        all,
      ),
    ),
    card(
      h("h2", {}, "Noch ana Id"),
      h("p", { className: "hint" }, "Fia Gruppn, de do ned stengan, zum Beispü wei i scho laung drin bin."),
      field("Id vo da Gruppn", id),
      h(
        "div",
        { className: "row" },
        action("Erlaubn", () => decideGroup(wanted(), id.value.trim(), true), "quiet"),
        action("Sperrn", () => decideGroup(wanted(), id.value.trim(), false), "bad"),
      ),
    ),
  ];
}

// ─────────────────────────────────── log ──────────────────────────────────

async function log() {
  const pick = (label, options) =>
    h("select", { ariaLabel: label }, h("option", { value: "" }, "Ois"), options.map(([value, text]) => h("option", { value }, text)));
  const first = await api("GET", "/log");
  const kind = pick("Wos", first.actions.map((name) => [name, name]));
  const who = pick("Wer", [["0", "Scheduler"], ...first.people.map((one) => [one.user_id, one.name])]);
  const list = h("ul", { className: "list" });
  const more = h("div", {});
  let asked = 0;
  const show = ({ entries, more: further }) => {
    list.append(...entries.map((entry) => h("li", {}, entry.text)));
    if (!list.children.length) list.append(h("li", { className: "hint" }, "Do gibts nix."));
    more.replaceChildren(
      ...(further ? [action("Ödare", () => load(entries.at(-1).key), "quiet")] : []),
    );
  };
  const load = async (before) => {
    const filters = new URLSearchParams();
    if (kind.value) filters.set("action", kind.value);
    if (who.value) filters.set("user", who.value);
    if (before) filters.set("before", before);
    const mine = ++asked;
    const found = await api("GET", `/log?${filters}`);
    // somebody has chosen something else in the meantime
    if (mine !== asked) return;
    if (!before) list.replaceChildren();
    show(found);
  };
  for (const select of [kind, who])
    select.addEventListener("change", () => load().catch((error) => toast(error.message, true)));
  show(first);
  return [
    h("h1", {}, "Admin-Log"),
    card(h("div", { className: "filters" }, field("Wos", kind), field("Wer", who)), list, more),
  ];
}

// ───────────────────────────────── upkeep ─────────────────────────────────

const PARTS = { polling: "Verbindung zu Telegram", scheduler: "Scheduler" };

function save(blob) {
  const url = URL.createObjectURL(blob);
  const day = new Date().toLocaleDateString("sv");
  h("a", { href: url, download: `leistungsbot-${day}.sqlite` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function upkeep() {
  const { version, health, jobs } = await api("GET", "/status");
  return [
    h("h1", {}, "Wartung"),
    h(
      "div",
      { className: "columns" },
      card(
        h("h2", {}, "Zustand"),
        h(
          "ul",
          { className: "list" },
          h("li", { className: "row between" }, "Version", h("strong", {}, version)),
          health.map((one) =>
            h(
              "li",
              { className: "row between" },
              PARTS[one.part] || one.part,
              h("strong", {}, one.fine ? `✅ vor ${one.seconds} s` : `❌ seit ${one.seconds} s nix ghört`),
            ),
          ),
        ),
      ),
      card(
        h("h2", {}, "Backup"),
        h("p", { className: "hint" }, "De gaunze Datenbank, mit olle Namen. Pass auf drauf auf."),
        h("div", {}, action("Owilodn", async () => save(await api("POST", "/backup")))),
      ),
    ),
    card(
      h("h2", {}, "Wos da Scheduler mocht"),
      table(
        [
          ["Aufgob", (job) => job.name, "title"],
          ["Nächstes Moi", (job) => showTime(job.next)],
          ["Zletzt", (job) => (job.last ? showTime(job.last) : "seit'm Start nu ned")],
        ],
        jobs,
      ),
    ),
  ];
}

// ───────────────────────────────── getting in ─────────────────────────────

const TABS = {
  people: ["Leit", people],
  groups: ["Gruppn", groups],
  log: ["Admin-Log", log],
  upkeep: ["Wartung", upkeep],
};
let current = 0;

async function open(name) {
  const mine = ++current;
  for (const button of top.querySelectorAll("nav button"))
    if (button.dataset.tab === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  let content;
  try {
    content = await TABS[name][1]();
  } catch (error) {
    if (!csrf) return;
    content = [card(h("p", {}, error.message), h("div", {}, action("Numoi", () => open(name))))];
  }
  if (mine === current && csrf) view.replaceChildren(...content.filter(Boolean));
}

async function showLogin(reason) {
  current++;
  top.replaceChildren();
  const box = h("div", {});
  view.replaceChildren(
    h(
      "section",
      { className: "card login" },
      h("h1", {}, "Leistungsbot Konsole"),
      h("p", {}, "Nur fia de Owner. Möd di mit Telegram au."),
      reason ? h("p", { className: "hint" }, reason) : null,
      box,
    ),
  );
  try {
    const { bot } = await api("GET", "/widget");
    box.replaceChildren(
      h("script", {
        src: "https://telegram.org/js/telegram-widget.js?22",
        "data-telegram-login": bot,
        "data-size": "large",
        "data-auth-url": `${location.origin}/owner/login`,
      }),
    );
  } catch (error) {
    box.replaceChildren(h("p", {}, error.message));
  }
}

async function start() {
  if (location.pathname === "/owner/login") {
    const signed = Object.fromEntries(new URLSearchParams(location.search));
    // it is good for one login, and nobody should find it in the history
    history.replaceState(null, "", "/owner");
    try {
      await api("POST", "/login", signed);
    } catch (error) {
      await showLogin(error.message);
      return;
    }
  }
  let me;
  try {
    me = await api("GET", "/me");
  } catch (error) {
    await showLogin(error.status === 401 ? "" : error.message);
    return;
  }
  csrf = me.csrf;
  top.replaceChildren(
    h(
      "nav",
      { ariaLabel: "Bereiche" },
      Object.entries(TABS).map(([name, [label]]) =>
        h("button", { type: "button", "data-tab": name, onclick: () => open(name) }, label),
      ),
    ),
    h("span", { className: "hint" }, me.name),
    action(
      "Obmödn",
      async () => {
        await api("POST", "/logout");
        csrf = "";
        await showLogin("Pfiat di!");
      },
      "quiet",
    ),
  );
  await open("people");
}

start();
