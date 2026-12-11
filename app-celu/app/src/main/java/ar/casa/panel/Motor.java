package ar.casa.panel;

import java.io.IOException;
import java.net.ConnectException;
import java.net.NoRouteToHostException;
import java.net.SocketTimeoutException;
import java.net.URI;
import java.net.UnknownHostException;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.regex.Pattern;

/**
 * El "servidor" de la app, adentro del celu. Contesta los mismos pedidos que el panel de la compu
 * (api/estado, api/nombre, api/accion...). Si la compu esta prendida, le pasa todo a ella; si no,
 * le habla directo al router con la clave guardada en el celu.
 */
final class Motor {

    static final String VERSION = "app-1.0";

    static final class Respuesta {
        final int estado;
        final String json;

        Respuesta(int estado, Object cuerpo) {
            this.estado = estado;
            this.json = Json.escribir(cuerpo);
        }
    }

    // ---- configuracion (las pruebas la cambian)
    String compu = "192.168.0.10:8765"; // IP de la compu donde corre el panel: cambiala por la tuya
    String routerBase = "https://192.168.0.1";
    String routerHost = "192.168.0.1";
    String routerUsuario = "custadmin";
    String velocidadBase = "https://speed.cloudflare.com";
    double segundosPorPrueba = 6;
    int esperaCompu = 1500;

    private static final Pattern MAC = Pattern.compile("^[0-9A-F]{2}(:[0-9A-F]{2}){5}$");
    private static final DateTimeFormatter ISO = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ssXXX");
    private static final long MINUTO = 60_000L;

    private final Entorno ent;
    private final Object est = new Object();      // protege el estado en memoria
    private final Object routerLock = new Object(); // una sola sesion con el router a la vez

    private Map<String, Object> equipos;        // {"lista": [...], "actualizado": iso}
    private Map<String, Object> nombres;        // MAC -> nombre propio
    private Map<String, Object> pendientes;     // nombres cambiados sin la compu, para mandarle despues
    private Map<String, Object> vistos;         // {"desde": iso, "equipos": {MAC: {primera_vez, ultima_vez}}}
    private Map<String, Object> config;         // {"compu": ip:puerto, "mac_compu": MAC}
    private Map<String, Object> ultimoPc;       // ultimo estado que mando la compu
    private List<Object> historial;             // mediciones de velocidad
    private List<Object> avisosCelu;            // equipos nuevos que vio el celu solo (con la compu apagada)
    private List<Object> notificados;           // MACs que ya se avisaron en el celu
    private final Set<String> bloqueados = new HashSet<>();

    private volatile String modo = "directo";
    private volatile boolean midiendoMapa;
    private volatile String errorRouter;
    private volatile boolean consultando, midiendo, routerAlcanzable = true;
    private volatile long ultimaConsulta, bloqueadoHasta, reiniciandoHasta, pausadoHasta;

    Motor(Entorno ent) {
        this.ent = ent;
        equipos = cargarObj("equipos.json");
        nombres = cargarObj("nombres.json");
        pendientes = cargarObj("pendientes.json");
        vistos = cargarObj("vistos.json");
        config = cargarObj("config.json");
        ultimoPc = cargarObj("ultimo-compu.json");
        historial = cargarLis("velocidad.json");
        avisosCelu = cargarLis("avisos-celu.json");
        notificados = cargarLis("notificados.json");
        if (config.get("compu") instanceof String) compu = (String) config.get("compu");
        for (Object o : Json.lis(equipos.get("lista"))) {
            Map<String, Object> d = Json.obj(o);
            if (Json.si(d.get("bloqueado"))) bloqueados.add(Json.txt(d.get("mac")));
        }
    }

    // ================================================================ utilidades
    private Map<String, Object> cargarObj(String nombre) {
        try {
            String t = ent.leer(nombre);
            if (t != null) return Json.objeto(t);
        } catch (RuntimeException e) {
            ent.anotar("No pude leer " + nombre + ": " + e.getMessage());
        }
        return new LinkedHashMap<>();
    }

    private List<Object> cargarLis(String nombre) {
        try {
            String t = ent.leer(nombre);
            if (t != null) return Json.lis(Json.leer(t));
        } catch (RuntimeException e) {
            ent.anotar("No pude leer " + nombre + ": " + e.getMessage());
        }
        return new ArrayList<>();
    }

    private void guardar(String nombre, Object datos) {
        String t;
        synchronized (est) { t = Json.escribir(datos); }
        ent.guardar(nombre, t);
    }

    static String iso(long ms) {
        return ZonedDateTime.ofInstant(Instant.ofEpochMilli(ms), ZoneId.systemDefault()).format(ISO);
    }

    static String iso() {
        return iso(System.currentTimeMillis());
    }

    /** Fecha guardada (con o sin zona) a hora del celu. */
    static LocalDateTime local(String texto) {
        try {
            return OffsetDateTime.parse(texto).atZoneSameInstant(ZoneId.systemDefault()).toLocalDateTime();
        } catch (RuntimeException e) {
            return LocalDateTime.parse(texto);
        }
    }

    private static Map<String, Object> ok(String mensaje) {
        return Json.mapa("ok", true, "mensaje", mensaje);
    }

    private static Map<String, Object> no(String mensaje) {
        return Json.mapa("ok", false, "mensaje", mensaje);
    }

    private static boolean esDeRed(IOException e) {
        return e instanceof ConnectException || e instanceof SocketTimeoutException
                || e instanceof NoRouteToHostException || e instanceof UnknownHostException;
    }

    private String hostCompu() {
        return compu.split(":")[0];
    }

    // ================================================================ entrada
    Respuesta atender(String metodo, String ruta, String cuerpo) {
        String r = ruta == null ? "" : ruta.replaceFirst("^/+", "").split("\\?")[0];
        try {
            if (metodo.equals("GET") && r.equals("api/estado")) return new Respuesta(200, estado());
            if (metodo.equals("GET") && r.equals("api/velocidad")) return informe(consulta(ruta, "mes"));
            if (metodo.equals("GET") && r.equals("api/mapa")) return mapa();
            if (metodo.equals("GET") && r.equals("api/velocimetro")) return new Respuesta(200, velocimetro());
            if (r.equals("api/seguridad") || r.equals("api/seguridad/revisar") || r.equals("api/historial")) return seguridad(metodo, r);
            if (!metodo.equals("POST")) return new Respuesta(404, Json.mapa("error", "no existe"));
            Map<String, Object> datos = cuerpo == null || cuerpo.isEmpty() ? new LinkedHashMap<>() : Json.objeto(cuerpo);
            switch (r) {
                case "api/nombre": return nombre(datos);
                case "api/actualizar": return actualizar();
                case "api/accion": return accion(datos);
                case "api/pausa-router": return pausa();
                case "api/bloquear": return bloquear(datos);
                case "api/clave": return clave(datos);
                case "api/acceso/entrar": return accesoEntrar(datos);
                case "api/mapa/medir": return medirAmbiente(datos);
                default: return new Respuesta(404, Json.mapa("error", "no existe"));
            }
        } catch (IllegalArgumentException e) {
            return new Respuesta(400, Json.mapa("error", "pedido inválido"));
        } catch (RuntimeException e) {
            ent.anotar("Error inesperado en " + r + ": " + e);
            return new Respuesta(500, Json.mapa("error", "error inesperado", "mensaje", "Algo falló en la app (" + e.getClass().getSimpleName() + ")."));
        }
    }

    private static String consulta(String ruta, String nombre) {
        int q = ruta == null ? -1 : ruta.indexOf('?');
        if (q < 0) return null;
        for (String par : ruta.substring(q + 1).split("&")) {
            String[] kv = par.split("=", 2);
            if (kv.length == 2 && kv[0].equals(nombre)) return kv[1];
        }
        return null;
    }

    // ================================================================ la compu
    /** Pide algo al panel de la compu. Devuelve null si la compu no contesta. */
    /** Archivo donde se guarda la llave que da la compu cuando en este celu se pone el PIN de la casa. */
    static final String LLAVE_COMPU = "llave-compu.txt";

    private Http.Respuesta pedirCompu(String metodo, String ruta, Map<String, Object> datos, int esperaLectura) {
        try {
            Map<String, String> h = new LinkedHashMap<>();
            h.put("X-Panel", "1");
            String llave = ent.leer(LLAVE_COMPU);
            if (llave != null && !llave.trim().isEmpty()) h.put("X-Panel-Llave", llave.trim()); // este celu, autorizado con el PIN
            byte[] cuerpo = null;
            if (datos != null) {
                h.put("Content-Type", "application/json");
                cuerpo = Json.escribir(datos).getBytes(StandardCharsets.UTF_8);
            }
            Http.Respuesta r = Http.simple(metodo, "http://" + compu + "/" + ruta, h, cuerpo, esperaCompu, esperaLectura);
            String tipo = r.cabecera("Content-Type");
            if (tipo == null || !tipo.contains("json")) return null; // no es el panel
            return r;
        } catch (IOException | RuntimeException e) {
            return null;
        }
    }

    private Respuesta reenviar(String ruta, Map<String, Object> datos) {
        Http.Respuesta r = pedirCompu("POST", ruta, datos, 130_000);
        if (r == null) return null;
        try {
            return new Respuesta(r.estado, Json.leer(r.texto()));
        } catch (RuntimeException e) {
            return null;
        }
    }

    // ================================================================ estado
    Map<String, Object> estado() {
        Map<String, Object> pc = estadoCompu();
        if (pc != null) {
            modo = "compu";
            return desdeCompu(pc);
        }
        return directo();
    }

    /** El estado del panel de la compu, o null si no contesta. */
    private Map<String, Object> estadoCompu() {
        Http.Respuesta r = pedirCompu("GET", "api/estado", null, 8000);
        Map<String, Object> pc = null;
        if (r != null && r.estado == 200) {
            try { pc = Json.objeto(r.texto()); } catch (RuntimeException ignorado) { pc = null; }
        }
        if (pc != null && subirPendientes()) {
            Http.Respuesta otra = pedirCompu("GET", "api/estado", null, 8000);
            if (otra != null && otra.estado == 200) {
                try { pc = Json.objeto(otra.texto()); } catch (RuntimeException ignorado) { /* queda el anterior */ }
            }
        }
        return pc;
    }

    /** Manda a la compu los nombres que se cambiaron sin ella. Devuelve true si mando alguno. */
    private boolean subirPendientes() {
        Map<String, Object> copia;
        synchronized (est) { copia = new LinkedHashMap<>(pendientes); }
        if (copia.isEmpty()) return false;
        for (Map.Entry<String, Object> e : copia.entrySet()) {
            Http.Respuesta r = pedirCompu("POST", "api/nombre", Json.mapa("mac", e.getKey(), "nombre", Json.txt(e.getValue())), 8000);
            if (r != null && r.estado == 200) {
                synchronized (est) { pendientes.remove(e.getKey()); }
            }
        }
        guardar("pendientes.json", pendientes);
        return true;
    }

    private Map<String, Object> desdeCompu(Map<String, Object> pc) {
        Map<String, Object> dis = Json.obj(pc.get("dispositivos"));
        List<Object> lista = Json.lis(dis.get("lista"));
        synchronized (est) {
            ultimoPc = pc;
            // los nombres de la compu son los que valen; se guardan para cuando la compu este apagada
            Map<String, Object> nuevos = new LinkedHashMap<>();
            List<Object> crudos = new ArrayList<>();
            bloqueados.clear();
            for (Object o : lista) {
                Map<String, Object> d = Json.obj(o);
                String mac = Json.txt(d.get("mac"));
                if (mac == null) continue;
                if (Json.si(d.get("nombre_propio"))) nuevos.put(mac, d.get("nombre"));
                if (Json.si(d.get("bloqueado"))) bloqueados.add(mac);
                if (hostCompu().equals(d.get("ip"))) config.put("mac_compu", mac);
                crudos.add(Json.mapa("mac", mac, "nombre_router", d.get("nombre_router"), "ip", d.get("ip"),
                        "conexion", d.get("conexion"), "senal", d.get("senal"), "conectado", d.get("conectado"),
                        "bloqueado", Json.si(d.get("bloqueado"))));
            }
            nombres = nuevos;
            if (dis.get("actualizado") != null) equipos = Json.mapa("lista", crudos, "actualizado", dis.get("actualizado"));
            if (vistos.get("desde") == null) vistos.put("desde", iso());
            Map<String, Object> eqv = Json.obj(vistos.get("equipos"));
            vistos.put("equipos", eqv);
            for (Object o : crudos) {
                String mac = Json.txt(Json.obj(o).get("mac"));
                if (!eqv.containsKey(mac)) eqv.put(mac, Json.mapa("primera_vez", iso()));
            }
            // el historial de velocidad de la compu se suma al del celu
            Map<String, Object> vel = Json.obj(pc.get("velocidad"));
            Set<String> fechas = new HashSet<>();
            for (Object h : historial) fechas.add(Json.txt(Json.obj(h).get("fecha")));
            List<Object> desdePc = new ArrayList<>(Json.lis(vel.get("por_dia")));
            if (vel.get("ultima_ok") != null) desdePc.add(vel.get("ultima_ok"));
            for (Object h : desdePc) {
                Map<String, Object> m = new LinkedHashMap<>(Json.obj(h));
                m.remove("dia");
                String f = Json.txt(m.get("fecha"));
                if (f != null && !fechas.contains(f)) { historial.add(m); fechas.add(f); }
            }
            ordenarHistorial();
        }
        guardar("ultimo-compu.json", pc);
        guardar("vistos.json", vistos);
        guardar("nombres.json", nombres);
        guardar("equipos.json", equipos);
        guardar("velocidad.json", historial);
        guardar("config.json", config);

        Map<String, Object> e = new LinkedHashMap<>(pc);
        e.put("modo", "compu");
        e.put("app", infoApp());
        List<Object> acciones = new ArrayList<>(Json.lis(pc.get("acciones")));
        acciones.add(accionClave());
        e.put("acciones", acciones);
        // la compu y este celu no se pueden bloquear
        List<Object> marcados = new ArrayList<>();
        for (Object o : lista) {
            Map<String, Object> d = new LinkedHashMap<>(Json.obj(o));
            if (protegido(Json.txt(d.get("mac")), Json.txt(d.get("ip")))) d.put("protegido", true);
            marcados.add(d);
        }
        Map<String, Object> dis2 = new LinkedHashMap<>(dis);
        dis2.put("lista", marcados);
        e.put("dispositivos", dis2);
        return e;
    }

    private void ordenarHistorial() {
        historial.sort((a, b) -> {
            try {
                return local(Json.txt(Json.obj(a).get("fecha"))).compareTo(local(Json.txt(Json.obj(b).get("fecha"))));
            } catch (RuntimeException e) {
                return 0;
            }
        });
        while (historial.size() > 400) historial.remove(0);
    }

    private Map<String, Object> infoApp() {
        return Json.mapa("version", VERSION, "tiene_clave", ent.clave() != null, "compu", compu);
    }

    private boolean protegido(String mac, String ip) {
        if (mac == null) return false;
        if (mac.equals(config.get("mac_compu"))) return true;
        if (ip != null && ip.equals(hostCompu())) return true;
        String mia = ent.miIp();
        return ip != null && ip.equals(mia);
    }

    // ================================================================ modo directo (compu apagada)
    private Map<String, Object> directo() {
        long ahora = System.currentTimeMillis();
        String clave = ent.clave();
        if (clave == null) {
            modo = "sin-clave";
        } else {
            modo = routerAlcanzable ? "directo" : "fuera";
            if (!consultando && ahora - ultimaConsulta > 2 * MINUTO
                    && ahora > Math.max(bloqueadoHasta, Math.max(reiniciandoHasta, pausadoHasta))) {
                consultarDeFondo("al abrir");
            }
        }
        return armarEstado();
    }

    private void consultarDeFondo(String motivo) {
        consultando = true;
        Thread t = new Thread(() -> consultar(motivo), "router");
        t.setDaemon(true);
        t.start();
    }

    private RouterSagemcom nuevoRouter() {
        String esperada;
        synchronized (est) { esperada = Json.txt(config.get("huella_router")); }
        return new RouterSagemcom(routerBase, routerHost, esperada);
    }

    /** La primera vez que el login sale bien, se anota la huella del router de casa. */
    private void recordarHuella(RouterSagemcom r) {
        boolean cambio = false;
        synchronized (est) {
            if (config.get("huella_router") == null && r.huella() != null) {
                config.put("huella_router", r.huella());
                cambio = true;
            }
        }
        if (cambio) guardar("config.json", config);
    }

    private static final String OTRO_ROUTER = "Este Wi‑Fi no es el de casa: no le mando la clave a otro router.";

    /** Pregunta al router quien esta conectado (y quien esta bloqueado). */
    void consultar(String motivo) {
        synchronized (routerLock) {
            consultando = true;
            try {
                String clave = ent.clave();
                if (clave == null) { errorRouter = null; return; }
                RouterSagemcom r = nuevoRouter();
                try {
                    r.conectar(routerUsuario, clave);
                    recordarHuella(r);
                    List<RouterSagemcom.Equipo> lista = r.equipos();
                    RouterSagemcom.Bloqueos b = null;
                    try { b = r.bloqueos(); } catch (IOException e) { ent.anotar("Bloqueos: " + e.getMessage()); }
                    guardarEquipos(lista, b);
                    errorRouter = null;
                    routerAlcanzable = true;
                } finally {
                    r.desconectar();
                }
            } catch (RouterSagemcom.LoginRechazado e) {
                bloqueadoHasta = System.currentTimeMillis() + 15 * MINUTO;
                errorRouter = "El router rechazó la clave guardada en el celu. Revisala con el botón \"Clave del router\" (no reintento por 15 minutos para no bloquearte).";
                routerAlcanzable = true;
            } catch (RouterSagemcom.OtroRouter e) {
                routerAlcanzable = false;
                errorRouter = OTRO_ROUTER;
            } catch (IOException e) {
                if (esDeRed(e)) {
                    routerAlcanzable = false;
                    errorRouter = "No llego ni a la compu ni al router: ¿estás conectado al Wi‑Fi de casa?";
                } else {
                    errorRouter = "No pude consultar el router (" + e.getMessage() + ").";
                }
                ent.anotar("Router (" + motivo + "): " + e);
            } catch (RuntimeException e) {
                errorRouter = "No pude leer la respuesta del router.";
                ent.anotar("Router (" + motivo + "): " + e);
            } finally {
                ultimaConsulta = System.currentTimeMillis();
                consultando = false;
            }
        }
    }

    private void guardarEquipos(List<RouterSagemcom.Equipo> lista, RouterSagemcom.Bloqueos b) {
        String ahora = iso();
        long ms = System.currentTimeMillis();
        synchronized (est) {
            if (b != null) { bloqueados.clear(); bloqueados.addAll(b.bloqueados.keySet()); }
            List<Object> crudos = new ArrayList<>();
            if (vistos.get("desde") == null) vistos.put("desde", ahora);
            Map<String, Object> eq = Json.obj(vistos.get("equipos"));
            vistos.put("equipos", eq);
            // la primera vez (y las 2 horas siguientes) todo es "nuevo": no se anota como aviso
            boolean vigilando = local(Json.txt(vistos.get("desde"))).isBefore(LocalDateTime.now().minusHours(2));
            for (RouterSagemcom.Equipo e : lista) {
                if (vigilando && e.conectado && !eq.containsKey(e.mac)) {
                    avisosCelu.add(Json.mapa("fecha", ahora, "mac", e.mac, "nombre_router", e.nombre, "ip", e.ip, "conexion", e.conexion));
                    while (avisosCelu.size() > 200) avisosCelu.remove(0);
                }
                crudos.add(Json.mapa("mac", e.mac, "nombre_router", e.nombre, "ip", e.ip, "conexion", e.conexion,
                        "senal", e.senal, "conectado", e.conectado, "bloqueado", bloqueados.contains(e.mac)));
                Map<String, Object> v = Json.obj(eq.get(e.mac));
                if (v.get("primera_vez") == null) v.put("primera_vez", ahora);
                if (e.conectado) v.put("ultima_vez", ahora);
                eq.put(e.mac, v);
                // si la compu cambio de direccion, se la busca por su MAC
                if (e.mac.equals(config.get("mac_compu")) && e.conectado && !e.ip.equals(hostCompu())) {
                    compu = e.ip + ":" + compu.split(":")[1];
                    config.put("compu", compu);
                }
            }
            equipos = Json.mapa("lista", crudos, "actualizado", ahora);
        }
        guardar("equipos.json", equipos);
        guardar("vistos.json", vistos);
        guardar("config.json", config);
        guardar("avisos-celu.json", avisosCelu);
        ent.anotar("Router: " + lista.size() + " equipos (" + ms + ")");
    }

    private Map<String, Object> armarEstado() {
        long ahora = System.currentTimeMillis();
        List<Object> lista = new ArrayList<>();
        synchronized (est) {
            LocalDateTime haceUnDia = LocalDateTime.now().minusDays(1);
            LocalDateTime desde = vistos.get("desde") != null ? local(Json.txt(vistos.get("desde"))) : LocalDateTime.now();
            Map<String, Object> eq = Json.obj(vistos.get("equipos"));
            for (Object o : Json.lis(equipos.get("lista"))) {
                Map<String, Object> d = new LinkedHashMap<>(Json.obj(o));
                String mac = Json.txt(d.get("mac"));
                Object propio = nombres.get(mac);
                d.put("nombre", propio != null ? propio : (d.get("nombre_router") != null ? d.get("nombre_router") : mac));
                d.put("nombre_propio", propio != null);
                String pv = Json.txt(Json.obj(eq.get(mac)).get("primera_vez"));
                LocalDateTime primera = pv != null ? local(pv) : null;
                d.put("nuevo", primera != null && primera.isAfter(haceUnDia) && primera.isAfter(desde.plusHours(2)));
                d.put("bloqueado", bloqueados.contains(mac));
                if (protegido(mac, Json.txt(d.get("ip")))) d.put("protegido", true);
                lista.add(d);
            }
        }
        String error = errorRouter;
        if (ent.clave() == null) {
            error = "La compu no responde. Para ver la casa sin la compu, guardá la clave del router con el botón \"Clave del router\".";
        }
        Map<String, Object> estado = new LinkedHashMap<>();
        estado.put("version", VERSION);
        estado.put("hora", iso());
        estado.put("url_lan", null);
        estado.put("modo", modo);
        estado.put("dispositivos", Json.mapa("lista", lista, "actualizado", equipos.get("actualizado"), "error", error,
                "consultando", consultando, "minutos_entre_consultas", 2));
        estado.put("velocidad", estadoVelocidad());
        estado.put("router", Json.mapa("reiniciando_hasta", reiniciandoHasta > ahora ? iso(reiniciandoHasta) : null));
        estado.put("acciones", accionesDirectas());
        estado.put("app", infoApp());
        estado.put("puede_bloquear", ent.clave() != null);
        return estado;
    }

    private Map<String, Object> estadoVelocidad() {
        synchronized (est) {
            TreeMap<String, Map<String, Object>> porDia = new TreeMap<>();
            Map<String, Object> ultimaOk = null;
            for (Object o : historial) {
                Map<String, Object> h = Json.obj(o);
                if (h.containsKey("error") || h.get("fecha") == null) continue;
                ultimaOk = h;
                String dia;
                try { dia = local(Json.txt(h.get("fecha"))).toLocalDate().toString(); } catch (RuntimeException e) { continue; }
                Map<String, Object> previo = porDia.get(dia);
                boolean diaria = "diaria".equals(h.get("motivo"));
                if (previo == null || diaria || !"diaria".equals(previo.get("motivo"))) {
                    Map<String, Object> c = new LinkedHashMap<>(h);
                    c.put("dia", dia);
                    porDia.put(dia, c);
                }
            }
            List<Object> dias = new ArrayList<>(porDia.values());
            while (dias.size() > 30) dias.remove(0);
            Object ultima = historial.isEmpty() ? null : historial.get(historial.size() - 1);
            return Json.mapa("ultima", ultima, "ultima_ok", ultimaOk, "por_dia", dias, "midiendo", midiendo,
                    "hoy", porDia.get(LocalDate.now().toString()), "proxima", null, "plan_mbps", plan());
        }
    }

    private List<Object> accionesDirectas() {
        List<Object> a = new ArrayList<>();
        a.add(Json.mapa("id", "reiniciar-router", "titulo", "Reiniciar router", "tipo", "router-reiniciar", "icono", "power",
                "confirmar", "¿Reiniciar el router? Internet se corta en toda la casa durante 3 a 5 minutos.", "peligro", true));
        a.add(Json.mapa("id", "medir-velocidad", "titulo", "Medir velocidad ahora", "tipo", "velocidad", "icono", "speed",
                "confirmar", "¿Medir la velocidad ahora? Tarda unos 20 segundos y usa unos 150 MB de internet."));
        a.add(Json.mapa("id", "abrir-router", "titulo", "Abrir el router", "tipo", "enlace", "icono", "link",
                "url", routerBase, "detalle", "La página del router de siempre (te pide la clave)."));
        synchronized (est) {
            for (Object o : Json.lis(ultimoPc.get("acciones"))) {
                Map<String, Object> x = Json.obj(o);
                if ("http".equals(x.get("tipo"))) a.add(x); // los botones extra (aire, deco) andan sin la compu
            }
        }
        a.add(accionClave());
        return a;
    }

    private Map<String, Object> accionClave() {
        boolean tiene = ent.clave() != null;
        return Json.mapa("id", "clave-router", "titulo", "Clave del router", "tipo", "clave", "icono", "key",
                "detalle", tiene ? "Guardada en este celu. Tocá para cambiarla." : "Guardala para usar la app con la compu apagada.");
    }

    // ================================================================ pedidos
    private static String macValida(Object v) {
        String mac = v == null ? "" : v.toString().toUpperCase().trim();
        if (!MAC.matcher(mac).matches()) throw new IllegalArgumentException("equipo inválido");
        return mac;
    }

    private Respuesta nombre(Map<String, Object> datos) {
        String mac = macValida(datos.get("mac"));
        String nombre = Json.txt(datos.get("nombre"));
        nombre = nombre == null ? "" : nombre.replaceAll("\\s+", " ").trim();
        if (nombre.length() > 40) nombre = nombre.substring(0, 40);
        if (modo.equals("compu")) {
            Respuesta r = reenviar("api/nombre", Json.mapa("mac", mac, "nombre", nombre));
            if (r != null) {
                if (r.estado == 200) { // si la compu pide el PIN, no se cambia nada acá
                    synchronized (est) { if (nombre.isEmpty()) nombres.remove(mac); else nombres.put(mac, nombre); }
                    guardar("nombres.json", nombres);
                }
                return r;
            }
        }
        synchronized (est) {
            if (nombre.isEmpty()) nombres.remove(mac); else nombres.put(mac, nombre);
            pendientes.put(mac, nombre);
        }
        guardar("nombres.json", nombres);
        guardar("pendientes.json", pendientes);
        return new Respuesta(200, Json.mapa("ok", true));
    }

    private Respuesta actualizar() {
        if (modo.equals("compu")) {
            Respuesta r = reenviar("api/actualizar", new LinkedHashMap<>());
            if (r != null) return r;
        }
        pausadoHasta = 0;
        if (ent.clave() != null && !consultando && System.currentTimeMillis() - ultimaConsulta > 20_000) {
            bloqueadoHasta = Math.min(bloqueadoHasta, System.currentTimeMillis() + 15 * MINUTO);
            consultarDeFondo("a pedido");
        }
        return new Respuesta(200, Json.mapa("ok", true));
    }

    private Respuesta pausa() {
        if (modo.equals("compu")) {
            Respuesta r = reenviar("api/pausa-router", new LinkedHashMap<>());
            if (r != null) return r;
        }
        pausadoHasta = System.currentTimeMillis() + 15 * MINUTO;
        return new Respuesta(200, Json.mapa("ok", true));
    }

    private Respuesta accion(Map<String, Object> datos) {
        String id = Json.txt(datos.get("id"));
        // la velocidad del boton se mide siempre desde el celu (lo que llega por Wi-Fi), aunque la compu este prendida
        if ("medir-velocidad".equals(id)) return new Respuesta(200, medirAhora());
        if (modo.equals("compu")) {
            Respuesta r = reenviar("api/accion", datos);
            if (r != null) return r;
        }
        Map<String, Object> acc = null;
        for (Object o : accionesDirectas()) if (Json.obj(o).get("id") != null && Json.obj(o).get("id").equals(id)) acc = Json.obj(o);
        if (acc == null || "enlace".equals(acc.get("tipo")) || "clave".equals(acc.get("tipo"))) {
            return new Respuesta(400, Json.mapa("error", "acción inválida"));
        }
        if (acc.get("confirmar") != null && !Json.si(datos.get("confirmado"))) {
            return new Respuesta(400, Json.mapa("error", "falta confirmar"));
        }
        String tipo = Json.txt(acc.get("tipo"));
        if ("router-reiniciar".equals(tipo)) return new Respuesta(200, reiniciar());
        if ("velocidad".equals(tipo)) return new Respuesta(200, medirAhora());
        if ("http".equals(tipo)) return new Respuesta(200, accionHttp(acc));
        return new Respuesta(200, no("Ese botón solo funciona con la compu prendida."));
    }

    private Map<String, Object> reiniciar() {
        String clave = ent.clave();
        if (clave == null) return no("Primero guardá la clave del router (botón \"Clave del router\").");
        if (System.currentTimeMillis() < bloqueadoHasta) return no("El router rechazó la clave hace poco. Esperá unos minutos o revisá la clave.");
        synchronized (routerLock) {
            RouterSagemcom r = nuevoRouter();
            try {
                r.conectar(routerUsuario, clave);
                recordarHuella(r);
                r.reiniciar();
                reiniciandoHasta = System.currentTimeMillis() + 5 * MINUTO;
                ent.anotar("Router: pedido de reinicio enviado");
                return ok("Listo: el router se está reiniciando. Internet vuelve en 3 a 5 minutos.");
            } catch (RouterSagemcom.LoginRechazado e) {
                bloqueadoHasta = System.currentTimeMillis() + 15 * MINUTO;
                r.desconectar();
                return no("El router rechazó la clave guardada en el celu. No reinicié nada.");
            } catch (RouterSagemcom.OtroRouter e) {
                return no(OTRO_ROUTER + " No reinicié nada.");
            } catch (IOException e) {
                r.desconectar();
                return no(esDeRed(e) ? "No llego al router: ¿estás en el Wi‑Fi de casa? No reinicié nada."
                        : "No pude reiniciar el router (" + e.getMessage() + ").");
            }
        }
    }

    private Map<String, Object> medirAhora() {
        if (midiendo) return no("Ya se está midiendo la velocidad.");
        if (!ent.enWifi()) return no("Para medir, conectate al Wi‑Fi de casa (así no gasta tus datos).");
        midiendo = true;
        synchronized (vivo) {
            vivo.clear();
            vivo.put("n", ++vivoN);
            vivo.put("fase", "ping");
        }
        Thread t = new Thread(() -> medir("celu"), "velocidad");
        t.setDaemon(true);
        t.start();
        return ok("Midiendo… el resultado aparece en unos 20 segundos.");
    }

    /** Lo que muestra el velocimetro mientras se mide (y el resultado al terminar). */
    private final Map<String, Object> vivo = new LinkedHashMap<>();
    private long vivoN = 0;

    private void enVivo(Object... kv) {
        synchronized (vivo) {
            for (int i = 0; i + 1 < kv.length; i += 2) vivo.put((String) kv[i], kv[i + 1]);
        }
    }

    private Map<String, Object> velocimetro() {
        synchronized (vivo) {
            Map<String, Object> c = new LinkedHashMap<>(vivo);
            c.put("midiendo", midiendo);
            c.put("donde", "celu");
            return c;
        }
    }

    void medir(String motivo) {
        midiendo = true;
        synchronized (vivo) {
            vivo.clear();
            vivo.put("n", ++vivoN);
            vivo.put("fase", "ping");
        }
        Map<String, Object> r;
        try {
            Velocidad v = new Velocidad(velocidadBase, segundosPorPrueba);
            v.progreso = new Velocidad.Progreso() {
                public void ping(double ms) { enVivo("ping", Velocidad.redondear(ms)); }
                public void carga(boolean subida, double mbps) {
                    enVivo("fase", subida ? "subida" : "bajada", "valor", Velocidad.redondear(mbps));
                }
            };
            Object[] lat = v.latencia();
            enVivo("ping", Velocidad.redondear((Double) lat[0]), "jitter", Velocidad.redondear((Double) lat[1]), "fase", "bajada", "valor", 0.0);
            double bajada = v.carga(false);
            enVivo("bajada", Velocidad.redondear(bajada), "fase", "subida", "valor", 0.0);
            double subida = v.carga(true);
            String colo = (String) lat[2];
            String ciudad = colo == null ? "" : (Velocidad.CIUDADES.containsKey(colo) ? Velocidad.CIUDADES.get(colo) : colo);
            r = Json.mapa("fecha", iso(), "bajada", Velocidad.redondear(bajada), "subida", Velocidad.redondear(subida),
                    "ping", Velocidad.redondear((Double) lat[0]), "jitter", Velocidad.redondear((Double) lat[1]),
                    "servidor", ciudad, "motivo", motivo);
        } catch (IOException | InterruptedException | RuntimeException e) {
            ent.anotar("Velocidad: " + e);
            r = Json.mapa("fecha", iso(), "error", "Sin conexión a internet", "motivo", motivo);
        }
        synchronized (est) {
            historial.add(r);
            while (historial.size() > 400) historial.remove(0);
        }
        guardar("velocidad.json", historial);
        enVivo("fase", r.containsKey("error") ? "error" : "listo", "resultado", r);
        midiendo = false;
    }

    private Map<String, Object> accionHttp(Map<String, Object> acc) {
        String url = Json.txt(acc.get("url"));
        try {
            String host = URI.create(url).getHost();
            if (host == null || !(host.startsWith("192.168.") || host.startsWith("10.") || host.matches("172\\.(1[6-9]|2\\d|3[01])\\..*"))) {
                return no("La dirección de este botón no es de la red de casa.");
            }
            String metodo = acc.get("metodo") != null ? Json.txt(acc.get("metodo")) : "GET";
            byte[] cuerpo = acc.get("cuerpo") != null ? Json.escribir(acc.get("cuerpo")).getBytes(StandardCharsets.UTF_8)
                    : (metodo.equals("POST") ? new byte[0] : null);
            Map<String, String> h = new LinkedHashMap<>();
            if (acc.get("cuerpo") != null) h.put("Content-Type", "application/json");
            Http.Respuesta r = Http.simple(metodo, url, h, cuerpo, 5000, 10000);
            String okMsg = Json.txt(acc.get("mensaje_ok"));
            return r.estado < 400 ? ok(okMsg != null ? okMsg : "Hecho.") : no("El equipo contestó con error (" + r.estado + ").");
        } catch (IOException | RuntimeException e) {
            return no("El equipo no respondió.");
        }
    }

    private Respuesta bloquear(Map<String, Object> datos) {
        String mac = macValida(datos.get("mac"));
        boolean bloquear = Json.si(datos.get("bloquear"));
        if (modo.equals("compu")) {
            Respuesta r = reenviar("api/bloquear", Json.mapa("mac", mac, "bloquear", bloquear));
            if (r != null) return r;
        }
        String ip = null, nombre = null;
        synchronized (est) {
            for (Object o : Json.lis(equipos.get("lista"))) {
                Map<String, Object> d = Json.obj(o);
                if (mac.equals(d.get("mac"))) {
                    ip = Json.txt(d.get("ip"));
                    Object propio = nombres.get(mac);
                    nombre = propio != null ? propio.toString() : Json.txt(d.get("nombre_router"));
                }
            }
        }
        if (bloquear && protegido(mac, ip)) {
            return new Respuesta(200, no("No te dejo bloquear este equipo: es la compu o este mismo celu."));
        }
        String clave = ent.clave();
        if (clave == null) return new Respuesta(200, no("Primero guardá la clave del router (botón \"Clave del router\")."));
        if (System.currentTimeMillis() < bloqueadoHasta) return new Respuesta(200, no("El router rechazó la clave hace poco. Esperá unos minutos."));
        String quien = nombre != null ? nombre : mac;
        synchronized (routerLock) {
            RouterSagemcom r = nuevoRouter();
            try {
                r.conectar(routerUsuario, clave);
                recordarHuella(r);
                String problema = bloquear ? r.bloquear(mac, quien) : r.desbloquear(mac);
                RouterSagemcom.Bloqueos b = null;
                try { b = r.bloqueos(); } catch (IOException ignorado) { /* se ve en la proxima consulta */ }
                if (b != null) {
                    synchronized (est) {
                        bloqueados.clear();
                        bloqueados.addAll(b.bloqueados.keySet());
                        for (Object o : Json.lis(equipos.get("lista"))) {
                            Map<String, Object> d = Json.obj(o);
                            d.put("bloqueado", bloqueados.contains(Json.txt(d.get("mac"))));
                        }
                    }
                    guardar("equipos.json", equipos);
                }
                if (problema != null) return new Respuesta(200, no(problema));
                ent.anotar("Router: " + (bloquear ? "bloqueado " : "desbloqueado ") + mac);
                return new Respuesta(200, ok(bloquear ? "Listo: " + quien + " quedó sin internet."
                        : "Listo: " + quien + " tiene internet de nuevo."));
            } catch (RouterSagemcom.LoginRechazado e) {
                bloqueadoHasta = System.currentTimeMillis() + 15 * MINUTO;
                return new Respuesta(200, no("El router rechazó la clave guardada en el celu."));
            } catch (RouterSagemcom.OtroRouter e) {
                return new Respuesta(200, no(OTRO_ROUTER));
            } catch (IOException e) {
                return new Respuesta(200, no(esDeRed(e) ? "No llego al router: ¿estás en el Wi‑Fi de casa?"
                        : "No pude hablar con el router (" + e.getMessage() + ")."));
            } finally {
                r.desconectar();
            }
        }
    }

    private Respuesta clave(Map<String, Object> datos) {
        String c = Json.txt(datos.get("clave"));
        if (c == null || c.isEmpty()) {
            ent.guardarClave(null);
            return new Respuesta(200, ok("Listo: borré la clave del router de este celu."));
        }
        if (c.length() > 64) return new Respuesta(400, Json.mapa("error", "clave demasiado larga"));
        ent.guardarClave(c);
        synchronized (est) { config.remove("huella_router"); }
        guardar("config.json", config);
        bloqueadoHasta = 0;
        ultimaConsulta = 0;
        return new Respuesta(200, ok("Listo: la clave quedó guardada en este celu (no se muestra en ningún lado)."));
    }

    // ================================================================ vigilante (cada hora, aunque la app este cerrada)
    private Object plan() {
        Object p = Json.obj(ultimoPc.get("velocidad")).get("plan_mbps");
        return p != null ? p : (Object) 100L;
    }

    /** Nombre para mostrar en un aviso: el que le pusiste, el del router, o "Sin nombre". */
    String nombreVisible(Map<String, Object> aviso) {
        String mac = Json.txt(aviso.get("mac"));
        synchronized (est) {
            Object propio = nombres.get(mac);
            if (propio != null) return propio.toString();
        }
        String n = Json.txt(aviso.get("nombre_router"));
        if (n == null || n.trim().isEmpty() || n.matches("(?i)^[0-9a-f]{2}([:-][0-9a-f]{2}){5}$")) {
            return "Sin nombre (termina en " + (mac == null ? "?" : mac.substring(Math.max(0, mac.length() - 5))) + ")";
        }
        return n.trim();
    }

    /** Revisa la red y devuelve los equipos nuevos que todavia no se avisaron en el celu (cada uno, una sola vez). */
    List<Map<String, Object>> vigilar() {
        boolean primera;
        synchronized (est) {
            primera = config.get("vigilante_desde") == null;
            if (primera) config.put("vigilante_desde", iso());
        }
        if (primera) guardar("config.json", config);
        LocalDateTime desde = local(Json.txt(config.get("vigilante_desde")));
        List<Object> candidatos = new ArrayList<>();
        Map<String, Object> pc = estadoCompu();
        if (pc != null) {
            modo = "compu";
            desdeCompu(pc);
            candidatos.addAll(Json.lis(pc.get("avisos")));     // los avisos que ya detecto la compu
        } else if (ent.clave() != null
                && System.currentTimeMillis() > Math.max(bloqueadoHasta, Math.max(reiniciandoHasta, pausadoHasta))) {
            consultar("vigilante");                            // sin la compu: el celu le pregunta al router
        }
        List<Map<String, Object>> nuevos = new ArrayList<>();
        synchronized (est) {
            candidatos.addAll(avisosCelu);
            Set<String> ya = new HashSet<>();
            for (Object o : notificados) ya.add(Json.txt(o));
            for (Object o : candidatos) {
                Map<String, Object> a = Json.obj(o);
                String mac = Json.txt(a.get("mac"));
                String fecha = Json.txt(a.get("fecha"));
                if (mac == null || fecha == null || ya.contains(mac)) continue;
                ya.add(mac);
                notificados.add(mac);
                try {
                    if (local(fecha).isBefore(desde)) continue; // de antes de prender los avisos en este celu
                } catch (RuntimeException e) {
                    continue;
                }
                nuevos.add(a);
            }
            while (notificados.size() > 500) notificados.remove(0);
        }
        guardar("notificados.json", notificados);
        return nuevos;
    }

    // ================================================================ informe del mes
    private Respuesta informe(String mes) {
        if (mes != null && !mes.matches("\\d{4}-\\d{2}")) return new Respuesta(400, Json.mapa("error", "mes inválido"));
        if (modo.equals("compu")) {
            Http.Respuesta r = pedirCompu("GET", "api/velocidad" + (mes != null ? "?mes=" + mes : ""), null, 8000);
            if (r != null && r.estado == 200) {
                try { return new Respuesta(200, Json.objeto(r.texto())); } catch (RuntimeException ignorado) { /* sigue con lo guardado */ }
            }
        }
        TreeMap<String, List<Object>> porMes = new TreeMap<>();
        synchronized (est) {
            for (Object o : historial) {
                Map<String, Object> h = Json.obj(o);
                try {
                    String dia = local(Json.txt(h.get("fecha"))).toLocalDate().toString();
                    Map<String, Object> c = new LinkedHashMap<>(h);
                    c.put("dia", dia);
                    porMes.computeIfAbsent(dia.substring(0, 7), k -> new ArrayList<>()).add(c);
                } catch (RuntimeException e) {
                    // fecha rara: se saltea
                }
            }
        }
        List<Object> meses = new ArrayList<>(porMes.keySet());
        String elegido = mes != null && porMes.containsKey(mes) ? mes
                : meses.isEmpty() ? LocalDate.now().toString().substring(0, 7) : (String) meses.get(meses.size() - 1);
        return new Respuesta(200, Json.mapa("mes", elegido, "meses", meses, "plan_mbps", plan(), "umbral", 80L,
                "mediciones", porMes.getOrDefault(elegido, new ArrayList<>()), "origen", "celu", "generado", iso()));
    }

    // ================================================================ mapa del Wi-Fi
    private static Double mediana(List<Double> v) {
        if (v.isEmpty()) return null;
        List<Double> o = new ArrayList<>(v);
        java.util.Collections.sort(o);
        int n = o.size();
        return n % 2 == 1 ? o.get(n / 2) : (o.get(n / 2 - 1) + o.get(n / 2)) / 2;
    }

    /** Las mediciones del mapa: las de la compu si esta prendida, si no las que guardo el celu. */
    /** La revisión de seguridad la hace la compu (la app solo la muestra). */
    private Respuesta seguridad(String metodo, String r) {
        Http.Respuesta c = pedirCompu(metodo, r, metodo.equals("POST") ? new LinkedHashMap<>() : null, 8000);
        if (c != null) {
            // tal cual la compu (también un 403 si este celu todavía no puso el PIN)
            try { return new Respuesta(c.estado, Json.objeto(c.texto())); } catch (RuntimeException ignorado) { /* abajo */ }
        }
        return new Respuesta(503, Json.mapa("error", "sin compu", "mensaje", "Para ver esto, la compu tiene que estar prendida."));
    }

    /** Autoriza este celu en la compu con el PIN de la casa; la llave queda guardada en la app. */
    private Respuesta accesoEntrar(Map<String, Object> datos) {
        Http.Respuesta c = pedirCompu("POST", "api/acceso/entrar", datos, 15000);
        if (c == null) {
            return new Respuesta(503, Json.mapa("ok", false, "mensaje", "La compu tiene que estar prendida para autorizar este celu."));
        }
        Map<String, Object> r;
        try { r = Json.objeto(c.texto()); } catch (RuntimeException e) {
            return new Respuesta(502, Json.mapa("ok", false, "mensaje", "La compu contestó algo raro."));
        }
        String llave = Json.txt(r.remove("llave"));
        if (Json.si(r.get("ok")) && llave != null) {
            ent.guardar(LLAVE_COMPU, llave);
            ent.anotar("Acceso: este celu quedó autorizado en la compu");
        }
        return new Respuesta(c.estado, r);
    }

    private Respuesta mapa() {
        Http.Respuesta r = pedirCompu("GET", "api/mapa", null, 8000);
        if (r != null && r.estado == 200) {
            try {
                return new Respuesta(200, Json.mapa("mediciones", Json.objeto(r.texto()).get("mediciones"), "origen", "compu"));
            } catch (RuntimeException ignorado) { /* sigue con lo del celu */ }
        }
        Map<String, Object> local = cargarObj("mapa.json");
        return new Respuesta(200, Json.mapa("mediciones", local, "origen", "celu"));
    }

    /** Mide en el ambiente donde esta parado: señal, banda y velocidad del Wi-Fi hasta la compu. */
    private Respuesta medirAmbiente(Map<String, Object> datos) {
        String id = Json.txt(datos.get("ambiente"));
        if (id == null || !id.matches("[a-z-]{1,30}")) throw new IllegalArgumentException("ambiente inválido");
        if (midiendoMapa) return new Respuesta(200, no("Ya se está midiendo."));
        midiendoMapa = true;
        try {
            Map<String, Object> w = ent.wifi();
            if (w == null) return new Respuesta(200, no("Conectate al Wi‑Fi de casa para medir."));
            List<Double> senales = new ArrayList<>();
            Map<String, Object> ultimo = w;
            for (int i = 0; i < 5; i++) {
                Map<String, Object> x = ent.wifi();
                if (x != null) {
                    ultimo = x;
                    if (x.get("rssi") instanceof Number) senales.add(((Number) x.get("rssi")).doubleValue());
                }
                try { Thread.sleep(500); } catch (InterruptedException e) { break; }
            }
            double frecuencia = Json.num(ultimo.get("frecuencia_mhz"), 0);
            String banda = frecuencia >= 4900 ? "5 GHz" : "2,4 GHz";
            // la velocidad del Wi-Fi se mide contra la compu: no gasta internet ni depende de la empresa
            String base = "http://" + compu + "/api/prueba-red?bytes=";
            List<Double> tiempos = new ArrayList<>();
            for (int i = 0; i < 7; i++) {
                long t0 = System.nanoTime();
                try {
                    Http.Respuesta r = Http.simple("GET", base + "0", null, null, 1500, 3000);
                    if (r.estado != 200) break;
                } catch (IOException e) {
                    break;
                }
                if (i > 0) tiempos.add((System.nanoTime() - t0) / 1e6);
            }
            Double demora = mediana(tiempos);
            Double lan = null;
            if (demora != null) {
                try {
                    lan = Velocidad.redondear(Velocidad.cargaUrl(base + "50000000", 2, 5));
                } catch (InterruptedException e) {
                    lan = null;
                }
            }
            Double senal = mediana(senales);
            Map<String, Object> m = Json.mapa("ambiente", id, "banda", banda, "fecha", iso(),
                    "rssi", senal == null ? null : (Object) (double) Math.round(senal),
                    "enlace_mbps", ultimo.get("enlace_mbps"), "frecuencia_mhz", ultimo.get("frecuencia_mhz"),
                    "lan_mbps", lan, "demora_ms", demora == null ? null : (Object) Velocidad.redondear(demora));
            Map<String, Object> local = cargarObj("mapa.json");
            Map<String, Object> amb = Json.obj(local.get("ambientes"));
            Map<String, Object> bandas = Json.obj(amb.get(id));
            bandas.put(banda, m);
            amb.put(id, bandas);
            List<Object> hist = Json.lis(local.get("historial"));
            hist.add(m);
            while (hist.size() > 300) hist.remove(0);
            local.put("ambientes", amb);
            local.put("historial", hist);
            ent.guardar("mapa.json", Json.escribir(local));
            Http.Respuesta enviado = pedirCompu("POST", "api/mapa", m, 8000);
            boolean enLaCompu = enviado != null && enviado.estado == 200;
            ent.anotar("Mapa: " + id + " " + banda + " " + senal + " dBm, " + lan + " Mbps"
                    + (enLaCompu ? " (guardado en la compu)" : enviado != null && enviado.estado == 403 ? " (la compu pide el PIN: quedó solo en el celu)" : ""));
            String msg = lan != null ? "Listo." : "Listo. La compu no respondió, así que solo medí la señal (sin la velocidad del Wi‑Fi).";
            return new Respuesta(200, Json.mapa("ok", true, "mensaje", msg, "medicion", m));
        } finally {
            midiendoMapa = false;
        }
    }
}
