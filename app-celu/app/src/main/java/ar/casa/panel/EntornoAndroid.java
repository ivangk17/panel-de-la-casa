package ar.casa.panel;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.util.Log;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.net.Inet4Address;
import java.nio.charset.StandardCharsets;

/** Lo que el motor necesita del celu: archivos de la app, la clave guardada y el estado del Wi-Fi. */
final class EntornoAndroid implements Entorno {
    private static final String TAG = "Casa";
    private static final Object ARCHIVOS = new Object();

    private final Context ctx;
    private final SharedPreferences prefs;

    EntornoAndroid(Context c) {
        ctx = c.getApplicationContext();
        prefs = ctx.getSharedPreferences("casa", Context.MODE_PRIVATE);
    }

    @Override
    public String leer(String nombre) {
        synchronized (ARCHIVOS) {
            File f = new File(ctx.getFilesDir(), nombre);
            if (!f.exists()) return null;
            try (FileInputStream in = new FileInputStream(f)) {
                ByteArrayOutputStream b = new ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                int n;
                while ((n = in.read(buf)) > 0) b.write(buf, 0, n);
                return new String(b.toByteArray(), StandardCharsets.UTF_8);
            } catch (IOException e) {
                Log.w(TAG, "No pude leer " + nombre, e);
                return null;
            }
        }
    }

    @Override
    public void guardar(String nombre, String contenido) {
        synchronized (ARCHIVOS) {
            File tmp = new File(ctx.getFilesDir(), nombre + ".tmp");
            try (FileOutputStream o = new FileOutputStream(tmp)) {
                o.write(contenido.getBytes(StandardCharsets.UTF_8));
            } catch (IOException e) {
                Log.w(TAG, "No pude guardar " + nombre, e);
                return;
            }
            if (!tmp.renameTo(new File(ctx.getFilesDir(), nombre))) Log.w(TAG, "No pude reemplazar " + nombre);
        }
    }

    @Override
    public String clave() {
        return prefs.getString("clave_router", null);
    }

    @Override
    public void guardarClave(String clave) {
        if (clave == null) prefs.edit().remove("clave_router").apply();
        else prefs.edit().putString("clave_router", clave).apply();
    }

    @Override
    public boolean enWifi() {
        ConnectivityManager cm = ctx.getSystemService(ConnectivityManager.class);
        Network n = cm == null ? null : cm.getActiveNetwork();
        NetworkCapabilities c = n == null ? null : cm.getNetworkCapabilities(n);
        return c != null && c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
    }

    @Override
    public String miIp() {
        ConnectivityManager cm = ctx.getSystemService(ConnectivityManager.class);
        Network n = cm == null ? null : cm.getActiveNetwork();
        LinkProperties lp = n == null ? null : cm.getLinkProperties(n);
        if (lp == null) return null;
        for (LinkAddress la : lp.getLinkAddresses()) {
            if (la.getAddress() instanceof Inet4Address) return la.getAddress().getHostAddress();
        }
        return null;
    }

    @Override
    public java.util.Map<String, Object> wifi() {
        ConnectivityManager cm = ctx.getSystemService(ConnectivityManager.class);
        Network n = cm == null ? null : cm.getActiveNetwork();
        NetworkCapabilities c = n == null ? null : cm.getNetworkCapabilities(n);
        if (c == null || !c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return null;
        java.util.Map<String, Object> m = new java.util.LinkedHashMap<>();
        android.net.wifi.WifiInfo w = null;
        if (android.os.Build.VERSION.SDK_INT >= 29 && c.getTransportInfo() instanceof android.net.wifi.WifiInfo) {
            w = (android.net.wifi.WifiInfo) c.getTransportInfo();
        } else {
            android.net.wifi.WifiManager wm = ctx.getSystemService(android.net.wifi.WifiManager.class);
            if (wm != null) w = wm.getConnectionInfo();
        }
        int rssi = w != null ? w.getRssi() : Integer.MIN_VALUE;
        if ((rssi <= -127 || rssi >= 0) && android.os.Build.VERSION.SDK_INT >= 29) rssi = c.getSignalStrength();
        m.put("rssi", rssi > -127 && rssi < 0 ? (Object) (long) rssi : null);
        m.put("enlace_mbps", w != null && w.getLinkSpeed() > 0 ? (Object) (long) w.getLinkSpeed() : null);
        m.put("frecuencia_mhz", w != null && w.getFrequency() > 0 ? (Object) (long) w.getFrequency() : null);
        return m;
    }

    @Override
    public void anotar(String mensaje) {
        Log.i(TAG, mensaje);
    }
}
