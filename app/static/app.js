// Campus Lost & Found: browser code. Calls the JSON API and draws the results.
// Data is always inserted with textContent (never innerHTML), so user text cannot inject HTML.

const $ = (selector) => document.querySelector(selector);
const SVG_NS = "http://www.w3.org/2000/svg";

// Small helper: el("p", {class: "x"}, "text", childElement) → <p class="x">text…</p>
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "onclick") node.addEventListener("click", value);
    else node.setAttribute(key, value);
  }
  for (const child of children) {
    if (child !== null && child !== undefined && child !== false) node.append(child);
  }
  return node;
}

// An icon from the SVG sprite in templates/icons.html: icon("map-pin")
function icon(name, extraClass = "") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `icon ${extraClass}`.trim());
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

const CATEGORY_ICONS = {
  "Electronics": "cat-electronics", "Wallet & Cards": "cat-wallet", "Keys": "cat-keys",
  "Bags": "cat-bags", "Clothing": "cat-clothing", "Books & Notes": "cat-books",
  "ID & Documents": "cat-id", "Jewelry & Accessories": "cat-jewelry", "Other": "cat-other",
};

// Call the API; throws an Error with the API's "error" message on 4xx/5xx.
async function api(method, url, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function showError(box, error) {
  box.replaceChildren();
  if (error) box.append(icon("alert"), el("span", {}, error.message));
  box.hidden = !error;
}

function todayLocal() {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());   // local date, not UTC
  return d.toISOString().slice(0, 10);
}

function debounce(fn, ms = 300) {             // run fn only after typing pauses
  let timer;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), ms); };
}

// ---------- Small building blocks ----------
const TYPE_ICONS = { lost: "search", found: "shield-check" };
const STATUS_ICONS = { open: "circle-dot", matched: "link", returned: "check" };

function typeBadge(type) {
  return el("span", { class: `badge badge-${type}` }, icon(TYPE_ICONS[type]), type);
}
function statusBadge(status) {
  return el("span", { class: `badge badge-${status}` }, icon(STATUS_ICONS[status]), status);
}

// "Other" + typed detail → "Other: spoon"
function withDetail(value, detail) {
  return detail ? `${value}: ${detail}` : value;
}

function categoryTile(item, small = false) {
  return el("div", { class: `cat-tile tile-${item.type}${small ? " sm" : ""}`, "aria-hidden": "true" },
    icon(CATEGORY_ICONS[item.category] || "cat-other"));
}

function titleLine(item, tag = "span") {
  return el("div", { class: "title-line" },
    el(tag, { class: "item-title" }, item.title), typeBadge(item.type), statusBadge(item.status));
}

function metaLine(item) {
  return el("div", { class: "meta" },
    el("span", {}, withDetail(item.category, item.category_detail)),
    el("span", { "aria-hidden": "true" }, "·"),
    el("span", {}, icon("map-pin"), withDetail(item.location, item.location_detail)),
    el("span", { "aria-hidden": "true" }, "·"),
    el("span", {}, icon("calendar"), item.event_date));
}

// Title + badges + meta + description, with or without the category tile.
function itemSummary(item, { tile = false } = {}) {
  const body = el("div", { class: "grow" },
    titleLine(item), metaLine(item),
    item.description ? el("p", { class: "desc" }, item.description) : null);
  return tile ? el("div", { class: "row" }, categoryTile(item, true), body) : body;
}

// Circular score 0-100: green ≥ 80, blue ≥ 60, amber below.
function scoreRing(score, size = 56) {
  const stroke = 5, radius = (size - stroke) / 2, circ = 2 * Math.PI * radius;
  const level = score >= 80 ? "high" : score >= 60 ? "mid" : "low";
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("width", size); svg.setAttribute("height", size);
  svg.setAttribute("viewBox", `0 0 ${size} ${size}`);
  for (const [cls, dash] of [["track", 0], ["value", circ - (score / 100) * circ]]) {
    const c = document.createElementNS(SVG_NS, "circle");
    const attrs = { cx: size / 2, cy: size / 2, r: radius, fill: "none", "stroke-width": stroke, class: cls };
    if (cls === "value") Object.assign(attrs, { stroke: "currentColor", "stroke-dasharray": circ,
                                                "stroke-dashoffset": dash, "stroke-linecap": "round" });
    for (const [k, v] of Object.entries(attrs)) c.setAttribute(k, v);
    svg.append(c);
  }
  return el("div", { class: `score-ring score-${level}`, role: "img", "aria-label": `Match score ${score} out of 100`,
                     style: `width:${size}px;height:${size}px` }, svg, el("span", {}, String(score)));
}

function reasonsList(reasons) {
  return el("ul", { class: "reasons" }, ...reasons.map((r) => el("li", {}, icon("check"), el("span", {}, r))));
}

// "Other" dropdown value → show its text box (select has data-detail="input-id").
function syncDetail(select) {
  const input = document.getElementById(select.dataset.detail);
  const isOther = select.value === "Other";
  input.hidden = !isOther;
  input.required = isOther;
  if (!isOther) input.value = "";
}
document.querySelectorAll("select[data-detail]").forEach((select) => {
  select.addEventListener("change", () => syncDetail(select));
  syncDetail(select);
});

// ---------- Drawer / modal open + close ----------
let lastFocus = null;

function openPanel(panel) {
  if (panel.hidden) lastFocus = document.activeElement;
  document.querySelectorAll(".overlay").forEach((p) => { if (p !== panel) p.hidden = true; });
  panel.hidden = false;
  document.body.classList.add("no-scroll");
  panel.querySelector(".icon-btn").focus({ preventScroll: true });
}

function closePanel(panel) {
  if (panel.hidden) return;
  panel.hidden = true;
  document.body.classList.remove("no-scroll");
  if (lastFocus) lastFocus.focus({ preventScroll: true });
}

document.querySelectorAll(".overlay").forEach((panel) => {
  panel.addEventListener("click", (event) => {
    if (event.target.closest("[data-close]")) closePanel(panel);   // backdrop, X, Cancel
  });
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") document.querySelectorAll(".overlay:not([hidden])").forEach(closePanel);
});

// ---------- 1. Report form ----------
const form = $("#report-form");

function updateTypeFields() {
  const isFound = form.type.value === "found";
  $("#secret-box").hidden = !isFound;                         // hidden detail only for found
  $("#date-label").textContent = isFound ? "Date found" : "Date lost";
  showSuggestions();
}

form.addEventListener("change", (event) => {
  if (event.target.name === "type") updateTypeFields();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = Object.fromEntries(new FormData(form));
  if (body.type === "lost") delete body.secret_detail;
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  showError($("#form-error"), null);
  try {
    const data = await api("POST", "/api/items", body);
    showReportResult(data);
    resetReportForm();
    loadItems();
  } catch (error) {
    showError($("#form-error"), error);
  } finally {
    button.disabled = false;
  }
});

function resetReportForm() {
  const type = form.type.value;                 // keep the chosen lost/found mode
  form.reset();
  form.querySelector(`input[name=type][value=${type}]`).checked = true;
  form.event_date.value = todayLocal();
  form.querySelectorAll("select[data-detail]").forEach(syncDetail);
  updateTypeFields();
}

function successBanner(text) {
  return el("div", { class: "alert alert-success" }, icon("check"), el("span", {}, text));
}

function showReportResult(data) {
  const box = $("#form-result");
  const n = data.suggested_matches.length;
  box.replaceChildren(successBanner(`Report #${data.item.id} saved. ` +
    (n ? `We found ${n} possible match${n > 1 ? "es" : ""}:` : "No possible matches yet. We will compare it with new reports.")));
  for (const match of data.suggested_matches) {
    box.append(el("div", { class: "match-card" },
      el("div", { class: "row" }, scoreRing(match.score, 52), itemSummary(match.item)),
      reasonsList(match.reasons),
      el("button", { type: "button", class: "btn-link", onclick: () => loadMatches(data.item.id) },
        "Open matches & contact")));
  }
  box.hidden = false;
}

// ---------- 2. Suggestions while typing a FOUND title ----------
// "Did someone lose this?" → pick it and go straight to the short "I found it" form.
const showSuggestions = debounce(async () => {
  const box = $("#suggestions");
  const title = form.elements.title.value.trim();
  if (form.type.value !== "found" || title.length < 2) {
    box.hidden = true;
    return;
  }
  try {
    const data = await api("GET", `/api/items?${new URLSearchParams({ type: "lost", q: title })}`);
    const lost = data.items.filter((item) => item.status !== "returned").slice(0, 5);
    box.replaceChildren(
      el("p", { class: "suggestions-title" }, "Did someone lose this?"),
      el("p", { class: "suggestions-sub" }, "Pick it to contact the owner directly:"),
      ...lost.map((item) => el("div", { class: "suggestion" },
        itemSummary(item),
        el("button", { type: "button", class: "btn btn-success", onclick: () => openFoundIt(item) }, "Yes, I found this"))));
    box.hidden = lost.length === 0;
  } catch {
    box.hidden = true;                        // suggestions are only a help; ignore errors
  }
});
form.elements.title.addEventListener("input", showSuggestions);

// ---------- 3. "I found it" modal for one lost report ----------
const foundItForm = $("#found-it-form");
let foundItTarget = null;                     // the lost report being answered

function openFoundIt(lostItem) {
  foundItTarget = lostItem;
  $("#found-it-item").replaceChildren(itemSummary(lostItem));
  foundItForm.reset();
  // Start from what the lost report says, and from anything already typed in the main form.
  foundItForm.location.value = lostItem.location;
  syncDetail(foundItForm.location);
  foundItForm.location_detail.value = lostItem.location_detail || "";
  foundItForm.event_date.value = form.type.value === "found" ? form.event_date.value : todayLocal();
  foundItForm.event_date.max = todayLocal();
  foundItForm.contact.value = form.contact.value;
  foundItForm.description.value = form.type.value === "found" ? form.description.value : "";
  foundItForm.secret_detail.value = form.secret_detail.value;
  showError($("#found-it-error"), null);
  openPanel($("#found-it-panel"));
}

foundItForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!foundItTarget) return;
  // The found report copies title and category from the lost report.
  const body = {
    ...Object.fromEntries(new FormData(foundItForm)),
    type: "found",
    title: foundItTarget.title,
    category: foundItTarget.category,
    category_detail: foundItTarget.category_detail,
    lost_item_id: foundItTarget.id,
  };
  const button = foundItForm.querySelector("button[type=submit]");
  button.disabled = true;
  showError($("#found-it-error"), null);
  try {
    const data = await api("POST", "/api/items", body);
    foundItTarget = null;
    resetReportForm();
    const result = $("#form-result");
    result.replaceChildren(successBanner(`Thank you! Your report #${data.item.id} was sent. ` +
      "The owner can now see your contact, and you can see theirs."));
    result.hidden = false;
    loadItems();
    loadMatches(data.item.id);               // opens the matches drawer instead of the modal
  } catch (error) {
    showError($("#found-it-error"), error);
  } finally {
    button.disabled = false;
  }
});

// ---------- 4. Recent reports with filters ----------
const filters = $("#filters");

function activeFilterCount() {
  return ["type", "category", "location", "status"].filter((name) => filters.elements[name].value).length;
}

function reportCard(item) {
  const canAnswer = item.type === "lost" && item.status !== "returned";
  const open = () => loadMatches(item.id);
  const card = el("article", { class: "report", role: "button", tabindex: "0",
                               "aria-label": `View matches for ${item.title}` },
    el("div", { class: "row" },
      categoryTile(item),
      el("div", { class: "grow" },
        titleLine(item, "h3"),
        metaLine(item),
        item.description ? el("p", { class: "desc" }, item.description) : null,
        el("div", { class: "report-foot" },
          el("span", { class: `report-link${item.status === "matched" ? " has-matches" : ""}` },
            item.status === "matched" ? "Has possible matches" : "Check matches", icon("chevron-right")),
          canAnswer
            ? el("button", { type: "button", class: "btn btn-found-it",
                             onclick: (event) => { event.stopPropagation(); openFoundIt(item); } }, "I found it")
            : null))));
  card.addEventListener("click", open);
  card.addEventListener("keydown", (event) => {
    if (event.target === card && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); open(); }
  });
  return card;
}

async function loadItems() {
  const params = new URLSearchParams();
  for (const [key, value] of new FormData(filters)) if (value) params.set(key, value);
  const filtered = activeFilterCount() > 0 || filters.elements.q.value.trim() !== "";
  $("#clear-filters").hidden = !filtered;
  const count = activeFilterCount();
  $("#filters-count").textContent = count ? `(${count})` : "";
  try {
    const data = await api("GET", `/api/items?${params}`);
    showError($("#list-error"), null);
    const n = data.items.length;
    $("#items-count").textContent = `${n} ${n === 1 ? "item" : "items"}`;
    const list = $("#items");
    list.replaceChildren(...data.items.map(reportCard));
    if (n === 0) {
      list.append(el("div", { class: "empty" }, "No reports found.",
        filtered ? el("button", { type: "button", class: "btn-link", onclick: clearFilters }, "Reset filters") : null));
    }
  } catch (error) {
    showError($("#list-error"), error);
  }
}

function clearFilters() {
  filters.reset();
  loadItems();
}

filters.addEventListener("change", loadItems);
filters.addEventListener("input", debounce((event) => {   // search box: wait until typing pauses
  if (event.target.name === "q") loadItems();
}));
filters.addEventListener("submit", (event) => event.preventDefault());
$("#clear-filters").addEventListener("click", clearFilters);
$("#filters-toggle").addEventListener("click", (event) => {   // mobile: show / hide dropdowns
  const selects = $("#filter-selects");
  selects.hidden = !selects.hidden;
  event.currentTarget.setAttribute("aria-expanded", String(!selects.hidden));
});

// ---------- 5. Matches drawer ----------
async function loadMatches(itemId) {
  const panel = $("#matches-panel");
  $("#matches").replaceChildren();
  $("#matches-sub").textContent = `Matches for report #${itemId}:`;
  openPanel(panel);
  try {
    const data = await api("GET", `/api/items/${itemId}/matches`);
    showError($("#matches-error"), null);
    renderMatches(data);
  } catch (error) {
    showError($("#matches-error"), error);
  }
}

function renderMatches(data) {
  const box = $("#matches");
  box.replaceChildren(el("div", { class: "selected-summary" }, itemSummary(data.item, { tile: true })));
  if (data.matches.length === 0) {
    box.append(el("div", { class: "empty" }, "No possible matches for this report yet.",
      el("span", { class: "small" }, data.item.type === "lost"
        ? "If someone finds it, they can press \"I found it\" on this report."
        : "New reports are compared with it automatically.")));
    return;
  }
  for (const match of data.matches) {
    const other = match.other_item;
    const actions = match.status === "suggested"
      ? el("div", { class: "actions" },
          el("button", { type: "button", class: "btn btn-primary",
                         onclick: () => decide(match.match_id, "confirm", data.item.id) }, "Confirm match"),
          el("button", { type: "button", class: "btn btn-secondary",
                         onclick: () => decide(match.match_id, "reject", data.item.id) }, "Reject"))
      : successBanner("Confirmed: item returned to its owner.");
    box.append(el("div", { class: "match-card" },
      el("div", { class: "row" }, scoreRing(match.score), itemSummary(other)),
      reasonsList(match.reasons),
      el("div", { class: "contact-box" },
        el("div", { class: "contact-line" }, icon("mail"),
          el("strong", {}, other.type === "found" ? "Finder's contact:" : "Owner's contact:"),
          el("span", { class: "value" }, other.contact)),
        match.verification ? el("div", { class: "verify" }, icon("lock"), el("span", {}, match.verification)) : null),
      actions));
  }
}

async function decide(matchId, action, itemId) {
  try {
    await api("PATCH", `/api/matches/${matchId}`, { action });
    await loadMatches(itemId);
    loadItems();
  } catch (error) {
    showError($("#matches-error"), error);
  }
}

// ---------- Start ----------
form.event_date.value = todayLocal();
form.event_date.max = todayLocal();
updateTypeFields();
loadItems();
