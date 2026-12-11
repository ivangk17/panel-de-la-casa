package ar.casa.panel;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/** Pedidos HTTP simples, con galletas (cookies) propias y redirecciones a mano. */
final class Http {

    static final class Respuesta {
        final int estado;
        final Map<String, String> cabeceras = new LinkedHashMap<>();
        final byte[] cuerpo;
        final String url;

        Respuesta(int estado, byte[] cuerpo, String url) {
            this.estado = estado;
            this.cuerpo = cuerpo;
            this.url = url;
        }

        String texto() {
            return new String(cuerpo, StandardCharsets.UTF_8);
        }

        String cabecera(String nombre) {
            for (Map.Entry<String, String> e : cabeceras.entrySet()) {
                if (e.getKey().equalsIgnoreCase(nombre)) return e.getValue();
            }
            return null;
        }
    }

    /** Un "navegador" minimo: guarda las galletas entre pedidos. */
    static final class Sesion {
        final Map<String, String> galletas = new LinkedHashMap<>();
        SSLSocketFactory ssl;            // para el router: certificado propio del modem
        String hostConfiable;            // solo a este host se le acepta el certificado propio
        int espera = 25000;

        String galletasTexto() {
            StringBuilder b = new StringBuilder();
            for (Map.Entry<String, String> e : galletas.entrySet()) {
                if (b.length() > 0) b.append("; ");
                b.append(e.getKey()).append('=').append(e.getValue());
            }
            return b.toString();
        }

        void guardarGalleta(String linea) {
            String primera = linea.split(";", 2)[0];
            int igual = primera.indexOf('=');
            if (igual <= 0) return;
            String nombre = primera.substring(0, igual).trim();
            String valor = primera.substring(igual + 1).trim();
            String resto = linea.toLowerCase();
            if (valor.isEmpty() || valor.equals("deleted") || resto.contains("max-age=0")) galletas.remove(nombre);
            else galletas.put(nombre, valor);
        }

        Respuesta pedir(String metodo, String url, Map<String, String> cabeceras, byte[] cuerpo) throws IOException {
            String actual = url;
            String met = metodo;
            byte[] datos = cuerpo;
            for (int salto = 0; salto < 6; salto++) {
                Respuesta r = uno(met, actual, cabeceras, datos);
                if (r.estado >= 300 && r.estado < 400 && r.cabecera("Location") != null) {
                    actual = new URL(new URL(actual), r.cabecera("Location")).toString();
                    if (r.estado != 307 && r.estado != 308) { met = "GET"; datos = null; }
                    continue;
                }
                return r;
            }
            throw new IOException("demasiadas redirecciones");
        }

        private Respuesta uno(String metodo, String url, Map<String, String> cabeceras, byte[] cuerpo) throws IOException {
            HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection(Proxy.NO_PROXY);
            try {
                if (c instanceof HttpsURLConnection && ssl != null) {
                    HttpsURLConnection s = (HttpsURLConnection) c;
                    s.setSSLSocketFactory(ssl);
                    final String host = hostConfiable;
                    s.setHostnameVerifier((h, sesion) -> h.equals(host));
                }
                c.setInstanceFollowRedirects(false);
                c.setConnectTimeout(Math.min(espera, 8000));
                c.setReadTimeout(espera);
                c.setUseCaches(false);
                c.setRequestMethod(metodo);
                if (cabeceras != null) for (Map.Entry<String, String> e : cabeceras.entrySet()) c.setRequestProperty(e.getKey(), e.getValue());
                if (!galletas.isEmpty()) c.setRequestProperty("Cookie", galletasTexto());
                if (cuerpo != null) {
                    c.setDoOutput(true);
                    c.setFixedLengthStreamingMode(cuerpo.length);
                    try (OutputStream o = c.getOutputStream()) { o.write(cuerpo); }
                }
                int estado = c.getResponseCode();
                Respuesta r = new Respuesta(estado, metodo.equals("HEAD") ? new byte[0] : leerTodo(c, estado), url);
                for (Map.Entry<String, List<String>> e : c.getHeaderFields().entrySet()) {
                    if (e.getKey() == null || e.getValue() == null || e.getValue().isEmpty()) continue;
                    if (e.getKey().equalsIgnoreCase("Set-Cookie")) {
                        for (String g : e.getValue()) guardarGalleta(g);
                    }
                    r.cabeceras.put(e.getKey(), e.getValue().get(0));
                }
                return r;
            } finally {
                c.disconnect();
            }
        }
    }

    static byte[] leerTodo(HttpURLConnection c, int estado) throws IOException {
        InputStream in = estado >= 400 ? c.getErrorStream() : c.getInputStream();
        if (in == null) return new byte[0];
        try (InputStream i = in) {
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int n;
            while ((n = i.read(buf)) > 0) {
                b.write(buf, 0, n);
                if (b.size() > 4 * 1024 * 1024) throw new IOException("respuesta demasiado grande");
            }
            return b.toByteArray();
        }
    }

    static byte[] formulario(Map<String, String> campos) {
        StringBuilder b = new StringBuilder();
        try {
            for (Map.Entry<String, String> e : campos.entrySet()) {
                if (b.length() > 0) b.append('&');
                b.append(URLEncoder.encode(e.getKey(), "UTF-8")).append('=').append(URLEncoder.encode(e.getValue(), "UTF-8"));
            }
        } catch (java.io.UnsupportedEncodingException imposible) {
            throw new IllegalStateException(imposible);
        }
        return b.toString().getBytes(StandardCharsets.UTF_8);
    }

    /**
     * Acepta el certificado propio del modem (solo se usa con la sesion del router) y anota su huella,
     * para comprobar despues que es el router de casa y no otro con la misma direccion.
     */
    static final class Huella {
        volatile String valor;
    }

    static SSLSocketFactory confiarEnTodo(Huella huella) {
        try {
            TrustManager[] tm = {new X509TrustManager() {
                @Override public void checkClientTrusted(X509Certificate[] c, String a) {}
                @Override public void checkServerTrusted(X509Certificate[] c, String a) {
                    if (huella != null && c != null && c.length > 0) {
                        try {
                            byte[] d = java.security.MessageDigest.getInstance("SHA-256").digest(c[0].getEncoded());
                            StringBuilder b = new StringBuilder();
                            for (byte x : d) b.append(String.format("%02x", x));
                            huella.valor = b.toString();
                        } catch (Exception e) {
                            huella.valor = null;
                        }
                    }
                }
                @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            }};
            SSLContext ctx = SSLContext.getInstance("TLS");
            ctx.init(null, tm, new SecureRandom());
            return ctx.getSocketFactory();
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    /** Pedido simple, sin galletas (para la compu y para los botones extra). */
    static Respuesta simple(String metodo, String url, Map<String, String> cabeceras, byte[] cuerpo,
                            int esperaConexion, int esperaLectura) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection(Proxy.NO_PROXY);
        try {
            c.setConnectTimeout(esperaConexion);
            c.setReadTimeout(esperaLectura);
            c.setUseCaches(false);
            c.setRequestMethod(metodo);
            if (cabeceras != null) for (Map.Entry<String, String> e : cabeceras.entrySet()) c.setRequestProperty(e.getKey(), e.getValue());
            if (cuerpo != null) {
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(cuerpo.length);
                try (OutputStream o = c.getOutputStream()) { o.write(cuerpo); }
            }
            int estado = c.getResponseCode();
            Respuesta r = new Respuesta(estado, leerTodo(c, estado), url);
            for (Map.Entry<String, List<String>> e : c.getHeaderFields().entrySet()) {
                if (e.getKey() != null && e.getValue() != null && !e.getValue().isEmpty()) r.cabeceras.put(e.getKey(), e.getValue().get(0));
            }
            return r;
        } finally {
            c.disconnect();
        }
    }
}
