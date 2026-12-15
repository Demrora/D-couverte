if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
{
  const f0 = window.fetch;
  window.fetch = async (...a) => {
    const r = await f0(...a);
    if (r.status === 401) location.reload();
    return r;
  };
}
const LIB = {
  "en préparation": "Envoi à Lidarr…",
  "demandé": "Demandé · recherche en cours",
  "en téléchargement": "Téléchargement",
  "disponible": "✓ Disponible",
  "introuvable": "Introuvable",
  "erreur": "Erreur",
  "mauvais album": "Mauvais album (autre tome)",
};
const esc = s =>
  String(s ?? "").replace(
    /[&<>"']/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
// Dates : le serveur envoie AAAA-MM-JJ (ou AAAA-MM-JJTHH:MM) ; affichage dans la langue de la page.
const LOCALE = () => (window.LANGUE === "en" ? "en-GB" : "fr-FR");
function quand(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(String(s ?? ""));
  if (!m) return String(s ?? "");
  const d = new Date(+m[1], m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0));
  const o = { day: "numeric", month: "short", year: "numeric" };
  return m[4] ? d.toLocaleString(LOCALE(), { ...o, hour: "2-digit", minute: "2-digit" }) : d.toLocaleDateString(LOCALE(), o);
}
let D = { cartes: [], demandes: [] },
  O = "s";
function teinte(s) {
  let h = 0;
  for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360;
  return h;
}
function repli(c) {
  const h = teinte(c.artiste + c.titre);
  return `<div class="repli" style="background:linear-gradient(135deg,hsl(${h} 65% 45%),hsl(${(h + 50) % 360} 70% 35%))">${esc((c.artiste || "?").trim()[0] || "?")}</div>`;
}
function img(c, cls = "") {
  return `<img class="${cls}" decoding="async" src="https://coverartarchive.org/release-group/${c.mbid}/front-500" alt="" onerror="this.outerHTML=this.dataset.r" data-r='${repli(c).replace(/'/g, "&#39;")}'>`;
}
function yt(c) {
  return "https://www.youtube.com/results?search_query=" + encodeURIComponent(c.artiste + " " + c.titre + " album");
}
function carte(c, i) {
  const st = c.statut;
  const fini = !st || st === "erreur" || st === "introuvable";
  return `<article class="c" style="animation-delay:${Math.min(i, 20) * 25}ms"><div class="pochette" onclick="ouvrir('${c.mbid}')">${img(c)}
 ${c.annee ? `<span class="annee">${esc(c.annee)}</span>` : ""}${st ? `<div class="statut s-${st.replace(/ /g, "-")}"><span>${LIB[st] || esc(st)}</span>${c.detail && st !== "disponible" ? " · <span>" + esc(c.detail) + "</span>" : ""}</div>` : ""}</div>
 <div class="corps"><div class="titre">${esc(c.titre)}</div><div class="artiste">${esc(c.artiste)}</div>
 <div class="chips">${c.flac ? `<span class="chip l">✓ FLAC dispo</span>` : ""}${
   (c.parce_que || []).length
     ? `<span class="chip l">${c.nouveaute ? "Nouveauté de" : "Parce que tu écoutes"}</span>` +
       c.parce_que
         .slice(0, 3)
         .map(p => `<span class="chip">${esc(p)}</span>`)
         .join("")
     : ""
 }</div>
 <div class="acts">${fini ? `<button class="btn prim" onclick="act('demander','${c.mbid}',this)">Demander</button>` : `<span></span>`}
 <a class="btn ghost ico" title="Écouter sur YouTube" target="_blank" rel="noopener" href="${yt(c)}">▶</a>
 ${!st ? `<button class="btn ghost ico" title="Pas intéressé" onclick="act('refuser','${c.mbid}',this)">✕</button>` : "<span></span>"}</div></div></article>`;
}
function amC(c, i, grand) {
  const st = c.statut;
  const fini = !st || st === "erreur" || st === "introuvable";
  return `<div class="am${grand ? " grand" : ""}" style="animation-delay:${Math.min(i, 12) * 30}ms" onclick="ouvrir('${c.mbid}')"><div class="pc">${img(c)}
 ${c.flac && !st ? `<span class="flac">FLAC</span>` : ""}${c.note ? `<span class="nt">★ ${String(c.note).replace(".", ",")}</span>` : ""}${st ? `<div class="statut s-${st.replace(/ /g, "-")}">${LIB[st] || esc(st)}</div>` : ""}
 ${fini ? `<button class="plus" title="Demander" onclick="event.stopPropagation();act('demander','${c.mbid}',this)">+</button>` : ""}</div>
 <div class="t">${esc(c.titre)}</div><div class="a">${esc(c.artiste)}${c.annee ? " · " + esc(c.annee) : ""}</div></div>`;
}
function rendu() {
  const g = document.getElementById("g");
  const n = D.demandes.filter(d => ["en préparation", "demandé", "en téléchargement"].includes(d.statut)).length;
  const b = document.getElementById("nD");
  b.hidden = !n;
  b.textContent = n;
  if (O === "d") {
    g.innerHTML = D.demandes.length
      ? `<div class="lst">${D.demandes.map(c => `<div class="rw" onclick="ouvrir('${c.mbid}')"><div class="mi">${img(c)}</div><div class="tx"><b>${esc(c.titre)}</b><span>${esc(c.artiste)}</span></div><div class="st">${LIB[c.statut] || esc(c.statut)}</div></div>`).join("")}</div>`
      : `<div class="vide">Aucune demande pour l'instant.</div>`;
    return;
  }
  const l = D.cartes;
  if (!l.length) {
    g.innerHTML = `<div class="vide">Aucune suggestion pour l'instant.<br>Touche ↻ pour lancer un calcul.</div>`;
    return;
  }
  const nouv = l.filter(c => c.nouveaute),
    autres = l.filter(c => !c.nouveaute),
    grp = {};
  for (const c of autres) {
    const k = (c.parce_que || [])[0] || "";
    (grp[k] = grp[k] || []).push(c);
  }
  for (const k in grp) grp[k].sort((a, b) => (b.note || 0) - (a.note || 0));
  const ks = Object.keys(grp)
    .filter(k => k && grp[k].length >= 2)
    .sort((a, b) => grp[b].length - grp[a].length);
  const reste = autres.filter(c => !ks.includes((c.parce_que || [])[0] || ""));
  let h = "",
    i = 0;
  if (nouv.length)
    h += `<div class="sec-h"><h2>Nouveautés de tes artistes</h2><span>${nouv.length}</span></div><div class="rail">${nouv.map(c => amC(c, i++, true)).join("")}</div>`;
  for (const k of ks)
    h += `<div class="sec-h"><h2>Parce que tu écoutes ${esc(k)}</h2></div><div class="rail">${grp[k].map(c => amC(c, i++)).join("")}</div>`;
  if (reste.length)
    h += `<div class="sec-h"><h2>D'autres idées pour toi</h2></div><div class="rail">${reste.map(c => amC(c, i++)).join("")}</div>`;
  g.innerHTML = h;
}
async function charger() {
  try {
    const r = await (await fetch("api/reco")).json();
    D = r;
    const e = r.etat;
    document.getElementById("prog").hidden = !e.en_cours;
    document.getElementById("progT").textContent = e.progression || "";
    const sous = document.getElementById("sous");
    sous.textContent = `${r.cartes.length} albums · écoutes des ${{ "1month": "30 derniers jours", "3month": "3 derniers mois", "6month": "6 derniers mois", "12month": "12 derniers mois" }[r.periode] || r.periode} · mis à jour le ${quand(e.calcul)}`;
    if (e.erreur) {
      sous.append(" · ⚠ ");
      sous.append(Object.assign(document.createElement("span"), { textContent: e.erreur })); // traduit à part
    }
    document.getElementById("bR").disabled = e.en_cours;
    rendu();
  } catch (x) {
    toast("Connexion impossible");
  }
}
function onglet(o) {
  O = o;
  document.querySelectorAll(".onglet").forEach(b => b.classList.toggle("on", b.dataset.o === o));
  rendu();
}
function toast(t) {
  const e = document.getElementById("toast");
  e.textContent = t;
  e.classList.add("on");
  clearTimeout(e._t);
  e._t = setTimeout(() => e.classList.remove("on"), 2600);
}
async function act(a, m, b) {
  if (b) b.disabled = true;
  const r = await fetch("api/" + a, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mbid: m }),
  });
  if (!r.ok) {
    toast(await r.text());
    if (b) b.disabled = false;
    return;
  }
  toast(a === "demander" ? "Demande envoyée à Lidarr" : "D'accord, on ne le proposera plus");
  fermer();
  await charger();
}
async function rafraichir() {
  await fetch("api/rafraichir", { method: "POST" });
  toast("Calcul lancé (quelques minutes)");
  setTimeout(charger, 1500);
}
function ouvrir(m) {
  const c = [...D.cartes, ...D.demandes].find(x => x.mbid === m);
  if (!c) return;
  const st = c.statut;
  const fini = !st || st === "erreur" || st === "introuvable";
  document.getElementById("fiche").innerHTML =
    `<div class="fiche-h">${img(c)}<div><div class="sous">${esc(c.annee || "")}</div><h2>${esc(c.titre)}</h2><div class="artiste" style="font-size:15px">${esc(c.artiste)}</div>
 ${st ? `<div class="sous" style="margin-top:8px"><b>${LIB[st] || esc(st)}</b>${c.detail ? " · <span>" + esc(c.detail) + "</span>" : ""}</div>` : ""}</div></div>
 ${(c.parce_que || []).length ? `<div class="chips" style="margin-top:14px"><span class="chip l">${c.nouveaute ? "Nouveauté de" : "Parce que tu écoutes"}</span>${c.parce_que.map(p => `<span class="chip">${esc(p)}</span>`).join("")}</div>` : ""}
 ${(c.notes || []).length ? `<div class="notes"><div class="nt-g">${c.note ? `<b>★ ${String(c.note).replace(".", ",")}</b><span>/10 · indice composite (${c.notes.filter(n => n.note != null).length} source${c.notes.filter(n => n.note != null).length > 1 ? "s" : ""})</span>` : `<span>Pas assez de notes pour un indice</span>`}</div>${c.notes.map(n => `<div class="nt-l"><span>${esc(n.source)}</span><b>${esc(n.brut)}</b></div>`).join("")}</div>` : ""}
 <div class="liens"><a class="btn ghost" target="_blank" rel="noopener" href="${yt(c)}">▶ YouTube</a>
 <a class="btn ghost" target="_blank" rel="noopener" href="https://www.last.fm/music/${encodeURIComponent(c.artiste)}">Last.fm</a>
 <a class="btn ghost" target="_blank" rel="noopener" href="https://musicbrainz.org/release-group/${c.mbid}">MusicBrainz</a></div>
 <div class="acts2">${fini ? `<button class="btn prim" onclick="act('demander','${c.mbid}',this)">Demander à Lidarr</button>` : `<span></span>`}
 ${!st ? `<button class="btn ghost" onclick="act('refuser','${c.mbid}',this)">Pas intéressé</button>` : `<button class="btn ghost" onclick="fermer()">Fermer</button>`}</div>`;
  document.getElementById("voile").classList.add("on");
}
function fermer() {
  document.getElementById("voile").classList.remove("on");
}
document.addEventListener("keydown", e => {
  if (e.key === "Escape") fermer();
});
charger();
setInterval(charger, 15000);

/* ---------- barre d'onglets du bas ---------- */
let V = "D";
function vue(v) {
  V = v;
  document.body.dataset.v = v;
  for (const k of ["D", "S", "F", "T", "R"]) {
    document.getElementById("vue" + k).hidden = v !== k;
    document.getElementById("t" + k).classList.toggle("on", v === k);
  }
  window.scrollTo(0, 0);
  if (v === "S" && SO === "l") chargerListe();
  if (v === "F") chargerFilms();
  if (v === "T") chargerSeries();
  if (v === "R") chargerReglages();
}

/* ---------- films ---------- */
let FILMS = null,
  SF = "p";
const ORDRE_D = [
  ["en téléchargement", "En téléchargement"],
  ["demandé", "Recherche lancée"],
  ["attente", "En file d'attente"],
  ["disponible", "Arrivés dans la bibliothèque"],
];
function sousF(o) {
  SF = o;
  rendreFilms();
  window.scrollTo(0, 0);
}
const LIB_F = {
  "attente": "En file d'attente",
  "demandé": "Recherche lancée",
  "en téléchargement": "En téléchargement",
  "disponible": "Dans la bibliothèque",
};
function duree(m) {
  return m ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : "";
}
async function chargerFilms(silencieux) {
  const z = document.getElementById("zF");
  try {
    const r = await fetch("api/films");
    if (r.status === 503) {
      z.innerHTML = `<div class="prog" style="padding:0 16px"><span class="spin"></span>${esc(await r.text())}</div>`;
      clearTimeout(ATTF);
      ATTF = setTimeout(() => {
        if (V === "F") chargerFilms(true);
      }, 15000);
      return;
    }
    if (!r.ok) throw new Error(await r.text());
    FILMS = await r.json();
    rendreFilms();
    suivreRecharge();
  } catch (e) {
    if (!silencieux)
      z.innerHTML = `<div class="vide">${esc(e.message)}<br><br><button class="btn ghost" onclick="chargerFilms()">Réessayer</button></div>`;
  }
}
function rendreFilms() {
  const d = FILMS,
    z = document.getElementById("zF"),
    obj = d.objectif,
    pos = d.possedes;
  const LIBR = d.films.filter(f => !f.statut),
    DEM = d.films.filter(f => f.statut),
    n = LIBR.length;
  document.querySelectorAll("[data-sf]").forEach(b => b.classList.toggle("on", b.dataset.sf === SF));
  const bP = document.getElementById("nFP"),
    bD = document.getElementById("nFD");
  bP.textContent = LIBR.length;
  bP.hidden = !LIBR.length;
  bD.textContent = DEM.length;
  bD.hidden = !DEM.length;
  const arr = d.arrives,
    dem = d.demandes - d.arrives,
    reste = Math.max(0, obj - pos - arr);
  document.getElementById("sousF").textContent =
    `Propositions pour atteindre ${obj} films` + (d.calcul_erreur ? " · ⚠ " + d.calcul_erreur : "");
  document.getElementById("teteF").innerHTML =
    `<div class="objF"><b>${pos + arr}</b><span>/ ${obj} films dans ta bibliothèque</span></div>
  <div class="jauge2" role="img" aria-label="${pos + arr} films sur ${obj}"><i style="width:${(100 * pos) / obj}%;background:var(--accent)"></i><i style="width:${(100 * arr) / obj}%;background:#3ccf8e"></i><i style="width:${(100 * dem) / obj}%;background:#f5c51866"></i></div>
  <div class="jauge-l"><span><b style="background:var(--accent)"></b>${pos} au départ</span><span><b style="background:#3ccf8e"></b>${arr} arrivés</span><span><b style="background:#f5c51866"></b>${dem} demandés</span><span>Encore ${reste} · ${n} proposés · calcul du ${esc(quand(d.calcul))}</span></div>
  <div class="films-actions" ${SF === "d" ? "hidden" : ""}>${n ? `<button class="btn prim" onclick="toutDemander(null,this)">Tout demander</button>` : ""}<button class="btn ghost" onclick="rechargerF(this)" ${d.recharge ? "disabled" : ""}>${d.recharge ? "Recalcul en cours…" : "🔄 Recharger"}</button><span>${d.recharge ? "Nouvelles propositions en préparation (quelques minutes). " : ""}${d.en_attente ? `${d.en_attente} en file d'attente : ils partent quelques-uns à la fois, quand le serveur a de la place.` : "Les films demandés partent quelques-uns à la fois, quand le serveur a de la place."}</span></div>`;
  let i = 0;
  if (SF === "d") {
    z.innerHTML = DEM.length
      ? ORDRE_D.map(([st, lib]) => {
          const fs = DEM.filter(f => f.statut === st).sort((a, b) => (a.rang || 0) - (b.rang || 0));
          if (!fs.length) return "";
          return `<div class="sec-f"><h2>${lib}</h2><span>${fs.length} films</span></div><div class="lst">${fs.map(ligneF).join("")}</div>`;
        }).join("")
      : `<div class="vide">Aucun film demandé pour l'instant.</div>`;
    return;
  }
  if (!n) {
    z.innerHTML = `<div class="vide">Plus aucune proposition : tout a été demandé. Utilise « Recharger » pour en obtenir de nouvelles.</div>`;
    return;
  }
  const top = [...LIBR].sort((a, b) => (b.imdb || 0) - (a.imdb || 0) || (b.votes || 0) - (a.votes || 0)).slice(0, 10);
  let h = `<div class="sec-f"><h2>Top 10 des propositions</h2><span>les mieux notées</span></div><div class="rail top">${top.map((f, k) => carteF(f, i++, k + 1)).join("")}</div>`;
  h += d.ordre
    .map(cat => {
      const fs = LIBR.filter(f => f.categorie === cat);
      if (!fs.length) return "";
      return `<div class="sec-f"><h2>${esc(cat)}</h2><span>${fs.length}</span><button class="btn" data-cat="${esc(cat)}" onclick="toutDemander(this.dataset.cat,this)">Tout demander ›</button></div><div class="rail">${fs.map(f => carteF(f, i++)).join("")}</div>`;
    })
    .join("");
  z.innerHTML = h;
}
const GF = {
  "Action": "Action",
  "Adventure": "Aventure",
  "Comedy": "Comédie",
  "Drama": "Drame",
  "Crime": "Policier",
  "Thriller": "Thriller",
  "Science Fiction": "Science-fiction",
  "Fantasy": "Fantastique",
  "Horror": "Horreur",
  "Romance": "Romance",
  "History": "Histoire",
  "War": "Guerre",
  "Family": "Famille",
  "Mystery": "Mystère",
  "Music": "Musique",
  "Western": "Western",
  "Animation": "Animation",
  "Documentary": "Documentaire",
  "TV Movie": "Téléfilm",
};
function noteF(f) {
  return f.imdb ? String(f.imdb).replace(".", ",") : "–";
}
function ruban(f) {
  const libre = !f.statut;
  return `<button class="ruban" title="${libre ? "Demander" : "Déjà demandé"}" onclick="event.stopPropagation();${libre ? `demanderF(${f.tmdb},this)` : ""}"><svg viewBox="0 0 34 44"><path d="M0 0h34v44l-17-8-17 8z" fill="${libre ? "#000000b3" : "#f5c518"}"/><path d="${libre ? "M17 12v14M10 19h14" : "M10 20l5 5 9-10"}" stroke="${libre ? "#fff" : "#000"}" stroke-width="3" fill="none" stroke-linecap="round"/></svg></button>`;
}
function carteF(f, i, rang) {
  const st = f.statut;
  return `<div class="fm" style="animation-delay:${Math.min(i, 12) * 25}ms">${rang ? `<span class="rg">${rang}</span>` : ""}<div class="af" onclick="ouvrirF(${f.tmdb})">${f.affiche ? `<img loading="lazy" src="${esc(f.affiche)}" alt="">` : ""}${ruban(f)}</div>
 <div class="co"><div class="etoile"><i>★</i>${noteF(f)}</div><div class="t">${esc(f.titre_fr)}</div><div class="m">${f.annee || ""}${f.duree ? " · " + duree(f.duree) : ""}</div>${st ? `<div class="stf"><span>${LIB_F[st] || esc(st)}</span>${st === "attente" && f.rang ? ` · <span>${f.rang}${f.rang === 1 ? "er" : "e"}</span>` : ""}</div>` : ""}</div></div>`;
}
function ligneF(f) {
  const st = f.statut;
  return `<div class="rw" onclick="ouvrirF(${f.tmdb})"><div class="mi" style="width:46px;height:69px">${f.affiche ? `<img loading="lazy" src="${esc(f.affiche)}" alt="">` : ""}</div>
 <div class="tx"><b>${esc(f.titre_fr)}</b><span>★ ${noteF(f)} · ${f.annee || ""}${f.duree ? " · " + duree(f.duree) : ""}</span></div>
 <div class="st"><span>${LIB_F[st] || esc(st)}</span>${st === "attente" && f.rang ? ` · <span>${f.rang}${f.rang === 1 ? "er" : "e"}</span>` : ""}</div></div>`;
}
function ouvrirF(t) {
  const f = FILMS.films.find(x => x.tmdb === t);
  if (!f) return;
  const libre = !f.statut;
  document.getElementById("fiche").innerHTML =
    `<div class="fiche-f">${f.affiche ? `<img src="${esc(f.affiche)}" alt="">` : ""}<div style="min-width:0"><h2 style="margin-top:0">${esc(f.titre_fr)}</h2>
 <div class="sous">${f.titre_fr !== f.titre ? esc(f.titre) + " · " : ""}${f.annee || ""}${f.duree ? " · " + duree(f.duree) : ""}</div>
 <div class="etoile" style="font-size:18px;margin-top:8px"><i>★</i>${noteF(f)}<span class="sous" style="font-weight:400">/10${f.votes ? " · " + Number(f.votes).toLocaleString("fr-BE") + " votes " + (f.source || "IMDb") : ""}</span></div>
 ${f.statut ? `<div style="color:var(--accent);font-weight:700;margin-top:6px">${LIB_F[f.statut] || esc(f.statut)}</div>` : ""}</div></div>
 <div class="genres">${(f.genres || []).map(g => `<span>${esc(GF[g] || g)}</span>`).join("")}</div>
 <p style="color:#ddd;font-size:14px;line-height:1.5">${esc(f.resume || "")}</p>
 <div class="raison" style="-webkit-line-clamp:3">${esc(f.raison || "")}</div>
 <div class="acts2">${libre ? `<button class="btn prim" onclick="demanderF(${f.tmdb},this);fermer()">+ Demander</button>` : `<span></span>`}
 ${f.imdb_id ? `<a class="btn ghost" target="_blank" rel="noopener" href="https://www.imdb.com/title/${esc(f.imdb_id)}/">Fiche IMDb</a>` : `<button class="btn ghost" onclick="fermer()">Fermer</button>`}</div>`;
  document.getElementById("voile").classList.add("on");
}
async function demanderF(t, b) {
  if (b) b.disabled = true;
  try {
    const r = await fetch("api/films/demander", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tmdb: t }),
    });
    const j = await r.json();
    toast(r.ok ? "Film mis en file d'attente" : j.message || "Demande refusée");
  } catch (e) {
    toast("Demande impossible");
    if (b) b.disabled = false;
  }
  chargerFilms(true);
}
let ATTF = null;
async function rechargerF(b) {
  if (
    !confirm(
      "Remplacer toutes les propositions par de nouvelles ?\nLes films affichés seront écartés pendant 6 mois (les films déjà demandés restent).",
    )
  )
    return;
  if (b) b.disabled = true;
  try {
    const r = await fetch("api/films/recharger", { method: "POST" });
    const j = await r.json();
    toast(j.message || "Recalcul demandé");
  } catch (e) {
    toast("Demande impossible");
    if (b) b.disabled = false;
  }
  chargerFilms(true);
}
function suivreRecharge() {
  clearTimeout(ATTF);
  if (FILMS && FILMS.recharge) ATTF = setTimeout(() => chargerFilms(true), 15000);
}
async function toutDemander(cat, b) {
  if (b) b.disabled = true;
  try {
    const r = await fetch("api/films/tout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ categorie: cat }),
    });
    const j = await r.json();
    toast(j.message || "Fait");
  } catch (e) {
    toast("Demande impossible");
  }
  chargerFilms(true);
}

/* ---------- séries ---------- */
let SER = null,
  ST = "p",
  ATTT = null;
const LIB_T = {
  "demandé": "Recherche lancée",
  "en téléchargement": "En téléchargement",
  "disponible": "Dans la bibliothèque",
};
function sousT(o) {
  ST = o;
  rendreSeries();
  window.scrollTo(0, 0);
}
async function chargerSeries(silencieux) {
  const z = document.getElementById("zT");
  try {
    const r = await fetch("api/series");
    if (r.status === 503) {
      z.innerHTML = `<div class="prog" style="padding:0 16px"><span class="spin"></span>${esc(await r.text())}</div>`;
      clearTimeout(ATTT);
      ATTT = setTimeout(() => {
        if (V === "T") chargerSeries(true);
      }, 10000);
      return;
    }
    if (!r.ok) throw new Error(await r.text());
    SER = await r.json();
    rendreSeries();
    clearTimeout(ATTT);
    if (SER.recharge) ATTT = setTimeout(() => chargerSeries(true), 10000);
  } catch (e) {
    if (!silencieux)
      z.innerHTML = `<div class="vide">${esc(e.message)}<br><br><button class="btn ghost" onclick="rechargerT(this,1)">Recharger</button></div>`;
  }
}
function noteT(x) {
  return x.note ? String(x.note).replace(".", ",") : "–";
}
function infoT(x) {
  return [x.annee, x.saisons ? x.saisons + " saison" + (x.saisons > 1 ? "s" : "") : "", x.en_cours ? "en cours" : ""]
    .filter(Boolean)
    .join(" · ");
}
function carteT(x, i, rang) {
  const st = x.statut;
  return `<div class="fm" style="animation-delay:${Math.min(i, 12) * 25}ms">${rang ? `<span class="rg">${rang}</span>` : ""}<div class="af" onclick="ouvrirT(${x.tmdb})">${x.affiche ? `<img loading="lazy" src="${esc(x.affiche)}" alt="">` : ""}</div>
 <div class="co"><div class="etoile"><i>★</i>${noteT(x)}</div><div class="t">${esc(x.titre)}</div><div class="m">${esc(infoT(x))}</div>${st ? `<div class="stf">${LIB_T[st] || esc(st)}</div>` : ""}</div></div>`;
}
function ligneT(x) {
  return `<div class="rw" onclick="ouvrirT(${x.tmdb})"><div class="mi" style="width:46px;height:69px">${x.affiche ? `<img loading="lazy" src="${esc(x.affiche)}" alt="">` : ""}</div>
 <div class="tx"><b>${esc(x.titre)}</b><span>★ ${noteT(x)} · ${esc(infoT(x))}</span></div><div class="st">${LIB_T[x.statut] || esc(x.statut)}</div></div>`;
}
function rendreSeries() {
  const d = SER,
    z = document.getElementById("zT"),
    LIBR = d.series.filter(x => !x.statut),
    DEM = d.series.filter(x => x.statut);
  document.querySelectorAll("[data-st]").forEach(b => b.classList.toggle("on", b.dataset.st === ST));
  const bP = document.getElementById("nTP"),
    bD = document.getElementById("nTD");
  bP.textContent = LIBR.length;
  bP.hidden = !LIBR.length;
  bD.textContent = DEM.length;
  bD.hidden = !DEM.length;
  document.getElementById("sousT").textContent =
    `D'après les ${d.possedees} séries de ta bibliothèque · calcul du ${esc(quand(d.calcul))}` +
    (d.calcul_erreur ? " · ⚠ " + d.calcul_erreur : "");
  document.getElementById("teteT").innerHTML =
    ST === "d"
      ? ""
      : `<div class="films-actions"><button class="btn ghost" onclick="rechargerT(this)" ${d.recharge ? "disabled" : ""}>${d.recharge ? "Recalcul en cours…" : "🔄 Recharger"}</button><span>Une série demandée part dans Sonarr tout de suite (${{ firstSeason: "première saison", all: "toutes les saisons", pilot: "premier épisode", future: "nouveaux épisodes" }[(RG && RG.valeurs.series_surveiller) || "firstSeason"] || ""}).</span></div>`;
  let i = 0;
  if (ST === "d") {
    z.innerHTML = DEM.length
      ? `<div class="lst">${DEM.map(ligneT).join("")}</div>`
      : `<div class="vide">Aucune série demandée pour l'instant.</div>`;
    return;
  }
  if (!LIBR.length) {
    z.innerHTML = `<div class="vide">Plus aucune proposition. Utilise « Recharger » pour en obtenir de nouvelles.</div>`;
    return;
  }
  const top = [...LIBR].sort((a, b) => b.score - a.score).slice(0, 10),
    vus = new Set(top.map(x => x.tmdb)),
    grp = {};
  for (const x of LIBR)
    if (!vus.has(x.tmdb)) {
      const k = (x.parce_que || [])[0] || "";
      (grp[k] = grp[k] || []).push(x);
    }
  let h = `<div class="sec-f"><h2>Top 10 pour toi</h2></div><div class="rail top">${top.map((x, k) => carteT(x, i++, k + 1)).join("")}</div>`;
  const reste = [];
  for (const [k, xs] of Object.entries(grp).sort((a, b) => b[1].length - a[1].length)) {
    if (k && xs.length >= 2)
      h += `<div class="sec-f"><h2>Parce que tu regardes ${esc(k)}</h2><span>${xs.length}</span></div><div class="rail">${xs.map(x => carteT(x, i++)).join("")}</div>`;
    else reste.push(...xs);
  }
  if (reste.length)
    h += `<div class="sec-f"><h2>D'autres idées</h2><span>${reste.length}</span></div><div class="rail">${reste.map(x => carteT(x, i++)).join("")}</div>`;
  z.innerHTML = h;
}
function ouvrirT(t) {
  const x = SER.series.find(s => s.tmdb === t);
  if (!x) return;
  const libre = !x.statut;
  document.getElementById("fiche").innerHTML =
    `<div class="fiche-f">${x.affiche ? `<img src="${esc(x.affiche)}" alt="">` : ""}<div style="min-width:0"><h2 style="margin-top:0">${esc(x.titre)}</h2>
 <div class="sous">${x.titre_original && x.titre_original !== x.titre ? esc(x.titre_original) + " · " : ""}${esc(infoT(x))}</div>
 <div class="etoile" style="font-size:18px;margin-top:8px"><i>★</i>${noteT(x)}<span class="sous" style="font-weight:400">/10${x.votes ? " · " + x.votes + " votes TMDB" : ""}</span></div>
 ${x.statut ? `<div style="color:var(--accent);font-weight:700;margin-top:6px">${LIB_T[x.statut] || esc(x.statut)}</div>` : ""}</div></div>
 <div class="genres">${(x.genres || []).map(g => `<span>${esc(g)}</span>`).join("")}</div>
 <p style="color:#ddd;font-size:14px;line-height:1.5">${esc(x.resume || "")}</p>
 ${(x.parce_que || []).length ? `<div class="raison">Parce que tu regardes ${x.parce_que.map(esc).join(", ")}</div>` : ""}
 <div class="acts2">${
   libre
     ? `<button class="btn prim" onclick="actT('demander',${x.tmdb},this)">+ Demander à Sonarr</button><button class="btn ghost" onclick="actT('refuser',${x.tmdb},this)">Pas intéressé</button>`
     : `<span></span><a class="btn ghost" target="_blank" rel="noopener" href="https://www.themoviedb.org/tv/${x.tmdb}">Fiche TMDB</a>`
 }</div>`;
  document.getElementById("voile").classList.add("on");
}
async function actT(a, t, b) {
  if (b) b.disabled = true;
  try {
    const r = await fetch("api/series/" + a, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tmdb: t }),
    });
    const j = await r.json();
    toast(r.ok && a === "demander" ? "Série ajoutée à Sonarr" : j.message || "Demande refusée");
  } catch (e) {
    toast("Demande impossible");
  }
  fermer();
  chargerSeries(true);
}
async function rechargerT(b, sans) {
  if (
    !sans &&
    !confirm(
      "Remplacer les propositions par de nouvelles séries ? Celles affichées seront écartées pendant 6 mois (les séries déjà demandées restent).",
    )
  )
    return;
  if (b) b.disabled = true;
  try {
    const j = await (await fetch("api/series/recharger", { method: "POST" })).json();
    toast(j.message || "Recalcul demandé");
  } catch (e) {
    toast("Demande impossible");
  }
  setTimeout(() => chargerSeries(true), 1500);
}

/* ---------- liste de souhaits ---------- */
const LIB_S = {
  ...LIB,
  "possede": "✓ Déjà possédé",
  "demandé": "Demandé · en attente",
  "disponible": "✓ Disponible",
  "retiré": "Retiré",
};
let SO = "r",
  RES = [],
  ART = null,
  TOUT = false,
  LISTE = [],
  etape = "res",
  MODE = "artiste",
  RESA = [],
  QA = "";
function choisirMode(m) {
  MODE = m;
  document.querySelectorAll("[data-m]").forEach(b => b.classList.toggle("on", b.dataset.m === m));
  document.getElementById("q").placeholder =
    m === "album"
      ? "Titre d'un album (et artiste si besoin)…"
      : m === "morceau"
        ? "Titre d'un morceau (et artiste si besoin)…"
        : "Nom d'un artiste…";
  etape = m === "album" || m === "morceau" ? "albums" : "res";
  rendreS();
  document.getElementById("q").focus();
}
function sousOnglet(o) {
  SO = o;
  document.querySelectorAll("[data-so]").forEach(b => b.classList.toggle("on", b.dataset.so === o));
  document.getElementById("fR").style.display = o === "r" ? "" : "none";
  document.getElementById("modeR").style.display = o === "r" ? "" : "none";
  if (o === "l") chargerListe();
  else rendreS();
}
function avatar(n) {
  const h = teinte(n || "?");
  return `<div class="av" style="background:linear-gradient(135deg,hsl(${h} 60% 45%),hsl(${(h + 50) % 360} 65% 35%))">${esc((n || "?").trim()[0] || "?")}</div>`;
}
async function chercher() {
  const q = document.getElementById("q").value.trim();
  if (q.length < 2) {
    toast("Tape au moins 2 lettres");
    return;
  }
  if (MODE === "album" || MODE === "morceau") return chercherAlbums(q);
  document.activeElement.blur();
  etape = "res";
  document.getElementById("zS").innerHTML =
    `<div class="prog" style="padding:0 16px"><span class="spin"></span>Recherche de « ${esc(q)} »…</div>`;
  try {
    const r = await fetch("api/souhaits/artistes?q=" + encodeURIComponent(q));
    if (!r.ok) throw new Error(await r.text());
    RES = await r.json();
    rendreS();
  } catch (e) {
    document.getElementById("zS").innerHTML = `<div class="vide">Recherche impossible : ${esc(e.message)}</div>`;
  }
}
async function chercherAlbums(q, silencieux) {
  QA = q;
  etape = "albums";
  const z = document.getElementById("zS");
  if (!silencieux) {
    document.activeElement.blur();
    z.innerHTML = `<div class="prog" style="padding:0 16px"><span class="spin"></span>Recherche ${MODE === "morceau" ? "du morceau" : "de l'album"} « ${esc(q)} »…</div>`;
  }
  try {
    const r = await fetch(
      (MODE === "morceau" ? "api/souhaits/morceaux?q=" : "api/souhaits/albums?q=") + encodeURIComponent(q),
    );
    if (!r.ok) throw new Error(await r.text());
    RESA = await r.json();
    rendreS();
  } catch (e) {
    z.innerHTML = `<div class="vide">Recherche impossible : ${esc(e.message)}</div>`;
  }
}
function rendreAlbums() {
  const z = document.getElementById("zS");
  z.innerHTML = RESA.length
    ? `<main>${RESA.map((a, i) => carteS(a, i)).join("")}</main>`
    : `<div class="vide">${QA ? "Aucun album trouvé pour « " + esc(QA) + " ».<br>Essaie avec le nom de l'artiste en plus." : MODE === "morceau" ? "Tape le titre d'un morceau : je te montre les albums qui le contiennent." : "Tape le titre d'un album."}</div>`;
}
function rendreS() {
  const z = document.getElementById("zS");
  if (SO !== "r") return;
  if (etape === "disco" && ART) return rendreDisco();
  if (etape === "albums") return rendreAlbums();
  z.innerHTML = RES.length
    ? `<div class="liste">${RES.map(
        (
          a,
          i,
        ) => `<div class="art" style="animation-delay:${i * 30}ms" onclick="ouvrirArtiste('${a.mbid}')">${avatar(a.nom)}
  <div style="flex:1;min-width:0"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="nm">${esc(a.nom)}</span>${a.dans_lidarr ? '<span class="badge">Déjà dans Lidarr</span>' : ""}</div>
  <div class="chips" style="margin:4px 0 2px">${[a.pays, a.annees, a.type]
    .filter(Boolean)
    .map(x => `<span class="chip">${esc(x)}</span>`)
    .join("")}</div>
  <div class="ds">${esc(a.description || a.resume || "")}</div></div></div>`,
      ).join("")}</div>`
    : `<div class="vide">Cherche un artiste pour voir sa discographie.</div>`;
}
async function ouvrirArtiste(m, silencieux) {
  etape = "disco";
  const z = document.getElementById("zS");
  if (!silencieux)
    z.innerHTML = `<div class="prog" style="padding:0 16px"><span class="spin"></span>Discographie (MusicBrainz)…</div>`;
  try {
    const r = await fetch(`api/souhaits/discographie?mbid=${m}&tout=${TOUT ? 1 : 0}`);
    if (!r.ok) throw new Error(await r.text());
    ART = await r.json();
    rendreDisco();
  } catch (e) {
    z.innerHTML = `<div class="vide">${esc(e.message)}<br><br><button class="btn ghost" onclick="ouvrirArtiste('${m}')">Réessayer</button></div>`;
  }
}
function carteS(a, i) {
  const st = a.statut;
  const libre = !st || st === "erreur" || st === "introuvable" || st === "retiré" || st === "mauvais album";
  const parAlbum = !!a.artiste_mbid,
    nomArt = parAlbum ? a.artiste : ART.artiste,
    c = { mbid: a.mbid, artiste: nomArt, titre: a.titre };
  return `<article class="c" style="animation-delay:${Math.min(i, 20) * 25}ms"><div class="pochette">${img(c)}
 ${a.annee ? `<span class="annee">${esc(a.annee)}</span>` : ""}${st ? `<div class="statut s-${st.replace(/ /g, "-")}"><span>${LIB_S[st] || esc(st)}</span>${a.detail && !["disponible", "possede"].includes(st) ? " · <span>" + esc(a.detail) + "</span>" : ""}</div>` : ""}</div>
 <div class="corps"><div class="titre">${esc(a.titre)}</div><div class="artiste">${parAlbum ? `<a href="#" onclick="event.preventDefault();ouvrirArtiste('${a.artiste_mbid}')" title="Voir la discographie">${esc(a.artiste)}</a> · ` : ""}${esc(a.type)}</div><div class="chips">${a.morceau ? `<span class="chip">♪ contient « ${esc(a.morceau)} »</span>` : ""}</div>
 <div class="acts" style="grid-template-columns:1fr auto">${libre ? `<button class="btn prim" onclick="demanderS('${a.mbid}',this,${parAlbum ? `'${a.artiste_mbid}'` : "null"})">Demander</button>` : `<span></span>`}
 <a class="btn ghost ico" title="Écouter sur YouTube" target="_blank" rel="noopener" href="${yt(c)}">▶</a></div></div></article>`;
}
function rendreDisco() {
  const z = document.getElementById("zS");
  z.innerHTML = `<div class="tete"><button class="btn ghost" onclick="etape='res';rendreS()">‹ Résultats</button><h2>${esc(ART.artiste)}</h2>
 <label class="coche"><input type="checkbox" ${TOUT ? "checked" : ""} onchange="TOUT=this.checked;ouvrirArtiste('${ART.mbid}')">EP, live, compilations</label></div>
 <main>${ART.albums.length ? ART.albums.map(carteS).join("") : `<div class="vide">Aucun album ${TOUT ? "" : "studio "}trouvé.${TOUT ? "" : " Coche « EP, live, compilations »."}</div>`}</main>`;
}
async function demanderS(m, b, am) {
  if (b) b.disabled = true;
  const r = await fetch("api/souhaits/demander", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mbid: m, artiste_mbid: am || ART.mbid }),
  });
  if (!r.ok) {
    toast(await r.text());
    if (b) b.disabled = false;
    return;
  }
  toast("Demande envoyée à Lidarr");
  if (am) chercherAlbums(QA, true);
  else ouvrirArtiste(ART.mbid, true);
  majCompteur();
}
async function chargerListe() {
  try {
    LISTE = await (await fetch("api/souhaits/liste")).json();
  } catch (e) {
    toast("Connexion impossible");
    return;
  }
  majCompteur(LISTE);
  if (SO !== "l" || V !== "S") return;
  const z = document.getElementById("zS");
  const dt = t => new Date(t * 1000).toLocaleDateString(LOCALE(), { day: "numeric", month: "short", year: "numeric" });
  const coul = {
    "possede": "#3ccf8e",
    "disponible": "#3ccf8e",
    "en téléchargement": "#7c5cff",
    "erreur": "#ff6b6b",
    "introuvable": "#ff6b6b",
    "mauvais album": "#ff6b6b",
  };
  z.innerHTML = LISTE.length
    ? `<div class="liste">${LISTE.map(a => {
        const c = { mbid: a.mbid, artiste: a.artiste, titre: a.titre };
        const k = coul[a.statut] || "#f5b84b";
        return `<div class="ligne-l"><div class="mini">${img(c)}</div><div class="tx"><div class="titre">${esc(a.titre)}</div>
  <div class="artiste">${esc(a.artiste)}${a.annee ? " · " + esc(a.annee) : ""} · demandé le ${dt(a.ts)}</div>
  <span class="pastille" style="background:${k}33;color:${k}"><span>${LIB_S[a.statut] || esc(a.statut)}</span>${a.detail ? " · <span>" + esc(a.detail) + "</span>" : ""}</span></div>
  <button class="btn ghost ico" title="Retirer de la liste" onclick="demanderRetrait('${a.mbid}')">✕</button></div>`;
      }).join("")}</div>`
    : `<div class="vide">Ta liste est vide.<br>Cherche un artiste et demande un album.</div>`;
}
function majCompteur(l) {
  if (l) {
    const n = l.filter(a => ["en préparation", "demandé", "en téléchargement"].includes(a.statut)).length;
    const b = document.getElementById("nL");
    b.hidden = !n;
    b.textContent = n;
  } else chargerListe();
}
function demanderRetrait(m) {
  const a = LISTE.find(x => x.mbid === m);
  if (!a) return;
  const actif = ["demandé", "en téléchargement"].includes(a.statut);
  document.getElementById("fiche").innerHTML = `<h2 style="margin-top:0">Retirer « ${esc(a.titre)} » ?</h2>
 <div class="sous">${actif ? "Cet album est encore surveillé par Lidarr. Faut-il aussi arrêter sa surveillance ?" : "L'album sera retiré de ta liste."} Aucun fichier n'est supprimé.</div>
 <div style="display:grid;gap:8px;margin-top:16px">${
   actif
     ? `<button class="btn prim" onclick="retirerS('${m}',true)">Retirer et arrêter la surveillance</button>
 <button class="btn ghost" onclick="retirerS('${m}',false)">Retirer seulement (le téléchargement continue)</button>`
     : `<button class="btn prim" onclick="retirerS('${m}',false)">Retirer de la liste</button>`
 }
 <button class="btn ghost" onclick="fermer()">Annuler</button></div>`;
  document.getElementById("voile").classList.add("on");
}
async function retirerS(m, arreter) {
  const r = await fetch("api/souhaits/retirer", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mbid: m, arreter }),
  });
  toast(await r.text());
  fermer();
  chargerListe();
}
setInterval(() => {
  if (V !== "S") return;
  if (SO === "l") chargerListe();
  else if (
    etape === "disco" &&
    ART &&
    ART.albums.some(a => ["en préparation", "demandé", "en téléchargement"].includes(a.statut))
  )
    ouvrirArtiste(ART.mbid, true);
}, 15000);
majCompteur();

/* ---------- réglages ---------- */
let RG = null,
  OPT = {},
  RG_PROTEGE = null;
const CLE_DE = {
  plex: "plex_token",
  jellyfin: "jellyfin_cle",
  lidarr: "lidarr_cle",
  prowlarr: "prowlarr_cle",
  radarr: "radarr_cle",
  sonarr: "sonarr_cle",
  tmdb: "tmdb_cle",
};
const VIDE = {
  profil_qualite: "— teste la connexion pour choisir —",
  profil_meta: "— teste la connexion pour choisir —",
  racine: "— teste la connexion pour choisir —",
  profil_films: "— teste la connexion pour choisir —",
  profil_meta_tout: "Comme le profil des albums",
  jellyfin_utilisateur: "Tous les utilisateurs",
  films_dossier: "— teste la connexion pour choisir —",
  films_dossier_animation: "Le même dossier",
};
const FACULTATIF = new Set(["profil_meta_tout", "jellyfin_utilisateur", "films_dossier_animation"]);
function majOnglets() {
  if (!RG) return;
  const sansMusique = !RG.complet && (RG.films || RG.series);
  document.getElementById("tF").hidden = !RG.films;
  document.getElementById("tT").hidden = !RG.series;
  document.getElementById("tD").hidden = sansMusique;
  document.getElementById("tS").hidden = sansMusique;
  if ((V === "F" && !RG.films) || (V === "T" && !RG.series) || (sansMusique && (V === "D" || V === "S")))
    vue(RG.films ? "F" : RG.series ? "T" : "D");
}
async function initReglages() {
  try {
    RG = await (await fetch("api/reglages")).json();
    RG_PROTEGE = RG.valeurs.acces_protege;
    majOnglets();
    if (!RG.complet && !RG.films && !RG.series) vue("R");
  } catch (e) {}
}
async function chargerReglages() {
  const z = document.getElementById("zR");
  try {
    RG = await (await fetch("api/reglages")).json();
    majOnglets();
    rendreReglages();
  } catch (e) {
    z.innerHTML = `<div class="vide">Connexion impossible<br><br><button class="btn ghost" onclick="chargerReglages()">Réessayer</button></div>`;
  }
}
function inp(k, lib, aide, type) {
  const sec = k in RG.definis,
    v = sec ? "" : (RG.valeurs[k] ?? "");
  const ph = sec ? (RG.definis[k] ? "•••••• enregistrée" : "à saisir") : "";
  return `<label class="champ"><span>${lib}</span><input data-k="${k}" type="${sec ? "password" : type || "text"}" value="${esc(v)}" placeholder="${esc(ph)}" autocomplete="off" autocapitalize="off" spellcheck="false">${aide ? `<small>${aide}</small>` : ""}</label>`;
}
function optsDe(k, cur) {
  const L = OPT.lidarr,
    Ra = OPT.radarr,
    J = OPT.jellyfin;
  let o = null;
  if (k === "profil_qualite" && L) o = L.profils.map(x => ({ v: x.id, t: x.nom }));
  if ((k === "profil_meta" || k === "profil_meta_tout") && L) o = L.metas.map(x => ({ v: x.id, t: x.nom }));
  if (k === "racine" && L) o = L.dossiers.map(x => ({ v: x, t: x }));
  if (k === "profil_films" && Ra) o = Ra.profils.map(x => ({ v: x.id, t: x.nom }));
  if (k === "jellyfin_utilisateur" && J) o = J.utilisateurs.map(x => ({ v: x, t: x }));
  if ((k === "films_dossier" || k === "films_dossier_animation") && Ra)
    o = (Ra.dossiers || []).map(x => ({ v: x, t: x }));
  const So = OPT.sonarr;
  if (k === "profil_series" && So) o = So.profils.map(x => ({ v: x.id, t: x.nom }));
  if (k === "series_dossier" && So) o = (So.dossiers || []).map(x => ({ v: x, t: x }));
  if (!o)
    o = cur
      ? [
          {
            v: cur,
            t: /^(racine|jellyfin_utilisateur|films_dossier|series_dossier)/.test(k) ? cur : `n° ${cur} (enregistré)`,
          },
        ]
      : [];
  return o;
}
function optionsHTML(k, cur) {
  cur = String(cur ?? "");
  const o = optsDe(k, cur);
  return (
    (k in VIDE ? `<option value="">${esc(VIDE[k])}</option>` : "") +
    o.map(x => `<option value="${esc(x.v)}"${String(x.v) === cur ? " selected" : ""}>${esc(x.t)}</option>`).join("")
  );
}
function sel(k, lib, aide) {
  return `<label class="champ"><span>${lib}</span><select data-k="${k}">${optionsHTML(k, RG.valeurs[k])}</select>${aide ? `<small>${aide}</small>` : ""}</label>`;
}
function remplir(k) {
  const e = document.querySelector(`#zR [data-k="${k}"]`);
  if (!e) return;
  const cur = e.value;
  e.innerHTML = optionsHTML(k, cur);
  if (!e.value && !FACULTATIF.has(k) && e.options.length > 1) {
    let i = 1;
    if (k === "profil_qualite") {
      const q = document.querySelector('#zR [data-k="qualite"]:checked');
      const re = q && q.value === "toutes" ? null : /lossless|flac|sans perte/i;
      if (re)
        for (let j = 1; j < e.options.length; j++)
          if (re.test(e.options[j].text)) {
            i = j;
            break;
          }
    }
    e.selectedIndex = i;
  }
}
function radio(k, val, lib, on, aide) {
  return `<label class="opt"><input type="radio" name="r_${k}" data-k="${k}" value="${val}"${on ? " checked" : ""}${k === "serveur" ? ' onchange="basculerServeur()"' : ""}><span><b>${lib}</b>${aide ? `<small>${aide}</small>` : ""}</span></label>`;
}
function bloc(titre, sous, corps) {
  return `<section class="reg"><h2>${titre}</h2>${sous ? `<p>${sous}</p>` : ""}${corps}</section>`;
}
function btnTest(s) {
  return `<div class="reg-test"><button class="btn ghost" type="button" onclick="tester('${s}',this)">Tester la connexion</button><span id="res_${s}"></span></div>`;
}
function lignesIx() {
  const sp = x =>
      String(x || "")
        .split(",")
        .map(t => t.trim())
        .filter(Boolean),
    ex = sp(RG.valeurs.indexeurs_exclus),
    pr = sp(RG.valeurs.indexeurs_preferes),
    dom = {};
  document.querySelectorAll("#zR [data-ix]").forEach(e => (dom[e.dataset.ix] = e.value));
  const noms = [...new Set([...((OPT.prowlarr || {}).indexeurs || []), ...ex, ...pr, ...Object.keys(dom)])].sort(
    (a, b) => a.localeCompare(b),
  );
  if (!noms.length) return `<small>Teste la connexion à Prowlarr pour voir la liste de tes indexeurs.</small>`;
  return noms
    .map(n => {
      const v = dom[n] ?? (ex.includes(n) ? "x" : pr.includes(n) ? "p" : "");
      return `<div class="ix"><span>${esc(n)}</span><select data-ix="${esc(n)}"><option value="">Normal</option><option value="p"${v === "p" ? " selected" : ""}>Préféré</option><option value="x"${v === "x" ? " selected" : ""}>Ignoré</option></select></div>`;
    })
    .join("");
}
function lignesBibs() {
  const sav = String(RG.valeurs.films_bibliotheques || "")
      .split(",")
      .map(t => t.trim())
      .filter(Boolean),
    dom = {};
  document.querySelectorAll("#zR [data-bib]").forEach(e => (dom[e.dataset.bib] = e.checked));
  const q = document.querySelector('#zR [data-k="serveur"]:checked'),
    srv = q ? q.value : RG.valeurs.serveur,
    trouv = (OPT[srv] || {}).bibs_films || [];
  const noms = [...new Set([...trouv, ...sav, ...Object.keys(dom)])];
  if (!noms.length)
    return `<small>Teste la connexion au serveur multimédia (tout en haut) pour voir tes bibliothèques de films.</small>`;
  return noms
    .map(
      n =>
        `<label class="ix"><span>${esc(n)}</span><input type="checkbox" data-bib="${esc(n)}"${(dom[n] ?? sav.includes(n)) ? " checked" : ""}></label>`,
    )
    .join("");
}
function basculerServeur() {
  const j = document.querySelector('#zR [data-k="serveur"]:checked').value === "jellyfin";
  document.getElementById("bPlex").hidden = j;
  document.getElementById("bJelly").hidden = !j;
  const b = document.getElementById("bibs");
  if (b) b.innerHTML = lignesBibs();
}
function rendreReglages() {
  const v = RG.valeurs,
    j = v.serveur === "jellyfin",
    P = {
      "1month": "30 derniers jours",
      "3month": "3 derniers mois",
      "6month": "6 derniers mois",
      "12month": "12 derniers mois",
    };
  let h = RG.complet
    ? ""
    : RG.films || RG.series
      ? `<div class="reg-info"><b>Musique pas encore réglée</b> (facultatif). Il manque : ${RG.manque.map(esc).join(", ")}</div>`
      : `<div class="reg-info"><b>Bienvenue !</b> Pour commencer, remplis ton serveur multimédia, puis au moins un service : Lidarr et le contact MusicBrainz (musique), Radarr (films) ou Sonarr (séries). Appuie ensuite sur « Enregistrer ». Le bouton « Tester la connexion » vérifie chaque service et remplit les menus.<br><b>Pour la musique, il manque :</b> ${RG.manque.map(esc).join(", ")}</div>`;
  h += bloc(
    "Serveur multimédia",
    "Découverte lit ce que tu écoutes pour te proposer des albums.",
    `<div class="choix">${radio("serveur", "plex", "Plex", !j)}${radio("serveur", "jellyfin", "Jellyfin / Emby", j)}</div>
  <div id="bPlex"${j ? " hidden" : ""}>${inp("plex_url", "Adresse de Plex", "Ex. http://192.168.1.10:32400")}${inp("plex_token", "Jeton Plex", "Le « X-Plex-Token » du compte propriétaire du serveur. Clé déjà enregistrée : laisse le champ vide pour la garder.")}${btnTest("plex")}</div>
  <div id="bJelly"${j ? "" : " hidden"}>${inp("jellyfin_url", "Adresse de Jellyfin", "Ex. http://192.168.1.10:8096")}${inp("jellyfin_cle", "Clé API", "Tableau de bord → Clés API → « + »")}${btnTest("jellyfin")}${sel("jellyfin_utilisateur", "Écoutes prises en compte", "Jellyfin ne garde que la dernière date d'écoute de chaque morceau : le classement est approximatif.")}</div>`,
  );
  h += bloc(
    "Lidarr",
    "Télécharge les albums que tu demandes.",
    inp("lidarr_url", "Adresse de Lidarr", "Ex. http://192.168.1.10:8686") +
      inp("lidarr_cle", "Clé API", "Lidarr → Settings → General → API Key") +
      btnTest("lidarr") +
      sel("profil_qualite", "Profil de qualité") +
      sel("profil_meta", "Profil de métadonnées des albums", "Choisis celui qui ne garde que les albums studio") +
      sel(
        "profil_meta_tout",
        "Profil de métadonnées « tout »",
        "Pour les EP, live et compilations demandés dans la liste de souhaits",
      ) +
      sel("racine", "Dossier de la musique"),
  );
  h += bloc(
    "Qualité de la musique",
    "",
    `<div class="choix col">${radio("qualite", "sans_perte", "Sans perte uniquement (FLAC, ALAC)", v.qualite !== "toutes", "Ne propose que les albums trouvés en sans perte chez tes indexeurs (vérifié avec Prowlarr).")}${radio("qualite", "toutes", "Toutes qualités", v.qualite === "toutes", "Aucune vérification : Lidarr choisit la version selon son profil de qualité.")}</div>`,
  );
  h += bloc(
    "Prowlarr <em>facultatif</em>",
    "Vérifie qu'un album existe dans la qualité voulue, et lance une recherche de secours quand Lidarr ne trouve rien.",
    inp("prowlarr_url", "Adresse de Prowlarr", "Ex. http://192.168.1.10:9696") +
      inp("prowlarr_cle", "Clé API", "Prowlarr → Settings → General → API Key") +
      btnTest("prowlarr") +
      `<div class="champ"><span>Indexeurs</span><div id="ixs">${lignesIx()}</div><small>« Préféré » : essayé en premier · « Ignoré » : jamais utilisé par la recherche de secours</small></div>`,
  );
  h += bloc(
    "MusicBrainz",
    "La base de données musicale MusicBrainz demande un moyen de contact à chaque programme qui l'interroge.",
    inp(
      "mb_contact",
      "Ton adresse e-mail (ou l'adresse d'une page web)",
      "Envoyée uniquement à MusicBrainz, dans chaque requête",
      "email",
    ),
  );
  h += bloc(
    "TMDB <em>pour les films et les séries</em>",
    "La base de films et de séries TMDB fournit les fiches, les affiches et les recommandations des onglets Films et Séries.",
    inp(
      "tmdb_cle",
      "Clé TMDB",
      "Gratuite : crée un compte sur themoviedb.org → Paramètres → API. La « clé d'API » ou le « jeton d'accès en lecture » conviennent.",
    ) +
      `<div class="reg-test"><button class="btn ghost" type="button" onclick="tester('tmdb',this)">Tester la clé</button><span id="res_tmdb"></span></div>`,
  );
  h += bloc(
    "Films <em>facultatif</em>",
    "Fait apparaître l'onglet Films (avec la clé TMDB) : des propositions pour faire grandir ta bibliothèque, recalculées chaque lundi, envoyées à Radarr quelques-unes à la fois.",
    inp("radarr_url", "Adresse de Radarr", "Ex. http://192.168.1.10:7878") +
      inp("radarr_cle", "Clé API", "Radarr → Settings → General → API Key") +
      btnTest("radarr") +
      sel("profil_films", "Profil de qualité des films") +
      sel("films_dossier", "Dossier des films") +
      sel("films_dossier_animation", "Dossier des films d'animation") +
      inp(
        "films_objectif",
        "Objectif (nombre de films)",
        "Les propositions visent ce nombre de films dans la bibliothèque",
        "number",
      ) +
      `<div class="champ"><span>Bibliothèques comptées pour l'objectif</span><div id="bibs">${lignesBibs()}</div><small>Aucune cochée = toutes les bibliothèques de films</small></div>` +
      `<details class="champ"><summary><b>File d'attente des téléchargements</b></summary>` +
      inp("films_max_actifs", "Téléchargements de films en même temps (maximum)", "", "number") +
      inp("films_max_passage", "Recherches lancées par quart d'heure (maximum)", "", "number") +
      inp(
        "films_chemin_disque",
        "Dossier dont surveiller l'espace libre (facultatif)",
        "Chemin DANS le conteneur, par ex. /telechargements (à monter dans Docker)",
      ) +
      inp("films_min_libre_go", "Espace libre minimum (Go)", "", "number") +
      inp(
        "films_chemin_nas",
        "Dossier qui doit répondre (facultatif)",
        "Chemin DANS le conteneur, par ex. un dossier du NAS : en pause s'il ne répond pas",
      ) +
      `</details>` +
      `<small class="reg-note">Tes listes personnelles (franchises suivies, rubriques à thème, films exclus…) : fichier films/listes.json dans le dossier de données, créé au premier calcul.</small>`,
  );
  const SV = {
    firstSeason: "La première saison",
    all: "Toutes les saisons",
    pilot: "Seulement le premier épisode",
    future: "Seulement les nouveaux épisodes",
  };
  h += bloc(
    "Séries <em>facultatif</em>",
    "Fait apparaître l'onglet Séries (avec la clé TMDB) : des séries proches de celles que tu regardes, ajoutées à Sonarr en un geste.",
    inp("sonarr_url", "Adresse de Sonarr", "Ex. http://192.168.1.10:8989") +
      inp("sonarr_cle", "Clé API", "Sonarr → Settings → General → API Key") +
      btnTest("sonarr") +
      sel("profil_series", "Profil de qualité des séries") +
      sel("series_dossier", "Dossier des séries") +
      `<label class="champ"><span>À télécharger pour une nouvelle série</span><select data-k="series_surveiller">${Object.entries(
        SV,
      )
        .map(
          ([k, t]) =>
            `<option value="${k}"${(v.series_surveiller || "firstSeason") === k ? " selected" : ""}>${t}</option>`,
        )
        .join("")}</select><small>« La première saison » permet d'essayer sans remplir le disque.</small></label>` +
      inp("series_nombre", "Nombre de propositions", "", "number"),
  );
  const EV = String(v.notif_evenements || "").split(","),
    evt = (k, t) =>
      `<label class="ix"><span>${t}</span><input type="checkbox" data-ev="${k}"${EV.includes(k) ? " checked" : ""}></label>`;
  h += bloc(
    "Notifications <em>facultatif</em>",
    "Reçois un message quand quelque chose arrive.",
    inp("notif_ntfy", "ntfy : adresse du sujet", "Ex. https://ntfy.sh/mon-sujet-secret (ou ton propre serveur ntfy)") +
      inp("notif_ntfy_jeton", "ntfy : jeton d'accès", "Seulement si ton serveur ntfy est protégé") +
      inp("notif_discord", "Discord : adresse du webhook", "Salon → Modifier → Intégrations → Webhooks") +
      inp("notif_telegram_jeton", "Telegram : jeton du bot", "Donné par @BotFather") +
      inp("notif_telegram_chat", "Telegram : identifiant de la conversation", "Ex. 123456789") +
      `<div class="champ"><span>Me prévenir quand</span>${evt("album", "un album demandé est disponible")}${evt("introuvable", "un album est introuvable")}${evt("film", "un film proposé est arrivé")}${evt("serie", "une série demandée a ses premiers épisodes")}</div>` +
      `<div class="reg-test"><button class="btn ghost" type="button" onclick="testerNotif(this)">Envoyer un test</button><span id="res_notif"></span></div><small>Le test utilise les réglages enregistrés : appuie d'abord sur « Enregistrer ».</small>`,
  );
  h += bloc(
    "Accès",
    "Protège Découverte si elle est visible ailleurs que chez toi.",
    inp(
      "mot_de_passe",
      "Mot de passe",
      "Au moins 8 caractères. Laisse vide pour ne rien changer" +
        (v.acces_protege ? " · <a href='#' onclick='deconnexion();return false'>Se déconnecter</a>" : ""),
    ) +
      inp(
        "auth_entete",
        "Connexion par un proxy (facultatif)",
        "Nom de l'en-tête envoyé par Authelia, Authentik… (ex. Remote-User). À n'utiliser que si Découverte n'est joignable QUE par ce proxy.",
      ) +
      `<div class="champ"><span>Clé API pour tes scripts</span><div class="reg-test"><button class="btn ghost" type="button" onclick="nouvelleCle(this)">${RG.definis.cle_api ? "Remplacer la clé" : "Créer une clé"}</button><span id="cleApi"></span></div><small>À envoyer dans l'en-tête X-Api-Key. Elle n'est affichée qu'une fois.</small></div>` +
      (RG.definis.mot_de_passe
        ? `<label class="champ"><span><input type="checkbox" id="sansMdp"> Supprimer le mot de passe</span></label>`
        : ""),
  );
  h += bloc(
    "Avancé",
    "",
    `<label class="champ"><span>Langue · Language</span><select data-k="langue"><option value="fr"${(v.langue || LANGUE) === "fr" ? " selected" : ""}>Français</option><option value="en"${(v.langue || LANGUE) === "en" ? " selected" : ""}>English</option></select></label>` +
      `<label class="champ"><span>Écoutes prises en compte</span><select data-k="periode">${Object.entries(P)
        .map(([k, t]) => `<option value="${k}"${v.periode === k ? " selected" : ""}>${t}</option>`)
        .join("")}</select></label>` +
      inp("affiches", "Albums affichés chaque jour", "", "number") +
      inp("reserve", "Albums gardés en réserve", "", "number") +
      inp("heure_recalcul_utc", "Heure du calcul de nuit (UTC)", "De 0 à 23", "number"),
  );
  h += `<div class="reg-fin"><button class="btn prim" onclick="enregistrer(this)">Enregistrer</button><span id="msgR"></span></div>
  <p class="reg-note">Les clés restent sur ton serveur : la page ne les réaffiche jamais. Si Découverte est visible hors de chez toi, mets un mot de passe (bloc « Accès ») ou passe par un VPN. Version ${esc(RG.version)}.</p>`;
  document.getElementById("zR").innerHTML = h;
}
function valeursForm() {
  const v = {};
  document.querySelectorAll("#zR [data-k]").forEach(e => {
    if (e.type === "radio") {
      if (e.checked) v[e.dataset.k] = e.value;
    } else v[e.dataset.k] = e.value.trim();
  });
  const ex = [],
    pr = [];
  document.querySelectorAll("#zR [data-ix]").forEach(e => {
    if (e.value === "x") ex.push(e.dataset.ix);
    if (e.value === "p") pr.push(e.dataset.ix);
  });
  v.indexeurs_exclus = ex.join(",");
  v.indexeurs_preferes = pr.join(",");
  if (document.querySelector("#zR [data-ev]"))
    v.notif_evenements = [...document.querySelectorAll("#zR [data-ev]")]
      .filter(e => e.checked)
      .map(e => e.dataset.ev)
      .join(",");
  if (document.querySelector("#zR [data-bib]"))
    v.films_bibliotheques = [...document.querySelectorAll("#zR [data-bib]")]
      .filter(e => e.checked)
      .map(e => e.dataset.bib)
      .join(",");
  return v;
}
async function testerNotif(b) {
  const r = document.getElementById("res_notif");
  b.disabled = true;
  r.className = "";
  r.textContent = "Envoi…";
  try {
    const j = await (await fetch("api/notifications/tester", { method: "POST" })).json();
    r.className = j.ok ? "rg-ok" : "rg-ko";
    r.textContent = j.message;
  } catch (e) {
    r.className = "rg-ko";
    r.textContent = "✕ Envoi impossible";
  }
  b.disabled = false;
}
async function nouvelleCle(b) {
  if (RG.definis.cle_api && !confirm("Remplacer la clé ? L'ancienne ne marchera plus.")) return;
  const j = await (await fetch("api/reglages/cle-api", { method: "POST" })).json();
  RG.definis.cle_api = true;
  b.textContent = "Remplacer la clé";
  const e = document.getElementById("cleApi");
  e.className = "rg-ok";
  e.textContent = j.cle;
  e.style.userSelect = "all";
  e.style.wordBreak = "break-all";
}
async function deconnexion() {
  await fetch("deconnexion", { method: "POST" });
  location.reload();
}
async function tester(s, b) {
  const v = valeursForm(),
    r = document.getElementById("res_" + s);
  b.disabled = true;
  r.className = "";
  r.textContent = "Test en cours…";
  try {
    const j = await (
      await fetch("api/reglages/tester", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ service: s, url: v[s + "_url"], cle: v[CLE_DE[s]] }),
      })
    ).json();
    r.className = j.ok ? "rg-ok" : "rg-ko";
    r.textContent = (j.ok ? "✓ " : "✕ ") + j.message;
    if (j.ok) {
      OPT[s] = j;
      if (s === "lidarr") ["profil_qualite", "profil_meta", "profil_meta_tout", "racine"].forEach(remplir);
      if (s === "radarr") ["profil_films", "films_dossier", "films_dossier_animation"].forEach(remplir);
      if (s === "sonarr") ["profil_series", "series_dossier"].forEach(remplir);
      if (s === "jellyfin") remplir("jellyfin_utilisateur");
      if ((s === "plex" || s === "jellyfin") && document.getElementById("bibs"))
        document.getElementById("bibs").innerHTML = lignesBibs();
      if (s === "prowlarr") document.getElementById("ixs").innerHTML = lignesIx();
    }
  } catch (e) {
    r.className = "rg-ko";
    r.textContent = "✕ Connexion impossible";
  }
  b.disabled = false;
}
async function enregistrer(b) {
  b.disabled = true;
  const m = () => document.getElementById("msgR");
  try {
    const j = await (
      await fetch("api/reglages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          valeurs: valeursForm(),
          effacer: (document.getElementById("sansMdp") || {}).checked ? ["mot_de_passe"] : [],
        }),
      })
    ).json();
    if (!j.ok) {
      m().className = "rg-ko";
      m().textContent = "✕ " + j.message;
      b.disabled = false;
      return;
    }
    const avant = RG.complet;
    RG = j;
    majOnglets();
    rendreReglages();
    m().className = j.complet ? "rg-ok" : "rg-ko";
    m().textContent = j.complet
      ? avant
        ? "✓ Réglages enregistrés"
        : "✓ C'est prêt ! Le premier calcul des suggestions démarre (quelques minutes)."
      : "Enregistré. Il manque encore : " + j.manque.join(", ");
    if ((j.valeurs.langue || "fr") !== LANGUE) {
      setTimeout(() => location.reload(), 900);
    }
    if (j.complet && !avant) charger();
    toast("Réglages enregistrés");
    if (j.valeurs.acces_protege && !RG_PROTEGE) setTimeout(() => location.reload(), 1200);
    RG_PROTEGE = j.valeurs.acces_protege;
  } catch (e) {
    m().className = "rg-ko";
    m().textContent = "✕ Enregistrement impossible";
    b.disabled = false;
  }
}
initReglages();
