import { action, ask, call, h, link, number, onlyOnce, showDate, toast } from "./common.js";

const telegram = window.Telegram?.WebApp;
const view = document.getElementById("view");
const proof = { Authorization: `tma ${telegram?.initData || ""}` };
const api = (method, path, body, press) => call(method, `/api${path}`, body, proof, press);

const KINDS = { 1: "Leistungstag", 2: "Konkurrenz", 3: "Zusatztermin", 4: "Jahresleistungstag" };
const PHOTOS = { gruppe: "Gruppenfoto", unterschrift: "Unterschrift vom Koch", album: "Foto" };

let me;

function moons(rating) {
  if (rating === null || rating === undefined) return h("span", { className: "hint" }, "nu ned bewertet");
  const full = Math.round(rating);
  return h(
    "span",
    { className: "moons", title: `${number(rating)} von 5` },
    `${"🌕".repeat(full)}${"🌑".repeat(5 - full)} `,
    h("span", { className: "hint" }, number(rating)),
  );
}

const card = (...children) => h("section", { className: "card" }, ...children);
const field = (label, input) => h("label", {}, label, input);

// ──────────────────────────────── moving around ─────────────────────────────

const TABS = [
  ["next", "🍻", "Termine", showNext],
  ["locations", "📍", "Locations", showLocations],
  ["history", "📖", "Historie", showHistory],
  ["statistik", "📊", "Statistik", showStatistics],
  ["admin", "🔧", "Admin", showAdmin],
];

let back = null;
let visit = 0;

/** Shows a page, unless somebody has gone on to another one meanwhile. */
async function open(page, ...args) {
  const mine = ++visit;
  view.setAttribute("aria-busy", "true");
  let content;
  try {
    content = await page(...args);
  } catch (error) {
    content = [card(h("p", {}, error.message), action("Numoi probiern", () => open(page, ...args)))];
  }
  if (mine !== visit) return;
  view.replaceChildren(...content.flat().filter(Boolean));
  view.removeAttribute("aria-busy");
  window.scrollTo(0, 0);
}

function openTab(name) {
  const [, , , page] = TABS.find(([tab]) => tab === name);
  for (const button of document.querySelectorAll("nav button")) {
    if (button.dataset.tab === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  back = null;
  telegram?.BackButton?.hide();
  return open(page);
}

function openDetail(from, page, ...args) {
  back = from;
  telegram?.BackButton?.show();
  return open(async () => [backButton(), await page(...args)]);
}

const goBack = () => back && openTab(back);
const backButton = () =>
  h("button", { type: "button", className: "quiet back", onclick: goBack }, "‹ Zruck");

// ──────────────────────────────── everybody ─────────────────────────────────

async function showNext() {
  const coming = await api("GET", "/next");
  if (!coming.length) {
    return [
      h("h1", {}, "Grod is nix ausgmocht"),
      h("p", { className: "hint" }, "Sobald a Poll draußen is, steht er do."),
    ];
  }
  return [
    h("h1", {}, coming.length > 1 ? "De nächsten Leistungstage" : "Da nächste Leistungstag"),
    ...coming.map((leistungstag) =>
      h(
        "section",
        { className: "card next" },
        h("p", { className: "date" }, showDate(leistungstag.date)),
        h("h2", {}, leistungstag.location.name),
        where(leistungstag.location),
        h(
          "p",
          { className: "hint" },
          leistungstag.closed ? "Abstimmung is zua" : "Abstimmung lafft nu, im Leistungschat",
          leistungstag.reserved ? ", reserviert" : "",
        ),
        leistungstag.coming && people("San dabei", leistungstag.coming),
      ),
    ),
  ];
}

const where = (location) =>
  h(
    "p",
    {},
    link(location.url, location.address),
    location.phone ? h("span", { className: "hint" }, ` · ${location.phone}`) : null,
  );

const people = (title, names) => [
  h("h3", {}, `${title} (${names.length})`),
  h("div", { className: "names" }, names.map((name) => h("span", {}, name))),
];

async function showHistory() {
  const visits = await api("GET", "/history");
  const list = h("ul", { className: "list" });
  const fill = (query) =>
    list.replaceChildren(
      ...visits
        .filter((visited) => visited.name.toLowerCase().includes(query.toLowerCase()))
        .map((visited) =>
          h(
            "li",
            {},
            h(
              "button",
              {
                type: "button",
                className: "open-row",
                onclick: () => openDetail("history", showLeistungstag, visited.key),
              },
              h(
                "span",
                {},
                h("strong", {}, visited.name),
                h("br"),
                h(
                  "span",
                  { className: "hint" },
                  showDate(visited.date),
                  visited.type === 1 ? "" : `, ${KINDS[visited.type] || ""}`,
                ),
              ),
              visited.rating === null ? null : h("span", {}, `🌕 ${number(visited.rating)}`),
            ),
          ),
        ),
    );
  fill("");
  return [
    h("h1", {}, "Wo ma scho woan"),
    visits.length
      ? h("input", {
          type: "search",
          placeholder: "Lokal suachn",
          ariaLabel: "Lokal suachn",
          oninput: (event) => fill(event.target.value.trim()),
        })
      : h("p", { className: "hint" }, "Nu nirgends."),
    visits.length ? card(list) : null,
  ];
}

async function showLeistungstag(key) {
  const shown = await api("GET", `/leistungstage/${key}`);
  return [
    card(
      h("h1", {}, shown.location.name),
      h("p", { className: "hint" }, shown.title.split(":")[0], ", ", showDate(shown.date)),
      where(shown.location),
      moons(shown.rating),
      shown.criteria.length
        ? h(
            "ul",
            { className: "list" },
            shown.criteria.map((criterion) =>
              h("li", { className: "row between" }, criterion.name, moons(criterion.rating)),
            ),
          )
        : null,
    ),
    shown.may_rate ? ratingForm(key) : null,
    shown.people?.length ? card(...people("Woan dabei", shown.people)) : null,
    shown.photos?.length ? card(h("h2", {}, "Fotos"), photos(shown.photos)) : null,
    shown.quotes?.length
      ? card(
          h("h2", {}, "Zitate"),
          shown.quotes.map((quote) =>
            h("blockquote", {}, `„${quote.text}“`, h("br"), h("span", { className: "hint" }, quote.name)),
          ),
        )
      : null,
  ];
}

function ratingForm(key) {
  const given = {};
  const rows = me.criteria.map((name) => {
    const stars = h("span", { className: "stars", role: "group", ariaLabel: name });
    const draw = () =>
      stars.replaceChildren(
        ...Array.from({ length: me.best }, (_, index) =>
          h(
            "button",
            {
              type: "button",
              ariaLabel: `${index + 1} von ${me.best}`,
              ariaPressed: String(given[name] === index + 1),
              onclick: () => {
                if (given[name] === index + 1) delete given[name];
                else given[name] = index + 1;
                draw();
                stars.children[index].focus();
              },
            },
            index < (given[name] || 0) ? "🌕" : "🌑",
          ),
        ),
      );
    draw();
    return h("div", { className: "rate" }, h("span", {}, name), stars);
  });
  return card(
    h("h2", {}, "Wia woas?"),
    rows,
    h("p", { className: "hint" }, "Auslossn geht a. Ändern kaunst as nimma."),
    action("Bewertung obgebn", async () => {
      if (!Object.keys(given).length) throw new Error("Ans brauch i scho.");
      toast((await api("POST", `/leistungstage/${key}/rating`, { ratings: given })).done);
      await openDetail("history", showLeistungstag, key);
    }),
  );
}

function photos(found) {
  return h(
    "div",
    { className: "photos" },
    found.map((photo) => {
      const box = h("div", {}, h("span", { className: "hint" }, "Foto lodt …"));
      api("GET", `/photos/${photo.key}`)
        .then((blob) => {
          const src = URL.createObjectURL(blob);
          const alt = PHOTOS[photo.kind] || "Foto";
          box.replaceChildren(
            h(
              "button",
              { type: "button", ariaLabel: `${alt} groß auschaun`, onclick: () => enlarge(src, alt) },
              h("img", { src, alt }),
            ),
          );
        })
        .catch((error) => box.replaceChildren(h("span", { className: "hint" }, error.message)));
      return box;
    }),
  );
}

function enlarge(src, alt) {
  const dialog = h(
    "dialog",
    { className: "photo", onclick: () => dialog.close(), onclose: () => dialog.remove() },
    h("img", { src, alt }),
  );
  document.body.append(dialog);
  dialog.showModal();
}

async function showLocations() {
  const wishes = await api("GET", "/locations");
  return [
    h("h1", {}, "Do wolln ma nu hi"),
    wishes.length
      ? card(h("ul", { className: "list" }, wishes.map(wishRow)))
      : h("p", { className: "hint" }, "De Listn is laa. Wast wos?"),
    me.member ? placeSearch() : null,
  ];
}

function wishRow(wish) {
  const press = onlyOnce();
  const button = action("", async () => {
    Object.assign(wish, await api("POST", `/locations/${wish.key}/vote`, undefined, press));
    draw();
  });
  const draw = () => {
    button.textContent = `👍 ${wish.votes}`;
    button.className = wish.mine ? "" : "quiet";
    button.ariaPressed = String(wish.mine);
    button.ariaLabel = `Do wü i hi: ${wish.name}, ${wish.votes} Stimmen`;
  };
  draw();
  return h(
    "li",
    { className: "row between" },
    h("span", {}, h("strong", {}, wish.name), h("br"), link(wish.url, wish.address, "hint")),
    me.member ? button : h("span", {}, `👍 ${wish.votes}`),
  );
}

function placeSearch() {
  const found = h("ul", { className: "list" });
  const query = h("input", { type: "search", required: true, maxLength: 200 });
  const search = async () => {
    found.replaceChildren(h("li", { className: "hint" }, "I suach …"));
    try {
      const places = await api("GET", `/places?q=${encodeURIComponent(query.value)}`);
      found.replaceChildren(
        ...(places.length ? places.map(placeRow) : [h("li", {}, "Do find i nix. Vielleicht verschriebn?")]),
      );
    } catch (error) {
      found.replaceChildren(h("li", {}, error.message));
    }
  };
  return card(
    h("h2", {}, "Neiche Location"),
    h(
      "form",
      {
        onsubmit: (event) => {
          event.preventDefault();
          search();
        },
      },
      field("Name, und bei Bedarf da Ort", query),
      h("button", { type: "submit", className: "quiet" }, "Suachn"),
    ),
    found,
  );
}

const placeRow = (place) =>
  h(
    "li",
    { className: "row between" },
    h("span", {}, h("strong", {}, place.name), h("br"), h("span", { className: "hint" }, place.address)),
    action("Dazua", async () => {
      toast((await api("POST", "/locations", { place_id: place.place_id })).done);
      await openTab("locations");
    }),
  );

async function showStatistics(year) {
  const stats = await api("GET", `/statistik${year ? `?year=${year}` : ""}`);
  // the years to choose from are only known when asking for all of them
  if (!year) showStatistics.years = Object.keys(stats.by_year).reverse();
  const picker = h(
    "select",
    { ariaLabel: "Joahr", onchange: (event) => open(showStatistics, event.target.value) },
    h("option", { value: "" }, "Olle Joahr"),
    showStatistics.years.map((one) => h("option", { value: one, selected: one === String(year) }, one)),
  );
  const figure = (value, label) => h("div", {}, h("strong", {}, value), h("span", { className: "hint" }, label));
  const years = Object.entries(stats.by_year);
  const most = Math.max(...years.map(([, count]) => count));
  return [
    h("h1", {}, "Statistik"),
    picker,
    stats.total ? null : h("p", { className: "hint" }, "Do gibts nu nix zum zöhn."),
    stats.total
      ? h(
          "section",
          { className: "card figures" },
          figure(stats.total, "Leistungstage"),
          figure(stats.locations, "Locations"),
          stats.average === null ? null : figure(number(stats.average), "Leit im Schnitt"),
        )
      : null,
    years.length > 1
      ? card(
          h("h2", {}, "Leistungstage pro Joahr"),
          h(
            "div",
            { className: "bars" },
            years.map(([name, count]) => [
              h("span", {}, name),
              h("progress", { max: most, value: count, ariaHidden: "true" }),
              h("span", {}, count),
            ]),
          ),
        )
      : null,
    stats.top.length ? ranking("De besten Locations", stats.top) : null,
    Object.keys(stats.best).length
      ? card(
          h("h2", {}, "De Besten bei …"),
          h(
            "ul",
            { className: "list" },
            Object.entries(stats.best).map(([name, best]) =>
              h("li", { className: "row between" }, h("span", {}, name, h("br"), h("strong", {}, best.name)), `🌕 ${number(best.rating)}`),
            ),
          ),
        )
      : null,
    stats.regulars?.length
      ? card(
          h("h2", {}, "De Fleißigsten"),
          h(
            "ul",
            { className: "list" },
            stats.regulars.map(([name, times]) => h("li", { className: "row between" }, h("span", {}, name), `${times}×`)),
          ),
        )
      : null,
  ];
}

const ranking = (title, locations) =>
  card(
    h("h2", {}, title),
    h(
      "ul",
      { className: "list" },
      locations.map((location) =>
        h("li", { className: "row between" }, h("strong", {}, location.name), `🌕 ${number(location.rating)}`),
      ),
    ),
  );

// ───────────────────────────────── admins ───────────────────────────────────
//
// Not showing these to others is only tidy. Whether somebody may use them is
// decided by the server, for every request.

async function showAdmin() {
  if (!me.admin) return [h("h1", {}, "Kassa"), await fees()];
  const [leistungstage, places] = await Promise.all([
    api("GET", "/admin/leistungstage"),
    api("GET", "/admin/locations"),
  ]);
  return [
    h("h1", {}, "Admin"),
    newPoll(places),
    card(h("h2", {}, "Leistungstage"), leistungstage.map((one) => manage(one, places))),
    messageForm(leistungstage),
    more("Location löschn", () => removeLocation(places)),
    more("Kassa", fees),
    more("Admin-Log", showLog),
    card(
      h("h2", {}, "Backup"),
      h("p", { className: "hint" }, "I schick da de Datenbank privat in unsan Chat."),
      action("Backup schickn", async () => toast((await api("POST", "/admin/backup")).done), "quiet"),
    ),
  ];
}

/** Something that is only loaded once it is opened. */
function more(title, load) {
  const body = h("div", {});
  const details = h(
    "details",
    {
      className: "card",
      ontoggle: async () => {
        if (!details.open) return;
        try {
          body.replaceChildren(await load());
        } catch (error) {
          body.replaceChildren(error.message);
        }
      },
    },
    h("summary", {}, title),
    body,
  );
  return details;
}

const placeOptions = (places) => places.map((place) => h("option", { value: place.key }, place.name));

/** Today and later, in the local time of whoever looks at it. */
function nextTuesday() {
  const when = new Date();
  when.setDate(when.getDate() + (((2 - when.getDay() + 7) % 7) || 7));
  return localDay(when);
}

const localDay = (when) =>
  [when.getFullYear(), when.getMonth() + 1, when.getDate()].map((part) => String(part).padStart(2, "0")).join("-");

function newPoll(places) {
  const open = places.filter((place) => !place.closed_down);
  const fresh = open.filter((place) => !place.visited).sort((a, b) => b.votes - a.votes);
  const type = h(
    "select",
    {},
    [1, 2, 3].map((kind) => h("option", { value: kind }, KINDS[kind])),
  );
  const location = h(
    "select",
    { required: true },
    h("optgroup", { label: "Auf da Listn" }, placeOptions(fresh)),
    h("optgroup", { label: "Do woan ma scho" }, placeOptions(open.filter((place) => place.visited))),
  );
  const date = h("input", { type: "date", required: true, min: localDay(new Date()), value: nextTuesday() });
  const publish = h("button", { type: "submit" }, "Weiter");
  return card(
    h("h2", {}, "Neicher Poll"),
    open.length
      ? h(
          "form",
          {
            onsubmit: async (event) => {
              event.preventDefault();
              publish.disabled = true;
              try {
                await confirmPoll({ type: +type.value, location: +location.value, date: date.value }, location.selectedOptions[0].text);
              } catch (error) {
                toast(error.message, true);
              } finally {
                publish.disabled = false;
              }
            },
          },
          field("Wos", type),
          field("Wo", location),
          field("Wann", date),
          publish,
        )
      : h("p", { className: "hint" }, "Zerst brauch ma a Location."),
  );
}

async function confirmPoll(poll, name) {
  const { warnings, hours } = await api("GET", `/admin/check?${new URLSearchParams(poll)}`);
  const yes = await ask(
    `${KINDS[poll.type]} am ${showDate(poll.date)} in ${name}`,
    h(
      "div",
      { className: "card" },
      warnings.map((warning) => h("p", { className: "warning" }, warning)),
      hours ? h("details", {}, h("summary", {}, "Öffnungszeitn"), h("p", { className: "pre" }, hours)) : null,
      h("p", {}, "De Abstimmung geht glei in den Leistungschat."),
    ),
    [["yes", warnings.length ? "Trotzdem veröffentlichn" : "Veröffentlichn"]],
  );
  if (!yes) return;
  toast((await api("POST", "/admin/leistungstage", poll)).done);
  await openTab("admin");
}

function manage(leistungstag, places) {
  const path = `/admin/leistungstage/${leistungstag.key}`;
  const past = leistungstag.date < localDay(new Date());
  const press = onlyOnce();
  const act = async (method, suffix, body, press) => {
    toast((await api(method, path + suffix, body, press)).done);
    await openTab("admin");
  };
  return h(
    "details",
    {},
    h(
      "summary",
      {},
      h(
        "span",
        {},
        leistungstag.location.name,
        h("br"),
        h("span", { className: "hint" }, showDate(leistungstag.date), leistungstag.closed ? "" : ", Poll offn"),
      ),
    ),
    h(
      "div",
      { className: "row" },
      leistungstag.closed
        ? null
        : [
            action("Poll schließn", async () => {
              const how = await ask(
                "Poll schließn?",
                h("p", {}, "Daun kaun neamd mehr obstimmen. Sneaky heißt, da Leistungschat kriagt ka Nochricht."),
                [
                  ["sneaky", "Sneaky", "quiet"],
                  ["yes", "Schließn"],
                ],
              );
              if (how) await act("POST", "/close", { sneaky: how === "sneaky" });
            }),
            action(
              "Erinnern",
              async () => {
                if (await ask("Erinnern?", h("p", {}, "Wer nu ned obgstimmt hot, wird im Leistungschat erwähnt."), [["yes", "Erinnern"]]))
                  await act("POST", "/remind", undefined, press);
              },
              "quiet",
            ),
          ],
      past
        ? action("Wer woa do?", () => openDetail("admin", showAttendance, leistungstag), "quiet")
        : action(
            "Location tauschn",
            async () => {
              const to = h("select", {}, placeOptions(places.filter((p) => !p.closed_down && p.key !== leistungstag.location.key)));
              if (await ask("Wo gemma stottdessen hi?", field("Location", to), [["yes", "Tauschn"]]))
                await act("POST", "/location", { location: +to.value });
            },
            "quiet",
          ),
      action(
        "Löschn",
        async () => {
          if (
            await ask(
              `${leistungstag.title} löschn?`,
              h("p", {}, "De Stimmen und Fotos san daun a weg. Des kaun neamd rückgängig mochn."),
              [["yes", "Weg damit", "bad"]],
            )
          )
            await act("DELETE", "");
        },
        "bad",
      ),
    ),
  );
}

async function showAttendance(leistungstag) {
  const path = `/admin/leistungstage/${leistungstag.key}/attendance`;
  const everybody = await api("GET", path);
  const boxes = everybody.map((person) => h("input", { type: "checkbox", checked: person.came, value: person.key }));
  return [
    card(
      h("h1", {}, "Wer woa wirklich do?"),
      h("p", { className: "hint" }, leistungstag.title),
      everybody.map((person, index) =>
        h(
          "label",
          { className: "check" },
          boxes[index],
          h("span", {}, person.name, person.coming ? h("span", { className: "hint" }, ", hot zuagsogt") : null),
        ),
      ),
      action("Speichern", async () => {
        const came = boxes.filter((box) => box.checked).map((box) => +box.value);
        toast((await api("POST", path, { came })).done);
        await openTab("admin");
      }),
    ),
  ];
}

function messageForm(leistungstage) {
  const text = h("textarea", { rows: 4, required: true, maxLength: 4096 });
  const reply = h(
    "select",
    {},
    h("option", { value: "" }, "Na"),
    leistungstage
      .filter((one) => !one.closed)
      .map((one) => h("option", { value: one.key }, one.title)),
  );
  const press = onlyOnce();
  // another text is another message
  for (const input of [text, reply]) input.addEventListener("input", press.renew);
  return card(
    h("h2", {}, "Nochricht an den Leistungschat"),
    field("Text", text),
    reply.options.length > 1 ? field("Ois Antwort auf an Poll?", reply) : null,
    action("Schickn", async () => {
      if (!text.value.trim()) throw new Error("Do steht jo nix.");
      if (!(await ask("So schickn?", h("p", { className: "pre" }, text.value), [["yes", "Schickn"]]))) return;
      const body = { text: text.value };
      if (reply.value) body.leistungstag = +reply.value;
      toast((await api("POST", "/admin/message", body, press)).done);
      text.value = "";
    }),
  );
}

function removeLocation(places) {
  const unused = places.filter((place) => !place.visited);
  if (!unused.length) return h("p", { className: "hint" }, "Do gibts nix zum Löschn.");
  const location = h("select", {}, placeOptions(unused));
  return h(
    "div",
    { className: "card" },
    field("Location", location),
    action(
      "Löschn",
      async () => {
        const name = location.selectedOptions[0].text;
        if (!(await ask(`${name} löschn?`, h("p", {}, "De Stimmen dafia san daun a weg."), [["yes", "Weg damit", "bad"]]))) return;
        toast((await api("DELETE", `/admin/locations/${location.value}`)).done);
        await openTab("admin");
      },
      "bad",
    ),
  );
}

async function showLog() {
  const lines = await api("GET", "/admin/log");
  return h("ul", { className: "list" }, lines.length ? lines.map((line) => h("li", {}, line)) : h("li", {}, "Nu laa."));
}

async function fees(year = new Date().getFullYear()) {
  const box = h("div", {});
  const draw = async () => {
    const shown = await api("GET", `/admin/fees?year=${year}`);
    if (!shown.fee) {
      box.replaceChildren(h("p", { className: "hint" }, "Es is ka Beitrag eingstellt."));
      return;
    }
    box.replaceChildren(
      h("p", {}, `${year}: ${shown.total} eingnumma, da Beitrag is ${shown.fee}.`),
      h(
        "ul",
        { className: "list" },
        shown.members.map((member) => ({ ...member, press: onlyOnce() })).map((member) =>
          h(
            "li",
            { className: "row between" },
            h(
              "span",
              {},
              member.name,
              h("br"),
              h("span", { className: "hint" }, member.missing ? `${member.missing} offn` : "zoiht"),
            ),
            member.missing ? action("Hot zoiht", () => pay(member, year, draw), "quiet") : "✓",
          ),
        ),
      ),
    );
  };
  await draw();
  return box;
}

async function pay(member, year, draw) {
  const amount = h("input", { inputMode: "decimal", placeholder: member.missing });
  if (!(await ask(`${member.name} hot zoiht`, field("Betrag, laa fia ois wos fehlt", amount), [["yes", "Aufschreibn"]]))) return;
  const body = { member: member.key, year };
  if (amount.value.trim()) body.amount = amount.value.trim();
  const { done, payment } = await api("POST", "/admin/fees", body, member.press);
  // it is written down, whether the list can be loaded or not
  const redraw = () => draw().catch(() => toast("De Listn is nimma aktuell, moch s' numoi auf.", true));
  await redraw();
  const mistaken = () => ask(done, h("p", {}, "Passt des so?"), [["undo", "Na, des woa a Irrtum", "bad"], ["ok", "Passt"]], null);
  // only here it can be taken back, so this stays until that has worked
  while ((await mistaken()) === "undo") {
    try {
      toast((await api("DELETE", `/admin/fees/${payment}`)).done);
    } catch (error) {
      toast(error.message, true);
      // 404: it did work, only the answer got lost
      if (error.status !== 404) continue;
    }
    await redraw();
    return;
  }
}

// ───────────────────────────────── starting ─────────────────────────────────

async function start() {
  telegram?.ready();
  telegram?.expand();
  telegram?.BackButton?.onClick(goBack);
  me = await api("GET", "/me");
  document.getElementById("tabs").replaceChildren(
    ...TABS.filter(([name]) => name !== "admin" || me.admin || me.money).map(([name, icon, label]) =>
      h(
        "button",
        { type: "button", "data-tab": name, onclick: () => openTab(name) },
        h("span", { ariaHidden: "true" }, icon),
        h("span", {}, name === "admin" && !me.admin ? "Kassa" : label),
      ),
    ),
  );
  if (me.testing) toast("Du bist im Testmodus. Do kaunst schaun, owa nix ändern.", true);
  await openTab("next");
}

open(async () => {
  await start();
  return [];
}).catch((error) => toast(error.message, true));
