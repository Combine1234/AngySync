const key = "angysync.member";
export function memberToken() {
  return sessionStorage.getItem(key) || "";
}
export function saveToken(token) {
  sessionStorage.setItem(key, token);
}
export function signOut() {
  sessionStorage.removeItem(key);
  sessionStorage.removeItem("angysync.owned");
  location.replace("/");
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
    if (response.status === 401 && token && token === memberToken()) {
      sessionStorage.removeItem(key);
      location.replace("/");
    }
    throw Error(message.detail || "Request failed (" + response.status + ")");
  }
  return response;
}
export async function api(...args) {
  return (await request(...args)).json();
}
export const post = (path, body = {}) => api(path, "POST", body);
