package ar.casa.panel;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.concurrent.atomic.AtomicLong;
import java.util.regex.Pattern;

/** Speed test contra Cloudflare, igual que el de la compu: demora, bajada y subida. */
final class Velocidad {

    static final Map<String, String> CIUDADES = new HashMap<>();

    static {
        CIUDADES.put("EZE", "Buenos Aires (Ezeiza)");
        CIUDADES.put("COR", "Córdoba");
        CIUDADES.put("ROS", "Rosario");
        CIUDADES.put("SCL", "Santiago de Chile");
        CIUDADES.put("GRU", "San Pablo");
        CIUDADES.put("MVD", "Montevideo");
        CIUDADES.put("ASU", "Asunción");
        CIUDADES.put("LIM", "Lima");
    }

    /** Para mostrar la medicion en vivo (el velocimetro). */
    interface Progreso {
        void ping(double ms);
        void carga(boolean subida, double mbps);
    }

    Progreso progreso;

    private static final Pattern COLO = Pattern.compile("[A-Z]{3}");
    private final String base;
    private final double segundos;

    Velocidad(String base, double segundos) {
        this.base = base.replaceAll("/+$", "");
        this.segundos = segundos;
    }

    private HttpURLConnection abrir(String ruta, String metodo) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(base + ruta).openConnection(Proxy.NO_PROXY);
        c.setConnectTimeout(8000);
        c.setReadTimeout(20000);
        c.setRequestMethod(metodo);
        c.setRequestProperty("User-Agent", "CasaApp/1.0");
        c.setUseCaches(false);
        return c;
    }

    /** Devuelve {demora mediana, variacion, centro de Cloudflare}. */
    Object[] latencia() throws IOException {
        List<Double> tiempos = new ArrayList<>();
        String colo = null;
        for (int i = 0; i < 11; i++) {
            long t0 = System.nanoTime();
            HttpURLConnection c = abrir("/__down?bytes=0", "GET");
            try (InputStream in = c.getInputStream()) {
                while (in.read() >= 0) { /* vacio */ }
            }
            double ms = (System.nanoTime() - t0) / 1e6;
            if (colo == null) {
                String ray = c.getHeaderField("cf-ray");
                String sufijo = ray == null ? "" : ray.substring(ray.lastIndexOf('-') + 1);
                colo = c.getHeaderField("cf-meta-colo");
                if (colo == null && COLO.matcher(sufijo).matches()) colo = sufijo;
            }
            if (i > 0) {
                tiempos.add(ms); // el primero incluye abrir la conexion: no cuenta
                if (progreso != null) {
                    List<Double> o = new ArrayList<>(tiempos);
                    Collections.sort(o);
                    progreso.ping(o.get(o.size() / 2));
                }
            }
        }
        double jitter = 0;
        for (int i = 1; i < tiempos.size(); i++) jitter += Math.abs(tiempos.get(i) - tiempos.get(i - 1));
        jitter /= Math.max(1, tiempos.size() - 1);
        List<Double> orden = new ArrayList<>(tiempos);
        Collections.sort(orden);
        int n = orden.size();
        double mediana = n % 2 == 1 ? orden.get(n / 2) : (orden.get(n / 2 - 1) + orden.get(n / 2)) / 2;
        return new Object[]{mediana, jitter, colo};
    }

    /** Mbps de bajada o de subida, con 4 conexiones a la vez. Se descarta el primer segundo y medio. */
    double carga(boolean subida) throws InterruptedException {
        final AtomicLong contador = new AtomicLong();
        final long inicio = System.nanoTime();
        final long fin = inicio + (long) ((segundos + 1.5) * 1e9);
        final byte[] cuerpo = new byte[2 * 1024 * 1024];
        new Random().nextBytes(cuerpo);
        List<Thread> hilos = new ArrayList<>();
        for (int h = 0; h < 4; h++) {
            Thread t = new Thread(() -> {
                byte[] buf = new byte[65536];
                while (System.nanoTime() < fin) {
                    try {
                        if (subida) {
                            HttpURLConnection c = abrir("/__up", "POST");
                            c.setDoOutput(true);
                            c.setFixedLengthStreamingMode(cuerpo.length);
                            c.setRequestProperty("Content-Type", "application/octet-stream");
                            try (OutputStream o = c.getOutputStream()) { o.write(cuerpo); }
                            try (InputStream in = c.getInputStream()) { while (in.read(buf) > 0) { /* vacio */ } }
                            contador.addAndGet(cuerpo.length);
                        } else {
                            HttpURLConnection c = abrir("/__down?bytes=25000000", "GET");
                            try (InputStream in = c.getInputStream()) {
                                int n;
                                while (System.nanoTime() < fin && (n = in.read(buf)) > 0) contador.addAndGet(n);
                            }
                            c.disconnect();
                        }
                    } catch (IOException e) {
                        try { Thread.sleep(200); } catch (InterruptedException ie) { return; }
                    }
                }
            });
            t.setDaemon(true);
            t.start();
            hilos.add(t);
        }
        List<long[]> muestras = new ArrayList<>();
        while (System.nanoTime() < fin) {
            Thread.sleep(250);
            long[] m = {System.nanoTime(), contador.get()};
            muestras.add(m);
            if (progreso != null) {
                // velocidad del ultimo segundo, para la aguja
                long[] antes = muestras.get(0);
                for (long[] x : muestras) if (m[0] - x[0] >= 1_000_000_000L) antes = x;
                if (m[0] > antes[0]) progreso.carga(subida, (m[1] - antes[1]) * 8.0 / ((m[0] - antes[0]) / 1e9) / 1e6);
            }
        }
        for (Thread t : hilos) t.join(25000);
        long[] primera = null, ultima = null;
        for (long[] m : muestras) {
            if ((m[0] - inicio) / 1e9 < 1.5) continue;
            if (primera == null) primera = m;
            ultima = m;
        }
        if (primera == null || ultima == null || ultima == primera) return 0;
        return (ultima[1] - primera[1]) * 8.0 / ((ultima[0] - primera[0]) / 1e9) / 1e6;
    }

    /** Mbps bajando desde una URL (la compu) con varias conexiones a la vez; no gasta internet. */
    static double cargaUrl(String url, int conexiones, double segundos) throws InterruptedException {
        final AtomicLong contador = new AtomicLong();
        final long inicio = System.nanoTime();
        final long fin = inicio + (long) ((segundos + 0.7) * 1e9);
        List<Thread> hilos = new ArrayList<>();
        for (int h = 0; h < conexiones; h++) {
            Thread t = new Thread(() -> {
                byte[] buf = new byte[65536];
                while (System.nanoTime() < fin) {
                    try {
                        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection(Proxy.NO_PROXY);
                        c.setConnectTimeout(3000);
                        c.setReadTimeout(5000);
                        c.setUseCaches(false);
                        try (InputStream in = c.getInputStream()) {
                            int n;
                            while (System.nanoTime() < fin && (n = in.read(buf)) > 0) contador.addAndGet(n);
                        }
                        c.disconnect();
                    } catch (IOException e) {
                        return;
                    }
                }
            });
            t.setDaemon(true);
            t.start();
            hilos.add(t);
        }
        long[] primera = null, ultima = null;
        while (System.nanoTime() < fin) {
            Thread.sleep(200);
            long[] m = {System.nanoTime(), contador.get()};
            if ((m[0] - inicio) / 1e9 < 0.7) continue; // el arranque no cuenta
            if (primera == null) primera = m;
            ultima = m;
        }
        for (Thread t : hilos) t.join(6000);
        if (primera == null || ultima == null || ultima == primera) return 0;
        return (ultima[1] - primera[1]) * 8.0 / ((ultima[0] - primera[0]) / 1e9) / 1e6;
    }

    static double redondear(double v) {
        return Math.round(v * 10) / 10.0;
    }
}
