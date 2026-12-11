/* Informe del mes: la bajada de cada día comparada con lo contratado, para tener pruebas si el proveedor no cumple.
   En la compu le pide los datos al panel; adentro de la app del celu, a la app (window.CasaNativa). */
"use strict";

const $ = (s) => document.querySelector(s);
const nativa = window.CasaNativa || null;
const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
  "noviembre", "diciembre"];
const DIAS = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];
const num = (v, dec) => Number(v).toLocaleString("es-AR", { minimumFractionDigits: dec, maximumFractionDigits: dec });
let datos = null;

/* ---------- pedir los datos ---------- */
let pedidoN = 0;
const pendientes = {};
window.__casaRespuesta = (id, codigo, texto) => {
  const p = pendientes[id];
  if (p) { delete pendientes[id]; p(codigo, texto); }
};

function pedir(ruta) {
  if (!nativa) {
    return fetch(ruta, { cache: "no-store" }).then((r) => {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }
  return new Promise((resolver, rechazar) => {
    const id = String(++pedidoN);
    const corte = setTimeout(() => { delete pendientes[id]; rechazar(new Error("tiempo")); }, 20000);
    pendientes[id] = (codigo, texto) => {
      clearTimeout(corte);
      if (codigo >= 400) rechazar(new Error("HTTP " + codigo));
      else resolver(JSON.parse(texto));
    };
    nativa.pedir(id, "GET", ruta, "");
  });
}

/* ---------- fechas ---------- */
function partes(iso) {
  const d = new Date(iso);
  return { dia: d.getDate(), sem: DIAS[d.getDay()], mes: d.getMonth() + 1,
    hora: d.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) };
}

function nombreMes(m) {
  const [a, mm] = m.split("-").map(Number);
  return MESES[mm - 1] + " de " + a;
}

/* un valor por día: la medición automática, o la última del día */
function porDia(meds) {
  const m = new Map();
  for (const x of meds) {
    if (x.error) continue;
    const previo = m.get(x.dia);
    if (!previo || x.motivo === "diaria" || previo.motivo !== "diaria") m.set(x.dia, x);
  }
  return m;
}

/* ---------- dibujo ---------- */
function pintar() {
  const plan = datos.plan_mbps;
  const umbral = datos.umbral || 80;
  const minimo = plan ? (plan * umbral) / 100 : null;
  const meds = (datos.mediciones || []).slice().sort((a, b) => new Date(a.fecha) - new Date(b.fecha));
  const dias = porDia(meds);
  const valores = [...dias.values()];
  const fallas = new Set(meds.filter((x) => x.error).map((x) => x.dia).filter((d) => !dias.has(d)));

  document.title = "Velocidad de internet, " + nombreMes(datos.mes);
  $("#mes-titulo").textContent = nombreMes(datos.mes);
  const i = datos.meses.indexOf(datos.mes);
  $("#mes-anterior").disabled = i <= 0;
  $("#mes-siguiente").disabled = i < 0 || i >= datos.meses.length - 1;
  $("#inf-plan").textContent = plan
    ? "Plan contratado: " + plan + " Mbps de bajada. Se mide sola todos los días, por cable desde la compu."
    : "Se mide sola todos los días, por cable desde la compu.";

  // resumen
  const dl = $("#resumen");
  dl.replaceChildren();
  const fila = (t, v) => {
    const dt = document.createElement("dt"); dt.textContent = t;
    const dd = document.createElement("dd"); dd.textContent = v;
    dl.append(dt, dd);
  };
  if (valores.length) {
    const prom = valores.reduce((a, x) => a + x.bajada, 0) / valores.length;
    const peor = valores.reduce((a, x) => (x.bajada < a.bajada ? x : a));
    const p = partes(peor.fecha);
    fila("Bajada promedio", num(prom, 0) + " Mbps" + (plan ? " (" + Math.round((prom / plan) * 100) + "% del plan)" : ""));
    fila("La más baja", num(peor.bajada, 1) + " Mbps, el " + p.sem + " " + p.dia + "/" + p.mes + " a las " + p.hora);
    if (minimo) {
      const debajo = valores.filter((x) => x.bajada < minimo).length;
      fila("Días con menos de " + num(minimo, 0) + " Mbps (" + umbral + "% del plan)", debajo + " de " + valores.length);
    }
    fila("Días sin poder medir", String(fallas.size));
  }
  const aviso = $("#inf-aviso");
  aviso.hidden = valores.length > 0;
  aviso.className = "aviso info";
  aviso.textContent = "Todavía no hay mediciones en " + nombreMes(datos.mes) + ".";

  dibujar(dias, fallas, plan, minimo);
  tabla(meds, plan);
  const g = partes(datos.generado || new Date().toISOString());
  $("#inf-pie").textContent = "Mediciones del panel de la casa contra speed.cloudflare.com (4 conexiones a la vez, unos 6 segundos de "
    + "bajada y 6 de subida). Las automáticas se hacen por cable desde la compu; las \"desde el celu\" van por Wi‑Fi. "
    + "Informe generado el " + g.dia + "/" + g.mes + " a las " + g.hora + ".";
}

function dibujar(dias, fallas, plan, minimo) {
  const svg = $("#inf-svg");
  const NS = "http://www.w3.org/2000/svg";
  svg.replaceChildren();
  // el dibujo usa el tamaño real en pantalla, así las letras se leen igual en la compu y en el celu
  const W = Math.max(300, Math.round(svg.clientWidth || 900));
  const H = W < 600 ? 240 : 320;
  const izq = 44, abajo = 30, arriba = 24;
  svg.setAttribute("viewBox", "0 0 " + W + " " + H);
  const [a, m] = datos.mes.split("-").map(Number);
  const nDias = new Date(a, m, 0).getDate();
  const valores = [...dias.values()].map((x) => x.bajada);
  const tope = Math.max(...valores, plan || 0, 10) * 1.12;
  const y = (v) => H - abajo - (v / tope) * (H - abajo - arriba);
  const paso = (W - izq) / nDias;
  const ancho = Math.max(4, paso * 0.62);
  const el = (tag, at, texto) => {
    const e = document.createElementNS(NS, tag);
    for (const k in at) e.setAttribute(k, at[k]);
    if (texto !== undefined) e.textContent = texto;
    svg.append(e);
    return e;
  };
  // rejilla
  const salto = tope > 400 ? 100 : tope > 160 ? 50 : 25;
  for (let v = 0; v <= tope; v += salto) {
    el("line", { x1: izq, x2: W, y1: y(v).toFixed(1), y2: y(v).toFixed(1), class: v === 0 ? "base" : "rejilla" });
    el("text", { x: izq - 8, y: (y(v) + 5).toFixed(1), "text-anchor": "end", class: "etiqueta" }, String(v));
  }
  if (plan) {
    el("line", { x1: izq, x2: W, y1: y(plan).toFixed(1), y2: y(plan).toFixed(1), class: "plan" });
    el("text", { x: W, y: (y(plan) - 7).toFixed(1), "text-anchor": "end", class: "etiqueta-plan" }, "Plan: " + plan + " Mbps");
  }
  for (let d = 1; d <= nDias; d++) {
    const clave = datos.mes + "-" + String(d).padStart(2, "0");
    const x = izq + (d - 1) * paso + (paso - ancho) / 2;
    const cx = (x + ancho / 2).toFixed(1);
    if (d === 1 || d % 5 === 0 || d === nDias) el("text", { x: cx, y: H - 8, "text-anchor": "middle", class: "etiqueta" }, String(d));
    const med = dias.get(clave);
    if (med) {
      const alto = Math.max(2, H - abajo - y(med.bajada));
      const r = el("rect", { x: x.toFixed(1), y: (H - abajo - alto).toFixed(1), width: ancho.toFixed(1), height: alto.toFixed(1),
        rx: 2, class: minimo && med.bajada < minimo ? "barra baja" : "barra" });
      const t = document.createElementNS(NS, "title");
      t.textContent = d + "/" + m + ": " + num(med.bajada, 1) + " Mbps de bajada";
      r.append(t);
    } else if (fallas.has(clave)) {
      el("text", { x: cx, y: H - abajo - 6, "text-anchor": "middle", class: "falla" }, "×");
    }
  }
  $("#inf-svg-titulo").textContent = "Bajada de cada día, en Mbps."
    + (plan ? " La línea punteada es lo contratado (" + plan + " Mbps)." : "")
    + (minimo ? " En rojo, los días con menos de " + num(minimo, 0) + " Mbps." : "")
    + (fallas.size ? " Con una ×, los días que no se pudo medir." : "");
}

function tabla(meds, plan) {
  const tb = $("#inf-filas");
  tb.replaceChildren();
  const como = { diaria: "automática", "a pedido": "a mano", celu: "desde el celu" };
  for (const x of meds) {
    const p = partes(x.fecha);
    const tr = document.createElement("tr");
    const celdas = x.error
      ? [p.sem + " " + p.dia + "/" + p.mes, p.hora, "—", "—", "—", "—", "no se pudo medir: " + x.error.toLowerCase()]
      : [p.sem + " " + p.dia + "/" + p.mes, p.hora, num(x.bajada, 1) + " Mbps", plan ? Math.round((x.bajada / plan) * 100) + "%" : "—",
        num(x.subida, 1) + " Mbps", num(x.ping, 0) + " ms", como[x.motivo] || x.motivo || ""];
    for (const c of celdas) {
      const td = document.createElement("td");
      td.textContent = c;
      tr.append(td);
    }
    if (x.error) tr.className = "con-falla";
    tb.append(tr);
  }
  if (!meds.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 7;
    td.textContent = "Sin mediciones este mes.";
    tr.append(td);
    tb.append(tr);
  }
}

/* ---------- arranque ---------- */
async function cargar(mes) {
  try {
    datos = await pedir("api/velocidad" + (mes ? "?mes=" + mes : ""));
    pintar();
    const u = new URL(location.href);
    u.searchParams.set("mes", datos.mes);
    history.replaceState(null, "", u);
  } catch (_) {
    $("#mes-titulo").textContent = "Sin datos";
    const a = $("#inf-aviso");
    a.hidden = false;
    a.className = "aviso";
    a.textContent = nativa ? "No pude leer las mediciones guardadas." : "No pude hablar con el panel de la compu. ¿Está prendida?";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("#mes-anterior").addEventListener("click", () => {
    const i = datos ? datos.meses.indexOf(datos.mes) : -1;
    if (i > 0) cargar(datos.meses[i - 1]);
  });
  $("#mes-siguiente").addEventListener("click", () => {
    const i = datos ? datos.meses.indexOf(datos.mes) : -1;
    if (i >= 0 && i < datos.meses.length - 1) cargar(datos.meses[i + 1]);
  });
  const imp = $("#imprimir");
  let espera = null;
  window.addEventListener("resize", () => {
    clearTimeout(espera);
    espera = setTimeout(() => { if (datos) pintar(); }, 200);
  });
  if (nativa) imp.hidden = true; // en la app no se imprime; desde la compu sí
  else imp.addEventListener("click", () => window.print());
  window.__casaAtras = () => { location.href = "index.html"; return true; };
  cargar(new URL(location.href).searchParams.get("mes"));
});
