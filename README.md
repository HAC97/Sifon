# sifón

Descargador local de video y audio para Windows. Pegás el enlace de un video, elegís video (con la calidad que quieras) o solo audio (MP3, M4A u Opus) y bajás el archivo. Corre en tu computadora: un servidor FastAPI con [yt-dlp](https://github.com/yt-dlp/yt-dlp) y una página web propia que abrís en tu navegador. No hay cuentas, ni nube, ni anuncios.

![sifón con un video encontrado, listo para descargar](docs/screenshot.png)

- Los archivos se preparan en la carpeta temporal de tu equipo y se borran solos (ver [Archivos temporales](#archivos-temporales)).
- Solo escucha en `127.0.0.1`: nadie más en tu red puede usarlo. **No lo expongas a internet** (ver [Seguridad](#seguridad)).
- No inicia sesión en ningún sitio **salvo que se lo pidas**: con Zen o Firefox puede usar la sesión que ya tenés abierta en el navegador para bajar videos privados, de miembros o con edad restringida (ver [Usar tu sesión del navegador](#usar-tu-sesión-del-navegador)).
- Bajá solo contenido sobre el que tengas derecho a hacerlo y respetá los términos de cada sitio.

## Descargar e instalar (recomendado)

No hace falta instalar Python, FFmpeg ni nada más: **todo viene incluido**. Entrá a [Releases](https://github.com/HAC97/Sifon/releases/latest) y bajá uno de estos archivos:

| Archivo | Para quién |
|---|---|
| `sifon-<versión>-setup.exe` | **La mayoría.** Instalador: no pide permisos de administrador, crea un acceso en el menú Inicio y se desinstala desde *Configuración > Aplicaciones*. |
| `sifon-<versión>-windows-portable.zip` | Sin instalar: descomprimilo donde quieras y ejecutá `sifon.exe` (no se desinstala solo: borrá la carpeta y `%LOCALAPPDATA%\sifon`). |

1. Ejecutá el instalador y seguí los pasos. Al terminar, sifón se inicia y abre **su propia ventana** con la página (usa el runtime WebView2 de Edge, que viene con Windows 11; si falta, abre la página en el navegador y aparece la ventana chica de control).
2. Pegá el enlace y descargá (ver [Usar](#usar)).
3. Cerrar la ventana de sifón la esconde en la bandeja: el ícono de sifón (cerca del reloj) la vuelve a abrir o **Cerrar sifón** (ahí sí termina sifón). Con `--browser` (o sin WebView2), la página va al navegador y la ventana chica muestra la dirección, deja abrir la página otra vez, buscar actualizaciones de yt-dlp y **Cerrar sifón**. Si abrís sifón de nuevo estando ya abierto, te trae la ventana al frente (aunque esté escondida en la bandeja).

**Aviso de Windows (SmartScreen).** El instalador **no está firmado digitalmente** (la firma requiere un certificado pago), así que Windows puede mostrar "Windows protegió su PC" o "Editor desconocido". Para continuar: **Más información > Ejecutar de todas formas**. Podés comprobar que el archivo es el publicado: cada release incluye `SHA256SUMS.txt` y se compara con `Get-FileHash .\sifon-<versión>-setup.exe -Algorithm SHA256`. Los archivos los construye automáticamente el flujo [`release.yml`](.github/workflows/release.yml) a partir del código de este repositorio. Algún antivirus puede marcar por error un ejecutable nuevo y sin firmar: si pasa, abrí un reporte de problema.

**Requisitos:** Windows de 64 bits. Probado en Windows 11; Windows 10 no está probado. El paquete pesa unos 100 MB y ocupa unos 300 MB instalado, porque trae FFmpeg y Deno.

**Dónde guarda cosas:** el programa en `%LOCALAPPDATA%\Programs\sifon` (la carpeta que elijas en el instalador); registros, preferencias de yt-dlp, las preferencias e historial de la página y los datos de la ventana de sifón (`webview`) en `%LOCALAPPDATA%\sifon`; los archivos de trabajo, en la carpeta temporal (ver [Archivos temporales](#archivos-temporales)). Lo que descargás lo guarda sifón en tu carpeta de Descargas (o en `SIFON_OUTPUT_DIR`), y la página te ofrece **Abrir carpeta**. Desinstalar borra el programa y `%LOCALAPPDATA%\sifon`, nunca tus descargas.

**yt-dlp se actualiza solo.** yt-dlp se rompe cuando un sitio cambia; el paquete trae una versión y, una vez por día, sifón busca una más nueva en PyPI, la descarga, comprueba su hash SHA-256, la prueba en un proceso aparte y, si funciona, la usa **al reiniciar** (la ventana de control ofrece «Reiniciar para aplicar»; con la ventana de sifón, se aplica la próxima vez que la abrís). Si una actualización no arranca, se descarta y sigue la versión incluida. Se puede apagar con la casilla de la ventana de control o con la variable `SIFON_NO_AUTO_UPDATE=1`. Esto descarga y ejecuta código publicado en PyPI, con la misma confianza que `update.cmd` en el modo de código fuente.

**Opciones de la línea de comandos** (opcionales): `sifon.exe --browser` (abre la página en el navegador en vez de la ventana de sifón; útil para inspeccionarla), `--no-browser` (no abre el navegador), `--port 8765` (puerto fijo; por defecto el primero libre desde el 8000), `--no-window` (sin ventana de control; se cierra con `Ctrl+C`, o creando un archivo `stop.request` en `%LOCALAPPDATA%\sifon`).

Si preferís trabajar con el código, o querés modificarlo, seguí con las secciones siguientes.

## Usar desde el código fuente

Alternativa para quien quiere el código: necesita instalar sus propias dependencias.

### Requisitos

| Qué | Versión | Obligatorio | Probado con |
|---|---|---|---|
| Windows 64 bits | 11 (10 no está probado) | sí | Windows 11 Home |
| [Python](https://www.python.org/downloads/) | 3.10 o más nuevo | sí | 3.12.10 |
| [FFmpeg](https://ffmpeg.org/download.html) | cualquiera reciente | sí | 8.1.1 y 9.0.2 (compilaciones `full` de gyan.dev) |
| FFprobe | el que trae FFmpeg | no (ver abajo) | 8.1.1 y 9.0.2; también sin él |
| [Deno](https://deno.com) | 2.x | recomendado, para YouTube | 2.9.7 |
| Conexión a internet | | sí | |

Linux y macOS **no están probados** y no se ofrecen como compatibles: los scripts son de Windows.

**FFmpeg** convierte el audio y une el video con el audio. Sin él, nada se descarga (la app lo dice con el error `FFMPEG_MISSING`). **FFprobe** viene en el mismo paquete y es opcional: sin él se probaron video, MP3, M4A y Opus de un video de YouTube; algunos videos HLS pueden fallar con `FFMPEG_MISSING`. **Deno** es el motor de JavaScript con el que yt-dlp resuelve los desafíos de YouTube. Es una recomendación: en las pruebas un video de YouTube se descargó con Deno, con Node.js y también sin ninguno de los dos, pero yt-dlp lo exige para otros videos y puede fallar sin él. Las demás páginas no lo necesitan. Si Deno no está pero sí Node.js, sifón usa Node.js (menos probado que Deno).

Una forma de instalar los tres con `winget` (el instalador de paquetes de Windows):

```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
winget install DenoLand.Deno
```

Después de instalar, **cerrá la terminal y abrí otra** para que Windows vea los programas nuevos. Comprobá que están disponibles; cada comando debe imprimir una versión:

```powershell
py --version
ffmpeg -version
ffprobe -version
deno --version
```

Si `py --version` falla pero `python --version` imprime una versión, también sirve. Si un comando dice que no se reconoce, ese programa no está en el `PATH`. `install.cmd` hace estas comprobaciones por vos y se detiene con un mensaje claro si falta algo obligatorio.

### Descargar el código

**Con ZIP** (no hace falta Git): en la página del repositorio en GitHub, botón verde **Code** → **Download ZIP**. Hacé clic derecho en el ZIP descargado → **Extraer todo…** y elegí una carpeta que puedas recordar (por ejemplo `C:\Users\vos\sifon`). Evitá carpetas dentro de OneDrive o del Escritorio sincronizado: el entorno virtual tiene miles de archivos chicos.

**Con Git:** `git clone` con la dirección que muestra el botón **Code**.

Después abrí una terminal **dentro de la carpeta del proyecto** (la que contiene `install.cmd` y `README.md`):

- En el Explorador de archivos, entrá a la carpeta, hacé clic en la barra de direcciones, escribí `powershell` y apretá Enter; o
- Clic derecho en un espacio vacío de la carpeta → **Abrir en Terminal**.

Para comprobar que estás en el lugar correcto, `dir` (o `ls`) tiene que mostrar `install.cmd`, `run.cmd` y `update.cmd`.

### Instalar

```powershell
.\install.cmd
```

(También podés hacer doble clic en `install.cmd`.) Hace, en orden: busca Python 3.10 o más nuevo, comprueba FFmpeg (y avisa si faltan FFprobe o Deno), crea el entorno virtual en `services\downloader\.venv`, instala las dependencias con `pip` y verifica el resultado. **Solo escribe dentro de la carpeta del proyecto**: no cambia el `PATH`, ni el registro, ni la política de ejecución de PowerShell, ni ningún Python global. Si algo falla, se detiene con un mensaje que dice qué pasó y qué hacer. Tarda unos minutos la primera vez.

`install.cmd` ejecuta el script con `-ExecutionPolicy Bypass` solo para ese proceso, así que no hace falta cambiar ninguna configuración de Windows. Si ejecutás `scripts\install.ps1` directamente y PowerShell lo bloquea, usá `install.cmd`.

Windows puede mostrar un aviso de SmartScreen al abrir un `.cmd` bajado de internet. Podés leer los scripts (son texto, en `scripts\`) antes de aceptar.

### Iniciar

```powershell
.\run.cmd
```

El lanzador comprueba que todo esté instalado, elige un puerto libre, muestra la dirección y **abre el navegador cuando el servidor ya responde**. La dirección normal es <http://127.0.0.1:8000>.

| Opción | Efecto |
|---|---|
| `.\run.cmd -Port 8765` | usa ese puerto; si está ocupado, se detiene con un mensaje |
| `.\run.cmd -NoBrowser` | no abre el navegador (abrí la dirección que muestra la ventana) |

Si no pasás `-Port` y el 8000 está ocupado, prueba del 8001 al 8020 y te dice cuál usó.

**Para cerrar la aplicación:** apretá `Ctrl+C` en la ventana de `run.cmd` (o cerrá la ventana). Las descargas en curso se cortan y sus archivos temporales se borran.

## Usar

1. Pegá el enlace del video. El botón **Pegar** lee el portapapeles (el navegador puede pedirte permiso la primera vez); con `Ctrl+V` dentro del campo también busca solo si el texto empieza con `http://` o `https://`.
2. Aparecen el título, la miniatura y las calidades disponibles. Elegí **Video** (con calidad y archivo **MP4**, que se abre en todos lados, o **MKV**, que admite los mejores formatos de imagen y sonido que ofrece el sitio) o **Solo audio** (MP3, M4A u Opus).
3. **Descargar.** La descarga aparece en la lista **Descargas** y, cuando termina, el navegador guarda el archivo en tu carpeta de descargas. Cada descarga tiene su **Cancelar**; al terminar, **Guardar otra vez** y **Quitar** (que también borra el archivo temporal). Si falló o la cancelaste, **Reintentar** la vuelve a empezar.
4. La **✕** junto al enlace vuelve al inicio para buscar otro video **sin cortar las descargas en curso**: podés agregar las que quieras. Corren de a `SIFON_MAX_CONCURRENT`; si pasan de `SIFON_MAX_QUEUE`, las demás muestran **Esperando lugar…** y arrancan solas cuando termina otra (con la página abierta).

**Listas de reproducción.** Con el enlace de una lista (por ejemplo `youtube.com/playlist?list=…`) aparecen sus videos (hasta 200) con una casilla cada uno; **Todos**/**Ninguno** marca o desmarca todo. Se bajan con las opciones que elijas, uno por tarjeta. El enlace de *un video dentro de una lista* (`watch?v=…&list=…`) baja solo ese video.

**Más opciones** (debajo de los formatos):

- **Subtítulos**: los del video, o los automáticos en el idioma hablado. Van incrustados en el archivo de video (se activan desde el reproductor).
- **Idioma del audio**: solo aparece si el video tiene doblajes; por defecto, el original.
- **Nombre del archivo**: `Título [id]` (por defecto), `Título`, `Autor - Título` o `Fecha Título`.
- **Modo suave**: pausas entre pedidos y bloques más chicos. Más lento, pero YouTube y otros sitios frenan menos (si ves `RATE_LIMITED`, probalo).

**Preferencias.** sifón recuerda lo que elegiste al descargar: la calidad (en el próximo video elige esa o la más cercana por debajo), MP4 o MKV, el formato de audio, los idiomas de subtítulos y de audio, el nombre de archivo, el modo suave y, **por sitio**, si bajaste video o solo audio. Solo se guarda al descargar; se guardan en `%LOCALAPPDATA%\sifon\ui\prefs.json` (y en el navegador como copia inmediata), así que sobreviven si cambia el puerto. Para borrarlas, borrá ese archivo o los datos del sitio `127.0.0.1` en tu navegador.

**Historial** (apagado por defecto). La casilla **Guardar historial** guarda las descargas terminadas o fallidas, con el enlace, para **Bajar de nuevo**. Se olvidan solas a los 7, 30 o 90 días; **Borrar historial** o desmarcar la casilla las borra al instante. Queda en tu equipo (`%LOCALAPPDATA%\sifon\ui\history.json`) y no se envía a ningún lado.

**Avisos.** La casilla **Avisarme cuando terminen** (en la lista de descargas) hace que sifón muestre una notificación de Windows cuando una descarga termina o falla, aunque estés en otra ventana; clic en la notificación abre el archivo. La notificación la genera el servidor (no la página), así que no hay que dar permisos al navegador y funciona igual en la ventana de sifón. La preferencia se guarda en `%LOCALAPPDATA%\sifon\ui\prefs.json`.

**Archivo incompleto.** Si el sitio no entregó algunas partes de un video por segmentos (HLS/DASH), el archivo se entrega igual con el aviso **Listo, pero puede estar incompleto**.

**Desde otras páginas.** En **Mandar videos desde otras páginas** hay un botón para arrastrar a la barra de favoritos. En la página de un video, **dale play** y tocalo:

- El botón mira lo que la página ya cargó (la lista de recursos del navegador, sin extensión) y junta los streams HLS (`.m3u8`), DASH (`.mpd`) y archivos de video que encuentre, más los `<video>` de la página.
- sifón se abre con esa lista para que elijas qué bajar, o **La página completa** para que sifón la analice como siempre. Si no encontró nada, busca la página directamente.
- Al bajar un stream encontrado así, sifón le manda al sitio la página como *Referer* (muchos lo exigen) y nombra el archivo con el título de la página.
- Nunca descarga sin que toques **Descargar**.
- Límites: el video tiene que haber empezado; si el reproductor está dentro de un marco de otro sitio (iframe), sus pedidos no se ven desde la página: elegí **La página completa** o abrí el reproductor en su propia pestaña. En páginas muy largas el navegador puede haber descartado los pedidos viejos: recargá, dale play y probá de nuevo.
- Apunta a la dirección y puerto de sifón de ese momento: si el puerto cambia (sin `--port` se usa el primero libre desde el 8000), volvé a arrastrarlo. También sirve abrir `http://127.0.0.1:8000/?url=<enlace>`.

## Usar tu sesión del navegador

Para videos privados (con acceso), de miembros o con restricción de edad en sitios que yt-dlp conoce. **Está apagado hasta que lo pidas.**

- Si una búsqueda falla con "requiere iniciar sesión", aparece **Probar con mi sesión de Zen** (o Firefox). sifón le pide a yt-dlp que lea las cookies de tu perfil del navegador (el que usaste último) y busca de nuevo.
- En **Más opciones**, **Usar mi sesión de Zen en este sitio** queda marcado; al descargar, sifón recuerda ese sitio y la próxima vez usa la sesión desde la búsqueda. Desmarcalo para que lo olvide.
- Solo navegadores de la familia Firefox (Zen, Firefox, LibreWolf, Floorp, Waterfox): Chrome y Edge cifran las cookies con una clave que solo ellos pueden usar, y yt-dlp no puede leerlas.
- Las cookies se leen de tu disco en el momento, se usan solo con los sitios a los que pertenecen y nunca se guardan ni se escriben en registros. Bajar con tu sesión es actuar con tu cuenta: respetá los términos del sitio.

## Límites

Para que una descarga no sature tu equipo, sifón impone límites. Se cambian con variables de entorno **antes** de iniciar (valen solo para esa ventana):

Con el paquete de Windows, definilas como variables de entorno de tu usuario (*Inicio > "Editar las variables de entorno de esta cuenta"*) y reiniciá sifón, o ejecutá `sifon.exe` desde una terminal con la variable puesta.

| Variable | Por defecto | Qué limita |
|---|---|---|
| `SIFON_MAX_CONCURRENT` | 2 | descargas a la vez |
| `SIFON_MAX_QUEUE` | 10 | descargas en curso + en cola; la siguiente se rechaza (`QUEUE_FULL`) |
| `SIFON_MAX_FILESIZE_MB` | 2048 | tamaño de cada archivo bajado; si lo supera se aborta (`TOO_LARGE`) |
| `SIFON_MAX_DURATION_MIN` | 180 | duración del video; las transmisiones en vivo se rechazan (`TOO_LONG`) |
| `SIFON_MIN_FREE_DISK_MB` | 1024 | espacio libre mínimo; por debajo no se acepta ni se sigue una descarga (`DISK_FULL`) |
| `SIFON_TTL_MINUTES` | 30 | cuánto dura un archivo terminado **que quedó en la carpeta temporal** antes de borrarse; lo guardado en tu carpeta no se borra |
| `SIFON_MAX_MEMORY_MB` | 4096 | memoria máxima del servidor (Windows). Una página hostil que no termina nunca no puede agotar la RAM de tu equipo: la descarga falla en su lugar |

```powershell
$env:SIFON_MAX_FILESIZE_MB = "500"; $env:SIFON_MAX_DURATION_MIN = "30"
.\run.cmd
```

En `cmd.exe`: `set SIFON_MAX_FILESIZE_MB=500` y después `run.cmd`. Un valor que no es un entero positivo hace que `run.cmd` se detenga con el nombre de la variable. El límite de tamaño se aplica a cada archivo descargado: un video con audio separado baja dos, así que el total puede acercarse al doble. El límite de espacio libre se mide en la unidad de la carpeta temporal y se comprueba mientras se descarga, no durante la conversión final de ffmpeg.

## Archivos temporales

Mientras se descarga y se convierte, sifón trabaja en una carpeta dentro de la carpeta temporal de Windows (`%TEMP%\sifon-<número>`). Al terminar, **mueve el archivo a tu carpeta de Descargas** (o a `SIFON_OUTPUT_DIR`, ver abajo): el navegador ya no baja ninguna copia y la tarjeta ofrece **Abrir carpeta**. Con `SIFON_OUTPUT_DIR=off` el archivo se queda en la carpeta temporal y el navegador baja la copia, como antes. sifón no guarda nada en la carpeta del proyecto. Se borra:

- **de inmediato**, los archivos parciales de una descarga que falla o que cancelás;
- **`SIFON_TTL_MINUTES` minutos (30 por defecto) después de terminar**, el archivo de una descarga completada que quedó en la carpeta temporal (con `SIFON_OUTPUT_DIR=off`, o porque no se pudo guardar en tu carpeta). La tarjeta dice hasta qué hora está. **Lo que ya se movió a tu carpeta no se borra nunca**;
- **al cerrar la aplicación**, toda la carpeta temporal: sifón cancela lo que esté en curso y espera unos segundos a que pare. Si una conversión no llega a cortarse, su carpeta queda para el próximo inicio;
- **al iniciar de nuevo**, lo que haya dejado una ejecución anterior que se cortó sin cerrar bien (por ejemplo, si apagaste la compu), una vez que pasaron 10 minutos sin señal de vida de esa ejecución.

`services\downloader\jobs.log` guarda una línea por descarga (fecha, modo, resultado, duración, código de error y solo el dominio del sitio, nunca la URL completa). Está ignorado por Git y podés borrarlo cuando quieras.

### Dónde queda lo que descargás

Por defecto, al terminar cada descarga sifón **mueve el archivo a tu carpeta de Descargas** (`%USERPROFILE%\Downloads`; la crea si no existe) y la tarjeta muestra **Abrir carpeta** en lugar de **Guardar otra vez**. Nunca pisa un archivo que ya esté ahí: si el nombre está tomado, agrega ` (1)`, ` (2)`… Para guardar en otra carpeta, poné `SIFON_OUTPUT_DIR` con la ruta:

```powershell
$env:SIFON_OUTPUT_DIR = "D:\Videos"
```

Con `SIFON_OUTPUT_DIR=off` el archivo queda en la carpeta temporal y lo baja el navegador, como antes.

El archivo guardado ya no se borra solo (`SIFON_TTL_MINUTES` solo se aplica a lo que queda en la carpeta temporal), y **Quitar** deja de borrarlo: es tuyo. Si el movimiento falla (carpeta de solo lectura, unidad desconectada), la descarga no se pierde: queda en la carpeta temporal y la tarjeta avisa hasta qué hora podés usar **Guardar una copia**.

**Preferencias e historial** se guardan en `%LOCALAPPDATA%\sifon\ui` (`prefs.json`, `history.json`), no en el navegador: sobreviven a que cambie el puerto y las ve cualquier ventana que uses para abrir sifón (la ventana de sifón o un navegador). Es la única copia. Lo que una versión anterior haya dejado en el navegador se pasa a `ui` una sola vez, si ahí todavía no había nada, y se borra del navegador.

El historial es opcional (casilla **Guardar historial**). Qué elimina cada acción:

- **Borrar** en una entrada, esa entrada; **Borrar historial**, todas.
- Desmarcar **Guardar historial**, todas, y deja de guardar.
- **Olvidar después de**, las que pasaron el plazo: salen del disco la próxima vez que se abre la página.
- Ninguna borra los archivos descargados.

## Actualizar yt-dlp

*Solo para el modo código fuente: el paquete de Windows lo hace solo (ver arriba).*

yt-dlp se rompe cuando un sitio cambia su página; la mayoría de los errores de "no se pudo descargar" se arreglan actualizándolo. Cerrá sifón y ejecutá:

```powershell
.\update.cmd
```

Actualiza `yt-dlp[default,curl-cffi]` (yt-dlp con `yt-dlp-ejs` y `curl-cffi`), comprueba que el entorno quede consistente y que `yt-dlp-ejs` coincida con la versión que pide yt-dlp, y muestra las versiones antes y después. **Solo dice "Actualización verificada" si todas las comprobaciones pasaron**; si algo falla, se detiene con el motivo. Después reiniciá con `run.cmd`.

## Problemas frecuentes

| Síntoma | Qué hacer |
|---|---|
| `install.cmd`: "No encontré Python" | Instalá Python desde python.org o con `winget`; cerrá la terminal y abrí otra. El Python de la Microsoft Store (el que se abre al escribir `python` sin tenerlo instalado) no cuenta. |
| "No encontré ffmpeg" / error `FFMPEG_MISSING` | Instalá FFmpeg, abrí una terminal nueva y comprobá `ffmpeg -version`. Después reiniciá sifón. |
| YouTube falla o muestra pocas calidades | Instalá Deno (`winget install DenoLand.Deno`), abrí una terminal nueva y ejecutá `update.cmd`. |
| "El puerto 8000 ya está en uso" | Otra aplicación lo usa. Sin `-Port`, sifón busca uno libre solo; con `-Port`, elegí otro. |
| "No se pudo descargar el video. Probá de nuevo o actualizá yt-dlp" | Ejecutá `update.cmd` y reiniciá. |
| `LOGIN_REQUIRED` | El video es privado, de miembros o requiere edad. Si tenés sesión en Zen o Firefox, usá **Probar con mi sesión** (ver [Usar tu sesión del navegador](#usar-tu-sesión-del-navegador)). |
| `NO_BROWSER_SESSION` | Pediste usar tu sesión pero no hay un perfil de Zen/Firefox en esta cuenta de Windows (`%APPDATA%`). |
| `RATE_LIMITED` ("está frenando las descargas") | El sitio limita tu conexión (en YouTube: "confirm you're not a bot"). Esperá un rato, bajá de a menos y activá **Modo suave** en Más opciones. |
| `DRM` | El video tiene protección anticopia: no se puede bajar. |
| `BLOCKED_ADDRESS` | El enlace (o una redirección) apunta a una dirección de red local; está bloqueado a propósito. |
| Windows dice "Windows protegió su PC" al abrir el instalador | El instalador no está firmado. **Más información > Ejecutar de todas formas** (ver arriba cómo comprobar el hash). |
| sifón no abre la página o se cierra solo (paquete) | Mirá `%LOCALAPPDATA%\sifon\logs\sifon.log` y `crash.log`, y abrí un reporte sin datos personales. |
| PowerShell dice que la ejecución de scripts está deshabilitada | Usá los `.cmd` (`install.cmd`, `run.cmd`, `update.cmd`), que no dependen de esa configuración. |

Si nada de esto ayuda, abrí un reporte con la plantilla de **Issues** del repositorio. Te pide las versiones y los pasos. **No adjuntes cookies, contraseñas, tokens ni enlaces privados.**

## Seguridad

- El servidor escucha únicamente en `127.0.0.1` y rechaza pedidos cuyo `Host` u `Origin` no sean locales (protege de páginas web que intenten usarlo desde tu navegador).
- Todo el tráfico de yt-dlp pasa por un proxy interno que resuelve cada nombre una sola vez y **rechaza cualquier destino que no sea una dirección pública**, incluidas las redirecciones y los cambios de DNS (la protección contra acceder a tu red local o a `127.0.0.1` a través de un enlace). Si usabas un proxy de empresa para salir a internet, esta versión no lo respeta, y mientras corre ignora las variables `NO_PROXY` y `ALL_PROXY` de tu entorno (para que ni ffmpeg ni yt-dlp puedan saltarse la protección).
- **Esta versión no está preparada para exponerse directamente a internet ni a tu red local.** No tiene autenticación. No uses `--host 0.0.0.0`, ni túneles, ni un proxy inverso hacia ella.

Detalles técnicos y cómo reportar una vulnerabilidad: [`services/downloader/README.md`](services/downloader/README.md) y [`SECURITY.md`](SECURITY.md).

## Versiones probadas y limitaciones

El paquete de Windows (v0.2.1) incluye Python 3.12.10, PyInstaller 6.22.3, FFmpeg/FFprobe n9.1 (compilación LGPL de BtbN) y Deno 2.9.7, además de yt-dlp 2026.12.12, yt-dlp-ejs 0.9.0, curl-cffi 0.17.1, pywebview 6.2.1, pystray 0.19.5, winotify 1.1.0 y Pillow 13.0.0. Todo lo demás se probó el 2026-12-14 en Windows 11 Home (compilación 10.0.26300), con Python 3.12.10, FFmpeg/FFprobe 9.0.2, Deno 2.9.7, Node.js 26.13.1, yt-dlp 2026.12.12, yt-dlp-ejs 0.9.0, curl-cffi 0.17.1 y FastAPI 0.168.1. Otras versiones de Python (3.10, 3.11, 3.13) y de Windows no se probaron. Los resultados de las pruebas y las limitaciones están en [`CHANGELOG.md`](CHANGELOG.md) y en [`docs/release-notes-v0.2.1.md`](docs/release-notes-v0.2.1.md).

## Estructura

```
packaging/                         PyInstaller, instalador (Inno Setup), pruebas del paquete
install.cmd, run.cmd, update.cmd   lanzadores (modo código fuente) (ejecutan scripts\*.ps1 sin cambiar la política de ejecución)
scripts/                           install.ps1, run.ps1, update-ytdlp.ps1, check_env.py, gen_contract.py
contracts/api.openapi.json         contrato HTTP (generado)
services/downloader/               backend, tests y evals (ver su README)
web/                               interfaz (index.html, app.js, style.css)
```

Desarrollo y tests: [`services/downloader/README.md`](services/downloader/README.md). Componentes de terceros: [`THIRD_PARTY.md`](THIRD_PARTY.md).

## Privacidad

sifón **no envía datos tuyos a nadie** y no tiene telemetría ni cuentas.

- Las descargas las hace tu computadora, directo a los sitios cuyos enlaces pegás.
- El paquete de Windows consulta **una vez por día** `pypi.org` y `files.pythonhosted.org` para ver si hay una versión nueva de yt-dlp. Esa consulta no lleva ningún dato tuyo (PyPI ve tu dirección IP, como con cualquier descarga). Se apaga con la casilla de la ventana o con `SIFON_NO_AUTO_UPDATE=1`. El modo de código fuente no consulta nada por su cuenta.
- Los registros (`%LOCALAPPDATA%\sifon\logs`, y `jobs.log`, que guarda solo el dominio de cada sitio, nunca el enlace completo) quedan en tu equipo. Podés borrarlos cuando quieras.
- Las preferencias y el historial (si lo activás) los guarda sifón en `%LOCALAPPDATA%\sifon\ui`, en tu equipo, y nunca salen de ahí. El historial incluye los enlaces completos de lo que bajaste.
- **Solo si lo pedís** (Usar mi sesión), sifón lee las cookies de tu perfil de Zen/Firefox para esa búsqueda o descarga. yt-dlp las manda únicamente a los sitios a los que pertenecen; sifón no las guarda ni las registra.
- Con el botón de favoritos, la dirección de la página y los enlaces de video que encontró viajan solo de tu navegador a sifón en tu equipo; la página se manda como *Referer* únicamente al sitio del video elegido.
- El instalador no se conecta a internet.

## Política de firma de código

**Estado:** el instalador y `sifon.exe` **todavía no están firmados**. Esta política describe cómo se firmarán cuando [SignPath Foundation](https://signpath.org) apruebe el proyecto; hasta entonces, los archivos se comprueban con `SHA256SUMS.txt` (ver [Descargar e instalar](#descargar-e-instalar-recomendado)).

Cuando esté activa:

- Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).
- Se firman **solo** los binarios construidos por el flujo [`release.yml`](.github/workflows/release.yml) a partir del código de este repositorio (`sifon.exe` y el instalador). Los componentes de terceros que trae el paquete (FFmpeg, Deno) no se firman con este certificado.
- Cada firma requiere una **aprobación manual** de una persona; el flujo de publicación nunca firma solo.
- Roles: proyecto de una sola persona. **Committer, revisor y aprobador de firmas:** [HAC97](https://github.com/HAC97).
- Privacidad: ver la sección anterior. El programa no transfiere datos a nadie sin tu consentimiento.
- Desinstalación: *Configuración > Aplicaciones > sifón*, o `unins000.exe` en la carpeta de instalación.

## Licencia

[MIT](LICENSE). Las dependencias que instala `install.cmd` y los programas externos (FFmpeg, Deno) tienen sus propias licencias; ver [`THIRD_PARTY.md`](THIRD_PARTY.md).
