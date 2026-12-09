// Shared helpers: service worker registration, online badge, CSRF fetch wrapper.
(function () {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  const net = document.getElementById("net");
  function paint() {
    if (!net) return;
    const on = navigator.onLine;
    net.textContent = on ? "online" : "offline";
    net.classList.toggle("offline", !on);
  }
  addEventListener("online", paint);
  addEventListener("offline", paint);
  paint();
})();

window.MA = {
  csrf: () => document.querySelector('meta[name="csrf-token"]').content,
  async api(url, opts = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      ...opts,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": MA.csrf(), ...(opts.headers || {}) },
    });
    if (!res.ok) throw new Error(res.status + " " + res.statusText);
    return res.json();
  },
  esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  },
};
