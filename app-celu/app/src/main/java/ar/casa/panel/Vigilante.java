package ar.casa.panel;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.util.Log;

import java.util.List;
import java.util.Map;

/**
 * Vigilante del Wi-Fi: cada hora (con el celu en un Wi-Fi) revisa quien esta conectado y avisa
 * si aparece un equipo que nunca se vio. Usa la compu si esta prendida; si no, el router directo.
 */
public class Vigilante extends JobService {
    static final int TRABAJO = 1;
    static final String CANAL = "equipos";
    private static final long HORA = 60L * 60L * 1000L;

    private Thread hilo;

    static void programar(Context c) {
        JobScheduler js = c.getSystemService(JobScheduler.class);
        if (js == null || js.getPendingJob(TRABAJO) != null) return;
        JobInfo info = new JobInfo.Builder(TRABAJO, new ComponentName(c, Vigilante.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
                .setPeriodic(HORA)
                .setPersisted(true)
                .build();
        js.schedule(info);
    }

    static void cancelar(Context c) {
        JobScheduler js = c.getSystemService(JobScheduler.class);
        if (js != null) js.cancel(TRABAJO);
    }

    static void crearCanal(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null) return;
        NotificationChannel canal = new NotificationChannel(CANAL, "Equipos nuevos en el Wi‑Fi", NotificationManager.IMPORTANCE_DEFAULT);
        canal.setDescription("Aviso cuando se conecta a tu Wi‑Fi un equipo que nunca se vio.");
        nm.createNotificationChannel(canal);
    }

    @Override
    public boolean onStartJob(JobParameters p) {
        hilo = new Thread(() -> {
            try {
                if (Casa.avisosPrendidos(this)) {
                    Motor m = Casa.motor(this);
                    List<Map<String, Object>> nuevos = m.vigilar();
                    if (!nuevos.isEmpty()) notificar(this, m, nuevos);
                }
            } catch (RuntimeException e) {
                Log.w("Casa", "Vigilante", e);
            }
            jobFinished(p, false);
        }, "vigilante");
        hilo.start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters p) {
        if (hilo != null) hilo.interrupt();
        return true;
    }

    static void notificar(Context c, Motor m, List<Map<String, Object>> nuevos) {
        if (Build.VERSION.SDK_INT >= 33
                && c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null) return;
        crearCanal(c);
        String titulo;
        String texto;
        if (nuevos.size() == 1) {
            titulo = "Se conectó un equipo nuevo";
            texto = m.nombreVisible(nuevos.get(0)) + ". Tocá para verlo.";
        } else {
            titulo = "Se conectaron " + nuevos.size() + " equipos nuevos";
            StringBuilder b = new StringBuilder();
            for (int i = 0; i < Math.min(3, nuevos.size()); i++) {
                if (i > 0) b.append(", ");
                b.append(m.nombreVisible(nuevos.get(i)));
            }
            if (nuevos.size() > 3) b.append(" y otros");
            texto = b + ". Tocá para verlos.";
        }
        Intent abrir = new Intent(c, Principal.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(c, 0, abrir, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification n = new Notification.Builder(c, CANAL)
                .setSmallIcon(R.drawable.ic_aviso)
                .setColor(0xFFF5B83D)
                .setContentTitle(titulo)
                .setContentText(texto)
                .setStyle(new Notification.BigTextStyle().bigText(texto))
                .setContentIntent(pi)
                .setAutoCancel(true)
                .build();
        nm.notify((int) (System.currentTimeMillis() % 1_000_000L), n);
    }
}
