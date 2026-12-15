import { t } from "./i18n.js";
const key = "angysync.member";
const projectKey = "angysync.project";
const selectedKey = "angysync.browserProject";
let browserMember = "";
// Keep in-flight requests on their original project until navigation completes.
let active = sessionStorage.getItem(projectKey);
let selected = null;

export function accountToken() {
  return sessionStorage.getItem(key) || "";
}
export function memberToken() {
  return active || accountToken();
}
export function useBrowserSession(member) {
  browserMember = member;
  active = null;
  sessionStorage.removeItem(projectKey);
  sessionStorage.removeItem(key);
  sessionStorage.removeItem("angysync.signedOut");
  const [account, project] = (sessionStorage.getItem(selectedKey) || "").split("/");
  selected = account === member && project ? { project } : null;
  if (!selected) sessionStorage.removeItem(selectedKey);
}
export function saveToken(token) {
  browserMember = "";
  active = selected = null;
  sessionStorage.removeItem(projectKey);
  sessionStorage.removeItem(selectedKey);
  sessionStorage.removeItem("angysync.signedOut");
  sessionStorage.setItem(key, token);
}
export function projectAccess(entry) {
  if (entry.token) return entry.token;
  if (!browserMember || !entry.id) throw Error(t("Sign in to this workspace again."));
  return entry.id === browserMember ? "" : { project: entry.id };
}
export function currentAccess() {
  return selected || memberToken();
}
export function switchProject(access) {
  if (browserMember) {
    if (access?.project) sessionStorage.setItem(selectedKey, browserMember + "/" + access.project);
    else sessionStorage.removeItem(selectedKey);
  } else if (access === accountToken()) sessionStorage.removeItem(projectKey);
  else sessionStorage.setItem(projectKey, access);
  location.replace("/");
}
export async function signOut(revoke = true) {
  if (revoke && browserMember) await post("/auth/logout");
  browserMember = "";
  sessionStorage.setItem("angysync.signedOut", "1");
  sessionStorage.removeItem(key);
  sessionStorage.removeItem(projectKey);
  sessionStorage.removeItem(selectedKey);
  sessionStorage.removeItem("angysync.owned");
  location.replace("/");
}
export function takeInvitation() {
  const fragment = new URLSearchParams(location.hash.slice(1));
  const invite = fragment.get("invite") || "";
  if (fragment.has("invite")) history.replaceState(null, "", "/");
  return /^join_[a-zA-Z0-9_-]{43}$/.test(invite) ? invite : "";
}
const fragment = new URLSearchParams(location.hash.slice(1));
if (fragment.has("token")) {
  const supplied = fragment.get("token");
  history.replaceState(null, "", "/");
  if (
    ["localhost", "127.0.0.1"].includes(location.hostname) &&
    /^angy_[a-zA-Z0-9_-]+$/.test(supplied)
  )
    saveToken(supplied);
}

export async function request(
  path,
  method = "GET",
  data = null,
  access = path.startsWith("/auth/") ? accountToken() : currentAccess(),
  extra = {},
) {
  const headers = new Headers(extra);
  headers.set("X-AngySync-Client", "web");
  if (typeof access === "string" && access) headers.set("Authorization", "Bearer " + access);
  else if (browserMember) {
    headers.set("X-AngySync-Member", browserMember);
    if (access?.project) headers.set("X-AngySync-Project", access.project);
  }
  let body;
  if (data instanceof Blob) {
    headers.set("Content-Type", "application/octet-stream");
    body = data;
  } else if (data !== null) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(data);
  }
  const response = await fetch("/v1" + path, {
    method,
    headers,
    body,
    redirect: "error",
    cache: "no-store",
  });
  if (!response.ok) {
    const message = await response.json().catch(() => ({}));
    if (response.status === 401) {
      if ((access && access === accountToken()) || (browserMember && path !== "/auth/login"))
        await signOut(false);
      else if (active && access === active) switchProject(accountToken());
    }
    if (selected && access === selected && response.headers.has("X-AngySync-Project-Ended"))
      switchProject("");
    const detail = typeof message.detail === "string" ? message.detail : "";
    const conflict = /^Shared version is now (\d+)\. Review it before retrying\.$/.exec(detail);
    if (conflict)
      throw Error(
        t("Shared version is now {version}. Review it before retrying.", { version: conflict[1] }),
      );
    throw Error(detail ? t(detail) : t("Request failed ({status})", { status: response.status }));
  }
  return response;
}
export async function api(...args) {
  return (await request(...args)).json();
}
export const post = (path, body = {}) => api(path, "POST", body);
