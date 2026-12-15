const key = "angysync.member";
const projectKey = "angysync.project";
// Keep requests from this page bound to its original project until navigation completes.
let active = sessionStorage.getItem(projectKey);
export function accountToken() {
  return sessionStorage.getItem(key) || "";
}
export function memberToken() {
  return active || accountToken();
}
export function saveToken(token) {
  active = null;
  sessionStorage.removeItem(projectKey);
  sessionStorage.setItem(key, token);
}
export function switchProject(token) {
  if (token === accountToken()) sessionStorage.removeItem(projectKey);
  else sessionStorage.setItem(projectKey, token);
  location.replace("/");
}
export function signOut() {
  sessionStorage.removeItem(key);
  sessionStorage.removeItem(projectKey);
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
  token = memberToken(),
  extra = {},
) {
  const headers = new Headers(extra);
  if (token) headers.set("Authorization", "Bearer " + token);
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
    if (response.status === 401 && token) {
      if (token === accountToken()) signOut();
      else if (token === active) switchProject(accountToken());
    }
    throw Error(message.detail || "Request failed (" + response.status + ")");
  }
  return response;
}
export async function api(...args) {
  return (await request(...args)).json();
}
export const post = (path, body = {}) => api(path, "POST", body);
