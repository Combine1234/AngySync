// A fresh document gives each flow a single GIS initialization and a fresh nonce.
window.addEventListener("message", function initialize(event) {
  if (window === parent || event.origin !== location.origin || event.source !== parent) return;
  const port = event.ports[0];
  if (!port) return;
  window.removeEventListener("message", initialize);
  const { clientId, nonce, locale, linking } = event.data;
  document.documentElement.lang = locale;
  const script = document.createElement("script");
  script.src = "https://accounts.google.com/gsi/client?hl=" + encodeURIComponent(locale);
  script.onerror = () => port.postMessage({ error: true });
  script.onload = () => {
    try {
      const identity = window.google.accounts.id;
      identity.initialize({
        client_id: clientId,
        nonce,
        ux_mode: "popup",
        auto_select: false,
        callback: ({ credential }) => port.postMessage({ credential }),
      });
      identity.renderButton(document.getElementById("button"), {
        type: "standard",
        theme: "outline",
        size: "large",
        shape: "rectangular",
        text: linking ? "continue_with" : "signin_with",
        width: Math.min(400, document.documentElement.clientWidth),
        locale: locale.replace("-", "_"),
      });
      port.postMessage({ ready: true });
    } catch {
      port.postMessage({ error: true });
    }
  };
  document.head.append(script);
});
