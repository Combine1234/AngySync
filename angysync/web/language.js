import { messages } from "./messages.js";

const preference = "angysync.language";
export const languages = { en: "English", "zh-CN": "简体中文", th: "ไทย", ja: "日本語" };
const column = { "zh-CN": 0, th: 1, ja: 2 };

function supported(tag) {
  const code = tag?.toLowerCase().split("-")[0];
  if (code === "zh") return "zh-CN";
  return Object.hasOwn(languages, code) ? code : null;
}

export function preferredLanguage(linkLanguage) {
  const requested = supported(linkLanguage);
  if (requested) return requested;
  try {
    const saved = supported(localStorage.getItem(preference));
    if (saved) return saved;
  } catch {
    // Private browsing can disable persistent storage.
  }
  for (const tag of navigator.languages || [navigator.language]) {
    const code = supported(tag);
    if (code) return code;
  }
  return "en";
}

export function rememberLanguage(language) {
  if (!Object.hasOwn(languages, language)) return;
  try {
    localStorage.setItem(preference, language);
  } catch {
    // The current tab still works without a saved preference.
  }
}

// Independent of the dashboard DOM so standalone forms can use the same dictionary.
export function translate(language, source, values) {
  const translation = messages[source]?.[column[language]] ?? source;
  if (!values) return translation;
  return translation.replace(/\{(\w+)\}/g, (match, key) =>
    Object.hasOwn(values, key) ? String(values[key]) : match,
  );
}
