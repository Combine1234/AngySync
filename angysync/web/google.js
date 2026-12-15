import { api, memberToken, post, signOut } from "./api.js";
import { locale, t } from "./i18n.js";
import { $, button, el, field, icon, modal, toast } from "./ui.js";

const endpoint = "/auth/google";

// Only the button document loads Google's SDK. Keep the credential in memory
// until the server checks it. No URL, persistent storage or global listeners.
function renderButton(host, challenge, linking, onCredential, retry) {
  const feedback = el("div", "google-feedback", t("Loading Google…"));
  feedback.setAttribute("role", "status");
  const frame = el("iframe", "google-button");
  frame.title = t(linking ? "Link Google" : "Sign in with Google");
  frame.allow = "identity-credentials-get";
  const { port1, port2 } = new MessageChannel();
  const timer = setTimeout(failed, 15000);
  function failed() {
    clearTimeout(timer);
    port1.close();
    frame.remove();
    feedback.replaceChildren(
      t("The Google button could not load."),
      button(t("Try again"), retry, "text"),
    );
  }
  port1.onmessage = async ({ data }) => {
    if (!frame.isConnected) return port1.close();
    clearTimeout(timer);
    if (data.ready) {
      feedback.textContent = "";
      return;
    }
    if (!data.credential) return failed();
    port1.close();
    frame.remove();
    feedback.textContent = t("Checking sign-in…");
    try {
      await onCredential({ nonce: challenge.nonce, credential: data.credential });
    } catch (error) {
      if (feedback.isConnected)
        feedback.replaceChildren(error.message, button(t("Try again"), retry, "text"));
    }
  };
  frame.onload = () => {
    if (frame.isConnected)
      frame.contentWindow.postMessage(
        { clientId: challenge.client_id, nonce: challenge.nonce, locale, linking },
        location.origin,
        [port2],
      );
  };
  frame.src = "/google-button.html";
  host.replaceChildren(frame, feedback);
}

export function googleLogin(signedIn) {
  const root = $("googleLogin");
  const hidden = () => $("passwordLogin").hidden || $("gate").hidden || memberToken();
  async function show() {
    root.replaceChildren();
    if (hidden() || !window.isSecureContext) return;
    const host = el("div");
    root.append(host);
    const config = await api(endpoint, "GET", null, "").catch(() => null);
    if (!config?.enabled || !host.isConnected || hidden()) return;
    if (config.invite_only === false) {
      $("entryInfo").textContent = t("Your first Google sign-in creates a private workspace.");
      $("signInTip").textContent = t(
        "Already have work here? Sign in as usual and link Google in your profile to keep it together.",
      );
    }
    const challenge = await api(endpoint + "/start", "POST", {}, "").catch(() => null);
    if (!host.isConnected || hidden()) return;
    root.append(el("div", "google-divider", t("or")));
    if (!challenge) {
      host.append(
        el(
          "div",
          "google-feedback",
          t("Google sign-in is temporarily unavailable. Try again later."),
        ),
        button(t("Try again"), show, "text"),
      );
      return;
    }
    renderButton(
      host,
      challenge,
      false,
      async (proof) => {
        const submit = $("passwordSubmit");
        if (submit.disabled || hidden()) return;
        submit.disabled = true;
        try {
          const result = await api(endpoint + "/login", "POST", proof, "");
          root.replaceChildren();
          await signedIn(result.member);
          if (result.created) toast(t("Your private workspace is ready."));
        } finally {
          submit.disabled = false;
        }
      },
      show,
    );
  }
  return show;
}

function currentPassword() {
  return field(t("Current password"), "password", {
    name: "current",
    autocomplete: "current-password",
    required: true,
    maxLength: 256,
  });
}

function connect(hasPassword, refresh) {
  const fields = modal(t("Link Google"), hasPassword ? t("Continue") : "", start);
  fields.append(
    el(
      "p",
      "",
      t("Choose your own Google account. It will open this membership and all its projects."),
    ),
  );
  const password = hasPassword ? currentPassword() : null;
  const host = el("div", "google-connect");
  fields.append(host);
  async function start() {
    const challenge = await post(
      endpoint + "/link/start",
      password ? { current: password.value } : {},
    );
    if (!host.isConnected) return false;
    if (password) {
      password.value = "";
      password.parentElement.remove();
    }
    $("submit").hidden = true;
    renderButton(
      host,
      challenge,
      true,
      async (proof) => {
        const linked = await post(endpoint + "/link", proof);
        toast(t("Google linked · {email}", { email: linked.email_hint }));
        if (host.isConnected) refresh();
      },
      () => connect(hasPassword, refresh),
    );
    return false;
  }
  if (password) password.focus();
  else
    start().catch((e) => {
      if (host.isConnected) $("formError").textContent = e.message;
    });
}

function disconnect() {
  const fields = modal(t("Unlink Google"), t("Unlink Google"), async () => {
    await post(endpoint + "/unlink", { current: password.value });
    if (!memberToken()) return signOut(false);
    toast(t("Google unlinked. All browser sessions have ended."));
  });
  fields.append(
    el("p", "", t("All browsers will sign out. Use your username and password to return.")),
  );
  const password = currentPassword();
  password.focus();
}

export function googleAccount(container, data, refresh) {
  const google = data.google;
  if (!google?.enabled && !google?.email_hint) return;
  const section = el("div", "google-account");
  if (google.email_hint) {
    const identity = el("div", "google-status", "Google · " + google.email_hint);
    identity.prepend(icon("check"));
    section.append(identity);
    if (!google.enabled)
      section.append(el("p", "small", t("Google sign-in is not enabled at this address.")));
    if (data.username) section.append(button(t("Unlink Google"), disconnect));
    else section.append(el("p", "small", t("Set up a password before unlinking Google.")));
  } else {
    section.append(
      el("strong", "", t("Sign in with Google")),
      el("p", "small", t("Link Google to return to your work on another device.")),
      button(t("Link Google"), () => connect(Boolean(data.username), refresh), "primary"),
    );
  }
  container.append(section);
}
