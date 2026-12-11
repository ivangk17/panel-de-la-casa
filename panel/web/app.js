"use strict";
/* Panel de la casa: pide el estado a la compu cada 30 segundos y lo dibuja.
   Si la compu no responde, muestra los últimos datos guardados en este dispositivo.
   Adentro de la app del celu (window.CasaNativa), los pedidos van a la app: ella le pregunta
   a la compu y, si está apagada, le habla directo al router. */

const $ = (s) => document.querySelector(s);
const CACHE = "casa:estado";
const PANTALLA = "casa:pantalla";
const LLAVE = "casa:llave"; // la llave que da el panel cuando este equipo pone el PIN
let estado = null;
let conectado = null;
let guardadoEn = null;
let ultimoPedido = 0;
const nativa = window.CasaNativa || null;

const ICONOS = {
  power: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M12 3v9"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/></svg>',
  speed: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M4.5 18a9 9 0 1 1 15 0"/><path d="M12 14l4-5"/></svg>',
  link: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6"/><path d="M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
  plug: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/></svg>',
  key: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3M14.5 8.5l2 2"/></svg>',
};

/* ---------- utilidades ---------- */
function hora(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

function cuando(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const hoy = new Date();
  const ayer = new Date(Date.now() - 86400000);
  if (d.toDateString() === hoy.toDateString()) return "hoy a las " + hora(iso);
  if (d.toDateString() === ayer.toDateString()) return "ayer a las " + hora(iso);
  return d.toLocaleDateString("es-AR", { day: "numeric", month: "numeric" }) + " a las " + hora(iso);
}

function textoConexion(c) {
  if (c === "Wi-Fi 5G") return "Wi‑Fi 5 GHz";
  if (c === "Wi-Fi 2.4G") return "Wi‑Fi 2,4 GHz";
  if (c === "Ethernet") return "Cable";
  return c || "";
}

function textoSenal(s) {
  const m = /(-\d+)\s*dBm/.exec(s || "");
  if (!m) return "";
  const v = parseInt(m[1], 10);
  if (v >= -55) return "señal excelente";
  if (v >= -67) return "señal buena";
  if (v >= -75) return "señal regular";
  return "señal débil";
}

/* ---------- pedidos por la app del celu ---------- */
let pedidoN = 0;
const pendientes = {};
window.__casaRespuesta = (id, codigo, texto) => {
  const p = pendientes[id];
  if (p) { delete pendientes[id]; p(codigo, texto); }
};

function apiNativa(ruta, datos) {
  return new Promise((resolver, rechazar) => {
    const id = String(++pedidoN);
    const corte = setTimeout(() => { delete pendientes[id]; rechazar(new Error("tiempo")); }, datos ? 130000 : 20000);
    pendientes[id] = (codigo, texto) => {
      clearTimeout(corte);
      let j = {};
      try { j = JSON.parse(texto || "{}"); } catch (_) { /* respuesta rara */ }
      if (codigo >= 400 && !j.mensaje) rechazar(new Error(j.error || "HTTP " + codigo));
      else resolver(j);
    };
    nativa.pedir(id, datos ? "POST" : "GET", ruta, datos ? JSON.stringify(datos) : "");
  });
}

function leerLlave() {
  try { return localStorage.getItem(LLAVE) || ""; } catch (_) { return ""; }
}

function guardarLlave(llave) {
  try { localStorage.setItem(LLAVE, llave); } catch (_) { /* sin almacenamiento: va a pedir el PIN de nuevo */ }
}

/* Pide algo al panel. Si el equipo todavía no está autorizado para usar los botones, pide el PIN
   una vez y reintenta. Con { sinPin: true } no pregunta nada (por ejemplo, la pausa al abrir el router). */
async function api(ruta, datos, opciones) {
  const o = opciones || {};
  const j = nativa ? await apiNativa(ruta, datos) : await apiWeb(ruta, datos);
  if (j && j.necesita_pin && datos && !o.sinPin && !o.reintento) {
    if (await pedirPin(j)) return api(ruta, datos, { reintento: true });
  }
  return j;
}

async function apiWeb(ruta, datos) {
  const cabeceras = {};
  const llave = leerLlave();
  if (llave) cabeceras["X-Panel-Llave"] = llave;
  const opciones = datos
    ? { method: "POST", headers: { ...cabeceras, "Content-Type": "application/json", "X-Panel": "1" }, body: JSON.stringify(datos) }
    : { cache: "no-store", headers: cabeceras };
  const control = new AbortController();
  const corte = setTimeout(() => control.abort(), datos ? 120000 : 8000);
  try {
    const r = await fetch(ruta, { ...opciones, signal: control.signal });
    const j = await r.json();
    if (!r.ok && !j.mensaje) throw new Error(j.error || "HTTP " + r.status);
    return j;
  } finally {
    clearTimeout(corte);
  }
}

// Avisos cortos: aparecen abajo de la pantalla y se van solos.
let avisoCorte = null;
function avisar(texto) {
  const p = $("#resultado");
  clearTimeout(avisoCorte);
  p.textContent = texto || "";
  p.classList.toggle("visible", !!texto);
  if (texto) avisoCorte = setTimeout(() => p.classList.remove("visible"), 4500);
}

/* ---------- carga ---------- */
async function cargar() {
  ultimoPedido = Date.now();
  try {
    const e = await api("api/estado");
    estado = e;
    conectado = true;
    guardadoEn = Date.now();
    try { localStorage.setItem(CACHE, JSON.stringify({ guardado: guardadoEn, estado: e })); } catch (_) { /* sin almacenamiento */ }
  } catch (_) {
    conectado = false;
    if (!estado) {
      try {
        const c = JSON.parse(localStorage.getItem(CACHE) || "null");
        if (c) { estado = c.estado; guardadoEn = c.guardado; }
      } catch (_) { /* nada guardado */ }
    }
  }
  pintar();
  // mientras el router contesta, se mira seguido para mostrar la lista apenas llega
  clearTimeout(cargar.pronto);
  if (conectado && estado && estado.dispositivos && estado.dispositivos.consultando) cargar.pronto = setTimeout(cargar, 3000);
}

/* ---------- dibujo ---------- */
function pintar() {
  pintarEnlace();
  if (!estado) {
    $("#cuenta").textContent = "";
    $("#casa-vacia").hidden = false;
    $("#casa-vacia").textContent = "Todavía no hay datos. Abrí el panel con la compu prendida y en el Wi‑Fi de casa.";
    pintarBotones();
    return;
  }
  pintarEquipos();
  pintarVelocidad();
  pintarBotones();
  // en la compu, abajo: la direccion para abrirlo desde el celu
  const enLaCompu = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  $("#pie").hidden = !(enLaCompu && estado.url_lan);
  if (enLaCompu && estado.url_lan) $("#pie-url").textContent = estado.url_lan;
}

/* compu = todo bien; directo = la app le habla al router; sin-clave / fuera = solo datos guardados */
function modoActual() {
  if (conectado === false) return "sin-respuesta";
  return (estado && estado.modo) || "compu";
}

function pintarEnlace() {
  const p = $("#enlace");
  const t = $("#enlace-texto");
  const aviso = $("#aviso");
  const modo = modoActual();
  p.classList.toggle("ok", conectado === true && modo === "compu");
  p.classList.toggle("directo", conectado === true && modo === "directo");
  p.classList.toggle("caido", conectado === false || modo === "fuera" || modo === "sin-clave");
  aviso.hidden = true;
  aviso.className = "aviso";
  if (conectado === null) { t.textContent = nativa ? "Buscando la compu…" : "Conectando con la compu…"; return; }
  if (modo === "compu" || modo === "directo") {
    t.textContent = modo === "compu" ? "Conectado a la compu" : "Directo al router (la compu no responde)";
    const r = estado && estado.router && estado.router.reiniciando_hasta;
    if (r && new Date(r) > new Date()) {
      aviso.hidden = false;
      aviso.classList.add("info");
      aviso.textContent = "El router se está reiniciando. Internet vuelve en unos minutos.";
    }
    return;
  }
  const dis = (estado && estado.dispositivos) || {};
  const de = dis.actualizado ? " Estos datos son de " + cuando(dis.actualizado) + "." : "";
  if (modo === "sin-clave") {
    t.textContent = "Sin conexión con la compu";
    aviso.hidden = false;
    aviso.classList.add("info");
    aviso.textContent = "La compu no responde. Para ver la casa sin ella, guardá la clave del router con el botón \"Clave del router\"." + de;
    return;
  }
  if (modo === "fuera") {
    t.textContent = "Fuera de casa";
    aviso.hidden = false;
    aviso.textContent = "No llego ni a la compu ni al router: ¿estás conectado al Wi‑Fi de casa?" + de;
    return;
  }
  t.textContent = "Sin conexión con la compu";
  aviso.hidden = false;
  aviso.textContent = guardadoEn
    ? "La compu no responde: puede estar apagada o dormida, o estás fuera de casa. Estos datos son de " + cuando(new Date(guardadoEn).toISOString()) + "."
    : "La compu no responde: puede estar apagada o dormida, o estás fuera de casa.";
}

const PARECE_MAC = /^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$/i;

function nombreVisible(d) {
  return !d.nombre_propio && PARECE_MAC.test(d.nombre) ? "Sin nombre" : d.nombre;
}

function crearVentana(d) {
  const li = document.createElement("li");
  const b = document.createElement("button");
  b.type = "button";
  b.className = "ventana";
  const visible = nombreVisible(d);
  b.setAttribute("aria-label", visible + ". Tocá para cambiarle el nombre.");
  const vidrio = document.createElement("span");
  vidrio.className = "vidrio";
  vidrio.setAttribute("aria-hidden", "true");
  const n = document.createElement("span");
  n.className = "nombre";
  n.textContent = visible;
  const det = document.createElement("span");
  det.className = "detalle";
  const partes = [textoConexion(d.conexion)];
  if (d.conectado && textoSenal(d.senal)) partes.push(textoSenal(d.senal));
  let texto = partes.filter(Boolean).join(", ");
  if (visible === "Sin nombre") texto += ". Termina en " + d.mac.slice(-5) + ".";
  det.textContent = texto;
  b.append(vidrio, n, det);
  if (d.bloqueado) {
    const m = document.createElement("span");
    m.className = "marca-bloqueado";
    m.textContent = "Sin internet";
    b.append(m);
    b.classList.add("bloqueada");
  } else if (d.nuevo && d.conectado) {
    const m = document.createElement("span");
    m.className = "marca-nuevo";
    m.textContent = "Nuevo hoy";
    b.append(m);
  }
  b.addEventListener("click", () => abrirNombre(d));
  li.append(b);
  return li;
}

function pintarEquipos() {
  const dis = estado.dispositivos || {};
  const lista = (dis.lista || []).slice().sort((a, b) =>
    (nombreVisible(a) === "Sin nombre") - (nombreVisible(b) === "Sin nombre") || nombreVisible(a).localeCompare(nombreVisible(b), "es"));
  const prendidos = lista.filter((d) => d.conectado);
  const apagados = lista.filter((d) => !d.conectado);
  const esperando = !dis.actualizado && !dis.error;  // todavia no llego la primera lista del router
  $("#cuenta").textContent = esperando ? "" : prendidos.length === 1 ? "1 conectado" : prendidos.length + " conectados";
  // sin la compu, la lista es la ultima que se vio: el titulo dice de cuando es
  const viejo = ["sin-respuesta", "fuera", "sin-clave"].includes(modoActual());
  $("#t-casa").textContent = viejo && dis.actualizado ? "En casa " + cuando(dis.actualizado) : "En casa ahora";
  const ul = $("#ventanas");
  ul.replaceChildren(...prendidos.map(crearVentana));
  const vacio = $("#casa-vacia");
  vacio.hidden = prendidos.length > 0;
  vacio.textContent = dis.error ? dis.error
    : esperando ? "Preguntándole al router quién está conectado…"
    : "No hay equipos conectados en este momento.";
  const det = $("#se-fueron");
  det.hidden = apagados.length === 0;
  $("#se-fueron-titulo").textContent = "Se fueron hace poco (" + apagados.length + ")";
  $("#ventanas-apagadas").replaceChildren(...apagados.map(crearVentana));
  const partes = [];
  if (dis.actualizado) partes.push("Lista del router de " + cuando(dis.actualizado) + ". Se actualiza sola cada " + dis.minutos_entre_consultas + " minutos.");
  if (dis.error && prendidos.length && !viejo) partes.push(dis.error);
  if (dis.consultando) partes.push("Consultando al router…");
  $("#actualizado").textContent = partes.join(" ");
  $("#btn-actualizar").disabled = !conectado;
}

function pintarVelocidad() {
  const v = estado.velocidad || {};
  const caja = $("#velocidad");
  caja.classList.toggle("midiendo", !!v.midiendo);
  const hoy = v.hoy;
  // el numero grande es la ultima medicion que salio bien (si mediste a mano, esa)
  const ultima = v.ultima_ok || hoy || (v.por_dia && v.por_dia[v.por_dia.length - 1]);
  $("#v-bajada").textContent = ultima ? Math.round(ultima.bajada) : "--";
  $("#v-subida").textContent = ultima ? Math.round(ultima.subida) : "--";
  $("#v-ping").textContent = ultima ? Math.round(ultima.ping) : "--";
  let nota = "";
  if (v.midiendo) nota = "Midiendo la velocidad…";
  else if (ultima) {
    nota = "Medido " + cuando(ultima.fecha) + (ultima.servidor ? " contra " + ultima.servidor : "") + ".";
    if (v.plan_mbps) nota += " Es el " + Math.round((ultima.bajada / v.plan_mbps) * 100) + "% de los " + v.plan_mbps + " Mbps contratados.";
    if (!hoy && v.proxima) nota += " La medición de hoy se hace " + v.proxima + ".";
  } else nota = v.proxima ? "Todavía no hay mediciones. La primera se hace " + v.proxima + "." : "Todavía no hay mediciones.";
  if (v.ultima && v.ultima.error && !v.midiendo) nota += " Último intento: " + v.ultima.error.toLowerCase() + " (" + cuando(v.ultima.fecha) + ").";
  $("#v-nota").textContent = nota;
  dibujarGrafico((v.por_dia || []).slice(-14), v.plan_mbps);
}

function dibujarGrafico(dias, plan) {
  const svg = $("#grafico");
  const NS = "http://www.w3.org/2000/svg";
  svg.replaceChildren();
  const W = 600, H = 180, abajo = 26, arriba = 22;
  if (!dias.length) {
    $("#grafico-titulo").textContent = "Acá va a aparecer la bajada de cada día.";
    return;
  }
  $("#grafico-titulo").textContent = dias.length === 1
    ? "Bajada del primer día medido, en Mbps. Cada día se suma una barra."
    : "Bajada de los últimos " + dias.length + " días, en Mbps";
  const max = Math.max(...dias.map((d) => d.bajada), plan || 0, 1);
  const paso = W / 14;
  const ancho = paso * 0.62;
  const h = new Date();
  const hoyTxt = h.getFullYear() + "-" + String(h.getMonth() + 1).padStart(2, "0") + "-" + String(h.getDate()).padStart(2, "0");
  const base = document.createElementNS(NS, "line");
  base.setAttribute("x1", 0); base.setAttribute("x2", W);
  base.setAttribute("y1", H - abajo); base.setAttribute("y2", H - abajo);
  base.setAttribute("class", "base");
  svg.append(base);
  if (plan) {
    // lo contratado, como referencia
    const y = (H - abajo - (plan / max) * (H - abajo - arriba)).toFixed(1);
    const l = document.createElementNS(NS, "line");
    l.setAttribute("x1", 0); l.setAttribute("x2", W);
    l.setAttribute("y1", y); l.setAttribute("y2", y);
    l.setAttribute("class", "plan");
    svg.append(l);
    const tp = document.createElementNS(NS, "text");
    tp.setAttribute("x", 0);
    tp.setAttribute("y", (y - 6).toFixed(1));
    tp.setAttribute("class", "etiqueta");
    tp.textContent = "Plan " + plan;
    svg.append(tp);
  }
  dias.forEach((d, i) => {
    const alto = Math.max(3, (d.bajada / max) * (H - abajo - arriba));
    const x = (14 - dias.length + i) * paso + (paso - ancho) / 2;
    const r = document.createElementNS(NS, "rect");
    r.setAttribute("x", x.toFixed(1));
    r.setAttribute("y", (H - abajo - alto).toFixed(1));
    r.setAttribute("width", ancho.toFixed(1));
    r.setAttribute("height", alto.toFixed(1));
    r.setAttribute("rx", 3);
    const dia = d.dia || d.fecha.slice(0, 10); // el dia tal como lo agrupo la compu
    const esHoy = dia === hoyTxt;
    r.setAttribute("class", esHoy ? "barra hoy" : "barra");
    const t = document.createElementNS(NS, "title");
    t.textContent = cuando(d.fecha) + ": " + Math.round(d.bajada) + " Mbps de bajada, " + Math.round(d.subida) + " de subida";
    r.append(t);
    svg.append(r);
    const val = document.createElementNS(NS, "text");
    val.setAttribute("x", (x + ancho / 2).toFixed(1));
    val.setAttribute("y", (H - abajo - alto - 6).toFixed(1));
    val.setAttribute("text-anchor", "middle");
    val.setAttribute("class", "valor");
    val.textContent = Math.round(d.bajada);
    svg.append(val);
    const et = document.createElementNS(NS, "text");
    et.setAttribute("x", (x + ancho / 2).toFixed(1));
    et.setAttribute("y", H - 6);
    et.setAttribute("text-anchor", "middle");
    et.setAttribute("class", "etiqueta");
    et.textContent = parseInt(dia.slice(8, 10), 10);
    svg.append(et);
  });
}

function pintarBotones() {
  const caja = $("#botones");
  const acciones = (estado && estado.acciones) || [];
  caja.replaceChildren(...acciones.map((a) => {
    let el;
    if (a.tipo === "enlace") {
      el = document.createElement("a");
      el.href = a.url;
      el.target = "_blank";
      el.rel = "noopener noreferrer";
      if (a.id === "abrir-router" && conectado) {
        // mientras usás la página del router, el panel no lo consulta (para no pisarte la sesión)
        el.addEventListener("click", () => {
          api("api/pausa-router", {}, { sinPin: true }).catch(() => {}); // sin aviso ni PIN: no hace falta
        });
      }
    } else if (a.tipo === "clave") {
      el = document.createElement("button");
      el.type = "button";
      el.addEventListener("click", abrirClave);
    } else {
      el = document.createElement("button");
      el.type = "button";
      el.disabled = !conectado || modoActual() === "fuera" || (a.tipo === "velocidad" && estado.velocidad && estado.velocidad.midiendo);
      el.addEventListener("click", () => pedirAccion(a));
    }
    el.className = "boton" + (a.peligro ? " peligro" : "");
    el.insertAdjacentHTML("afterbegin", ICONOS[a.icono] || ICONOS.plug);
    const txt = document.createElement("span");
    txt.textContent = a.titulo;
    if (a.detalle && a.tipo !== "enlace") {
      const sub = document.createElement("span");
      sub.className = "sub";
      sub.textContent = a.detalle;
      txt.append(sub);
    }
    el.append(txt);
    return el;
  }));
  const acc = estado && estado.acceso;
  if (acc && acc.es_la_compu) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "boton";
    b.insertAdjacentHTML("afterbegin", ICONOS.key);
    const t = document.createElement("span");
    t.textContent = acc.hay_pin ? "PIN para otros equipos" : "Elegir PIN para otros equipos";
    const sub = document.createElement("span");
    sub.className = "sub";
    const n = (acc.equipos || []).length;
    sub.textContent = !acc.hay_pin ? "Sin PIN, solo esta compu puede usar los botones"
      : n === 0 ? "Ningún equipo autorizado todavía" : n === 1 ? "1 equipo autorizado" : n + " equipos autorizados";
    t.append(sub);
    b.append(t);
    b.addEventListener("click", abrirAcceso);
    caja.append(b);
  }
  $("#acceso-nota").hidden = !(acc && !acc.autorizado && acc.hay_pin && conectado);
}

/* ---------- acciones ---------- */
function confirmar(titulo, texto, textoSi, peligro) {
  return new Promise((resolver) => {
    const d = $("#dlg-confirmar");
    $("#dlg-confirmar-titulo").textContent = titulo;
    $("#dlg-confirmar-texto").textContent = texto;
    const si = $("#dlg-confirmar-si");
    si.textContent = textoSi;
    si.className = "boton principal" + (peligro ? " peligro" : "");
    const cerrar = (v) => { d.close(); resolver(v); };
    si.onclick = () => cerrar(true);
    $("#dlg-confirmar-no").onclick = () => cerrar(false);
    d.oncancel = () => resolver(false);
    d.showModal();
    $("#dlg-confirmar-no").focus();
  });
}

async function pedirAccion(a) {
  if (a.tipo === "velocidad") { abrirVelocimetro(a); return; }
  if (a.confirmar) {
    const si = await confirmar(a.titulo, a.confirmar, a.tipo === "router-reiniciar" ? "Sí, reiniciar" : "Sí, " + a.titulo.charAt(0).toLowerCase() + a.titulo.slice(1), a.peligro);
    if (!si) return;
  }
  avisar(a.tipo === "router-reiniciar" ? "Pidiéndole al router que se reinicie…" : "Un momento…");
  try {
    const r = await api("api/accion", { id: a.id, confirmado: true });
    avisar(r.mensaje || (r.ok ? "Hecho." : "No se pudo."));
  } catch (_) {
    avisar("La compu no respondió. No se hizo nada.");
  }
  cargar();
}

/* ---------- velocímetro ---------- */
const MARCAS = [0, 5, 10, 25, 50, 100, 250, 500];
const ARCO_INICIO = 135, ARCO_GIRO = 270; // grados: arranca abajo a la izquierda y gira 3/4 de vuelta
const VC = { x: 150, y: 150, r: 118 };
let velAccion = null, velPedido = null, velAguja = 0, velObjetivo = 0, velAnim = null;

function fraccion(v) {
  if (!(v > 0)) return 0;
  for (let i = 1; i < MARCAS.length; i++) {
    if (v <= MARCAS[i]) return (i - 1 + (v - MARCAS[i - 1]) / (MARCAS[i] - MARCAS[i - 1])) / (MARCAS.length - 1);
  }
  return 1;
}
function punto(grados, r) {
  const a = grados * Math.PI / 180;
  return [VC.x + r * Math.cos(a), VC.y + r * Math.sin(a)];
}

function dibujarMedidor() {
  const svg = $("#vel-svg");
  if (svg.childElementCount) return;
  const [x0, y0] = punto(ARCO_INICIO, VC.r), [x1, y1] = punto(ARCO_INICIO + ARCO_GIRO, VC.r);
  const arco = "M" + x0 + " " + y0 + " A" + VC.r + " " + VC.r + " 0 1 1 " + x1 + " " + y1;
  let h = '<path class="vel-pista" d="' + arco + '"/>' +
    '<path id="vel-relleno" class="vel-relleno" d="' + arco + '" pathLength="100" stroke-dasharray="0 100"/>';
  MARCAS.forEach((m, i) => {
    const [x, y] = punto(ARCO_INICIO + ARCO_GIRO * i / (MARCAS.length - 1), VC.r - 30);
    h += '<text class="vel-marca" x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '">' + m + "</text>";
  });
  h += '<g id="vel-aguja" class="vel-aguja"><path d="M150 145 L228 150 L150 155 Z"/><circle cx="150" cy="150" r="9"/></g>';
  svg.innerHTML = h;
}

function moverAguja() {
  velAguja += (velObjetivo - velAguja) * 0.18;
  if (Math.abs(velObjetivo - velAguja) < 0.0005) velAguja = velObjetivo;
  $("#vel-aguja").setAttribute("transform", "rotate(" + (ARCO_INICIO + ARCO_GIRO * velAguja).toFixed(2) + " 150 150)");
  const rel = $("#vel-relleno");
  rel.setAttribute("stroke-dasharray", (velAguja * 100).toFixed(2) + " 200");
  rel.style.opacity = velAguja < 0.003 ? 0 : 1;
  velAnim = velAguja === velObjetivo ? null : requestAnimationFrame(moverAguja);
}
function apuntar(v) {
  velObjetivo = fraccion(v);
  if (!velAnim) velAnim = requestAnimationFrame(moverAguja);
}

const num1 = (v) => (v == null ? "–" : Number(v).toLocaleString("es-AR", { maximumFractionDigits: v < 10 ? 1 : 0 }));

function abrirVelocimetro(a) {
  velAccion = a;
  dibujarMedidor();
  ["#vel-bajada", "#vel-subida", "#vel-ping"].forEach((s) => { $(s).textContent = "–"; });
  $("#vel-donde").textContent = nativa
    ? "Mide lo que le llega a este celu por Wi‑Fi, en el lugar donde estás."
    : "Mide la conexión de la compu, por cable: lo que entrega Fibertel.";
  $("#vel-calidad").hidden = true;
  $("#vel-lectura").hidden = true;
  $("#vel-empezar").hidden = false;
  $("#vel-otra").hidden = true;
  $("#vel-nota").textContent = "Tarda unos 20 segundos y usa unos 150 MB de internet.";
  $(".velocimetro").dataset.fase = "";
  apuntar(0);
  $("#dlg-velocidad").showModal();
  $("#vel-empezar").focus();
}

async function empezarVelocidad() {
  $("#vel-empezar").hidden = true;
  $("#vel-otra").hidden = true;
  $("#vel-calidad").hidden = true;
  $("#vel-lectura").hidden = false;
  $("#vel-numero").textContent = "…";
  $("#vel-que").textContent = "conectando";
  ["#vel-bajada", "#vel-subida", "#vel-ping"].forEach((s) => { $(s).textContent = "–"; });
  $("#vel-nota").textContent = "No cierres la app hasta que termine.";
  apuntar(0);
  let r;
  try {
    r = await api("api/accion", { id: velAccion.id, confirmado: true });
  } catch (_) {
    r = { ok: false, mensaje: nativa ? "No se pudo empezar a medir." : "La compu no respondió." };
  }
  if (!r.ok) { terminarVelocidad(null, r.mensaje || "No se pudo medir."); return; }
  const desde = Date.now();
  clearInterval(velPedido);
  velPedido = setInterval(async () => {
    let v;
    try { v = await api("api/velocimetro"); } catch (_) { return; }
    if (v.ping != null) $("#vel-ping").textContent = num1(v.ping);
    if (v.bajada != null) $("#vel-bajada").textContent = num1(v.bajada);
    $(".velocimetro").dataset.fase = v.fase || "";
    if (v.fase === "ping") {
      $("#vel-numero").textContent = v.ping != null ? num1(v.ping) : "…";
      $("#vel-que").textContent = "ms de demora";
    } else if (v.fase === "bajada" || v.fase === "subida") {
      $("#vel-numero").textContent = num1(v.valor || 0);
      $("#vel-que").textContent = "Mbps de " + v.fase;
      if (v.fase === "subida") $("#vel-subida").textContent = num1(v.valor || 0);
      else $("#vel-bajada").textContent = num1(v.valor || 0);
      apuntar(v.valor || 0);
    } else if ((v.fase === "listo" || v.fase === "error") && !v.midiendo) {
      clearInterval(velPedido);
      terminarVelocidad(v.resultado, v.resultado && v.resultado.error);
    }
    if (Date.now() - desde > 120000) { clearInterval(velPedido); terminarVelocidad(null, "La medición tardó demasiado."); }
  }, 250);
}

// Para qué alcanza: 1 a 5 puntitos, como en Speedtest.
function calidades(r) {
  const b = r.bajada || 0, s = r.subida || 0, p = r.ping == null ? 999 : r.ping, j = r.jitter || 0;
  const escala = (v, cortes) => cortes.reduce((n, c) => (v >= c ? n + 1 : n), 1);
  return [
    ["Navegar y redes", escala(b, [2, 5, 10, 25]) - (p > 100 ? 1 : 0)],
    ["Juegos online", Math.min(escala(-p, [-100, -60, -40, -20]), escala(-j, [-30, -15, -8, -4]), b >= 3 ? 5 : 2)],
    ["Videos y series", escala(b, [3, 5, 15, 25])],
    ["Videollamadas", Math.min(escala(Math.min(b, s), [1, 2, 4, 10]), escala(-p, [-150, -100, -60, -40]))],
  ].map(([n, v]) => [n, Math.max(1, Math.min(5, v))]);
}
const PALABRA_CALIDAD = ["", "Malo", "Justo", "Bien", "Muy bien", "Excelente"];

function terminarVelocidad(r, error) {
  $("#vel-otra").hidden = false;
  $(".velocimetro").dataset.fase = "listo";
  apuntar(0);
  if (!r || error) {
    $("#vel-lectura").hidden = true;
    $("#vel-nota").textContent = error || "No se pudo medir.";
    $("#vel-otra").focus();
    return;
  }
  $("#vel-bajada").textContent = num1(r.bajada);
  $("#vel-subida").textContent = num1(r.subida);
  $("#vel-ping").textContent = num1(r.ping);
  $("#vel-numero").textContent = num1(r.bajada);
  $("#vel-que").textContent = "Mbps de bajada";
  const ul = $("#vel-calidad");
  ul.replaceChildren(...calidades(r).map(([nombre, n]) => {
    const li = document.createElement("li");
    li.className = "nivel-" + n;
    const t = document.createElement("span");
    t.className = "vel-cal-nombre";
    t.textContent = nombre;
    const pts = document.createElement("span");
    pts.className = "vel-puntos";
    pts.setAttribute("aria-hidden", "true");
    for (let i = 1; i <= 5; i++) {
      const d = document.createElement("i");
      if (i <= n) d.className = "lleno";
      pts.append(d);
    }
    const w = document.createElement("span");
    w.className = "vel-cal-palabra";
    w.textContent = PALABRA_CALIDAD[n];
    li.append(t, pts, w);
    return li;
  }));
  ul.hidden = false;
  $("#vel-nota").textContent = (r.servidor ? "Servidor: " + r.servidor + ". " : "") + "Demora " + num1(r.ping) + " ms, variación " + num1(r.jitter) + " ms.";
  $("#vel-otra").focus();
  cargar();
}

let equipoActual = null;

function abrirNombre(d) {
  if (!conectado) { avisar("Para cambiar nombres, la compu tiene que estar prendida."); return; }
  equipoActual = d;
  const bq = $("#dlg-nombre-bloquear");
  bq.hidden = !(estado && estado.puede_bloquear) || d.protegido || modoActual() === "fuera";
  bq.textContent = d.bloqueado ? "Devolverle internet" : "Cortarle internet";
  bq.className = "boton chico" + (d.bloqueado ? "" : " peligro");
  const i = $("#dlg-nombre-input");
  i.value = d.nombre_propio ? d.nombre : "";
  i.placeholder = PARECE_MAC.test(d.nombre_router || "") ? "Ej.: Celu de mamá" : (d.nombre_router || "Ej.: Celu de mamá");
  $("#dlg-nombre-detalle").textContent = "El router lo llama \"" + (d.nombre_router || "sin nombre") + "\" (" + textoConexion(d.conexion) + (d.ip ? ", " + d.ip : "") + ").";
  $("#dlg-nombre-original").hidden = !d.nombre_propio;
  $("#dlg-nombre").showModal();
  i.focus();
}

async function guardarNombre(nombre) {
  const d = equipoActual;
  $("#dlg-nombre").close();
  if (!d) return;
  try {
    const r = await api("api/nombre", { mac: d.mac, nombre });
    if (r && r.ok === false) avisar(r.mensaje || "No se pudo guardar el nombre.");
    else avisar(nombre ? "Listo: ahora se llama " + nombre + "." : "Listo: vuelve a usar el nombre del router.");
  } catch (_) {
    avisar("No se pudo guardar el nombre. ¿La compu está prendida?");
  }
  cargar();
}

async function bloquearActual() {
  const d = equipoActual;
  $("#dlg-nombre").close();
  if (!d) return;
  const quien = nombreVisible(d) === "Sin nombre" ? "este equipo" : nombreVisible(d);
  const bloquear = !d.bloqueado;
  if (bloquear) {
    const si = await confirmar("Cortarle internet a " + quien,
      "Se queda conectado al Wi‑Fi pero sin internet, hasta que se lo devuelvas desde acá.", "Sí, cortarle internet", true);
    if (!si) return;
  }
  avisar(bloquear ? "Pidiéndole al router que le corte internet…" : "Pidiéndole al router que le devuelva internet…");
  try {
    const r = await api("api/bloquear", { mac: d.mac, bloquear });
    avisar(r.mensaje || (r.ok ? "Hecho." : "No se pudo."));
  } catch (_) {
    avisar("No respondió nadie. No se cambió nada.");
  }
  cargar();
}

/* ---------- PIN de la casa ---------- */
// Devuelve true si este equipo quedó autorizado.
function pedirPin(info) {
  return new Promise((resolver) => {
    const d = $("#dlg-pin");
    const hay = info && info.hay_pin;
    $("#dlg-pin-texto").textContent = hay
      ? "Para usar los botones desde este equipo, poné el PIN de la casa. Te lo pido una sola vez."
      : "Desde este equipo todavía no se pueden usar los botones: primero hay que elegir un PIN en la compu del panel (en Acciones, «Elegir PIN para otros equipos»).";
    $("#dlg-pin-campos").hidden = !hay;
    $("#dlg-pin-entrar").hidden = !hay;
    $("#dlg-pin-cancelar").textContent = hay ? "Cancelar" : "Entendido";
    $("#dlg-pin-error").hidden = true;
    $("#dlg-pin-input").value = "";
    let listo = false;
    const terminar = (v) => { if (listo) return; listo = true; d.close(); resolver(v); };
    const entrar = async () => {
      const pin = $("#dlg-pin-input").value.trim();
      if (!/^\d{4,8}$/.test(pin)) {
        $("#dlg-pin-error").textContent = "El PIN tiene de 4 a 8 números.";
        $("#dlg-pin-error").hidden = false;
        return;
      }
      $("#dlg-pin-entrar").disabled = true;
      let r;
      try {
        const nombre = $("#dlg-pin-equipo").value.trim();
        r = nativa ? await apiNativa("api/acceso/entrar", { pin, nombre }) : await apiWeb("api/acceso/entrar", { pin, nombre });
      } catch (_) {
        r = { ok: false, mensaje: "La compu no respondió." };
      }
      $("#dlg-pin-entrar").disabled = false;
      if (r.ok) {
        if (!nativa && r.llave) guardarLlave(r.llave); // en la app del celu la guarda la app
        avisar(r.mensaje || "Listo.");
        terminar(true);
        cargar();
      } else {
        $("#dlg-pin-error").textContent = r.mensaje || "No se pudo.";
        $("#dlg-pin-error").hidden = false;
        $("#dlg-pin-input").select();
      }
    };
    $("#dlg-pin-entrar").onclick = entrar;
    $("#dlg-pin-input").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); entrar(); } };
    $("#dlg-pin-cancelar").onclick = () => terminar(false);
    d.onclose = () => terminar(false);
    d.showModal();
    if (hay) $("#dlg-pin-input").focus(); else $("#dlg-pin-cancelar").focus();
  });
}

/* ---------- quién puede usar los botones (solo en la compu del panel) ---------- */
function pintarAcceso(info) {
  $("#dlg-acceso-etiqueta").textContent = info.hay_pin ? "Cambiar el PIN (de 4 a 8 números)" : "Elegí un PIN (de 4 a 8 números)";
  $("#dlg-acceso-guardar").textContent = info.hay_pin ? "Cambiar PIN" : "Guardar PIN";
  const ul = $("#dlg-acceso-lista");
  const equipos = info.equipos || [];
  if (!equipos.length) {
    const li = document.createElement("li");
    li.className = "vacia";
    li.textContent = "Ninguno todavía. Solo esta compu puede usar los botones.";
    ul.replaceChildren(li);
    return;
  }
  ul.replaceChildren(...equipos.map((e) => {
    const li = document.createElement("li");
    const quien = document.createElement("div");
    quien.className = "quien";
    const n = document.createElement("strong");
    n.textContent = e.nombre;
    const f = document.createElement("span");
    f.textContent = "Autorizado " + cuando(e.desde) + (e.ultimo ? ". Último uso " + cuando(e.ultimo) : "") + ".";
    quien.append(n, f);
    const b = document.createElement("button");
    b.type = "button";
    b.className = "boton chico peligro";
    b.textContent = "Quitar";
    b.addEventListener("click", async () => {
      const si = await confirmar("Quitar " + e.nombre, "Va a tener que poner el PIN de nuevo para usar los botones.", "Sí, quitar", true);
      if (!si) return; // el diálogo de acceso sigue abierto abajo
      const r = await api("api/acceso/quitar", { id: e.id }, { sinPin: true }).catch(() => ({ mensaje: "La compu no respondió." }));
      avisar(r.mensaje || "Listo.");
      if (r.acceso) pintarAcceso(r.acceso);
      cargar();
    });
    li.append(quien, b);
    return li;
  }));
}

async function abrirAcceso() {
  let info;
  try { info = await api("api/acceso"); } catch (_) { avisar("La compu no respondió."); return; }
  $("#dlg-acceso-pin").value = "";
  $("#dlg-acceso-error").hidden = true;
  pintarAcceso(info);
  $("#dlg-acceso").showModal();
  $("#dlg-acceso-pin").focus();
}

async function guardarPinNuevo() {
  const pin = $("#dlg-acceso-pin").value.trim();
  const err = $("#dlg-acceso-error");
  if (!/^\d{4,8}$/.test(pin)) {
    err.textContent = "El PIN tiene que tener de 4 a 8 números.";
    err.hidden = false;
    return;
  }
  let r;
  try { r = await api("api/acceso/pin", { pin }, { sinPin: true }); } catch (_) { r = { ok: false, mensaje: "La compu no respondió." }; }
  if (!r.ok) {
    err.textContent = r.mensaje || "No se pudo.";
    err.hidden = false;
    return;
  }
  $("#dlg-acceso-pin").value = "";
  err.hidden = true;
  if (r.acceso) pintarAcceso(r.acceso);
  avisar(r.mensaje || "Listo.");
  cargar();
}

/* ---------- clave del router (solo en la app del celu) ---------- */
function abrirClave() {
  const i = $("#dlg-clave-input");
  i.value = "";
  const tiene = estado && estado.app && estado.app.tiene_clave;
  $("#dlg-clave-borrar").hidden = !tiene;
  $("#dlg-clave").showModal();
  i.focus();
}

async function guardarClave(clave) {
  $("#dlg-clave").close();
  $("#dlg-clave-input").value = "";
  try {
    const r = await api("api/clave", { clave });
    avisar(r.mensaje || "Listo.");
  } catch (_) {
    avisar("No se pudo guardar la clave.");
  }
  cargar();
}

/* ---------- pantalla prendida mientras carga ---------- */
let bloqueo = null;
let bateria = null;

// En el celu viene prendido (pantalla tactil); en la compu, apagado. Se puede cambiar con la casilla.
function quierePantalla() {
  const porDefecto = matchMedia("(pointer: coarse)").matches;
  try {
    const v = localStorage.getItem(PANTALLA);
    return v === null ? porDefecto : v === "1";
  } catch (_) { return porDefecto; }
}

async function actualizarPantalla() {
  const quiere = quierePantalla();
  const cargando = bateria ? bateria.charging : true;
  if (quiere && cargando && document.visibilityState === "visible") {
    if (!bloqueo) {
      try {
        bloqueo = await navigator.wakeLock.request("screen");
        bloqueo.addEventListener("release", () => { bloqueo = null; });
      } catch (_) { bloqueo = null; }
    }
  } else if (bloqueo) {
    bloqueo.release();
    bloqueo = null;
  }
}

async function prepararPantalla() {
  if (nativa) {
    // en la app, el celu deja la pantalla prendida mientras carga (sin depender del navegador)
    const chk = $("#pantalla");
    $("#pantalla-opcion").hidden = false;
    chk.checked = nativa.pantallaPrendida();
    chk.addEventListener("change", () => nativa.pantalla(chk.checked));
    if (nativa.avisosPrendidos) {
      const av = $("#avisos");
      $("#avisos-opcion").hidden = false;
      av.checked = nativa.avisosPrendidos();
      av.addEventListener("change", () => nativa.avisos(av.checked));
    }
    return;
  }
  if (!("wakeLock" in navigator)) return;
  const op = $("#pantalla-opcion");
  op.hidden = false;
  const chk = $("#pantalla");
  chk.checked = quierePantalla();
  chk.addEventListener("change", () => {
    try { localStorage.setItem(PANTALLA, chk.checked ? "1" : "0"); } catch (_) { /* sin almacenamiento */ }
    actualizarPantalla();
  });
  if (navigator.getBattery) {
    try {
      bateria = await navigator.getBattery();
      bateria.addEventListener("chargingchange", actualizarPantalla);
    } catch (_) { bateria = null; }
  }
  actualizarPantalla();
}

/* ---------- arranque ---------- */
function reloj() {
  const t = $("#reloj");
  const d = new Date();
  t.textContent = d.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  t.dateTime = d.toISOString();
}

window.__casaAtras = () => {
  const d = document.querySelector("dialog[open]");
  if (d) { d.close(); return true; }
  return false;
};

document.addEventListener("DOMContentLoaded", () => {
  $("#vel-empezar").addEventListener("click", empezarVelocidad);
  $("#vel-otra").addEventListener("click", empezarVelocidad);
  $("#vel-cerrar").addEventListener("click", () => $("#dlg-velocidad").close());
  $("#dlg-velocidad").addEventListener("close", () => clearInterval(velPedido));
  reloj();
  setInterval(reloj, 10000);
  $("#btn-actualizar").addEventListener("click", async () => {
    avisar("Le pregunto al router…");
    try {
      const r = await api("api/actualizar", {});
      if (r && r.ok === false) { avisar(r.mensaje || "No se pudo."); return; }
    } catch (_) { avisar("La compu no respondió."); return; }
    setTimeout(async () => { await cargar(); avisar(""); }, 9000);
  });
  $("#dlg-acceso-guardar").addEventListener("click", guardarPinNuevo);
  $("#dlg-acceso-cerrar").addEventListener("click", () => $("#dlg-acceso").close());
  $("#dlg-acceso-pin").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); guardarPinNuevo(); } });
  $("#dlg-acceso").addEventListener("close", () => { $("#dlg-acceso-pin").value = ""; });
  $("#dlg-nombre-guardar").addEventListener("click", () => guardarNombre($("#dlg-nombre-input").value.trim()));
  $("#dlg-nombre-cancelar").addEventListener("click", () => $("#dlg-nombre").close());
  $("#dlg-nombre-original").addEventListener("click", () => guardarNombre(""));
  $("#dlg-nombre-bloquear").addEventListener("click", bloquearActual);
  $("#dlg-clave-guardar").addEventListener("click", () => {
    const v = $("#dlg-clave-input").value;
    if (v) guardarClave(v);
  });
  $("#dlg-clave-cancelar").addEventListener("click", () => { $("#dlg-clave-input").value = ""; $("#dlg-clave").close(); });
  $("#dlg-clave-borrar").addEventListener("click", () => guardarClave(""));
  $("#dlg-clave").addEventListener("close", () => { $("#dlg-clave-input").value = ""; });
  $("#dlg-clave-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.value) { e.preventDefault(); guardarClave(e.target.value); }
  });
  $("#dlg-nombre-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); guardarNombre(e.target.value.trim()); }
  });
  document.addEventListener("visibilitychange", () => {
    actualizarPantalla();
    if (document.visibilityState === "visible" && Date.now() - ultimoPedido > 5000) cargar();
  });
  setInterval(() => { if (document.visibilityState === "visible") cargar(); }, 30000);
  prepararPantalla();
  cargar();
  if (!nativa && "serviceWorker" in navigator) {
    navigator.serviceWorker.register("sw.js").catch(() => { /* sin app instalable en esta dirección */ });
  }
});
