const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const topics = {
  sponsor: ["Sponsor AngySync", "เป็นสปอนเซอร์ให้ AngySync"],
  project: ["Discuss a project", "ติดต่องาน"],
  other: ["Other inquiries", "สอบถามเรื่องอื่น"],
};
let lang = params.get("lang");
if (!["en", "th"].includes(lang)) lang = navigator.language.startsWith("th") ? "th" : "en";
let topic = Object.hasOwn(topics, params.get("topic")) ? params.get("topic") : "sponsor";
let phase = "connecting",
  busy = false,
  receipt = null;
const t = (en, th) => (lang === "th" ? th : en);
const form = $("proposal");

function render() {
  document.documentElement.lang = lang;
  document.title = t(...topics[topic]) + " · AngySync";
  document
    .querySelectorAll("[data-lang]")
    .forEach((b) => b.setAttribute("aria-pressed", String(lang === b.dataset.lang)));
  document.querySelectorAll("[data-topic]").forEach((b) => {
    b.setAttribute("aria-pressed", String(topic === b.dataset.topic));
    b.querySelector("strong").textContent = t(...topics[b.dataset.topic]);
  });
  $("title").textContent = t("Work with RoboTarn", "ร่วมงานกับ RoboTarn");
  $("about").textContent = t(
    "Help us build AngySync, bring us a project or ask the team a question.",
    "สนับสนุนการพัฒนา AngySync ชวนทีมไปทำโปรเจกต์ หรือฝากคำถามถึงเราได้ที่นี่",
  );
  $("prefer").textContent = t("Prefer to email us?", "ติดต่อทางอีเมลได้ที่");
  $("caption").textContent = topic + ".request";
  $("yourName").textContent = t("Your name", "ชื่อผู้ติดต่อ");
  $("orgLabel").textContent = t("Organization (optional)", "องค์กร (ถ้ามี)");
  $("replyTo").textContent = t("Reply email", "อีเมลสำหรับติดต่อกลับ");
  $("brief").textContent = t(
    ...{
      sponsor: ["How would you like to support AngySync?", "อยากสนับสนุน AngySync อย่างไร"],
      project: ["What would you like us to build?", "อยากให้ทีมช่วยทำอะไร"],
      other: ["How can we help?", "อยากสอบถามเรื่องอะไร"],
    }[topic],
  );
  $("message").placeholder = t(
    ...{
      sponsor: [
        "Tell us about the partnership, resources you can offer and what you hope to achieve.",
        "เล่ารูปแบบความร่วมมือ สิ่งที่อยากสนับสนุน และเป้าหมายของคุณ",
      ],
      project: [
        "Outline the work, timeline and budget if you have one.",
        "เล่าขอบเขตงาน กำหนดส่ง และงบประมาณ (ถ้ามี)",
      ],
      other: [
        "Include enough context for the team to reply.",
        "เล่ารายละเอียดที่อยากให้ทีมช่วยตอบ",
      ],
    }[topic],
  );
  $("tip").textContent = t(
    "Keep passwords and payment details private.",
    "ไม่ต้องส่งรหัสผ่านหรือข้อมูลการชำระเงิน",
  );
  $("privacy").textContent = t(
    "I agree that RoboTarn may store this inquiry in its private inbox and reply by email.",
    "ยินยอมให้ RoboTarn เก็บข้อมูลนี้ในกล่องรับเรื่องส่วนตัวของทีมและติดต่อกลับทางอีเมล",
  );
  $("submit").textContent = busy
    ? t("Sending…", "กำลังส่ง…")
    : t("Send inquiry", "ส่งข้อความถึงทีม");
  $("back").textContent = $("home").textContent = t("Back to AngySync", "กลับไปที่ AngySync");
  form.hidden = phase !== "form";
  $("result").hidden = phase === "form";
  $("topics").hidden = phase === "sent";
  $("reference").hidden = phase !== "sent";
  $("retry").hidden = phase !== "failed";
  $("retry").textContent = t("Try again", "ลองอีกครั้ง");
  $("resultTitle").textContent =
    {
      sent: t("We received your inquiry.", "ทีมได้รับข้อความแล้ว"),
      closed: t("Use the team email", "ติดต่อทีมทางอีเมล"),
      failed: t("Couldn’t connect", "เชื่อมต่อไม่ได้"),
    }[phase] || t("Connecting…", "กำลังเชื่อมต่อ…");
  $("resultHint").textContent =
    {
      sent: t(
        "Keep this reference for your follow-up. We’ll reply to the email you provided.",
        "เก็บเลขอ้างอิงนี้ไว้ใช้ติดตามเรื่อง ทีมจะตอบกลับทางอีเมลที่คุณระบุ",
      ),
      closed: t(
        "This host does not accept inquiries. You can still reach RoboTarn by email.",
        "โฮสต์นี้ไม่ได้เปิดรับแบบฟอร์ม กรุณาติดต่อ RoboTarn ทางอีเมล",
      ),
      failed: t(
        "Check your connection or send the team an email.",
        "ตรวจสอบการเชื่อมต่อหรือติดต่อทีมทางอีเมล",
      ),
    }[phase] || "";
}

for (const b of document.querySelectorAll("[data-lang],[data-topic]")) {
  b.onclick = () => {
    if (busy) return;
    if (b.dataset.lang) lang = b.dataset.lang;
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
    $("feedback").textContent = t(
      "Enter your name and at least 10 characters about your request.",
      "กรอกชื่อและรายละเอียดอย่างน้อย 10 ตัวอักษร",
    );
    $(!data.name ? "name" : "message").focus();
    return;
  }
  busy = true;
  $("feedback").textContent = "";
  for (const el of form.elements) el.disabled = true;
  render();
  try {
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
        "ตรวจอีเมลและข้อความอีกครั้ง ห้ามใส่กุญแจเข้าระบบหรือลิงก์เชิญ",
      );
      return;
    }
    if (r.status === 429) {
      $("feedback").textContent = t(
        "Our inbox is busy. Please try again later or email us.",
        "ขณะนี้มีผู้ติดต่อจำนวนมาก กรุณาลองภายหลังหรือส่งอีเมลถึงเรา",
      );
      return;
    }
    if (!r.ok) throw Error();
    const { reference } = await r.json();
    if (!/^[0-9a-f]{24}$/.test(reference)) throw Error();
    $("reference").textContent = "#" + reference;
    form.reset();
    phase = "sent";
  } catch {
    $("feedback").textContent = t(
      "Couldn’t confirm delivery. Retry or email us directly.",
      "ยังยืนยันการส่งไม่ได้ ลองส่งอีกครั้งหรือติดต่อทางอีเมล",
    );
  } finally {
    busy = false;
    for (const el of form.elements) el.disabled = false;
    render();
    if (phase === "sent") $("result").focus();
  }
};
load();
