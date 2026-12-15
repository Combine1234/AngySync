import { questionnaire } from "./questions.js";

const byId = (id) => document.getElementById(id);
const form = byId("surveyForm");
const progress = byId("progress");
const fields = byId("choices");
const feedback = byId("feedback");
const outcome = byId("outcome");
const preference = new URLSearchParams(location.search).get("lang");
const receiptKey = "angysync.hosting.v1";
let language = ["en", "th"].includes(preference)
  ? preference
  : navigator.language.toLowerCase().startsWith("th")
    ? "th"
    : "en";
let questions,
  step = 0,
  phase = "loading",
  busy = false,
  receipt;
const answers = {};
const t = (en, th) => (language === "th" ? th : en);

function localReceipt() {
  try {
    const saved = localStorage.getItem(receiptKey);
    return saved === "done" || /^[a-f0-9]{32}$/.test(saved) ? saved : null;
  } catch {
    return null;
  }
}

function remember(value) {
  try {
    localStorage.setItem(receiptKey, value);
  } catch {
    // Private browsing can block storage. An open form still reuses its receipt on retries.
  }
}

function row(question, key, title) {
  const control = document.createElement("input");
  control.type = question.multiple ? "checkbox" : "radio";
  control.name = question.key;
  control.value = key;
  control.checked = answers[question.key]?.includes(key) ?? false;
  const label = document.createElement("label");
  const text = document.createElement("span");
  text.textContent = title;
  label.append(control, text);
  control.onchange = () => {
    feedback.textContent = "";
    if (question.multiple && control.checked) {
      if (key === "none") {
        for (const item of fields.querySelectorAll("input")) item.checked = item === control;
      } else {
        fields.querySelector('[value="none"]').checked = false;
        if (fields.querySelectorAll("input:checked").length > 3) {
          control.checked = false;
          feedback.textContent = t("Choose up to three options.", "เลือกได้สูงสุด 3 ข้อ");
        }
      }
    }
    answers[question.key] = Array.from(
      fields.querySelectorAll("input:checked"),
      (item) => item.value,
    );
  };
  return label;
}

function showOutcome() {
  outcome.replaceChildren();
  const action = document.createElement(phase === "failed" ? "button" : "a");
  action.className = "secondary";
  if (phase === "done") {
    byId("question").textContent = t(
      "Thanks for helping shape AngySync.",
      "ขอบคุณที่ช่วยออกแบบ AngySync",
    );
    byId("hint").textContent = t(
      "Your response has been counted. Invite a teammate to share their own view, too.",
      "นับคำตอบของคุณแล้ว คุณส่งลิงก์แบบสำรวจให้เพื่อนในทีมตอบได้ด้วย",
    );
    action.href = "/";
    action.textContent = t("Back to AngySync", "กลับไปที่ AngySync");
    const share = document.createElement("button");
    share.type = "button";
    share.className = "primary";
    share.textContent = t("Copy survey link", "คัดลอกลิงก์แบบสำรวจ");
    share.onclick = async () => {
      const url = new URL("/survey/?lang=" + language, location.origin).href;
      try {
        await navigator.clipboard.writeText(url);
        share.textContent = t("Copied", "คัดลอกแล้ว");
      } catch {
        const link = document.createElement("input");
        link.readOnly = true;
        link.value = url;
        link.setAttribute("aria-label", t("Survey link", "ลิงก์แบบสำรวจ"));
        share.replaceWith(link);
        link.select();
      }
    };
    outcome.append(share);
  } else if (phase === "failed") {
    byId("question").textContent = t("Couldn’t reach the survey", "เชื่อมต่อแบบสำรวจไม่ได้");
    byId("hint").textContent = t(
      "Check your connection and try again.",
      "ตรวจสอบอินเทอร์เน็ตแล้วลองอีกครั้ง",
    );
    action.textContent = t("Retry", "ลองอีกครั้ง");
    action.onclick = load;
  } else {
    byId("question").textContent = t(
      "This host isn’t collecting responses.",
      "โฮสต์นี้ยังไม่เปิดรับคำตอบ",
    );
    byId("hint").textContent = t(
      "No workspace information has been sent. Contact RoboTarn if you have a suggestion.",
      "ไม่มีการส่งข้อมูลงานของคุณ หากมีข้อเสนอแนะติดต่อทีม RoboTarn ได้โดยตรง",
    );
    action.href = "mailto:thanawatsukamporn@gmail.com";
    action.textContent = t("Email RoboTarn", "ส่งอีเมลถึง RoboTarn");
  }
  outcome.append(action);
}

function render(focus = false) {
  document.documentElement.lang = language;
  questions = questionnaire(language);
  for (const control of document.querySelectorAll("[data-language]")) {
    control.setAttribute("aria-pressed", String(control.dataset.language === language));
  }
  const title = t("Workspace survey", "แบบสำรวจ Workspace");
  byId("kicker").textContent = title;
  document.title = title + " · AngySync";
  byId("privacy").textContent = t(
    "RoboTarn is exploring this service. We count choices only. No name, email, project or files are requested. A random receipt helps prevent duplicate submissions.",
    "แบบสำรวจแนวทางบริการของ RoboTarn ไม่มีการสมัครบริการ เรานับเฉพาะยอดรวมแต่ละตัวเลือก ไม่ขอชื่อ อีเมล โปรเจกต์หรือไฟล์ และใช้รหัสสุ่มเพื่อป้องกันการส่งซ้ำ",
  );
  byId("contact").textContent = t("Contact RoboTarn", "ติดต่อ RoboTarn");
  byId("home").textContent = t("Open AngySync ↗", "เปิด AngySync ↗");
  const active = phase === "form";
  progress.hidden = form.hidden = !active;
  outcome.hidden = active || phase === "loading";
  feedback.textContent = "";
  byId("status").textContent = active
    ? String(step + 1).padStart(2, "0") + " / " + String(questions.length).padStart(2, "0")
    : "";
  if (active) {
    const question = questions[step];
    byId("question").textContent = question.title;
    byId("hint").textContent = question.hint;
    progress.replaceChildren(
      ...questions.map((_, i) => {
        const line = document.createElement("span");
        if (i <= step) line.className = "filled";
        return line;
      }),
    );
    fields.classList.toggle("multi", !!question.multiple);
    fields.replaceChildren(
      ...Object.entries(question.choices).map(([key, title]) => row(question, key, title)),
    );
    byId("back").hidden = step === 0;
    byId("back").textContent = t("← Back", "← ย้อนกลับ");
    byId("next").textContent =
      step === questions.length - 1 ? t("Submit answers", "ส่งคำตอบ") : t("Next →", "ถัดไป →");
  } else if (phase === "loading") {
    byId("question").textContent = t("Loading survey…", "กำลังเปิดแบบสำรวจ…");
    byId("hint").textContent = "";
  } else {
    showOutcome();
  }
  if (focus) {
    byId("question").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
}

async function load() {
  phase = "loading";
  render();
  try {
    const response = await fetch("/v1/community", {
      credentials: "omit",
      cache: "no-store",
      redirect: "error",
    });
    if (!response.ok) throw Error();
    const settings = await response.json();
    phase = settings.survey ? (localReceipt() === "done" ? "done" : "form") : "closed";
  } catch {
    phase = "failed";
  }
  render();
}

for (const control of document.querySelectorAll("[data-language]")) {
  control.onclick = () => {
    if (busy) return;
    language = control.dataset.language;
    history.replaceState(null, "", location.pathname + "?lang=" + language);
    render();
  };
}
byId("back").onclick = () => {
  if (busy || step === 0) return;
  step--;
  render(true);
};

form.onsubmit = async (event) => {
  event.preventDefault();
  if (busy || phase !== "form") return;
  const key = questions[step].key;
  if (!answers[key]?.length) {
    feedback.textContent = t("Choose an option to continue.", "เลือกคำตอบก่อนดำเนินการต่อ");
    fields.querySelector("input").focus();
    return;
  }
  if (step < questions.length - 1) {
    step++;
    render(true);
    return;
  }
  if (localReceipt() === "done") {
    phase = "done";
    render(true);
    return;
  }
  busy = true;
  fields.disabled = byId("next").disabled = byId("back").disabled = true;
  byId("next").textContent = t("Sending…", "กำลังส่ง…");
  feedback.textContent = "";
  try {
    receipt ||=
      localReceipt() ??
      Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) =>
        n.toString(16).padStart(2, "0"),
      ).join("");
    remember(receipt);
    const body = { receipt };
    for (const q of questions) body[q.key] = q.multiple ? answers[q.key] : answers[q.key][0];
    const response = await fetch("/v1/community/survey", {
      method: "POST",
      redirect: "error",
      credentials: "omit",
      headers: { "Content-Type": "application/json", "X-AngySync-Client": "web" },
      body: JSON.stringify(body),
    });
    if (response.status === 429) {
      feedback.textContent = t(
        "The survey is busy. Try again later.",
        "มีผู้ตอบจำนวนมาก โปรดลองใหม่ภายหลัง",
      );
      return;
    }
    if (!response.ok || (await response.json()).accepted !== true) throw Error();
    remember("done");
    phase = "done";
    render(true);
  } catch {
    feedback.textContent = t(
      "We couldn’t confirm your response. Try sending it again.",
      "ยังยืนยันการส่งไม่ได้ กรุณาลองส่งอีกครั้ง",
    );
  } finally {
    busy = false;
    fields.disabled = byId("next").disabled = byId("back").disabled = false;
    byId("next").textContent = t("Submit answers", "ส่งคำตอบ");
  }
};
load();
