/* Seguridad de la red: muestra la última revisión y permite revisar de nuevo (solo lectura). */
"use strict";

const $ = (s) => document.querySelector(s);
const nativa = window.CasaNativa || null;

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
      const corte = setTimeout(() => { delete pendientes[id]; rechazar(new Error("tiempo")); }, 20000);
      pendientes[id] = (codigo, texto) => {
        clearTimeout(corte);
        let j = {};
        try { j = JSON.parse(texto || "{}"); } catch (_) { /* nada */ }
        if (codigo >= 400 && !j.mensaje) rechazar(new Error("HTTP " + codigo)); else resolver(j);
      };
      nativa.pedir(id, datos ? "POST" : "GET", ruta, datos ? JSON.stringify(datos) : "");
    });
  }
  let llave = "";
  try { llave = localStorage.getItem("casa:llave") || ""; } catch (_) { /* sin almacenamiento */ }
  const cab = llave ? { "X-Panel-Llave": llave } : {};
  return fetch(ruta, {
    method: datos ? "POST" : "GET",
    headers: datos ? { ...cab, "Content-Type": "application/json", "X-Panel": "1" } : cab,
    body: datos ? JSON.stringify(datos) : undefined,
    cache: "no-store",
  }).then((r) => r.json());
}

const ETIQUETA = { riesgo: "Riesgo", atencion: "Mejorable", bien: "Bien", "sin-datos": "Sin datos" };
const ORDEN = { riesgo: 0, atencion: 1, "sin-datos": 2, bien: 3 };

function cuando(iso) {
  const d = new Date(iso);
  const hora = d.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return d.toDateString() === new Date().toDateString() ? "hoy a las " + hora : "el " + d.getDate() + "/" + (d.getMonth() + 1) + " a las " + hora;
}

function pintar(e) {
  const a = e.actual;
  $("#seg-revisar").disabled = !!e.revisando;
  $("#seg-revisar").textContent = e.revisando ? "Revisando…" : "Revisar ahora";
  if (!a) {
    $("#seg-numero").textContent = "–";
    $("#seg-cobertura").textContent = e.revisando ? "Revisando por primera vez. Tarda menos de un minuto." : "Todavía no se revisó. Tocá Revisar ahora.";
    $("#seg-fecha").textContent = "";
    return;
  }
  const n = a.puntaje;
  $("#seg-numero").textContent = n == null ? "–" : n;
  $(".seg-puntaje").dataset.nivel = n == null ? "" : n >= 85 ? "bien" : n >= 60 ? "atencion" : "riesgo";
  $("#seg-cobertura").textContent = "Pude revisar el " + a.cobertura + " % de lo que importa."
    + (e.anterior_puntaje != null && n != null && e.anterior_puntaje !== n ? " Antes: " + e.anterior_puntaje + "." : "");
  $("#seg-fecha").textContent = "Última revisión " + cuando(a.fecha) + (a.version_router ? ". Router: " + a.version_router : "") + ".";

  const cambios = a.cambios || [];
  $("#seg-cambios").hidden = !cambios.length;
  $("#seg-lista-cambios").replaceChildren(...cambios.map((c) => {
    const li = document.createElement("li");
    li.textContent = c.titulo + ": " + ETIQUETA[c.antes] + " → " + ETIQUETA[c.ahora];
    return li;
  }));

  const lista = a.chequeos.slice().sort((x, y) => ORDEN[x.estado] - ORDEN[y.estado] || y.peso - x.peso);
  $("#seg-lista").replaceChildren(...lista.map((c) => {
    const li = document.createElement("li");
    li.className = "seg-item " + c.estado;
    const fila = document.createElement("div");
    fila.className = "seg-fila";
    const t = document.createElement("h3");
    t.textContent = c.titulo;
    const chip = document.createElement("span");
    chip.className = "seg-chip";
    chip.textContent = ETIQUETA[c.estado];
    fila.append(t, chip);
    const d = document.createElement("p");
    d.textContent = c.detalle;
    li.append(fila, d);
    if (c.consejo) {
      const k = document.createElement("p");
      k.className = "seg-consejo";
      k.textContent = c.consejo;
      li.append(k);
    }
    return li;
  }));
}

let siguiendo = null;
async function cargar() {
  try {
    const e = await api("api/seguridad");
    if (e.error) throw new Error(e.error);
    $("#seg-aviso").hidden = true;
    pintar(e);
    clearTimeout(siguiendo);
    if (e.revisando) siguiendo = setTimeout(cargar, 3000);
  } catch (_) {
    const a = $("#seg-aviso");
    a.hidden = false;
    a.textContent = nativa ? "Para ver la seguridad de la red, la compu tiene que estar prendida." : "No pude hablar con el panel de la compu.";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("#seg-revisar").addEventListener("click", async () => {
    $("#seg-revisar").disabled = true;
    $("#seg-revisar").textContent = "Revisando…";
    let r = null;
    try { r = await api("api/seguridad/revisar", {}); } catch (_) { /* cargar() muestra el error */ }
    if (r && r.necesita_pin) {
      const aviso = $("#seg-aviso");
      aviso.hidden = false;
      aviso.textContent = "Para revisar desde este equipo, primero autorizalo con el PIN de la casa: tocá cualquier botón del panel y te lo pide.";
      $("#seg-revisar").disabled = false;
      $("#seg-revisar").textContent = "Revisar ahora";
      return;
    }
    setTimeout(cargar, 1500);
  });
  window.__casaAtras = () => { location.href = "index.html"; return true; };
  cargar();
});
