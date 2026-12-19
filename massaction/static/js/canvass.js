// Offline-first door canvassing.
// The walk packet is saved in IndexedDB so a canvasser can lose signal mid-turf;
// each result is queued locally and synced (deduped by client_uuid) when back online.
(function () {
  const root = document.getElementById("walk");
  const LIST_ID = Number(root.dataset.list);
  const RESULTS = [
    ["contacted", "Talked to them"], ["not_home", "Not home"], ["refused", "Refused"],
    ["left_lit", "Left literature"], ["come_back", "Come back later"], ["moved", "Moved"],
    ["inaccessible", "Can't reach door"], ["deceased", "Deceased"],
  ];
  const LABEL = Object.fromEntries(RESULTS);
  const $ = (id) => document.getElementById(id);
  const esc = MA.esc;

  // ---- IndexedDB ---------------------------------------------------------
  const dbp = new Promise((resolve, reject) => {
    const req = indexedDB.open("massaction", 1);
    req.onupgradeneeded = () => {
      req.result.createObjectStore("packets");
      req.result.createObjectStore("queue", { keyPath: "client_uuid" });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  async function idb(store, mode, fn) {
    const db = await dbp;
    return new Promise((resolve, reject) => {
      const tx = db.transaction(store, mode);
      const r = fn(tx.objectStore(store));
      tx.oncomplete = () => resolve(r && r.result);
      tx.onerror = () => reject(tx.error);
    });
  }
  const putPacket = (p) => idb("packets", "readwrite", (s) => s.put(p, LIST_ID));
  const getPacket = () => idb("packets", "readonly", (s) => s.get(LIST_ID));
  const enqueue = (a) => idb("queue", "readwrite", (s) => s.put(a));
  const allQueued = () => idb("queue", "readonly", (s) => s.getAll());
  const dequeue = (ids) => idb("queue", "readwrite", (s) => ids.forEach((id) => s.delete(id)));

  const uuid = () => (crypto.randomUUID ? crypto.randomUUID()
    : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
        const r = (Math.random() * 16) | 0; return (c === "x" ? r : (r & 3) | 8).toString(16); }));

  // ---- state ---------------------------------------------------------------
  let packet = null;
  let map = null, markers = {};

  async function load() {
    try {
      const fresh = await MA.api(`/api/lists/${LIST_ID}/packet`);
      // Re-apply any results still waiting to sync so they don't "un-finish".
      const q = (await allQueued()).filter((a) => a.list_id === LIST_ID);
      applyLocal(fresh, q);
      packet = fresh;
      await putPacket(packet);
    } catch (e) {
      packet = await getPacket();
      if (!packet) {
        $("doors").innerHTML = '<div class="card">Can\'t load this list offline yet. Open it once with signal so it saves to your phone.</div>';
        return;
      }
    }
    render();
    refreshSync();
  }

  function applyLocal(p, attempts) {
    const byId = {};
    p.households.forEach((h) => h.voters.forEach((v) => (byId[v.id] = v)));
    attempts.forEach((a) => {
      const v = byId[a.voter_id];
      if (v) { v.last_result = a.result; v.done = a.result !== "come_back"; }
    });
  }

  // ---- rendering -------------------------------------------------------------
  const doorDone = (h) => h.voters.every((v) => v.done);

  function render() {
    const total = packet.households.length;
    const done = packet.households.filter(doorDone).length;
    $("bar").style.width = total ? (done / total) * 100 + "%" : "0";
    $("progress-text").textContent = `${done} of ${total} doors done`;
    const hide = $("hide-done").checked;
    const next = packet.households.findIndex((h) => !doorDone(h));
    $("doors").innerHTML = packet.households.map((h, i) => {
      if (hide && doorDone(h)) return "";
      const names = h.voters.map((v) =>
        `${esc(v.name)}${v.unit ? ` <small>#${esc(v.unit)}</small>` : ""}${v.last_result ? ` <span class="pill ${v.done ? "ok" : "warn"}">${esc(LABEL[v.last_result] || v.last_result)}</span>` : ""}`
      ).join("<br>");
      return `<div class="card tight door ${doorDone(h) ? "done" : ""} ${i === next ? "current" : ""}" data-i="${i}">
        <div class="row"><b class="grow">${esc(h.address)}</b><small>${h.voters.length} voter${h.voters.length > 1 ? "s" : ""}</small></div>
        <div style="margin-top:.3rem">${names}</div></div>`;
    }).join("") || '<div class="card">All done! 🎉 Sync your results and head back.</div>';
    document.querySelectorAll(".door").forEach((el) => (el.onclick = () => openDoor(Number(el.dataset.i))));
    if (packet.survey && packet.survey.script) {
      $("script").classList.remove("hidden");
      $("script").innerHTML = `<details><summary><b>Script</b></summary><div class="script" style="margin-top:.5rem">${esc(fill(packet.survey.script, ""))}</div></details>`;
    }
    if (map) paintMarkers();
  }

  function fill(t, first) {
    return (t || "").replaceAll("{first_name}", first || "there").replaceAll("{last_name}", "")
      .replaceAll("{volunteer}", packet.volunteer).replaceAll("{chapter}", packet.chapter);
  }

  // ---- door sheet ------------------------------------------------------------
  function closeSheet() { $("sheet").classList.add("hidden"); $("backdrop").classList.add("hidden"); }
  $("backdrop").onclick = closeSheet;

  function openDoor(i) {
    const h = packet.households[i];
    const nav = h.lat ? `https://www.google.com/maps/dir/?api=1&destination=${h.lat},${h.lng}`
                      : `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(h.address + ", " + (h.city || "") + " MA")}`;
    $("sheet").innerHTML = `
      <div class="row"><h2 class="grow" style="margin:0">${esc(h.address)}</h2><button class="small" id="x">Close</button></div>
      <p class="row"><a class="btn small" target="_blank" rel="noopener" href="${nav}">Directions</a>
        <button class="small" id="nobody">Nobody home (all)</button>
        <button class="small" id="lit">Left lit (all)</button></p>
      ${h.voters.map((v) => `<div class="card tight door ${v.done ? "done" : ""}" data-v="${v.id}">
          <div class="row"><b class="grow">${esc(v.name)}${v.unit ? ` <small>#${esc(v.unit)}</small>` : ""}</b>
          <small>${v.age ? v.age + " · " : ""}${esc(v.party || "")}</small></div>
          ${v.last_result ? `<small>Last: ${esc(LABEL[v.last_result] || v.last_result)}</small>` : ""}</div>`).join("")}`;
    $("sheet").classList.remove("hidden"); $("backdrop").classList.remove("hidden");
    $("x").onclick = closeSheet;
    $("nobody").onclick = () => recordMany(h, "not_home");
    $("lit").onclick = () => recordMany(h, "left_lit");
    $("sheet").querySelectorAll("[data-v]").forEach((el) =>
      (el.onclick = () => openVoter(i, h.voters.find((v) => v.id === Number(el.dataset.v)))));
  }

  function questionHTML(q) {
    if (q.kind === "text") return `<label>${esc(q.prompt)}</label><input name="q_${q.id}">`;
    const opts = q.kind === "scale" ? ["1", "2", "3", "4", "5"] : q.options;
    return `<label>${esc(q.prompt)}</label><div class="choices">${opts.map((o) =>
      `<label><input type="radio" name="q_${q.id}" value="${esc(o)}"><span>${esc(o)}</span></label>`).join("")}</div>`;
  }

  function openVoter(i, v) {
    const s = packet.survey;
    $("sheet").innerHTML = `
      <div class="row"><h2 class="grow" style="margin:0">${esc(v.name)}</h2><button class="small" id="back">Back</button></div>
      <form id="vform">
        <label>Result</label>
        <div class="choices">${RESULTS.map(([k, l]) =>
          `<label><input type="radio" name="result" value="${k}" ><span>${l}</span></label>`).join("")}</div>
        <div id="survey-block" class="hidden">
          ${s ? `<div class="script" style="margin-top:.8rem">${esc(fill(s.script, v.first_name))}</div>` : ""}
          ${s ? s.questions.map(questionHTML).join("") : ""}
          ${v.has_phone ? "" : '<label>Phone (if they share it)</label><input name="phone" inputmode="tel">'}
        </div>
        <label>Notes</label><textarea name="notes" placeholder="Anything the next volunteer should know"></textarea>
        <label class="check"><input type="checkbox" name="dnc"> Asked not to be contacted again</label>
        <p><button class="primary big" type="submit">Save</button></p>
      </form>`;
    $("back").onclick = () => openDoor(i);
    const form = $("vform");
    form.querySelectorAll('input[name="result"]').forEach((r) =>
      (r.onchange = () => $("survey-block").classList.toggle("hidden", r.value !== "contacted")));
    form.onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      const result = fd.get("result");
      if (!result) { alert("Pick a result."); return; }
      const answers = {};
      if (s && result === "contacted") s.questions.forEach((q) => { const a = fd.get("q_" + q.id); if (a) answers[q.id] = a; });
      await record(v, result, { notes: fd.get("notes"), answers, phone: fd.get("phone"), do_not_contact: !!fd.get("dnc") });
      const h = packet.households[i];
      if (doorDone(h)) { closeSheet(); } else { openDoor(i); }
    };
  }

  async function record(v, result, extra = {}) {
    const a = { client_uuid: uuid(), list_id: LIST_ID, voter_id: v.id, result,
      contacted_at: new Date().toISOString().slice(0, 19).replace("T", " "), ...extra };
    await enqueue(a);
    v.last_result = result; v.done = result !== "come_back";
    await putPacket(packet);
    render();
    sync();
  }

  async function recordMany(h, result) {
    for (const v of h.voters) if (!v.done) await record(v, result);
    closeSheet();
  }

  // ---- sync ----------------------------------------------------------------------
  let syncing = false;
  async function refreshSync() {
    const n = (await allQueued()).length;
    $("sync-text").textContent = n ? `${n} waiting to sync` : "All synced ✓";
  }
  async function sync() {
    if (syncing || !navigator.onLine) return refreshSync();
    syncing = true;
    try {
      const q = await allQueued();
      if (q.length) {
        const res = await MA.api("/api/sync", { method: "POST", body: JSON.stringify({ attempts: q }) });
        await dequeue(res.accepted.filter(Boolean));
      }
    } catch (e) { /* stay queued */ }
    syncing = false;
    refreshSync();
  }
  $("sync-btn").onclick = sync;
  addEventListener("online", sync);
  setInterval(sync, 60000);
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && sync());

  // ---- controls ------------------------------------------------------------------
  $("hide-done").onchange = render;
  $("next-btn").onclick = () => {
    const i = packet.households.findIndex((h) => !doorDone(h));
    if (i >= 0) openDoor(i);
  };
  $("toggle-map").onclick = () => {
    const el = $("map");
    el.classList.toggle("hidden");
    if (!el.classList.contains("hidden") && !map && window.L) {
      map = L.map("map");
      const tiles = JSON.parse(root.dataset.tiles);
      L.tileLayer(tiles.url, { maxZoom: 19, attribution: tiles.attribution,
        referrerPolicy: "strict-origin-when-cross-origin" }).addTo(map);
      map.locate({ watch: true, enableHighAccuracy: true });
      let me = null;
      map.on("locationfound", (e) => { me ? me.setLatLng(e.latlng) : (me = L.circleMarker(e.latlng, { radius: 7, color: "#1a73e8", fillOpacity: 1 }).addTo(map)); });
      paintMarkers(true);
    } else if (map) { map.invalidateSize(); }
  };
  function paintMarkers(fit) {
    Object.values(markers).forEach((m) => m.remove());
    markers = {};
    const pts = [];
    packet.households.forEach((h, i) => {
      if (!h.lat) return;
      const m = L.circleMarker([h.lat, h.lng], { radius: 8, weight: 2, color: "#fff",
        fillColor: doorDone(h) ? "#1f7a4d" : "#d1202f", fillOpacity: .9 }).addTo(map);
      m.on("click", () => openDoor(i));
      markers[i] = m; pts.push([h.lat, h.lng]);
    });
    if (fit && pts.length) map.fitBounds(pts, { padding: [20, 20] });
  }

  load();
})();
