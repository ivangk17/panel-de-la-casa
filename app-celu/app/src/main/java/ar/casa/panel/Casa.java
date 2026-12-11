package ar.casa.panel;

import android.content.Context;

/** Un solo Motor para toda la app (la pantalla y el vigilante de cada hora comparten los mismos datos). */
final class Casa {
    private static Motor motor;

    private Casa() {}

    static synchronized Motor motor(Context c) {
        if (motor == null) motor = new Motor(new EntornoAndroid(c));
        return motor;
    }

    static boolean avisosPrendidos(Context c) {
        return c.getSharedPreferences("casa", Context.MODE_PRIVATE).getBoolean("avisos", true);
    }
}
