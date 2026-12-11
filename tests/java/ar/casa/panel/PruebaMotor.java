package ar.casa.panel;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

/**
 * Prueba de la app del celu contra un panel de verdad (el de las pruebas, con el router de mentira).
 * La corre tests/test_app_celu.py: le pasa la dirección del panel y el PIN de la casa.
 * Desde el punto de vista del panel, este "celu" es otro equipo de la casa: tiene que pedir el PIN.
 */
public class PruebaMotor {
    static int fallas = 0;

    static void ver(boolean cond, String que) {
        System.out.println((cond ? "  OK    " : "  FALLA ") + que);
        if (!cond) fallas++;
    }

    static class EntornoPrueba implements Entorno {
        final Path dir;
        String clave;

        EntornoPrueba(Path dir) { this.dir = dir; }

        public String leer(String n) {
            try {
                Path p = dir.resolve(n);
                return Files.exists(p) ? new String(Files.readAllBytes(p), StandardCharsets.UTF_8) : null;
            } catch (IOException e) {
                return null;
            }
        }

        public void guardar(String n, String c) {
            try { Files.write(dir.resolve(n), c.getBytes(StandardCharsets.UTF_8)); } catch (IOException e) { throw new RuntimeException(e); }
        }

        public String clave() { return clave; }
        public void guardarClave(String c) { clave = c; }
        public boolean enWifi() { return true; }
        public String miIp() { return "192.168.0.20"; }
        public Map<String, Object> wifi() { return Json.mapa("rssi", -50L, "enlace_mbps", 400L, "frecuencia_mhz", 5180L); }
        public void anotar(String m) { System.out.println("          [app] " + m); }
    }

    static Map<String, Object> pedir(Motor m, String metodo, String ruta, String cuerpo, int[] estado) {
        Motor.Respuesta r = m.atender(metodo, ruta, cuerpo);
        estado[0] = r.estado;
        return Json.objeto(r.json);
    }

    public static void main(String[] args) throws Exception {
        String compu = args[0];
        String pin = args[1];
        Path dir = Files.createTempDirectory("app-celu");
        EntornoPrueba ent = new EntornoPrueba(dir);
        Motor m = new Motor(ent);
        m.compu = compu;
        m.routerBase = "https://127.0.0.1:9";
        m.routerHost = "127.0.0.1";
        int[] st = new int[1];

        System.out.println("1) Con la compu prendida, la app muestra lo que dice la compu");
        Map<String, Object> e = pedir(m, "GET", "api/estado", null, st);
        ver("compu".equals(e.get("modo")), "modo compu (" + e.get("modo") + ")");
        List<Object> lista = Json.lis(Json.obj(e.get("dispositivos")).get("lista"));
        ver(lista.size() == 4, "trae los 4 equipos del router de mentira (" + lista.size() + ")");
        ver(!Json.si(Json.obj(e.get("acceso")).get("autorizado")), "la compu dice que este celu todavía no está autorizado");

        System.out.println("2) Sin el PIN, los botones no hacen nada");
        Map<String, Object> r = pedir(m, "POST", "api/nombre", "{\"mac\":\"AA:BB:CC:00:00:03\",\"nombre\":\"Tele del living\"}", st);
        ver(st[0] == 403 && Json.si(r.get("necesita_pin")), "cambiar un nombre pide el PIN (" + st[0] + ")");
        r = pedir(m, "POST", "api/bloquear", "{\"mac\":\"AA:BB:CC:00:00:03\",\"bloquear\":true}", st);
        ver(st[0] == 403 && Json.si(r.get("necesita_pin")), "cortar internet pide el PIN (" + st[0] + ")");
        r = pedir(m, "POST", "api/accion", "{\"id\":\"reiniciar-router\",\"confirmado\":true}", st);
        ver(st[0] == 403, "reiniciar el router pide el PIN (" + st[0] + ")");
        e = pedir(m, "GET", "api/estado", null, st);
        boolean cambio = false;
        for (Object o : Json.lis(Json.obj(e.get("dispositivos")).get("lista"))) {
            if ("Tele del living".equals(Json.obj(o).get("nombre"))) cambio = true;
        }
        ver(!cambio, "el nombre no se cambió (ni en la compu ni en el celu)");

        System.out.println("3) Con el PIN equivocado no entra");
        r = pedir(m, "POST", "api/acceso/entrar", "{\"pin\":\"0000\",\"nombre\":\"Celu de prueba\"}", st);
        ver(st[0] == 403 && !Json.si(r.get("ok")), "PIN equivocado rechazado: " + r.get("mensaje"));
        ver(ent.leer(Motor.LLAVE_COMPU) == null, "no guardó ninguna llave");

        System.out.println("4) Con el PIN correcto, el celu queda autorizado");
        r = pedir(m, "POST", "api/acceso/entrar", "{\"pin\":\"" + pin + "\",\"nombre\":\"Celu de prueba\"}", st);
        ver(st[0] == 200 && Json.si(r.get("ok")), "PIN correcto: " + r.get("mensaje"));
        ver(r.get("llave") == null, "la llave no se le pasa a la página");
        String llave = ent.leer(Motor.LLAVE_COMPU);
        ver(llave != null && llave.length() > 20, "la llave quedó guardada en la app");
        e = pedir(m, "GET", "api/estado", null, st);
        ver(Json.si(Json.obj(e.get("acceso")).get("autorizado")), "la compu ahora lo ve autorizado");

        System.out.println("5) Ahora los botones funcionan");
        r = pedir(m, "POST", "api/nombre", "{\"mac\":\"AA:BB:CC:00:00:03\",\"nombre\":\"Tele del living\"}", st);
        ver(st[0] == 200 && Json.si(r.get("ok")), "cambia el nombre (" + st[0] + ")");
        e = pedir(m, "GET", "api/estado", null, st);
        cambio = false;
        for (Object o : Json.lis(Json.obj(e.get("dispositivos")).get("lista"))) {
            if ("Tele del living".equals(Json.obj(o).get("nombre"))) cambio = true;
        }
        ver(cambio, "el nombre nuevo se ve");
        r = pedir(m, "GET", "api/seguridad", null, st);
        ver(st[0] == 200, "la página de seguridad responde (" + st[0] + ")");
        r = pedir(m, "GET", "api/historial", null, st);
        ver(st[0] == 200 && r.get("sesiones") != null, "el historial responde (" + st[0] + ")");

        System.out.println("6) Con la compu apagada no se puede autorizar");
        Motor sinCompu = new Motor(new EntornoPrueba(Files.createTempDirectory("app-celu-2")));
        sinCompu.compu = "127.0.0.1:9";
        sinCompu.routerBase = "https://127.0.0.1:9";
        sinCompu.routerHost = "127.0.0.1";
        r = pedir(sinCompu, "POST", "api/acceso/entrar", "{\"pin\":\"" + pin + "\"}", st);
        ver(st[0] == 503 && !Json.si(r.get("ok")), "avisa que la compu tiene que estar prendida (" + st[0] + ")");

        System.out.println(fallas == 0 ? "\nTODO OK" : "\nFALLAS: " + fallas);
        System.exit(fallas == 0 ? 0 : 1);
    }
}
