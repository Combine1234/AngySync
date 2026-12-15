import { preferredLanguage, rememberLanguage, translate } from "../language.js";
const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const topics = {
  sponsor: "Sponsor AngySync",
  project: "Discuss a project",
  other: "Other inquiries",
};
let lang = preferredLanguage(params.get("lang"));
let topic = Object.hasOwn(topics, params.get("topic")) ? params.get("topic") : "sponsor";
let phase = "connecting",
  busy = false,
  attempt = null,
  receipt = null;
const t = (source) => translate(lang, source);
const form = $("proposal");

function render() {
  document.documentElement.lang = lang;
  document.querySelector(".lang").setAttribute("aria-label", t("Language"));
  $("topics").setAttribute("aria-label", t("Contact topic"));
  document.title = t(topics[topic]) + " · AngySync";
  document
    .querySelectorAll("[data-lang]")
    .forEach((b) => b.setAttribute("aria-pressed", String(lang === b.dataset.lang)));
  document.querySelectorAll("[data-topic]").forEach((b) => {
    b.setAttribute("aria-pressed", String(topic === b.dataset.topic));
    b.querySelector("strong").textContent = t(topics[b.dataset.topic]);
  });
  $("title").textContent = t("Work with RoboTarn");
  $("about").textContent = t(
    "Help us build AngySync, bring us a project or ask the team a question.",
  );
  $("prefer").textContent = t("Prefer to email us?");
  $("caption").textContent = topic + ".request";
  $("yourName").textContent = t("Your name");
  $("orgLabel").textContent = t("Organization (optional)");
  $("replyTo").textContent = t("Reply email");
  $("brief").textContent = t(
    {
      sponsor: "How would you like to support AngySync?",
      project: "What would you like us to build?",
      other: "How can we help?",
    }[topic],
  );
  $("message").placeholder = t(
    {
      sponsor:
        "Tell us about the partnership, resources you can offer and what you hope to achieve.",
      project: "Outline the work, timeline and budget if you have one.",
      other: "Include enough context for the team to reply.",
    }[topic],
  );
  $("tip").textContent = t("Keep passwords and payment details private.");
  $("privacy").textContent = t(
    "I agree that RoboTarn may store this inquiry in its private inbox and reply by email.",
  );
  $("submit").textContent = busy ? t("Sending…") : t("Send inquiry");
  $("back").textContent = $("home").textContent = t("Back to AngySync");
  form.hidden = phase !== "form";
  $("result").hidden = phase === "form";
  $("topics").hidden = phase === "sent";
  $("reference").hidden = phase !== "sent";
  $("retry").hidden = phase !== "failed";
  $("retry").textContent = t("Try again");
  $("resultTitle").textContent =
    {
      sent: t("We received your inquiry."),
      closed: t("Use the team email"),
      failed: t("Couldn’t connect"),
    }[phase] || t("Connecting…");
  $("resultHint").textContent =
    {
      sent: t("Keep this reference for your follow-up. We’ll reply to the email you provided."),
      closed: t("This host does not accept inquiries. You can still reach RoboTarn by email."),
      failed: t("Check your connection or send the team an email."),
    }[phase] || "";
}

for (const b of document.querySelectorAll("[data-lang],[data-topic]")) {
  b.onclick = () => {
    if (busy) return;
    if (b.dataset.lang) {
      lang = b.dataset.lang;
      rememberLanguage(lang);
    }
    if (b.dataset.topic) topic = b.dataset.topic;
    history.replaceState(null, "", "?lang=" + lang + "&topic=" + topic);
    $("feedback").textContent = "";
    render();
  };
}
$("message").oninput = () => ($("count").textContent = $("message").value.length + " / 2000");
const options = { credentials: "omit", cache: "no-store", redirect: "error" };
async function load() {
  phase = "connecting";
  render();
  try {
    const r = await fetch("/v1/contact", options);
    if (!r.ok) throw Error();
    phase = (await r.json()).open ? "form" : "closed";
  } catch {
    phase = "failed";
  }
  render();
}
$("retry").onclick = load;
form.onsubmit = async (e) => {
  e.preventDefault();
  if (busy || phase !== "form") return;
  const data = { topic, consent: $("consent").checked };
  for (const key of ["name", "organization", "email", "message"]) data[key] = $(key).value.trim();
  if (!data.name || data.message.length < 10) {
    $("feedback").textContent = t("Enter your name and at least 10 characters about your request.");
    $(!data.name ? "name" : "message").focus();
    return;
  }
  busy = true;
  $("feedback").textContent = "";
  for (const el of form.elements) el.disabled = true;
  render();
  try {
    // Retry an unconfirmed delivery once per identical form, even after a language change.
    const payload = JSON.stringify(data);
    if (attempt !== payload) receipt = null;
    attempt = payload;
    receipt ||= Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) =>
      n.toString(16).padStart(2, "0"),
    ).join("");
    const r = await fetch("/v1/contact", {
      ...options,
      method: "POST",
      headers: { "Content-Type": "application/json", "X-AngySync-Client": "web" },
      body: JSON.stringify({ ...data, receipt }),
    });
    if (r.status === 422) {
      $("feedback").textContent = t(
        "Check your email and message. Remove any access keys or invite links.",
      );
      return;
    }
    if (r.status === 429) {
      $("feedback").textContent = t("Our inbox is busy. Please try again later or email us.");
      return;
    }
    if (!r.ok) throw Error();
    const { reference } = await r.json();
    if (!/^[0-9a-f]{24}$/.test(reference)) throw Error();
    $("reference").textContent = "#" + reference;
    attempt = receipt = null;
    form.reset();
    phase = "sent";
  } catch {
    $("feedback").textContent = t("Couldn’t confirm delivery. Retry or email us directly.");
  } finally {
    busy = false;
    for (const el of form.elements) el.disabled = false;
    render();
    if (phase === "sent") $("result").focus();
  }
};
load();
