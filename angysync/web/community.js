import { api } from "./api.js";
import { button, el, modal } from "./ui.js";
import { questionnaire } from "./survey/questions.js";
import { inquiries } from "./requests.js";

const email = "thanawatsukamporn@gmail.com";
const officialSurvey = "https://angysync.robotarn.org/survey/";
const contactSettings = fetch("/v1/contact", {
  credentials: "omit",
  redirect: "error",
  cache: "no-store",
})
  .then((r) => (r.ok ? r.json() : null))
  .catch(() => null);
const language = () => (document.documentElement.lang.startsWith("th") ? "th" : "en");
const t = (en, th) => (language() === "th" ? th : en);
const settings = fetch("/v1/community", {
  credentials: "omit",
  redirect: "error",
  cache: "no-store",
})
  .then((response) => (response.ok ? response.json() : null))
  .catch(() => null);

function logo() {
  const mark = el("span", "team-signature");
  const image = el("img");
  image.alt = "RoboTarn";
  image.src = "/robotarn.png";
  mark.append(image);
  return mark;
}

function link(href, text, cls = "") {
  const a = el("a", cls, text);
  a.href = href;
  if (!href.startsWith("mailto:")) {
    a.target = "_blank";
    a.rel = "noopener noreferrer";
  }
  return a;
}

function workLink() {
  const a = link("/sponsor/", t("Sponsor or hire us ↗", "สนับสนุนหรือติดต่องาน ↗"), "work-link");
  contactSettings.then((options) => {
    const url = new URL("/sponsor/", options?.open === false ? officialSurvey : location.origin);
    url.searchParams.set("lang", language());
    a.href = url.href;
    a.title = url.hostname;
  });
  return a;
}

function surveyLink() {
  const a = link("/survey/", t("Service survey ↗", "แบบสำรวจบริการ ↗"), "survey-link");
  settings.then((options) => {
    const url = new URL(options?.survey === false ? officialSurvey : "/survey/", location.origin);
    url.searchParams.set("lang", language());
    a.href = url.href;
    a.title = url.hostname;
  });
  return a;
}

// Export the same fixed labels and aggregate counts that the owner can see.
function download(rows) {
  const csv = rows
    .map((row) => row.map((value) => '"' + String(value).replaceAll('"', '""') + '"').join(","))
    .join("\r\n");
  const a = el("a");
  a.href = URL.createObjectURL(
    new Blob(["\ufeff", csv, "\r\n"], { type: "text/csv;charset=utf-8" }),
  );
  a.download = "angysync-workspace-survey.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function summary(data, locale = language()) {
  const { total, counts } = data;
  const thai = locale === "th";
  const fields = modal(thai ? "ผลแบบสำรวจ" : "Survey results", "", null);
  const panel = el("section", "survey-summary");
  panel.lang = locale;
  const top = el("div", "survey-total");
  const rows = [["question", "choice", "label", "votes", "responses"]];
  top.append(
    el("strong", "", thai ? total + " คำตอบ" : total === 1 ? "1 response" : total + " responses"),
    button(thai ? "English" : "ไทย", () => summary(data, thai ? "en" : "th"), "text"),
    button(thai ? "ดาวน์โหลด CSV" : "Download CSV", () => download(rows)),
  );
  panel.append(
    top,
    el(
      "p",
      "small",
      thai ? "ข้อสุดท้ายเลือกได้สูงสุด 3 ข้อ" : "The last question allows up to three choices.",
    ),
  );
  for (const { key, title, choices } of questionnaire(locale)) {
    const group = el("section", "survey-tally");
    group.append(el("h3", "", title));
    for (const [choice, label] of Object.entries(choices)) {
      const n = counts[key][choice] ?? 0;
      rows.push([key, choice, label, n, total]);
      const entry = el("div", "survey-count");
      const percent = total ? Math.round((n * 100) / total) : 0;
      const meter = el("progress");
      meter.max = total || 1;
      meter.value = n;
      meter.setAttribute("aria-label", label);
      entry.append(el("span", "", label), el("span", "mono", n + " · " + percent + "%"), meter);
      group.append(entry);
    }
    panel.append(group);
  }
  fields.append(panel);
  fields.closest("dialog").scrollTop = 0;
}

function team(ctx) {
  const fields = modal(t("Team & contact", "ทีมและการติดต่อ"), "", null);
  const panel = el("section", "team-panel");
  const signature = el("div", "team-head");
  signature.append(
    logo(),
    el("strong", "", "Thanawat Sukamporn"),
    el("span", "", "Tanakorn suansan"),
  );
  const contact = el("section");
  contact.append(
    el("h3", "", t("Work & partnerships", "ติดต่องานและความร่วมมือ")),
    link("mailto:" + email, email, "team-email"),
    workLink(),
  );
  contactSettings.then(async (config) => {
    if (!config?.open || ctx?.getState().role !== "owner" || !panel.isConnected) return;
    const page = await api("/contact/inbox").catch(() => null);
    if (page && panel.isConnected)
      contact.append(
        button(t("Partnership inbox", "กล่องรับเรื่อง") + " (" + page.open + ")", () =>
          inquiries(),
        ),
      );
  });
  const survey = el("section");
  const formLink = surveyLink();
  const actions = el("div", "team-survey-actions");
  const copy = button(
    t("Copy survey link", "คัดลอกลิงก์แบบสำรวจ"),
    async () => {
      await settings;
      try {
        await navigator.clipboard.writeText(formLink.href);
        copy.textContent = t("Copied", "คัดลอกแล้ว");
      } catch {
        const input = el("input");
        input.readOnly = true;
        input.setAttribute("aria-label", t("Survey link", "ลิงก์แบบสำรวจ"));
        input.value = formLink.href;
        copy.replaceWith(input);
        input.select();
      }
    },
    "text",
  );
  actions.append(copy);
  survey.append(
    formLink,
    el(
      "p",
      "small",
      t(
        "How should teams store projects and pick up work from one another?",
        "อยากให้ทีมเก็บโปรเจกต์และส่งต่องานกันแบบไหน",
      ),
    ),
    actions,
  );
  const support = el("section", "team-support");
  support.append(el("h3", "", t("Donate", "สนับสนุนทีม")));
  const inactive = el("p", "small", t("Donations are not open yet.", "ยังไม่เปิดรับเงินสนับสนุน"));
  support.append(inactive);
  panel.append(signature, contact, survey, support);
  fields.append(panel);
  fields.closest("dialog").scrollTop = 0;
  settings.then(async (options) => {
    if (!panel.isConnected) return;
    if (/^https:\/\/ko-fi\.com\/[A-Za-z0-9_]{1,40}$/.test(options?.donation_url)) {
      inactive.replaceWith(
        link(
          options.donation_url,
          t("Support this host on Ko-fi ↗", "สนับสนุนผู้ดูแลโฮสต์ผ่าน Ko-fi ↗"),
        ),
      );
    }
    if (options?.survey && ctx?.getState().role === "owner") {
      const result = await api("/community/results").catch(() => null);
      if (result && panel.isConnected) {
        actions.append(button(t("Survey results", "ผลแบบสำรวจ"), () => summary(result)));
      }
    }
  });
}

export function communityBar(ctx = null) {
  const bar = el("footer", "community-bar");
  const about = button("", () => team(ctx), "team-link");
  about.append(logo(), el("span", "", t("Team & contact", "ทีมและการติดต่อ")));
  bar.append(about, workLink(), surveyLink());
  return bar;
}
