package ar.casa.panel;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * La app "Casa": muestra la misma pantalla del panel (guardada adentro de la app) y le pasa
 * los pedidos al Motor, que le pregunta a la compu o, si esta apagada, directo al router.
 */
public class Principal extends Activity {

    /** Direccion interna de la app (reservada por Android: nunca sale a internet). */
    static final String HOST = "appassets.androidplatform.net";
    private static final String TAG = "Casa";

    private WebView web;
    private Motor motor;
    private SharedPreferences prefs;
    private final ExecutorService hilos = Executors.newFixedThreadPool(4);
    private boolean cargando;

    private final BroadcastReceiver bateria = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent i) {
            cargando = i.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0;
            aplicarPantalla();
        }
    };

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override
    protected void onCreate(Bundle guardado) {
        super.onCreate(guardado);
        prefs = getSharedPreferences("casa", MODE_PRIVATE);
        motor = Casa.motor(this);
        prepararVigilante();

        web = new WebView(this);
        web.setBackgroundColor(0xFF101A2E);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        web.addJavascriptInterface(new Puente(), "CasaNativa");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest pedido) {
                Uri u = pedido.getUrl();
                if (!HOST.equals(u.getHost())) return null;
                return archivo(u.getPath());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest pedido) {
                Uri u = pedido.getUrl();
                if (HOST.equals(u.getHost())) return false;
                // "Abrir el router" y cualquier otro enlace: en el navegador del celu
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                } catch (RuntimeException e) {
                    Log.w(TAG, "No pude abrir " + u, e);
                }
                return true;
            }
        });
        setContentView(web);
        web.loadUrl("https://" + HOST + "/index.html");
    }

    /** Sirve los archivos de la pantalla (index.html, app.js, estilo.css...) desde adentro de la app. */
    private WebResourceResponse archivo(String ruta) {
        if (ruta == null || ruta.isEmpty() || ruta.equals("/")) ruta = "/index.html";
        Map<String, String> cab = new HashMap<>();
        cab.put("Cache-Control", "no-cache");
        if (ruta.contains("..")) {
            return new WebResourceResponse("text/plain", "utf-8", 404, "No existe", cab, new ByteArrayInputStream(new byte[0]));
        }
        try {
            InputStream in = getAssets().open("web" + ruta);
            String tipo = tipo(ruta);
            boolean texto = tipo.startsWith("text/") || tipo.contains("javascript") || tipo.contains("json") || tipo.contains("svg");
            return new WebResourceResponse(tipo, texto ? "utf-8" : null, 200, "OK", cab, in);
        } catch (IOException e) {
            return new WebResourceResponse("text/plain", "utf-8", 404, "No existe", cab, new ByteArrayInputStream(new byte[0]));
        }
    }

    private static String tipo(String ruta) {
        String r = ruta.toLowerCase();
        if (r.endsWith(".html")) return "text/html";
        if (r.endsWith(".js")) return "text/javascript";
        if (r.endsWith(".css")) return "text/css";
        if (r.endsWith(".json") || r.endsWith(".webmanifest")) return "application/json";
        if (r.endsWith(".svg")) return "image/svg+xml";
        if (r.endsWith(".png")) return "image/png";
        if (r.endsWith(".woff2")) return "font/woff2";
        return "application/octet-stream";
    }

    // ---------------------------------------------------------------- vigilante (avisos de equipos nuevos)
    private void prepararVigilante() {
        Vigilante.crearCanal(this);
        if (!Casa.avisosPrendidos(this)) return;
        Vigilante.programar(this);
        // Android 13 o mas nuevo: hay que pedir permiso para mostrar notificaciones (una sola vez)
        if (Build.VERSION.SDK_INT >= 33 && !prefs.getBoolean("pidio_avisos", false)
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            prefs.edit().putBoolean("pidio_avisos", true).apply();
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
    }

    // ---------------------------------------------------------------- pantalla prendida mientras carga
    private void aplicarPantalla() {
        if (prefs.getBoolean("pantalla", true) && cargando) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        IntentFilter filtro = new IntentFilter(Intent.ACTION_BATTERY_CHANGED);
        Intent i = Build.VERSION.SDK_INT >= 33
                ? registerReceiver(bateria, filtro, Context.RECEIVER_NOT_EXPORTED)
                : registerReceiver(bateria, filtro);
        if (i != null) cargando = i.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0;
        aplicarPantalla();
        web.onResume();
    }

    @Override
    protected void onPause() {
        try { unregisterReceiver(bateria); } catch (IllegalArgumentException ignorado) { /* ya estaba */ }
        web.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        hilos.shutdownNow();
        if (web != null) {
            web.removeJavascriptInterface("CasaNativa");
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }

    @SuppressWarnings("deprecation")
    @Override
    public void onBackPressed() {
        // si hay un cartel abierto en la pantalla, "atras" lo cierra; si no, sale de la app
        web.evaluateJavascript("window.__casaAtras ? window.__casaAtras() : false", valor -> {
            if (!"true".equals(valor)) Principal.super.onBackPressed();
        });
    }

    // ---------------------------------------------------------------- lo que la pantalla puede pedirle a la app
    final class Puente {
        @JavascriptInterface
        public void pedir(String id, String metodo, String ruta, String cuerpo) {
            hilos.execute(() -> {
                Motor.Respuesta r = motor.atender(metodo, ruta, cuerpo);
                String js = "window.__casaRespuesta(" + Json.escribir(id) + "," + r.estado + "," + Json.escribir(r.json) + ")";
                runOnUiThread(() -> {
                    if (web != null) web.evaluateJavascript(js, null);
                });
            });
        }

        @JavascriptInterface
        public void pantalla(boolean prendida) {
            prefs.edit().putBoolean("pantalla", prendida).apply();
            runOnUiThread(Principal.this::aplicarPantalla);
        }

        @JavascriptInterface
        public boolean pantallaPrendida() {
            return prefs.getBoolean("pantalla", true);
        }

        @JavascriptInterface
        public void avisos(boolean prendidos) {
            prefs.edit().putBoolean("avisos", prendidos).apply();
            runOnUiThread(() -> {
                if (prendidos) prepararVigilante();
                else Vigilante.cancelar(Principal.this);
            });
        }

        @JavascriptInterface
        public boolean avisosPrendidos() {
            return Casa.avisosPrendidos(Principal.this);
        }
    }
}
