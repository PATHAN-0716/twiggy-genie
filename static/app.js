"use strict";
const $ = (selector) => document.querySelector(selector);
const iconPaths = {
  pin: '<path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.7"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  right: '<path d="m9 6 6 6-6 6"/>',
  orders:
    '<path d="M5 22V3l3 1.5L12 2l4 2.5L19 3v19l-3-2-4 2-4-2Z M9 9h6m-6 4h6"/>',
  bag: '<path d="M5 7h14l2 13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM8 9V6a4 4 0 1 1 8 0v3"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a6 6 0 0 1 6-5h4a6 6 0 0 1 6 5v2"/>',
  spark: '<path d="M10 3q1 9 9 10-8 1-9 9-1-8-9-9 8-1 9-10Zm9-2v6m-3-3h6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  x: '<path d="m6 6 12 12M6 18 18 6"/>',
  tag: '<path d="M3 3h9l10 10-9 9L3 12Z"/><circle cx="8" cy="8" r="1.2"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  shuffle:
    '<path d="M3 6h2c5 0 9 12 14 12h2m-4-4 4 4-4 4M3 18h2q3 0 5-4m4-5q2-3 5-3h2m-4-4 4 4-4 4"/>',
  send: '<path d="M12 20V4m-7 7 7-7 7 7"/>',
  shield:
    '<path d="M12 2 3.5 5.5v6Q4 18 12 22q8-4 8.5-10.5v-6ZM8 12l3 3 5-6"/>',
  sliders:
    '<path d="M3 6h5m4 0h9M3 18h10m4 0h4M3 12h12m4 0h2"/><circle cx="10" cy="6" r="2"/><circle cx="15" cy="18" r="2"/><circle cx="17" cy="12" r="2"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 1v3m0 16v3M1 12h3m16 0h3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2"/>',
  leaf: '<path d="M20 3C16 6 4 3 4 13c0 11 20 9 16-10ZM3 21l12-11"/>',
  wallet:
    '<rect x="3" y="5" width="18" height="15" rx="3"/><path d="M21 10h-5a2 2 0 0 0 0 4h5M5 5l11-3v3"/>',
};
function icon(name) {
  return (
    '<svg viewBox="0 0 24 24" aria-hidden="true">' + iconPaths[name] + "</svg>"
  );
}
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => (el.outerHTML = icon(el.dataset.icon)));
const escapeHTML = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const money = (n) => "₹" + Number(n).toLocaleString("en-IN");
const diets = {
  veg: "Vegetarian",
  nonveg: "Non-vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
};
const friendly = (s) => s.replaceAll("_", " ").toLowerCase();
const modal = $("#modal"),
  content = $("#content"),
  messages = $("#messages"),
  input = $("#message");
let token = localStorage.getItem("twiggy_token"),
  profile,
  email,
  cart,
  config,
  busy = false,
  notification;
let watch = new Map(),
  lastProfile = "";
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(notification);
  notification = setTimeout(() => (t.hidden = true), 4700);
}
function show(title, html) {
  $("#title").textContent = title;
  content.innerHTML = html;
  if (!modal.open) modal.showModal();
}
function closeCart() {
  document.body.classList.remove("cart-open");
  $("#shade").hidden = true;
}
async function request(path, method = "GET", body, signal) {
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (body) headers["Content-Type"] = "application/json";
  const r = await fetch("/api/" + path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  if (!r.ok) {
    let message = "Something went wrong. Please try again.";
    try {
      message = (await r.json()).detail || message;
    } catch {}
    if (r.status === 401 && !path.startsWith("auth/")) {
      token = null;
      localStorage.removeItem("twiggy_token");
      if (path !== "profile") location.reload();
    }
    throw Error(message);
  }
  return r;
}
async function api(...args) {
  return (await request(...args)).json();
}
async function events(path, body, handle, signal) {
  const response = await request(path, body ? "POST" : "GET", body, signal);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop();
    for (const block of chunks) {
      if (!block.startsWith("event: ")) continue;
      const [name, payload] = block.split("\n");
      handle(name.slice(7), JSON.parse(payload.slice(6)));
    }
  }
}
function renderProfile() {
  $("#city").textContent = profile.city;
  $("#who").textContent = email ? email.split("@")[0] : "Sign in";
  $("#prefs").innerHTML =
    '<span class="pill">' +
    icon("leaf") +
    diets[profile.diet] +
    '</span><span class="pill">' +
    icon("wallet") +
    money(profile.budget) +
    " budget</span>" +
    profile.allergens
      .map(
        (a) => '<span class="pill">No ' + escapeHTML(friendly(a)) + "</span>",
      )
      .join("");
  lastProfile = JSON.stringify(profile);
}
function renderCart(c) {
  cart = c;
  const n = c.items.reduce((sum, x) => sum + x.quantity, 0);
  $("#count").textContent = $("#badge").textContent = n;
  $("#badge").hidden = !n;
  $("#clear").hidden = !n;
  const box = $("#cartbody");
  if (!n) {
    box.innerHTML =
      '<div class="empty"><img src="/static/bag.svg" alt=""><h3>Your cart is empty</h3><p>Tell Genie what you’d like, and your picks will appear here.</p></div>';
    return;
  }
  box.innerHTML =
    "<h3>" +
    escapeHTML(c.restaurant) +
    '</h3><div class="detail">' +
    c.eta_minutes +
    " min · " +
    escapeHTML(c.address) +
    "</div>" +
    c.items
      .map(
        ({ dish: d, quantity: q, subtotal }) =>
          '<div class="cartitem"><strong>' +
          escapeHTML(d.name) +
          '</strong><div class="detail">' +
          escapeHTML(friendly(d.veg_type)) +
          " · Spice " +
          d.spice_level +
          "/5 · " +
          money(d.price) +
          " each</div>" +
          (d.allergens.length
            ? '<div class="detail">Contains ' +
              escapeHTML(d.allergens.map(friendly).join(", ")) +
              "</div>"
            : "") +
          '<div class="row"><div class="stepper"><button data-edit="' +
          d.id +
          '" data-qty="' +
          (q - 1) +
          '" aria-label="Decrease quantity">' +
          icon("minus") +
          "</button><span>" +
          q +
          '</span><button data-edit="' +
          d.id +
          '" data-qty="' +
          (q + 1) +
          '" aria-label="Increase quantity">' +
          icon("plus") +
          "</button></div><b>" +
          money(subtotal) +
          "</b></div></div>",
      )
      .join("") +
    '<div class="row bill"><span>Total</span><span>' +
    money(c.total) +
    '</span></div><button class="primary" data-prompt="Preview order">Review order</button>';
}
async function refreshCart() {
  renderCart(await api("cart"));
}
function resetView() {
  messages.replaceChildren();
  messages.hidden = true;
  $("#welcome").hidden = false;
  input.value = "";
  $("#scroll").scrollTop = 0;
}
function showConversation() {
  messages.hidden = false;
  $("#welcome").hidden = true;
}
function scroll() {
  const box = $("#scroll");
  box.scrollTop = box.scrollHeight;
}
function line(type) {
  const el = document.createElement("div");
  el.className = type;
  messages.append(el);
  return el;
}
function removeChoices() {
  document.querySelectorAll(".choices,.suggestions").forEach((n) => n.remove());
}
function showActions(node, result) {
  if (result.choices) {
    const div = document.createElement("div");
    div.className = "choices";
    for (const choice of result.choices) {
      const b = document.createElement("button");
      b.textContent = choice;
      b.dataset.prompt = choice;
      div.append(b);
    }
    node.append(div);
  }
  if (result.suggestions) {
    const div = document.createElement("div");
    div.className = "suggestions";
    for (const d of result.suggestions) {
      const b = document.createElement("button");
      b.className = "suggestion";
      b.dataset.prompt = "Add " + d.id + " for " + d.quantity;
      b.innerHTML =
        "<strong>" +
        escapeHTML(d.name) +
        "</strong><small>" +
        escapeHTML(d.restaurant) +
        " · " +
        money(d.price) +
        " · " +
        d.eta_minutes +
        " min</small>";
      div.append(b);
    }
    node.append(div);
  }
}
function lockControls(locked) {
  busy = locked;
  document
    .querySelectorAll(
      '.send,[data-prompt],[data-edit],[data-track],[data-cancel],button[data-action]:not([data-action^="close"])',
    )
    .forEach((el) => (el.disabled = locked));
}
async function send(text) {
  if (busy || !text.trim()) return;
  lockControls(true);
  closeCart();
  modal.close();
  removeChoices();
  showConversation();
  input.value = "";
  input.rows = 1;
  $(".send").disabled = true;
  line("user").textContent = text;
  const bot = line("bot");
  bot.innerHTML =
    '<img alt="Genie" src="/static/genie.svg"><div class="botmain"><details class="trace"><summary>Checking…</summary></details><p></p></div>';
  const node = bot.lastElementChild,
    trace = node.firstElementChild,
    output = node.querySelector("p");
  let count = 0,
    done = false;
  scroll();
  try {
    await events("chat", { message: text }, (type, data) => {
      if (type === "tool") {
        count++;
        const code = document.createElement("code");
        code.textContent =
          data.name +
          "(" +
          Object.entries(data.args)
            .filter(([, v]) => v != null && v !== "" && String(v))
            .map(([k, v]) => k + "=" + v)
            .join(", ") +
          ")";
        trace.append(code);
        trace.firstElementChild.textContent =
          data.name.replaceAll("_", " ") + "…";
      }
      if (type === "delta") output.textContent += data;
      if (type === "error") throw Error(data);
      if (type === "result") {
        done = true;
        if (data.cart) renderCart(data.cart);
        if (data.order) track(data.order);
        showActions(node, data);
        lockControls(true);
      }
      scroll();
    });
    if (!done)
      throw Error(
        "Connection ended. Check your cart or orders before retrying.",
      );
  } catch (e) {
    output.textContent = e.message;
  } finally {
    if (count)
      trace.firstElementChild.textContent =
        count + " tool call" + (count === 1 ? "" : "s");
    else trace.remove();
    try {
      await refreshCart();
    } catch (e) {
      toast(e.message);
    }
    lockControls(false);
    scroll();
    if (innerWidth > 650) input.focus();
  }
}
function track(order) {
  showConversation();
  const id = order.order_id;
  watch.get(id)?.abort();
  const controller = new AbortController();
  watch.set(id, controller);
  const card = document.getElementById(id) || line("track");
  card.id = id;
  const stages = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
  ];
  function update(o) {
    const stage = stages.indexOf(o.status);
    card.innerHTML =
      '<div class="row"><strong>' +
      escapeHTML(o.restaurant) +
      "</strong><b>" +
      money(o.total) +
      '</b></div><div class="detail">' +
      id +
      " · " +
      escapeHTML(friendly(o.status)) +
      "</div>" +
      (stage >= 0
        ? '<progress aria-label="Delivery progress" value="' +
          (stage + 1) +
          '" max="5"></progress>'
        : "") +
      (o.can_cancel
        ? '<button class="textbtn" data-cancel="' +
          id +
          '">Cancel order</button>'
        : "");
    if (card.isConnected && card === messages.lastElementChild) scroll();
  }
  update(order);
  if (["DELIVERED", "CANCELLED"].includes(order.status)) {
    watch.delete(id);
    return;
  }
  events(
    "orders/" + id + "/events",
    null,
    (_, o) => update(o),
    controller.signal,
  )
    .catch((e) => {
      if (!controller.signal.aborted)
        toast("Tracking paused. Reopen Orders to reconnect.");
    })
    .finally(() => {
      if (watch.get(id) === controller) watch.delete(id);
    });
}
async function orders() {
  const list = await api("orders");
  show(
    "Your orders",
    list.length
      ? list
          .map(
            (o) =>
              '<div class="order"><div class="row"><b>' +
              escapeHTML(o.restaurant) +
              "</b><b>" +
              money(o.total) +
              '</b></div><p class="detail">' +
              o.items
                .map((x) => x.quantity + " × " + escapeHTML(x.dish.name))
                .join(", ") +
              '</p><p class="detail">' +
              escapeHTML(friendly(o.status)) +
              " · " +
              new Date(o.created_at * 1000).toLocaleString("en-IN") +
              '</p><div class="row"><button class="textbtn" data-track="' +
              o.order_id +
              '">View status</button>' +
              (o.can_cancel
                ? '<button class="textbtn" data-cancel="' +
                  o.order_id +
                  '">Cancel order</button>'
                : "") +
              "</div></div>",
          )
          .join("")
      : '<p class="hint">Your order history will appear here once you confirm a meal.</p>',
  );
}
function formError(e) {
  const box = content.querySelector(".error");
  if (box) box.textContent = e.message;
  else toast(e.message);
}
function profileForm() {
  const options = (pairs, value) =>
    pairs
      .map(
        ([id, label]) =>
          '<option value="' +
          id +
          '" ' +
          (value === id ? "selected" : "") +
          ">" +
          label +
          "</option>",
      )
      .join("");
  show(
    "Delivery & preferences",
    '<form id="profileForm"><label>City<select name="city">' +
      options(
        config.cities.map((c) => [c, c]),
        profile.city,
      ) +
      "</select></label>" +
      '<label>Delivery address<input name="address" maxlength="180" required value="' +
      escapeHTML(profile.address) +
      '"></label>' +
      '<div class="formgrid"><label>Diet<select name="diet">' +
      options(Object.entries(diets), profile.diet) +
      '</select></label><label>Budget (₹)<input name="budget" type="number" min="1" max="100000" required value="' +
      profile.budget +
      '"></label></div>' +
      "<fieldset><legend>Allergens to avoid</legend>" +
      config.allergens
        .map(
          (a) =>
            '<label><input name="allergens" value="' +
            a +
            '" type="checkbox" ' +
            (profile.allergens.includes(a) ? "checked" : "") +
            ">" +
            friendly(a) +
            "</label>",
        )
        .join("") +
      "</fieldset>" +
      '<details><summary>Exact delivery coordinates</summary><p class="hint">ETAs use the city centre unless you provide both coordinates.</p><div class="formgrid"><label>Latitude<input name="lat" type="number" min="-90" max="90" step="any" value="' +
      (profile.lat ?? "") +
      '"></label><label>Longitude<input name="lng" type="number" min="-180" max="180" step="any" value="' +
      (profile.lng ?? "") +
      '"></label></div></details>' +
      (cart?.items.length
        ? '<p class="hint">Changing these settings clears your current cart and preview.</p>'
        : "") +
      '<div class="error" role="alert"></div><button class="primary">Save preferences</button></form>',
  );
  const form = $("#profileForm");
  form.elements.city.onchange = () => {
    form.elements.address.value = form.elements.city.value + " city centre";
    form.elements.lat.value = "";
    form.elements.lng.value = "";
  };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const data = new FormData(form);
    const value = {
      ...Object.fromEntries(data),
      allergens: data.getAll("allergens"),
      budget: Number(data.get("budget")),
    };
    for (const field of ["lat", "lng"])
      value[field] = value[field] === "" ? null : Number(value[field]);
    try {
      profile = await api("profile", "PUT", value);
      if (JSON.stringify(profile) !== lastProfile) resetView();
      renderProfile();
      await refreshCart();
      modal.close();
      closeCart();
      toast("Preferences saved");
    } catch (err) {
      formError(err);
    }
  };
}
function account(signup = false) {
  if (email) {
    show(
      "Your account",
      "<section><p>" +
        escapeHTML(email) +
        '</p><button class="primary" data-action="profile">Delivery & preferences</button><button class="textbtn" data-action="logout">Sign out</button></section>',
    );
    return;
  }
  show(
    signup ? "Create account" : "Sign in",
    '<form id="auth"><p class="hint">' +
      (signup
        ? "Keep this guest cart, order history and preferences."
        : "Sign in to load your saved preferences and orders.") +
      '</p><label>Email<input type="email" name="email" required autocomplete="email"></label><label>Password<input type="password" name="password" minlength="8" maxlength="128" required placeholder="At least 8 characters" autocomplete="' +
      (signup ? "new-password" : "current-password") +
      '"></label><div class="error" role="alert"></div><button class="primary">' +
      (signup ? "Create account" : "Sign in") +
      '</button><button type="button" class="textbtn" data-action="' +
      (signup ? "account" : "signup") +
      '">' +
      (signup
        ? "Already have an account? Sign in"
        : "New to Twiggy? Create account") +
      "</button></form>",
  );
  $("#auth").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    f.querySelector(".primary").disabled = true;
    try {
      const result = await api(
        "auth/" + (signup ? "signup" : "login"),
        "POST",
        Object.fromEntries(new FormData(f)),
      );
      localStorage.setItem("twiggy_token", result.token);
      location.reload();
    } catch (err) {
      formError(err);
      f.querySelector(".primary").disabled = false;
    }
  };
}
function getTime() {
  const hour = Number(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      hourCycle: "h23",
    }).format(new Date()),
  );
  return hour >= 5 && hour < 11
    ? ["Breakfast picks", "Show me a mild breakfast"]
    : hour >= 11 && hour < 16
      ? ["Lunch picks", "Show me a light lunch"]
      : hour >= 16 && hour < 19
        ? ["Snack time", "Show me a quick snack under ₹250"]
        : ["Dinner picks", "Show me a comforting dinner"];
}
$("#composer").addEventListener("submit", (e) => {
  e.preventDefault();
  send(input.value.trim());
});
input.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
};
input.oninput = () => {
  input.rows = Math.min(4, input.value.split("\n").length);
};
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !modal.open) closeCart();
});
document.addEventListener("click", async (e) => {
  const el = e.target.closest("button,[data-action]");
  if (!el) return;
  const d = el.dataset;
  try {
    if (d.action === "close") {
      modal.close();
      return;
    }
    if (d.action === "close-cart") {
      closeCart();
      return;
    }
    if (!profile || busy) return;
    if (d.prompt) {
      await send(d.prompt);
      return;
    }
    if (d.edit) {
      renderCart(
        await api("cart/" + d.edit, "PATCH", { quantity: Number(d.qty) }),
      );
      removeChoices();
      return;
    }
    if (d.track) {
      modal.close();
      closeCart();
      track(await api("orders/" + d.track));
      return;
    }
    if (d.cancel) {
      modal.close();
      track(await api("orders/" + d.cancel + "/cancel", "POST"));
      return;
    }
    switch (d.action) {
      case "reset":
        await api("chat/reset", "POST");
        resetView();
        input.focus();
        break;
      case "profile":
        profileForm();
        break;
      case "cart":
        document.body.classList.add("cart-open");
        $("#shade").hidden = false;
        await refreshCart();
        break;
      case "orders":
        await orders();
        break;
      case "time":
        await send(getTime()[1]);
        break;
      case "clear":
        await send("Clear cart");
        break;
      case "signup":
        account(true);
        break;
      case "account":
        account();
        break;
      case "logout":
        await api("auth/logout", "POST");
        localStorage.removeItem("twiggy_token");
        location.reload();
        break;
    }
  } catch (err) {
    toast(err.message);
  }
});
async function init() {
  try {
    $(".send").disabled = true;
    config = await api("config");
    let me;
    if (token) {
      try {
        me = await api("profile");
      } catch (e) {
        if (token) throw e;
      }
    }
    if (!me) {
      ({ token } = await api("eval/token", "POST", {
        city: "Bengaluru",
        diet: "veg",
        budget: 500,
        allergens: [],
      }));
      localStorage.setItem("twiggy_token", token);
      me = await api("profile");
    }
    ({ profile, email } = me);
    renderProfile();
    await refreshCart();
    $("#time").textContent = getTime()[0];
    $(".send").disabled = false;
    const active = (await api("orders")).filter(
      (o) => !["CANCELLED", "DELIVERED"].includes(o.status),
    );
    active.slice(0, 3).forEach(track);
  } catch (e) {
    show(
      "Couldn’t connect",
      "<section><p>" +
        escapeHTML(e.message) +
        '</p><button class="primary" id="retry">Try again</button></section>',
    );
    $("#retry").onclick = () => location.reload();
  }
}
window.addEventListener("storage", (e) => {
  if (e.key === "twiggy_token" && e.newValue !== token) location.reload();
});
setInterval(async () => {
  if (!busy && profile && !document.hidden) {
    try {
      const next = await api("cart");
      if (JSON.stringify(next) !== JSON.stringify(cart) && !busy)
        renderCart(next);
    } catch {}
  }
}, 5000);
init();
