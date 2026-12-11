package ar.casa.panel;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Habla con el modem Sagemcom F@ST 3890 (Personal / Telecom), igual que router.ps1 en la compu:
 * login, equipos conectados, reiniciar y bloquear (control parental del router).
 * Nunca muestra ni guarda la clave: la recibe para el login y la descarta.
 */
final class RouterSagemcom {

    static final class LoginRechazado extends IOException {
        private static final long serialVersionUID = 1L;

        LoginRechazado(String m) { super(m); }
    }

    /** El que contesta en la direccion del router no es el router de casa (otra red Wi-Fi). */
    static final class OtroRouter extends IOException {
        private static final long serialVersionUID = 1L;

        OtroRouter(String m) { super(m); }
    }

    static final class Equipo {
        String nombre, ip, mac, conexion, senal;
        boolean conectado;
    }

    static final class Bloqueos {
        boolean activado;            // control de equipos prendido en el router
        boolean permitirTodos = true; // modo "dejar pasar a todos menos los bloqueados"
        final Map<String, String> bloqueados = new LinkedHashMap<>(); // MAC -> id para borrar
    }

    private static final String UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36";
    private static final Pattern MAC = Pattern.compile("[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}");

    private final String base;
    private final Http.Sesion s = new Http.Sesion();
    private final Http.Huella huella = new Http.Huella();
    private final String huellaEsperada;
    private String csrf;

    /** huellaEsperada: la del certificado del router de casa (null la primera vez). */
    RouterSagemcom(String base, String host, String huellaEsperada) {
        this.base = base.replaceAll("/+$", "");
        this.huellaEsperada = huellaEsperada;
        s.ssl = Http.confiarEnTodo(huella);
        s.hostConfiable = host;
    }

    /** Huella del certificado que mostro el router en esta sesion. */
    String huella() {
        return huella.valor;
    }

    private Http.Respuesta ir(String ruta, String metodo, Map<String, String> campos, String referer, boolean ajax) throws IOException {
        Map<String, String> h = new LinkedHashMap<>();
        h.put("User-Agent", UA);
        h.put("Referer", referer != null ? referer : base + "/main.php");
        if (metodo.equals("POST")) {
            h.put("Origin", base);
            h.put("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8");
        }
        if (ajax) {
            h.put("X-Requested-With", "XMLHttpRequest");
            if (csrf != null) h.put("X-Csrf-Token", csrf);
        }
        return s.pedir(metodo, base + "/" + ruta, h, campos != null ? Http.formulario(campos) : null);
    }

    private static Map<String, String> campos(String... kv) {
        Map<String, String> m = new LinkedHashMap<>();
        for (int i = 0; i + 1 < kv.length; i += 2) m.put(kv[i], kv[i + 1]);
        return m;
    }

    void conectar(String usuario, String clave) throws IOException {
        String b64 = Base64.getEncoder().encodeToString(clave.getBytes(StandardCharsets.UTF_8));
        ir("index.php", "GET", null, base + "/", false);
        // antes de mandar la clave: ¿es el router de casa? (en otro Wi-Fi puede haber otro en la misma direccion)
        if (huellaEsperada != null && !huellaEsperada.equals(huella.valor)) {
            throw new OtroRouter("El que contesta en " + base + " no es el router de casa.");
        }
        ir("check.php", "POST", campos("username", usuario.toLowerCase(), "password", b64), base + "/index.php", false);
        String t = ir("at_a_glance.php", "GET", null, null, false).texto();
        if (!t.contains("SSID") || t.contains("check.php") || Pattern.compile("type=\"password\"[^>]*name=\"password\"").matcher(t).find()) {
            throw new LoginRechazado("El router rechazó el login.");
        }
        try {
            Http.Respuesta r = ir("actionHandler/ajax_at_a_glance.php", "HEAD", null, null, false);
            csrf = r.cabecera("X-Csrf-Token");
        } catch (IOException e) {
            csrf = null;
        }
    }

    void desconectar() {
        try { ir("home_loggedout.php", "GET", null, null, false); } catch (IOException ignorado) { /* nada */ }
    }

    // ---------------------------------------------------------------- equipos
    static String texto(String h) {
        String t = h.replaceAll("(?s)<script.*?</script>", "").replaceAll("<[^>]+>", " ").replace("&nbsp;", " ");
        return t.replaceAll("\\s+", " ").trim();
    }

    private static final Pattern TABLA = Pattern.compile("(?is)<table.*?</table>");
    private static final Pattern FILA = Pattern.compile("(?is)<tr[^>]*>(.*?)</tr>");
    private static final Pattern EQUIPO = Pattern.compile(
            "^(?<host>.+?)\\s*IPV4[^\\d]*(?<ip>\\d+\\.\\d+\\.\\d+\\.\\d+)\\s*MAC\\s*Address\\s*(?<mac>[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5})");
    private static final Pattern SENAL = Pattern.compile("-\\d+ dBm");
    private static final Pattern CONEXION = Pattern.compile("Wi-Fi 2\\.4G|Wi-Fi 5G|Ethernet|MoCA");

    static List<Equipo> leerEquipos(String h) {
        List<Equipo> out = new ArrayList<>();
        Matcher mt = TABLA.matcher(h);
        while (mt.find()) {
            String tabla = mt.group();
            boolean conectado = tabla.contains("RSSI");
            Matcher mf = FILA.matcher(tabla);
            while (mf.find()) {
                String txt = texto(mf.group(1));
                Matcher me = EQUIPO.matcher(txt);
                if (!me.find()) continue;
                Equipo e = new Equipo();
                e.nombre = me.group("host");
                e.ip = me.group("ip");
                e.mac = me.group("mac").toUpperCase();
                Matcher ms = SENAL.matcher(txt);
                e.senal = ms.find() ? ms.group() : "";
                Matcher mc = CONEXION.matcher(txt);
                e.conexion = mc.find() ? mc.group() : "";
                e.conectado = conectado;
                out.add(e);
            }
        }
        return out;
    }

    List<Equipo> equipos() throws IOException {
        return leerEquipos(ir("connected_devices_computers.php", "GET", null, null, false).texto());
    }

    // ---------------------------------------------------------------- reiniciar
    String reiniciar() throws IOException {
        if (csrf == null) throw new IOException("No pude obtener el token de seguridad del router; no reinicié nada.");
        return ir("actionHandler/ajaxSet_Reset_Restore.php", "POST", campos("resetInfo", "[\"btn1\",\"Device\",\"admin\"]"),
                base + "/main.php", true).texto();
    }

    // ---------------------------------------------------------------- bloquear (control parental)
    private static final Pattern ACTIVADO = Pattern.compile("var\\s+jsEnableMD\\s*=\\s*(true|false)");
    private static final Pattern PERMITIR = Pattern.compile("var\\s+jsAllowAll\\s*=\\s*(true|false)");
    private static final Pattern BOTON_BORRAR = Pattern.compile("(?is)<a\\b[^>]*\\bid\\s*=\\s*[\"'][^\"']*delete[^\"']*[\"'][^>]*>");
    private static final Pattern HREF = Pattern.compile("(?is)\\bhref\\s*=\\s*[\"']([^\"']*)[\"']");

    static Bloqueos leerBloqueos(String h) {
        Bloqueos b = new Bloqueos();
        Matcher m = ACTIVADO.matcher(h);
        if (m.find()) b.activado = m.group(1).equals("true");
        m = PERMITIR.matcher(h);
        if (m.find()) b.permitirTodos = m.group(1).equals("true");
        // solo la tabla de equipos bloqueados
        int ini = h.indexOf("id=\"blocked-devices\"");
        if (ini < 0) ini = h.indexOf("Blocked Devices");
        String parte = ini >= 0 ? h.substring(ini) : h;
        int fin = parte.indexOf("</table>");
        if (fin > 0) parte = parte.substring(0, fin);
        Matcher mf = FILA.matcher(parte);
        while (mf.find()) {
            String fila = mf.group(1);
            Matcher mm = MAC.matcher(texto(fila));
            Matcher mb = BOTON_BORRAR.matcher(fila);
            if (!mm.find() || !mb.find()) continue;
            Matcher mh = HREF.matcher(mb.group());
            if (!mh.find()) continue;
            String href = mh.group(1);
            String id = href.substring(href.indexOf('=') + 1);
            b.bloqueados.put(mm.group().toUpperCase(), id);
        }
        return b;
    }

    Bloqueos bloqueos() throws IOException {
        return leerBloqueos(ir("managed_devices.php", "GET", null, null, false).texto());
    }

    private String ajaxEquipos(Map<String, String> c) throws IOException {
        return ir("actionHandler/ajax_managed_devices.php", "POST", c, base + "/managed_devices.php", true).texto().trim();
    }

    /** Le corta internet al equipo. Devuelve null si salio bien, o el motivo si no. */
    String bloquear(String mac, String nombre) throws IOException {
        Bloqueos b = bloqueos();
        if (!b.permitirTodos) return "El control parental del router está en \"bloquear a todos\". Cambialo desde la página del router.";
        if (b.bloqueados.containsKey(mac)) return null;
        if (!b.activado) {
            String r = ajaxEquipos(campos("set", "true", "UMDStatus", "Enabled"));
            if (!r.contains("Enabled")) return "El router no quiso activar el control de equipos.";
        }
        String limpio = nombre == null ? "" : nombre.replaceAll("[^A-Za-z0-9 _.-]", "").trim();
        if (limpio.isEmpty()) limpio = "Equipo";
        if (limpio.length() > 30) limpio = limpio.substring(0, 30).trim();
        String r = ajaxEquipos(campos("add", "true", "type", "Block", "name", limpio, "mac", mac.toLowerCase(), "block", "true"));
        if (!r.contains("Success")) return "El router no aceptó el bloqueo (" + recortar(r) + ").";
        if (!bloqueos().bloqueados.containsKey(mac)) return "El router dijo que sí, pero el equipo no aparece bloqueado.";
        return null;
    }

    /** Le devuelve internet. Si no queda nadie bloqueado, apaga el control de equipos como estaba. */
    String desbloquear(String mac) throws IOException {
        Bloqueos b = bloqueos();
        String id = b.bloqueados.get(mac);
        if (id == null) return null;
        ajaxEquipos(campos("del", id));
        Bloqueos despues = bloqueos();
        if (despues.bloqueados.containsKey(mac)) return "El router no quiso desbloquearlo.";
        if (despues.bloqueados.isEmpty() && despues.activado && despues.permitirTodos) {
            ajaxEquipos(campos("set", "true", "UMDStatus", "Disabled"));
        }
        return null;
    }

    private static String recortar(String r) {
        String t = texto(r);
        return t.length() > 60 ? t.substring(0, 60) + "…" : t;
    }
}
