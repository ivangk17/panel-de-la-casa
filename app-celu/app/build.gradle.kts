plugins {
    id("com.android.application")
}

// La app muestra la misma página que el panel de la compu. Hay una sola copia (la carpeta "web" del
// panel) y Gradle la mete en la app al compilar: así nunca se desincronizan.
abstract class CopiarWeb : DefaultTask() {
    @get:InputDirectory
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val origen: DirectoryProperty

    @get:OutputDirectory
    abstract val destino: DirectoryProperty

    @TaskAction
    fun copiar() {
        val salida = destino.get().asFile
        salida.deleteRecursively()
        origen.get().asFile.copyRecursively(File(salida, "web"), overwrite = true)
        // el plano propio (plano.local.json, fuera del repo) reemplaza al de ejemplo dentro de la app
        val local = File(salida, "web/plano.local.json")
        if (local.isFile) {
            local.copyTo(File(salida, "web/plano.json"), overwrite = true)
            local.delete()
        }
    }
}

// En el repo la página está en ../panel/web; en la carpeta instalada (panel/app-celu), en ../web.
val webDelPanel: File = listOf("../panel/web", "../web")
    .map { rootProject.file(it) }
    .firstOrNull { File(it, "index.html").isFile }
    ?: throw GradleException("No encuentro la página del panel: busqué ../panel/web y ../web al lado de app-celu.")

android {
    namespace = "ar.casa.panel"
    compileSdk = 35

    defaultConfig {
        applicationId = "ar.casa.panel"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "1.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    sourceSets {
        getByName("main") {
            // los assets salen solo de la página del panel (si quedó una copia vieja en src/main/assets, se ignora)
            assets.setSrcDirs(emptyList<File>())
        }
    }
}

androidComponents {
    onVariants { variante ->
        val tarea = tasks.register<CopiarWeb>("copiarWeb" + variante.name.replaceFirstChar { it.uppercase() }) {
            origen.set(webDelPanel)
        }
        variante.sources.assets?.addGeneratedSourceDirectory(tarea, CopiarWeb::destino)
    }
}
