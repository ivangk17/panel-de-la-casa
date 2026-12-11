package ar.casa.panel;

/** Lo que el motor necesita del celu (en las pruebas se reemplaza por una version de mentira). */
interface Entorno {
    /** Lee un archivo de datos de la app (null si no existe). */
    String leer(String nombre);

    /** Guarda un archivo de datos de la app. */
    void guardar(String nombre, String contenido);

    /** La clave del router guardada en el celu (null si no hay). */
    String clave();

    /** Guarda (o borra, con null) la clave del router. */
    void guardarClave(String clave);

    /** true si el celu esta conectado por Wi-Fi (para no gastar datos moviles en el speed test). */
    boolean enWifi();

    /** La IP de este celu en el Wi-Fi (null si no se sabe). */
    String miIp();

    /** Datos del Wi-Fi al que esta conectado el celu: rssi (dBm), enlace_mbps y frecuencia_mhz. Null si no hay Wi-Fi. */
    java.util.Map<String, Object> wifi();

    /** Para avisar errores al registro (logcat en el celu). */
    void anotar(String mensaje);
}
