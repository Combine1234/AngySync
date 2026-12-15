import { t, quantity } from "./i18n.js";
import { accountToken, api, post, memberToken, useBrowserSession, signOut } from "./api.js";
import { $, button, copyField, el, field, icon, modal, toast } from "./ui.js";
import { pairPanel } from "./pairing.js";
import { googleAccount, googleLogin } from "./google.js";
import { communityBar } from "./community.js";

function readyForPassword() {
  if (!window.isSecureContext)
    throw Error(t("Use the HTTPS workspace address or open it on localhost."));
}

export function signInForm(enter) {
  document.querySelector(".gate-main").append(communityBar());
  const form = $("passwordLogin");
  const error = $("passwordError");
  const submit = $("passwordSubmit");
  const toggle = $("tokenMode");
  let version = 0;
  let checked = false;
  async function signedIn(member) {
    ++version;
    form.reset();
    $("googleLogin").replaceChildren();
    useBrowserSession(member);
    await enter();
  }
  const google = googleLogin(signedIn);
  function choose(mode, token = false, preserve = false) {
    version++;
    const login = mode === "login";
    form.hidden = !login || token;
    toggle.hidden = !login;
    toggle.textContent = token ? t("Back to sign in") : t("Use a member token");
    $("commandStep").hidden = !login || !token;
    $("login").hidden = login && !token;
    error.textContent = "";
    if (!preserve) form.reset();
    if (checked) google();
    if (login) {
      if (!preserve) $("login").elements.key.value = "";
      $("loginError").textContent = "";
      $("entryTitle").textContent = token ? t("Use a member token") : t("Open your workspace");
      $("entryInfo").textContent = token
        ? t("Use your private key from a connected folder.")
        : t("Sign in to return to your tasks, files and history.");
    }
  }
  toggle.onclick = () => {
    choose("login", !form.hidden);
    (form.hidden ? $("login").elements.key : form.elements.username).focus();
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    ++version;
    error.textContent = "";
    submit.disabled = true;
    try {
      readyForPassword();
      const result = await api(
        "/auth/login",
        "POST",
        {
          username: form.elements.username.value.trim(),
          password: form.elements.password.value,
        },
        "",
      );
      await signedIn(result.member);
    } catch (e) {
      error.textContent = e.message;
      form.elements.password.value = "";
      form.elements.password.focus();
    } finally {
      submit.disabled = false;
    }
  };
  async function restore() {
    const attempt = version;
    const session = sessionStorage.getItem("angysync.signedOut")
      ? null
      : await api("/auth/session", "GET", null, "").catch(() => null);
    checked = true;
    if (session?.browser && attempt === version && !memberToken() && !form.hidden)
      return signedIn(session.member);
    google();
  }
  choose("login");
  return {
    choose,
    restore,
    translate(mode) {
      document.querySelector(".gate-main .community-bar")?.replaceWith(communityBar());
      choose(mode, mode === "login" && form.hidden, true);
    },
  };
}

function accountForm(ctx, username) {
  const changing = Boolean(username);
  const display = ctx.member(ctx.getState().me).display;
  const fields = modal(
    changing ? t("Change password") : t("Set up sign-in"),
    changing ? t("Change password") : t("Save sign-in"),
    async () => {
      readyForPassword();
      if (password.value !== repeat.value) throw Error(t("The new passwords do not match."));
      if ([...password.value].length < 15) throw Error(t("Use at least 15 characters."));
      if (changing) {
        await post("/auth/password", { current: current.value, password: password.value });
        if (!memberToken()) return signOut(false);
        toast(t("Password changed. Other browser sessions have ended."));
      } else {
        const result = await post("/auth/account", {
          username: name.value.trim(),
          password: password.value,
        });
        toast(
          t("Sign-in saved for {name}. You can now sign in on another device.", {
            name: result.username,
          }),
        );
      }
    },
  );
  fields.append(
    el(
      "p",
      "",
      changing
        ? t(
            "Changing your password signs you out of all browser sessions. Your tasks and files stay here.",
          )
        : t("Keep your current membership, work log and files when you sign in on another device."),
    ),
  );
  const name = field(t("Username"), "text", {
    name: "username",
    autoCapitalize: "none",
    autocomplete: "username",
    spellcheck: false,
    value:
      username ||
      display
        .normalize("NFKC")
        .replace(/[^\p{L}\p{M}\p{N}_.-]+/gu, "-")
        .slice(0, 48),
    required: true,
    readOnly: changing,
    minLength: 3,
    maxLength: 48,
  });
  if (!changing)
    fields.append(el("p", "small", t("Use 3–48 letters, numbers, dots, underscores or hyphens.")));
  const current = changing
    ? field(t("Current password"), "password", {
        name: "current",
        autocomplete: "current-password",
        required: true,
        maxLength: 256,
      })
    : null;
  const options = { required: true, autocomplete: "new-password", minLength: 15, maxLength: 256 };
  const password = field(t("New password"), "password", { ...options, name: "password" });
  fields.append(el("p", "small", t("Use at least 15 characters. Spaces are welcome.")));
  const repeat = field(t("Confirm password"), "password", { ...options, name: "repeat" });
  (changing ? current : name).focus();
}

export function account(ctx, joined = false) {
  const state = ctx.getState();
  const fields = modal(
    joined ? t("Welcome to {name}", { name: state.room.name }) : t("Account and connection"),
    "",
    null,
  );
  const token = memberToken();
  const profile = el("section", "sign-profile");
  const title = el(
    "strong",
    "account-identity",
    ctx.member(state.me).display + " · " + state.room.name,
  );
  const accountInfo = el("div", "account-info");
  accountInfo.append(el("p", "small", t("Checking sign-in…")));
  profile.append(title, accountInfo);
  fields.append(profile);
  api("/auth/session")
    .then((data) => {
      if (!profile.isConnected) return;
      accountInfo.replaceChildren();
      googleAccount(accountInfo, data, () => account(ctx, joined));
      const sessions = quantity(
        data.devices,
        "{count} browser session",
        "{count} browser sessions",
      );
      if (data.username) {
        accountInfo.append(
          el("p", "small", "@" + data.username + " · " + sessions),
          button(t("Change password"), () => accountForm(ctx, data.username)),
        );
      } else {
        accountInfo.append(
          el(
            "p",
            "small",
            t(
              "Save a username and password to return on any device. Keep your membership and work history.",
            ),
          ),
          button(
            t("Set up sign-in"),
            () => accountForm(ctx, null),
            data.google?.enabled ? "secondary" : "primary",
          ),
        );
        if (data.devices) accountInfo.append(el("p", "small", sessions));
      }
      if (data.devices)
        accountInfo.append(
          button(
            t("Sign out all devices"),
            () => {
              const confirm = modal(
                t("Sign out all devices?"),
                t("Sign out all devices"),
                async () => {
                  await post("/auth/logout-all");
                  if (!token) return signOut(false);
                  toast(t("All browser sessions have ended."));
                },
              );
              confirm.append(
                el(
                  "p",
                  "",
                  t(
                    "This ends your browser sessions on every device. CLI access and linked agents stay connected.",
                  ),
                ),
              );
            },
            "danger",
          ),
        );
    })
    .catch((e) => {
      if (profile.isConnected) accountInfo.replaceChildren(el("p", "error", e.message));
    });
  if (joined) pairPanel(ctx, fields);
  if (token) {
    const reveal = button(
      t("Show private member token"),
      () => {
        const secrets = modal(t("Private member token"), "", null);
        secrets.append(
          el(
            "p",
            "",
            token === accountToken()
              ? t(
                  "This key opens your workspace. Save it privately. For a coding agent, use Connect agent instead.",
                )
              : t(
                  "This key opens this project only. Use your original account to return to your project list.",
                ),
          ),
        );
        copyField(t("Private member token"), token);
      },
      "text",
    );
    fields.append(reveal);
  }
  const exit = button(
    token ? t("Sign out of this tab") : t("Sign out of this device"),
    () => signOut(),
    "danger",
  );
  exit.prepend(icon("login"));
  const actions = el("div", "account-exit");
  actions.append(el("span", "small mono", location.host), exit);
  fields.append(actions);
  if (!joined) fields.append(communityBar(ctx));
}
