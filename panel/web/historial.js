/* Historial de conexiones: una línea de tiempo por día, una fila por equipo. */
"use strict";

const $ = (s) => document.querySelector(s);
const nativa = window.CasaNativa || null;

let pedidoN = 0;
const pendientes = {};
window.__casaRespuesta = (id, codigo, texto) => {
  const p = pendientes[id];
  if (p) { delete pendientes[id]; p(codigo, texto); }
};
function api(ruta) {
  if (nativa) {
    return new Promise((resolver, rechazar) => {
      const id = String(++pedidoN);
      const corte = setTimeout(() => { delete pendientes[id]; rechazar(new Error("tiempo")); }, 20000);
      pendientes[id] = (codigo, texto) => {
        clearTimeout(corte);
        let j = {};
        try { j = JSON.parse(texto || "{}"); } catch (_) { /* nada */ }
        if (codigo >= 400) rechazar(new Error(j.mensaje || "HTTP " + codigo)); else resolver(j);
      };
      nativa.pedir(id, "GET", ruta, "");
    });
  }
  return fetch(ruta, { cache: "no-store" }).then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); });
}

let datos = null;
let dia = inicioDia(new Date());
const DIA_MS = 86400000;

function inicioDia(d) { return new Date(d.getFullYear(), d.getMonth(), d.getDate()); }
function sumarDias(d, n) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n); }
const hora = (d) => d.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

function nombreDia(d) {
  const hoy = inicioDia(new Date());
  if (+d === +hoy) return "Hoy";
  if (+d === +sumarDias(hoy, -1)) return "Ayer";
  const t = d.toLocaleDateString("es-AR", { weekday: "long", day: "numeric", month: "long" });
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function duracion(ms) {
  const min = Math.round(ms / 60000);
  if (min < 60) return min + " min";
  const h = Math.floor(min / 60), m = min % 60;
  return h + " h" + (m ? " " + m + " min" : "");
}

// Tramos de un equipo dentro de un día (recortados a ese día). Una sesión vista una sola vez cuenta como 5 minutos.
function tramos(mac, desde) {
  const hasta = new Date(+desde + DIA_MS);
  const out = [];
  for (const s of datos.sesiones) {
    if (s.mac !== mac) continue;
    let a = new Date(s.desde), b = new Date(s.hasta);
    if (+b - +a < 300000) b = new Date(+a + 300000);
    if (b <= desde || a >= hasta) continue;
    out.push([a < desde ? desde : a, b > hasta ? hasta : b, s.abierta]);
  }
  return out.sort((x, y) => x[0] - y[0]);
}

function barra(lista, desde, conAhora) {
  const b = document.createElement("div");
  b.className = "his-barra";
  for (const [a, z] of lista) {
    const t = document.createElement("i");
    t.style.left = ((a - desde) / DIA_MS * 100).toFixed(2) + "%";
    t.style.width = Math.max(0.4, (z - a) / DIA_MS * 100).toFixed(2) + "%";
    b.append(t);
  }
  if (conAhora) {
    const r = document.createElement("b");
    r.className = "his-ahora";
    r.style.left = ((Date.now() - desde) / DIA_MS * 100).toFixed(2) + "%";
    b.append(r);
  }
  return b;
}

function textoTramos(lista) {
  return lista.map(([a, z, abierta]) => hora(a) + " a " + (abierta && Date.now() - z < 900000 ? "ahora" : hora(z))).join(", ");
}

function pintar() {
  const hoy = inicioDia(new Date());
  $("#his-dia").textContent = nombreDia(dia);
  $("#his-despues").disabled = +dia >= +hoy;
  $("#his-antes").disabled = +dia <= +sumarDias(hoy, -30);
  const esHoy = +dia === +hoy;
  const filas = Object.keys(datos.equipos).map((mac) => {
    const t = tramos(mac, dia);
    return { mac, t, total: t.reduce((n, [a, z]) => n + (z - a), 0) };
  }).filter((f) => f.t.length).sort((x, y) => y.total - x.total);

  $("#his-lista").replaceChildren(...filas.map((f) => {
    const e = datos.equipos[f.mac];
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    b.className = "his-fila";
    const cab = document.createElement("span");
    cab.className = "his-nombre";
    cab.textContent = e.nombre;
    if (e.primera_vez && +inicioDia(new Date(e.primera_vez)) === +dia) {
      const n = document.createElement("span");
      n.className = "his-nuevo";
      n.textContent = "Nuevo";
      cab.append(" ", n);
    }
    const tot = document.createElement("span");
    tot.className = "his-total";
    tot.textContent = duracion(f.total);
    const arriba = document.createElement("span");
    arriba.className = "his-arriba";
    arriba.append(cab, tot);
    const txt = document.createElement("span");
    txt.className = "his-tramos";
    txt.textContent = textoTramos(f.t);
    b.append(arriba, barra(f.t, dia, esHoy), txt);
    b.addEventListener("click", () => abrirEquipo(f.mac));
    li.append(b);
    return li;
  }));
  const vacio = $("#his-vacio");
  vacio.hidden = filas.length > 0;
  vacio.textContent = datos.sesiones.length ? "Ese día no hay nada anotado (o la compu estuvo apagada)."
    : "Todavía no hay nada anotado. Se empieza a llenar en los próximos minutos.";
}

function abrirEquipo(mac) {
  const e = datos.equipos[mac];
  $("#dlg-equipo-titulo").textContent = e.nombre;
  $("#dlg-equipo-sub").textContent = (e.conectado ? "Conectado ahora. " : "")
    + (e.primera_vez ? "Lo vi por primera vez el " + new Date(e.primera_vez).toLocaleDateString("es-AR") + "." : "");
  const hoy = inicioDia(new Date());
  const items = [];
  for (let i = 0; i < 7; i++) {
    const d = sumarDias(hoy, -i);
    const t = tramos(mac, d);
    const li = document.createElement("li");
    const cab = document.createElement("span");
    cab.className = "his-arriba";
    const n = document.createElement("span");
    n.className = "his-nombre";
    n.textContent = nombreDia(d);
    const tot = document.createElement("span");
    tot.className = "his-total";
    tot.textContent = t.length ? duracion(t.reduce((x, [a, z]) => x + (z - a), 0)) : "No se conectó";
    cab.append(n, tot);
    li.append(cab, barra(t, d, i === 0));
    if (t.length) {
      const p = document.createElement("span");
      p.className = "his-tramos";
      p.textContent = textoTramos(t);
      li.append(p);
    }
    items.push(li);
  }
  $("#dlg-equipo-dias").replaceChildren(...items);
  $("#dlg-equipo").showModal();
}

async function cargar() {
  try {
    datos = await api("api/historial");
    $("#his-aviso").hidden = true;
    pintar();
  } catch (_) {
    const a = $("#his-aviso");
    a.hidden = false;
    a.textContent = nativa ? "Para ver el historial, la compu tiene que estar prendida." : "No pude hablar con el panel de la compu.";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("#his-antes").addEventListener("click", () => { dia = sumarDias(dia, -1); if (datos) pintar(); });
  $("#his-despues").addEventListener("click", () => { dia = sumarDias(dia, 1); if (datos) pintar(); });
  $("#dlg-equipo-cerrar").addEventListener("click", () => $("#dlg-equipo").close());
  window.__casaAtras = () => {
    const d = document.querySelector("dialog[open]");
    if (d) { d.close(); return true; }
    location.href = "index.html";
    return true;
  };
  cargar();
  setInterval(cargar, 5 * 60000);
});
