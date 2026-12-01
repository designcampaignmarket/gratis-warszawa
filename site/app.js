/* Gratis Warszawa — logika strony. Teksty zewnętrzne wyłącznie przez textContent. */
(() => {
  "use strict";

  const DATA_URL = "data/offers.json";
  const TZ = "Europe/Warsaw";
  const STALE_HOURS = 36;
  const LS_FAV = "gw:list:v1";
  const LS_FILTERS = "gw:filters:v1";
  const TYPES = [["all", "Wszystkie"], ["1+1", "1+1"], ["2+2", "2+2"], ["3+3", "3+3"], ["4+4", "4+4"], ["5+5", "5+5"], ["drugi-za-1zl", "Drugi za 1 zł"], ["rabat-50", "−50% i więcej"]];

  const $ = (id) => document.getElementById(id);
  const el = { meta: $("meta"), share: $("share"), stale: $("stale"), types: $("types"), q: $("q"), store: $("store"),
    cat: $("cat"), when: $("when"), sort: $("sort"), other: $("other"), favOnly: $("favOnly"), count: $("count"),
    state: $("state"), list: $("lista"), sources: $("sources"), shopping: $("shopping"), tpl: $("tpl-card") };

  let data = null;
  let filters = { type: "all", q: "", store: "", cat: "", when: "current", sort: "end", other: false, favOnly: false };
  let saved = {};

  // ---------- pomocnicze ----------
  const safeStorage = {
    get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* tryb prywatny */ } },
  };

  function todayWarsaw() {
    const p = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
    return p; // RRRR-MM-DD
  }
  function fmtDate(iso) {
    if (!iso) return "?";
    const [y, m, d] = iso.split("-");
    return `${d}.${m}.${y}`;
  }
  function fmtDateTime(iso) {
    try {
      return new Intl.DateTimeFormat("pl-PL", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
    } catch { return iso; }
  }
  function zl(gr) {
    if (gr === null || gr === undefined) return null;
    return (gr / 100).toFixed(2).replace(".", ",") + " zł";
  }
  function safeUrl(u) {
    try { const x = new URL(u); return x.protocol === "https:" ? x.href : null; } catch { return null; }
  }
  function status(o, today) {
    if (o.valid_to < today) return "expired";
    if (o.valid_from && o.valid_from > today) return "future";
    return "current";
  }
  function plural(n, one, few, many) {
    const m10 = n % 10, m100 = n % 100;
    if (n === 1) return one;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
    return many;
  }
  function toast(msg) {
    const t = document.createElement("div");
    t.className = "toast"; t.setAttribute("role", "status"); t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 2600);
  }
  function setState(kind, title, text, retry) {
    el.state.className = "state" + (kind === "error" ? " state--error" : "");
    el.state.replaceChildren();
    if (!kind) return;
    const h = document.createElement("strong"); h.textContent = title; el.state.appendChild(h);
    if (text) { const p = document.createElement("p"); p.textContent = text; el.state.appendChild(p); }
    if (retry) {
      const b = document.createElement("button"); b.type = "button"; b.className = "btn"; b.textContent = "Spróbuj ponownie";
      b.addEventListener("click", load); el.state.appendChild(b);
    }
  }

  // ---------- filtry ----------
  function buildTypeChips() {
    el.types.replaceChildren();
    for (const [v, label] of TYPES) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "chip"; b.textContent = label; b.dataset.v = v;
      b.setAttribute("aria-pressed", String(filters.type === v));
      b.addEventListener("click", () => { filters.type = v; persist(); buildTypeChips(); render(); });
      el.types.appendChild(b);
    }
  }
  function fillSelect(sel, values, current) {
    const first = sel.options[0];
    sel.replaceChildren(first);
    for (const v of values) { const o = document.createElement("option"); o.value = v; o.textContent = v; sel.appendChild(o); }
    sel.value = values.includes(current) ? current : "";
  }
  function persist() { safeStorage.set(LS_FILTERS, filters); }

  function applyFilters(offers) {
    const today = todayWarsaw();
    const q = filters.q.trim().toLocaleLowerCase("pl");
    let out = offers.filter((o) => {
      const st = status(o, today);
      if (st === "expired") return false;
      if (filters.when !== "all" && st !== filters.when) return false;
      const second = o.promo_kind === "second_for" || o.promo_kind === "discount";
      if (!filters.other && !o.is_equal_promo && !second) return false;
      if (filters.type !== "all" && o.promo_type !== filters.type) return false;
      if (filters.store && o.store !== filters.store) return false;
      if (filters.cat && o.category !== filters.cat) return false;
      if (filters.favOnly && !saved[o.id]) return false;
      if (q && !(`${o.product_name_pl} ${o.pack_size || ""} ${o.store}`.toLocaleLowerCase("pl").includes(q))) return false;
      return true;
    });
    const big = Number.MAX_SAFE_INTEGER;
    const cmp = {
      end: (a, b) => a.valid_to.localeCompare(b.valid_to) || a.product_name_pl.localeCompare(b.product_name_pl, "pl"),
      unit: (a, b) => (a.effective_unit_price_grosz ?? big) - (b.effective_unit_price_grosz ?? big),
      saving: (a, b) => (b.savings_grosz ?? -1) - (a.savings_grosz ?? -1),
      name: (a, b) => a.product_name_pl.localeCompare(b.product_name_pl, "pl"),
    }[filters.sort] || (() => 0);
    return out.sort(cmp);
  }

  // ---------- karty ----------
  function card(o, today) {
    const node = el.tpl.content.firstElementChild.cloneNode(true);
    const q = (s) => node.querySelector(s);
    q(".badge").textContent = o.promo_label;
    if (o.promo_kind === "second_for") q(".badge").classList.add("badge--second");
    else if (o.promo_kind === "discount") q(".badge").classList.add("badge--discount");
    else if (!o.is_equal_promo) q(".badge").classList.add("badge--other");
    q(".store").textContent = o.store;
    q(".name").textContent = o.product_name_pl;
    q(".pack").textContent = o.pack_size || "";
    if (!o.pack_size) q(".pack").remove();

    const img = (typeof o.image_url === "string" && /^img\/[a-z]+\/[0-9a-f]{16}\.jpg$/.test(o.image_url)) ? o.image_url : safeUrl(o.image_url);
    const ph = q(".ph");
    if (img) {
      const i = document.createElement("img");
      i.src = img; i.alt = o.product_name_pl; i.loading = "lazy"; i.decoding = "async"; i.referrerPolicy = "no-referrer";
      i.addEventListener("error", () => { i.remove(); const s = document.createElement("span"); s.textContent = o.promo_type; ph.appendChild(s); });
      ph.replaceChildren(i); ph.classList.add("ph--img"); ph.removeAttribute("aria-hidden");
    } else {
      q(".ph span").textContent = o.promo_kind === "second_for" ? "2. za 1 zł" : o.promo_kind === "discount" ? o.promo_label : o.promo_type;
    }

    const units = o.paid_qty + o.free_qty;
    if (o.promo_kind === "discount") {
      if (o.bundle_price_grosz != null) {
        q(".price__bundle").textContent = `${zl(o.bundle_price_grosz)}`;
        q(".price__unit").textContent = o.regular_unit_price_grosz != null ? `zamiast ${zl(o.regular_unit_price_grosz)}` : "";
        q(".price__save").textContent = o.savings_grosz != null ? `oszczędzasz ${zl(o.savings_grosz)}` : "";
      } else {
        q(".price__bundle").textContent = `Rabat ${o.promo_label}`;
        q(".price__unit").textContent = "Cena — sprawdź w gazetce";
        q(".price__save").remove();
      }
    } else if (o.bundle_price_grosz != null) {
      q(".price__bundle").textContent = `${units} szt. za ${zl(o.bundle_price_grosz)}`;
      q(".price__unit").textContent = o.effective_unit_price_grosz != null ? `= ${zl(o.effective_unit_price_grosz)} / szt.` : "";
      q(".price__save").textContent = o.regular_unit_price_grosz != null
        ? `cena regularna ${zl(o.regular_unit_price_grosz)}/szt.${o.savings_grosz != null ? ` · oszczędzasz ${zl(o.savings_grosz)}` : ""}` : "";
    } else if (o.promo_kind === "second_for") {
      q(".price__bundle").textContent = "Druga sztuka za 1 zł";
      q(".price__unit").textContent = "Cena — sprawdź w gazetce";
      q(".price__save").remove();
    } else {
      q(".price__bundle").textContent = `Kupujesz ${o.paid_qty}, dostajesz ${units} szt.`;
      q(".price__unit").textContent = "Cena — sprawdź w gazetce";
      q(".price__save").remove();
    }

    const st = status(o, today);
    q(".dates").textContent = st === "future"
      ? `Od ${fmtDate(o.valid_from)} do ${fmtDate(o.valid_to)}`
      : `Ważna do ${fmtDate(o.valid_to)}${o.valid_from ? ` (od ${fmtDate(o.valid_from)})` : ""}`;

    const tags = q(".tags");
    const addTag = (t, ok) => { const li = document.createElement("li"); li.textContent = t; if (ok) li.className = "ok"; tags.appendChild(li); };
    if (st === "future") addTag("Wkrótce", true);
    if (o.loyalty_required) addTag("Z kartą / aplikacją");
    if (o.coupon_required) addTag("Wymaga kuponu");
    if (o.purchase_limit) addTag(`Limit ${o.purchase_limit}`);
    if (o.conditions_pl && /łączyć/.test(o.conditions_pl)) addTag("Można łączyć rodzaje", true);
    if (o.verification_status === "auto_extracted") addTag("Odczyt automatyczny — sprawdź w gazetce");
    if (o.verification_status === "stale") { addTag("Nieodświeżone"); node.classList.add("card--stale"); }
    if (!tags.children.length) tags.remove();

    const a = q(".btn--src");
    const href = safeUrl(o.source_url);
    if (href) { a.href = href; a.setAttribute("aria-label", `Oryginalna gazetka: ${o.product_name_pl} (${o.store}), otwiera się w nowej karcie`); }
    else a.remove();

    const fav = q(".btn--fav");
    const setFav = () => { const on = !!saved[o.id]; fav.setAttribute("aria-pressed", String(on)); fav.textContent = on ? "★ Na liście" : "☆ Na listę"; };
    setFav();
    fav.addEventListener("click", () => {
      if (saved[o.id]) delete saved[o.id];
      else saved[o.id] = { store: o.store, name: o.product_name_pl, promo: o.promo_label, to: o.valid_to };
      safeStorage.set(LS_FAV, saved); setFav(); renderShopping();
      if (filters.favOnly) render();
    });
    return node;
  }

  function render() {
    if (!data) return;
    const today = todayWarsaw();
    const items = applyFilters(data.offers);
    el.list.replaceChildren(...items.map((o) => card(o, today)));
    el.count.textContent = items.length ? `${items.length} ${plural(items.length, "oferta", "oferty", "ofert")}` : "";
    if (!items.length) {
      const anyCurrent = data.offers.some((o) => status(o, today) === "current");
      setState("empty", "Brak ofert dla wybranych filtrów",
        anyCurrent ? "Zmień filtry lub wyczyść wyszukiwanie." :
          "Obecnie nie znaleźliśmy potwierdzonych promocji tego typu. Sprawdź „Wkrótce” albo zaznacz „Pokaż też 2+1, 3+1”.");
    } else setState(null);
  }

  function renderSources() {
    const names = { ok: "działa", partial: "w weryfikacji", error: "błąd", unsupported: "nieobsługiwany" };
    el.sources.replaceChildren(...data.sources.map((s) => {
      const li = document.createElement("li");
      const b = document.createElement("strong"); b.textContent = s.store;
      const st = document.createElement("span"); st.className = `st st--${s.status}`; st.textContent = names[s.status] || s.status;
      const c = document.createElement("span"); c.textContent = `${s.offer_count} ${plural(s.offer_count, "oferta", "oferty", "ofert")}`;
      li.append(b, st, c);
      const info = [];
      if (s.last_success_at) info.push(`ostatnio pobrano: ${fmtDateTime(s.last_success_at)}`);
      if (s.note) info.push(s.note);
      if (s.status !== "ok" && s.error_summary) info.push(s.error_summary);
      if (info.length) { const sm = document.createElement("small"); sm.textContent = info.join(" · "); li.appendChild(sm); }
      return li;
    }));
  }

  function renderShopping() {
    const today = todayWarsaw();
    const entries = Object.entries(saved).filter(([, v]) => !v.to || v.to >= today);
    el.shopping.replaceChildren();
    if (!entries.length) { const p = document.createElement("p"); p.className = "hint"; p.textContent = "Lista jest pusta."; el.shopping.appendChild(p); return; }
    const byStore = {};
    for (const [id, v] of entries) (byStore[v.store] ||= []).push([id, v]);
    for (const store of Object.keys(byStore).sort((a, b) => a.localeCompare(b, "pl"))) {
      const h = document.createElement("h3"); h.className = "shop-store"; h.textContent = store;
      const ul = document.createElement("ul"); ul.className = "shop-list";
      for (const [id, v] of byStore[store]) {
        const li = document.createElement("li");
        const span = document.createElement("span"); span.textContent = `${v.name} — ${v.promo} (do ${fmtDate(v.to)})`;
        const rm = document.createElement("button"); rm.type = "button"; rm.textContent = "✕"; rm.setAttribute("aria-label", `Usuń ${v.name} z listy`);
        rm.addEventListener("click", () => { delete saved[id]; safeStorage.set(LS_FAV, saved); renderShopping(); render(); });
        li.append(span, rm); ul.appendChild(li);
      }
      el.shopping.append(h, ul);
    }
  }

  function renderMeta() {
    const today = todayWarsaw();
    const current = data.offers.filter((o) => status(o, today) === "current" && (o.is_equal_promo || o.promo_kind === "second_for" || o.promo_kind === "discount")).length;
    const last = data.last_success_at ? fmtDateTime(data.last_success_at) : "brak";
    el.meta.textContent = `Aktualne oferty: ${current} · aktualizacja: ${last}`;
    const ageH = data.last_success_at ? (Date.now() - new Date(data.last_success_at).getTime()) / 36e5 : Infinity;
    if (ageH > STALE_HOURS) {
      el.stale.hidden = false;
      el.stale.textContent = `Dane mogą być nieaktualne — ostatnie udane pobranie: ${last}. Wygasłe promocje są automatycznie ukrywane.`;
    } else el.stale.hidden = true;
  }

  async function load() {
    setState("loading", "Ładowanie promocji…");
    el.list.replaceChildren(...Array.from({ length: 4 }, () => { const li = document.createElement("li"); li.className = "skeleton"; return li; }));
    try {
      const r = await fetch(DATA_URL, { cache: "no-cache" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      if (!d || !Array.isArray(d.offers) || !Array.isArray(d.sources)) throw new Error("Niepoprawny format danych");
      data = d;
    } catch (e) {
      el.list.replaceChildren();
      el.meta.textContent = "Nie udało się wczytać danych";
      setState("error", "Błąd połączenia", "Sprawdź internet i spróbuj ponownie.", true);
      return;
    }
    const stores = [...new Set(data.offers.map((o) => o.store))].sort((a, b) => a.localeCompare(b, "pl"));
    const cats = [...new Set(data.offers.map((o) => o.category).filter(Boolean))].sort((a, b) => a.localeCompare(b, "pl"));
    fillSelect(el.store, stores, filters.store);
    fillSelect(el.cat, cats, filters.cat);
    renderMeta(); renderSources(); renderShopping(); render();
  }

  // ---------- udostępnianie ----------
  el.share.addEventListener("click", async () => {
    const url = location.href.split("#")[0];
    const payload = { title: "Gratis Warszawa", text: "Promocje 1+1, 2+2… GRATIS w sklepach w Warszawie", url };
    if (navigator.share) {
      try { await navigator.share(payload); return; } catch (e) { if (e && e.name === "AbortError") return; }
    }
    try { await navigator.clipboard.writeText(url); toast("Skopiowano link do schowka"); }
    catch { window.prompt("Skopiuj link:", url); }
  });

  // ---------- start ----------
  filters = { ...filters, ...safeStorage.get(LS_FILTERS, {}) };
  saved = safeStorage.get(LS_FAV, {});
  el.q.value = filters.q; el.when.value = filters.when; el.sort.value = filters.sort;
  el.other.checked = !!filters.other; el.favOnly.checked = !!filters.favOnly;
  buildTypeChips();
  let t;
  el.q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { filters.q = el.q.value; persist(); render(); }, 150); });
  for (const [k, node] of [["store", el.store], ["cat", el.cat], ["when", el.when], ["sort", el.sort]]) {
    node.addEventListener("change", () => { filters[k] = node.value; persist(); render(); });
  }
  el.other.addEventListener("change", () => { filters.other = el.other.checked; persist(); render(); });
  el.favOnly.addEventListener("change", () => { filters.favOnly = el.favOnly.checked; persist(); render(); });
  load();
})();
