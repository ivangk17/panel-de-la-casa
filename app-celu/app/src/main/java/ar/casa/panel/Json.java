package ar.casa.panel;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** JSON minimo (sin librerias): objetos como Map, listas como List, numeros como Double o Long. */
final class Json {
    private Json() {}

    // ---------------------------------------------------------------- leer
    static Object leer(String texto) {
        Lector l = new Lector(texto == null ? "" : texto);
        l.espacios();
        Object v = l.valor();
        l.espacios();
        if (l.i != l.s.length()) throw new IllegalArgumentException("JSON con basura al final");
        return v;
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> objeto(String texto) {
        Object v = leer(texto);
        if (!(v instanceof Map)) throw new IllegalArgumentException("se esperaba un objeto JSON");
        return (Map<String, Object>) v;
    }

    private static final class Lector {
        final String s;
        int i;

        Lector(String s) { this.s = s; }

        void espacios() {
            while (i < s.length() && Character.isWhitespace(s.charAt(i))) i++;
        }

        Object valor() {
            if (i >= s.length()) throw new IllegalArgumentException("JSON incompleto");
            char c = s.charAt(i);
            switch (c) {
                case '{': return objeto();
                case '[': return lista();
                case '"': return cadena();
                case 't': literal("true"); return Boolean.TRUE;
                case 'f': literal("false"); return Boolean.FALSE;
                case 'n': literal("null"); return null;
                default: return numero();
            }
        }

        void literal(String p) {
            if (!s.startsWith(p, i)) throw new IllegalArgumentException("JSON invalido en " + i);
            i += p.length();
        }

        Map<String, Object> objeto() {
            Map<String, Object> m = new LinkedHashMap<>();
            i++;
            espacios();
            if (i < s.length() && s.charAt(i) == '}') { i++; return m; }
            while (true) {
                espacios();
                String k = cadena();
                espacios();
                if (i >= s.length() || s.charAt(i) != ':') throw new IllegalArgumentException("falta ':' en " + i);
                i++;
                espacios();
                m.put(k, valor());
                espacios();
                if (i >= s.length()) throw new IllegalArgumentException("objeto sin cerrar");
                char c = s.charAt(i++);
                if (c == '}') return m;
                if (c != ',') throw new IllegalArgumentException("falta ',' en " + (i - 1));
            }
        }

        List<Object> lista() {
            List<Object> l = new ArrayList<>();
            i++;
            espacios();
            if (i < s.length() && s.charAt(i) == ']') { i++; return l; }
            while (true) {
                espacios();
                l.add(valor());
                espacios();
                if (i >= s.length()) throw new IllegalArgumentException("lista sin cerrar");
                char c = s.charAt(i++);
                if (c == ']') return l;
                if (c != ',') throw new IllegalArgumentException("falta ',' en " + (i - 1));
            }
        }

        String cadena() {
            if (s.charAt(i) != '"') throw new IllegalArgumentException("se esperaba texto en " + i);
            i++;
            StringBuilder b = new StringBuilder();
            while (true) {
                if (i >= s.length()) throw new IllegalArgumentException("texto sin cerrar");
                char c = s.charAt(i++);
                if (c == '"') return b.toString();
                if (c != '\\') { b.append(c); continue; }
                char e = s.charAt(i++);
                switch (e) {
                    case 'b': b.append('\b'); break;
                    case 'f': b.append('\f'); break;
                    case 'n': b.append('\n'); break;
                    case 'r': b.append('\r'); break;
                    case 't': b.append('\t'); break;
                    case 'u': b.append((char) Integer.parseInt(s.substring(i, i + 4), 16)); i += 4; break;
                    default: b.append(e);
                }
            }
        }

        Object numero() {
            int ini = i;
            while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) i++;
            String t = s.substring(ini, i);
            if (t.isEmpty()) throw new IllegalArgumentException("JSON invalido en " + ini);
            if (t.indexOf('.') < 0 && t.indexOf('e') < 0 && t.indexOf('E') < 0) {
                try { return Long.parseLong(t); } catch (NumberFormatException ignorado) { /* sigue como double */ }
            }
            return Double.parseDouble(t);
        }
    }

    // ---------------------------------------------------------------- escribir
    static String escribir(Object v) {
        StringBuilder b = new StringBuilder();
        escribir(b, v);
        return b.toString();
    }

    @SuppressWarnings("unchecked")
    private static void escribir(StringBuilder b, Object v) {
        if (v == null) { b.append("null"); return; }
        if (v instanceof String) { texto(b, (String) v); return; }
        if (v instanceof Boolean) { b.append(v.toString()); return; }
        if (v instanceof Double || v instanceof Float) {
            double d = ((Number) v).doubleValue();
            if (Double.isNaN(d) || Double.isInfinite(d)) { b.append("null"); return; }
            if (d == Math.rint(d) && Math.abs(d) < 1e15) b.append((long) d).append(".0");
            else b.append(d);
            return;
        }
        if (v instanceof Number) { b.append(v.toString()); return; }
        if (v instanceof Map) {
            b.append('{');
            boolean primero = true;
            for (Map.Entry<String, Object> e : ((Map<String, Object>) v).entrySet()) {
                if (!primero) b.append(',');
                primero = false;
                texto(b, e.getKey());
                b.append(':');
                escribir(b, e.getValue());
            }
            b.append('}');
            return;
        }
        if (v instanceof List) {
            b.append('[');
            boolean primero = true;
            for (Object o : (List<Object>) v) {
                if (!primero) b.append(',');
                primero = false;
                escribir(b, o);
            }
            b.append(']');
            return;
        }
        texto(b, v.toString());
    }

    private static void texto(StringBuilder b, String s) {
        b.append('"');
        for (int k = 0; k < s.length(); k++) {
            char c = s.charAt(k);
            switch (c) {
                case '"': b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                case '<': b.append("\\u003c"); break;          // seguro dentro de HTML/JS
                case ' ': b.append("\\u2028"); break;     // seguro dentro de JavaScript
                case ' ': b.append("\\u2029"); break;
                default:
                    if (c < 0x20) b.append(String.format("\\u%04x", (int) c));
                    else b.append(c);
            }
        }
        b.append('"');
    }

    // ---------------------------------------------------------------- ayudas
    static Map<String, Object> mapa(Object... claveValor) {
        Map<String, Object> m = new LinkedHashMap<>();
        for (int k = 0; k + 1 < claveValor.length; k += 2) m.put((String) claveValor[k], claveValor[k + 1]);
        return m;
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> obj(Object v) {
        return v instanceof Map ? (Map<String, Object>) v : new LinkedHashMap<>();
    }

    @SuppressWarnings("unchecked")
    static List<Object> lis(Object v) {
        return v instanceof List ? (List<Object>) v : new ArrayList<>();
    }

    static String txt(Object v) {
        return v == null ? null : v.toString();
    }

    static boolean si(Object v) {
        return Boolean.TRUE.equals(v);
    }

    static double num(Object v, double defecto) {
        return v instanceof Number ? ((Number) v).doubleValue() : defecto;
    }
}
