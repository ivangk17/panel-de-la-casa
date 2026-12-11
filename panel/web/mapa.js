/* Mapa del Wi‑Fi: el plano de la casa pintado según cómo llega el Wi‑Fi a cada ambiente.
   En la app del celu se mide tocando el ambiente donde estás parado; en la compu solo se miran los resultados. */
"use strict";

const $ = (s) => document.querySelector(s);
const nativa = window.CasaNativa || null;
const NS = "http://www.w3.org/2000/svg";
let plano = null;
let mediciones = { ambientes: {} };
let actual = null;
const num = (v, d) => Number(v).toLocaleString("es-AR", { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 });

/* ---------- pedidos (igual que en el panel) ---------- */
let pedidoN = 0;
const pendientes = {};
window.__casaRespuesta = (id, codigo, texto) => {
  const p = pendientes[id];
  if (p) { delete pendientes[id]; p(codigo, texto); }
};

function api(ruta, datos) {
  if (nativa) {
    return new Promise((resolver, rechazar) => {
      const id = String(++pedidoN);
      const corte = setTimeout(() => { delete pendientes[id]; rechazar(new Error("tiempo")); }, datos ? 90000 : 20000);
      pendientes[id] = (codigo, texto) => {
        clearTimeout(corte);
        let j = {};
        try { j = JSON.parse(texto || "{}"); } catch (_) { /* nada */ }
        if (codigo >= 400 && !j.mensaje) rechazar(new Error("HTTP " + codigo));
        else resolver(j);
      };
      nativa.pedir(id, datos ? "POST" : "GET", ruta, datos ? JSON.stringify(datos) : "");
    });
  }
  return fetch(ruta, {
    method: datos ? "POST" : "GET",
    headers: datos ? { "Content-Type": "application/json", "X-Panel": "1" } : {},
    body: datos ? JSON.stringify(datos) : undefined,
    cache: "no-store",
  }).then((r) => r.json());
}

/* ---------- cómo anda cada ambiente ---------- */
// Con la velocidad del Wi‑Fi hasta la compu (lo más fiel); si no se pudo medir, con la señal.
function nota(m) {
  if (!m) return null;
  if (m.lan_mbps != null) return m.lan_mbps >= 90 ? "bien" : m.lan_mbps >= 30 ? "justo" : "mal";
  if (m.rssi != null) return m.rssi >= -67 ? "bien" : m.rssi >= -77 ? "justo" : "mal";
  return null;
}
const ORDEN = { bien: 3, justo: 2, mal: 1 };
const PALABRA = { bien: "Anda bien", justo: "Justo", mal: "Se cae" };

function mejor(id) {
  const bandas = (mediciones.ambientes || {})[id] || {};
  let elegido = null;
  for (const m of Object.values(bandas)) {
    const a = ORDEN[nota(m)] || 0, b = elegido ? ORDEN[nota(elegido)] || 0 : -1;
    if (a > b || (a === b && (m.lan_mbps || 0) > (elegido.lan_mbps || 0))) elegido = m;
  }
  return elegido;
}

function cuando(iso) {
  const d = new Date(iso);
  const hoy = new Date();
  const hora = d.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return d.toDateString() === hoy.toDateString() ? "hoy " + hora : d.getDate() + "/" + (d.getMonth() + 1) + " " + hora;
}

function detalle(m) {
  const partes = [];
  if (m.rssi != null) partes.push("señal " + num(m.rssi) + " dBm");
  if (m.lan_mbps != null) partes.push("Wi‑Fi hasta la compu " + num(m.lan_mbps) + " Mbps");
  else partes.push("sin la velocidad (la compu no respondió)");
  if (m.demora_ms != null) partes.push("demora " + num(m.demora_ms) + " ms");
  return m.banda + ": " + partes.join(", ") + " (" + cuando(m.fecha) + ")";
}

/* ---------- dibujo ---------- */
function centro(a) {
  if (a.etiqueta) return a.etiqueta;
  const [x1, y1, x2, y2] = a.rect;
  return [(x1 + x2) / 2, (y1 + y2) / 2];
}

function dibujar() {
  const svg = $("#plano");
  svg.replaceChildren();
  svg.setAttribute("viewBox", plano.vista.join(" "));
  const el = (tag, at, padre) => {
    const e = document.createElementNS(NS, tag);
    for (const k in at) e.setAttribute(k, at[k]);
    (padre || svg).append(e);
    return e;
  };
  for (const a of plano.ambientes) {
    const n = nota(mejor(a.id)) || "nada";
    const g = el("g", { class: "zona " + n + (a.afuera ? " afuera" : ""), tabindex: "0", role: "button",
      "aria-label": a.nombre + ": " + (PALABRA[n] || "sin medir") });
    if (a.forma) el("polygon", { points: a.forma.map((p) => p.join(",")).join(" ") }, g);
    else el("rect", { x: a.rect[0], y: a.rect[1], width: a.rect[2] - a.rect[0], height: a.rect[3] - a.rect[1] }, g);
    const [cx, cy] = centro(a);
    const t = el("text", { x: cx, y: cy, "text-anchor": "middle", "dominant-baseline": "middle", class: "nombre-zona" }, g);
    if (a.vertical) t.setAttribute("transform", "rotate(-90 " + cx + " " + cy + ")");
    if (a.rect) {
      // que el nombre entre en el ambiente (los chicos, con letra más chica)
      const largo = (a.vertical ? a.rect[3] - a.rect[1] : a.rect[2] - a.rect[0]) - 16;
      const fs = Math.max(16, Math.min(30, largo / (a.nombre.length * 0.56)));
      t.style.fontSize = fs.toFixed(0) + "px";
    }
    t.textContent = a.nombre;
    g.addEventListener("click", () => abrir(a));
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); abrir(a); } });
  }
  // el router
  const r = plano.router;
  el("circle", { cx: r.x, cy: r.y + 18, r: 13, class: "router" });
  const tr = el("text", { x: r.x, y: r.y + 52, "text-anchor": "middle", class: "nombre-router" });
  tr.textContent = "router";
}

function listar() {
  const ul = $("#lista-ambientes");
  ul.replaceChildren();
  let medidos = 0;
  for (const a of plano.ambientes) {
    const m = mejor(a.id);
    const n = nota(m) || "nada";
    if (m) medidos++;
    const li = document.createElement("li");
    li.className = "item-ambiente " + n;
    const b = document.createElement("button");
    b.type = "button";
    b.className = "fila-ambiente";
    const t = document.createElement("span");
    t.className = "titulo-ambiente";
    t.textContent = a.nombre;
    const v = document.createElement("span");
    v.className = "veredicto";
    v.textContent = PALABRA[n] || (nativa ? "Tocá para medir" : "Sin medir");
    b.append(t, v);
    b.addEventListener("click", () => abrir(a));
    li.append(b);
    for (const x of Object.values((mediciones.ambientes || {})[a.id] || {})) {
      const d = document.createElement("p");
      d.className = "nota";
      d.textContent = detalle(x);
      li.append(d);
    }
    ul.append(li);
  }
  $("#mapa-progreso").textContent = medidos + " de " + plano.ambientes.length + " ambientes medidos.";
}

function pintar() {
  dibujar();
  listar();
}

/* ---------- medir ---------- */
function abrir(a) {
  actual = a;
  const m = (mediciones.ambientes || {})[a.id] || {};
  $("#dlg-medir-titulo").textContent = a.nombre;
  const res = $("#dlg-medir-resultado");
  res.hidden = !Object.keys(m).length;
  res.replaceChildren(...Object.values(m).map((x) => {
    const p = document.createElement("p");
    p.textContent = (PALABRA[nota(x)] || "") + ". " + detalle(x);
    return p;
  }));
  const si = $("#dlg-medir-si");
  si.hidden = !nativa;
  si.disabled = false;
  si.textContent = Object.keys(m).length ? "Medir de nuevo" : "Medir acá";
  $("#dlg-medir-texto").textContent = nativa
    ? "Parate donde usás el celu en este ambiente (la cama, el sillón) y tocá Medir. Tarda unos 15 segundos."
    : "Para medir, abrí el mapa desde la app del celu y parate en este ambiente.";
  $("#dlg-medir").showModal();
}

async function medir() {
  const a = actual;
  if (!a) return;
  const si = $("#dlg-medir-si");
  si.disabled = true;
  si.textContent = "Midiendo…";
  $("#dlg-medir-texto").textContent = "Midiendo la señal y la velocidad del Wi‑Fi hasta la compu. No te muevas.";
  try {
    const r = await api("api/mapa/medir", { ambiente: a.id });
    if (r.ok && r.medicion) {
      mediciones.ambientes = mediciones.ambientes || {};
      mediciones.ambientes[a.id] = Object.assign({}, mediciones.ambientes[a.id], { [r.medicion.banda]: r.medicion });
      pintar();
      $("#dlg-medir-texto").textContent = r.mensaje || "Listo.";
      const res = $("#dlg-medir-resultado");
      res.hidden = false;
      res.replaceChildren(...Object.values(mediciones.ambientes[a.id]).map((x) => {
        const p = document.createElement("p");
        p.textContent = (PALABRA[nota(x)] || "") + ". " + detalle(x);
        return p;
      }));
      si.textContent = "Medir de nuevo";
    } else {
      $("#dlg-medir-texto").textContent = r.mensaje || "No se pudo medir.";
      si.textContent = "Probar de nuevo";
    }
  } catch (_) {
    $("#dlg-medir-texto").textContent = "No se pudo medir. Probá de nuevo.";
    si.textContent = "Probar de nuevo";
  }
  si.disabled = false;
}

/* ---------- arranque ---------- */
async function cargar() {
  try {
    plano = await fetch("plano.json", { cache: "no-store" }).then((r) => r.json());
    const r = await api("api/mapa");
    mediciones = r.mediciones || { ambientes: {} };
    pintar();
  } catch (_) {
    const a = $("#mapa-aviso");
    a.hidden = false;
    a.textContent = nativa ? "No pude cargar el mapa." : "No pude hablar con el panel de la compu.";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("#mapa-intro").textContent = nativa
    ? "Andá a cada ambiente con el celu y tocalo en el plano para medir cómo llega el Wi‑Fi ahí. "
      + "La compu tiene que estar prendida: la velocidad se mide hasta ella, sin gastar internet. "
      + "Si querés comparar las dos redes (2.4 y 5.8), medí el ambiente una vez conectado a cada una."
    : "Así llega el Wi‑Fi a cada ambiente de la casa. Las mediciones se hacen desde la app del celu.";
  $("#dlg-medir-si").addEventListener("click", medir);
  $("#dlg-medir-cerrar").addEventListener("click", () => $("#dlg-medir").close());
  window.__casaAtras = () => {
    const d = document.querySelector("dialog[open]");
    if (d) { d.close(); return true; }
    location.href = "index.html";
    return true;
  };
  cargar();
});
