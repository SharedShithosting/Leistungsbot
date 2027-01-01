// What the mini app and the owner console share.

/**
 * Builds an element. Text only ever goes in as text, so nothing that
 * somebody typed in the chat can become markup.
 */
export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name in element && name !== "list") element[name] = value;
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return element;
}

/** Only links that can do no harm. */
export function link(url, text, className) {
  if (!/^https:\/\//.test(url || "")) return h("span", { className }, text);
  return h("a", { href: url, target: "_blank", rel: "noopener", className }, text);
}

const day = new Intl.DateTimeFormat("de-AT", {
  weekday: "short",
  day: "numeric",
  month: "long",
  year: "numeric",
});

/** `2027-01-05` is a day, not midnight in London. */
export function showDate(iso) {
  const [year, month, date] = iso.slice(0, 10).split("-").map(Number);
  return day.format(new Date(year, month - 1, date));
}

export const number = (value, digits = 1) =>
  value.toLocaleString("de-AT", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });

/** Says something for a moment, at the bottom. */
export function toast(text, bad = false) {
  const box = document.getElementById("toast");
  box.textContent = text;
  box.className = bad ? "shown bad" : "shown";
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (box.className = ""), bad ? 6000 : 3500);
}

/**
 * Asks before something that cannot be taken back.
 * @returns the value of the button, or null
 */
export function ask(title, body, buttons) {
  return new Promise((resolve) => {
    const dialog = h(
      "dialog",
      {
        onclose: () => {
          dialog.remove();
          resolve(dialog.returnValue || null);
        },
      },
      h("h2", {}, title),
      body,
      h(
        "div",
        { className: "row end" },
        h("button", { type: "button", className: "quiet", onclick: () => dialog.close("") }, "Na"),
        buttons.map(([value, label, className]) =>
          h("button", { type: "button", className, onclick: () => dialog.close(value) }, label),
        ),
      ),
    );
    document.body.append(dialog);
    dialog.showModal();
  });
}

/** A button that cannot be pressed twice while it works. */
export function action(label, work, className) {
  const button = h(
    "button",
    {
      type: "button",
      className,
      onclick: async () => {
        button.disabled = true;
        try {
          await work();
        } catch (error) {
          toast(error.message, true);
        } finally {
          button.disabled = false;
        }
      },
    },
    label,
  );
  return button;
}

/**
 * What was sent without getting an answer, and the id it had. Sent again it
 * has the same one, so that the server can tell that from a second time. Only
 * until anything else has got an answer: from then on the page shows what has
 * happened, and the same button means it once more.
 */
const unanswered = new Map();

/** Talks to the server, and turns its "no" into an error with its words. */
export async function call(method, path, body, headers) {
  const sent = `${method} ${path} ${JSON.stringify(body)}`;
  const press = unanswered.get(sent) || crypto.randomUUID();
  if (method !== "GET") unanswered.set(sent, press);
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: {
        ...headers,
        ...(method === "GET" ? {} : { "X-Press": press }),
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("Ka Verbindung. Probiers glei numoi.");
  }
  // from 502 on it is the proxy that did not get one, or still being worked on
  if (response.status < 502) unanswered.clear();
  if ((response.headers.get("Content-Type") || "").startsWith("application/json")) {
    const answer = await response.json();
    if (!response.ok) {
      const error = new Error(answer.error || "Do is wos schiefgaunga.");
      error.status = response.status;
      throw error;
    }
    return answer;
  }
  if (!response.ok) throw new Error("Do is wos schiefgaunga.");
  return response.blob();
}
