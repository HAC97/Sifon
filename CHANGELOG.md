# Cambios

Formato: [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). Versionado: `0.x` mientras la instalación se pruebe en pocas máquinas.

## [Sin publicar]

### Corregido

- **El historial borrado ya no reaparece.** El servidor tiene la única copia de preferencias e historial, distingue «nunca guardado» de «vacío» y de «no se pudo leer», aplica el apagado y el vencimiento, y rechaza con `412` lo que escriba una ventana desactualizada (`ETag`/`If-Match`). Lo que quedó en `localStorage` se migra una sola vez y se borra. Dos ventanas ya no se pisan los cambios, y si algo no se pudo guardar la página lo dice y ofrece **Guardar ahora**.
- **Dos descargas con el mismo nombre que terminan a la vez** ya no pueden quedar en la misma ruta, y una copia cortada a otra unidad no deja un archivo a medias con nombre definitivo.
- **Cerrar sifón** desde la bandeja sale de verdad en vez de volver a esconder la ventana. Con descargas sin terminar pregunta si salir al terminar, cancelarlas y salir, o seguir. Al salir, sifón espera a los trabajos antes de borrar su carpeta temporal.
- **Cancelar y reintentar enseguida** ya no recupera el intento anterior.
- **Cambiar el enlace durante una búsqueda** descarta la respuesta vieja, y **Pegar** ya no arrastra el título y la página de una búsqueda anterior del botón de favoritos.
- **Un corte con el servidor local no es una descarga fallida**: la tarjeta muestra *Reconectando…* y, si no vuelve, **Consultar de nuevo**, sin crear otra descarga.
- **Si el archivo no se pudo guardar en tu carpeta** la tarjeta lo dice, con la hora límite y **Guardar una copia** (que en la ventana de sifón no hacía nada: WebView2 tenía las descargas apagadas). **Abrir carpeta** funciona más allá de los 30 minutos.
- **MP4 o MKV también cuando el sitio entrega un archivo único**: se pasa al contenedor elegido sin recodificar; si no entra, queda el original con un aviso (`warning: "CONTAINER"`).

### Cambiado

- El progreso es por pista (*Descargando el video*, *Descargando el audio*), con el tiempo que falta; cuando no hay un total, la barra es indeterminada y el 100 % queda para el archivo terminado.
- Con un resultado en pantalla, el encabezado y la miniatura se achican para que **Descargar** quede a la vista, con un resumen de la actividad al lado. Los errores de una descarga van en su tarjeta.
- «Más opciones» muestra plegado lo que no está por defecto; un sitio recordado avisa antes de buscar qué se va a usar (solo audio, tu sesión) y se puede olvidar.
- La pantalla inicial dice dónde se guarda y qué hacer si un sitio no funciona.
- API: `GET /api/jobs/{id}` suma `track`, `delivery` y `expires_at`; `/api/health`, `output_dir`. `percent` ahora es de la pista en curso.

### Pruebas

- Cada prueba usa su propia carpeta de datos: ya no tocan el perfil de quien las corre. Las dos pruebas de avisos que comprobaban `window.Notification` ahora comprueban el aviso del servidor.

## [0.2.1] - 2026-12-14

### Agregado

- **Bandeja**: al cerrar la ventana de sifón queda en la bandeja (ícono cerca del reloj) con **Abrir sifón** y **Cerrar sifón** (`app/tray.py`, `pystray`); abrir sifón de nuevo con la ventana escondida también la trae al frente. Sin pystray/Pillow no hay bandeja y cerrar la ventana termina sifón.
- **Avisos al terminar por Windows**: la casilla *Avisarme cuando terminen* ahora hace que el servidor muestre una notificación de Windows (`winotify`, `app/notify.py`) cuando una descarga termina o falla, con el archivo como destino del clic; ya no depende de que la pestaña esté abierta ni de permisos del navegador (`new Notification` se fue de la página).
- **La página en su propia ventana**: el ejecutable abre la página dentro de una ventana WebView2 (`pywebview` + runtime de Edge) en vez de mandarla al navegador (`app/app_window.py`); cerrar la ventana la esconde en la bandeja y abrir sifón de nuevo la trae al frente. Si el runtime WebView2 no está, o con `--browser`, sigue abriendo la página en el navegador con la ventana chica de control. El `localStorage` de la ventana se guarda en `<datos>/webview`, así que la página conserva su copia entre ejecuciones.
- **El archivo terminado va a tu carpeta de Descargas por defecto** (`%USERPROFILE%\Downloads`): ya no depende de que el navegador baje la copia. `SIFON_OUTPUT_DIR` elige otra carpeta y `SIFON_OUTPUT_DIR=off` vuelve al comportamiento anterior (el archivo queda en temporal y lo baja el navegador).
- **Preferencias e historial guardados por el servidor**: `GET`/`PUT /api/prefs` y `/api/history` en `<datos>/ui` (`app/user_state.py`, reemplazo atómico, tope 512 KB). Antes vivían solo en `localStorage`, atado al puerto: si el puerto cambiaba se perdían. La página sincroniza al cargar (`syncState`) y sigue usando `localStorage` como copia inmediata; la casilla pasa a llamarse **Guardar historial**.
- **Abrir sifón de nuevo trae la ventana al frente**: `POST /api/app/focus`; la segunda ejecución se lo pide a la que corre y solo abre el navegador si no hay ventana que mostrar (`app/desktop.py`).
- **Guardar sin el navegador** (`SIFON_OUTPUT_DIR`): con esa variable puesta, el archivo terminado se mueve a esa carpeta apenas termina la descarga, en vez de esperar a que el navegador baje la copia (`app/destination.py`). Nunca pisa un archivo que ya esté ahí: agrega ` (1)`, ` (2)`… Si el movimiento falla, la descarga queda en la carpeta temporal y `saved` lo dice, así que no se pierde. El TTL y **Quitar** dejan de borrar el archivo guardado. La página no baja la copia en ese caso y muestra **Abrir carpeta**. Es la base para la ventana propia de la aplicación, sin navegador.
- `GET /api/jobs/{id}` informa `path` (ruta absoluta del archivo) y `saved`; `/api/health` informa `saves_to_disk`.
- `POST /api/jobs/{id}/reveal` (explorador con el archivo seleccionado) y `POST /api/jobs/{id}/open` (el programa asociado) sobre el archivo terminado; `404`/`409` igual que `/file` (`app/file_actions.py`).
- **Varias descargas a la vez en la página**: cada descarga va a una lista **Descargas** con su progreso, **Cancelar**, **Guardar otra vez** y **Quitar** (que descarta el archivo temporal). La ✕ ya no espera a que termine una descarga: se puede buscar y agregar otro video mientras la anterior sigue.
- **Video en MKV**: `POST /api/jobs` acepta `container` (`mp4` por defecto, o `mkv`). Con MKV no se priorizan los códecs compatibles con MP4, así que se puede bajar AV1/VP9 con Opus. La reparación de MP4 (`mp4_repair`) solo se aplica a archivos `.mp4`.
- **Preferencias recordadas** al descargar: calidad (se elige la misma o la más cercana por debajo; una calidad elegida automáticamente no reemplaza la preferida), MP4/MKV, formato de audio y video o solo audio **por sitio**. La página las guarda en `localStorage` (clave `sifon.prefs`) como copia inmediata y el servidor en `<datos>/ui/prefs.json`.
- **Aviso al terminar**: casilla *Avisarme cuando terminen*; notificación del navegador cuando una descarga termina o falla y la página no tiene el foco.
- **Listas de reproducción**: `POST /api/info` devuelve `kind: "playlist"` con sus `entries` (extracción plana, hasta 200); la página las muestra con casillas y crea una descarga por video. Una lista de un solo video se muestra como ese video.
- **Cola en la página**: si el servidor responde `QUEUE_FULL`, la tarjeta queda en *Esperando lugar…* y se envía sola cuando termina otra descarga.
- **Subtítulos e idioma del audio**: `/api/info` informa `subtitles` (subidos y los automáticos del idioma hablado) y `audio_languages` (con la original marcada); `POST /api/jobs` acepta `subtitles` (se incrustan en el video) y `audio_lang` (con vuelta a la pista por defecto si falta). Ambos se validan como etiqueta de idioma porque terminan dentro de filtros de yt-dlp.
- **Nombre del archivo**: `name_template` (`title_id`, `title`, `uploader_title`, `date_title`).
- **Modo suave** (`gentle`): pausas entre pedidos y bloques de 10 MB para que el sitio limite menos.
- Códigos de error `RATE_LIMITED` (HTTP 429 y el "confirm you're not a bot" de YouTube, que antes se informaba como `LOGIN_REQUIRED`) y `DRM`. Los evals cuentan `RATE_LIMITED` como problema de red, igual que antes `LOGIN_REQUIRED`.
- **Aviso de archivo incompleto**: `GET /api/jobs/{id}` informa `warning: "INCOMPLETE"` cuando yt-dlp salteó fragmentos de un stream; la página lo muestra en la tarjeta.
- **Reintentar** en las descargas fallidas o canceladas.
- **Historial opcional** en el navegador (`sifon.history`): apagado por defecto, se olvida a los 7/30/90 días, con *Bajar de nuevo*; desactivarlo lo borra.
- **Desde otras páginas**: `/?url=<enlace>` llena el campo y busca (nunca descarga solo); botón para arrastrar a favoritos que abre sifón con la página actual.
- **El botón de favoritos encuentra los videos de la página**: lee la lista de recursos que la página ya cargó (Resource Timing, sin extensión) y los `<video>`, y manda a sifón los `.m3u8`, `.mpd` y archivos de video (`?url=&title=&media=`). sifón muestra qué encontró para elegir (o la página completa) y baja el elegido con la página como *Referer* y el título de la página como nombre. `POST /api/info` y `POST /api/jobs` aceptan `referer`; `POST /api/jobs`, `title`.
- **Usar tu sesión del navegador** (Zen y otros Firefox): `use_browser_cookies` en `/api/info` y `/api/jobs` lee las cookies del perfil más reciente con `cookiesfrombrowser` de yt-dlp. Apagado por defecto: aparece **Probar con mi sesión de Zen** cuando una búsqueda da `LOGIN_REQUIRED`, y la casilla en Más opciones se recuerda por sitio. `/api/health` informa `browser_session`; código nuevo `NO_BROWSER_SESSION`. El README deja de decir que sifón nunca inicia sesión.
- `packaging/winget/make_manifest.py`: genera, a partir del propio release (URL y `SHA256SUMS.txt`), los cuatro archivos del manifiesto de winget (`HAC97.sifon`), con tests; el resultado pasa `winget validate` sin advertencias. Guía en `packaging/winget/README.md`.
- README: secciones **Privacidad** y **Política de firma de código** (requisito de SignPath Foundation); `docs/code-signing.md`.

### Cambiado

- El repositorio pasó a llamarse `HAC97/Sifon`: URLs actualizadas.
- El paquete incluye **FFmpeg/FFprobe n9.1** (compilación LGPL de BtbN): BtbN dejó de publicar la n9.0 y el build fallaba con 404.

### Corregido

- El smoke test del paquete espera a que sifón escriba `instance.json` antes de pedirle que termine, y una orden de cierre que llega justo al arrancar ya no se pierde (`packaging/smoke_test.py`, `app/desktop.py`).
- Un video que solo ofrece alturas fuera de la lista fija (144p, 240p, …) no se podía bajar eligiéndolas: la API rechazaba la altura con 422. Ahora `height` acepta `best` o cualquier altura en píxeles.
- "The playlist does not exist" se informa como `UNSUPPORTED_SITE`, no como `UNKNOWN`.
- Página web, accesibilidad (auditoría en `anti-slop/audit-001-2026-10-07.md`):
  - Con el enlace ya fijado, el campo vuelve a mostrar el anillo de foco.
  - El foco ya no se pierde cuando desaparece o se deshabilita el botón que lo tenía: al encontrar el video pasa al título (y un lector de pantalla lo lee), al descargar pasa a «Cancelar descarga» y al terminar a «Descargar otra vez» o «Descargar»; si la búsqueda falla vuelve al campo.
  - Los bordes de los controles (barra, selector, Video/Solo audio, botones, progreso) suben a 3:1 de contraste en claro y oscuro (`--edge`); la opción elegida de Video/Solo audio lleva además un aro de color.
  - En modo de contraste alto de Windows se siguen viendo el foco de la barra y la opción elegida.
  - Tests: contraste de los colores del CSS (`test_web.py`) y foco/contraste alto en el navegador (`tests/e2e/test_ui_smoke.py`).

## [0.2.0] - 2026-10-02

Primera versión con **ejecutable para Windows**: se baja el instalador desde Releases y no hace falta instalar nada más.

### Agregado

- **Instalador (`sifon-<versión>-setup.exe`) y ZIP portable**: `sifon.exe` con Python, las dependencias, FFmpeg y FFprobe (compilación LGPL de BtbN, sin `--enable-gpl`) y Deno incluidos, verificados con SHA-256 al construir. El instalador es por usuario (sin administrador), crea un acceso en el menú Inicio y se desinstala limpio (programa, registro, acceso y datos propios; nunca las descargas).
- Ventana de control chica (tkinter): dirección, abrir la página, buscar actualización de yt-dlp, reiniciar para aplicarla y cerrar sifón (avisa si hay descargas en curso). Una segunda ejecución solo abre la página de la que ya está abierta.
- **Actualización de yt-dlp dentro del ejecutable**: una vez por día baja la versión nueva de PyPI, comprueba su SHA-256, la extrae con protección contra rutas maliciosas, la prueba en un proceso aparte y la usa al reiniciar; una actualización que no arranca se descarta. Se apaga con la casilla de la ventana o `SIFON_NO_AUTO_UPDATE=1`.
- `packaging/`: `build.py` (PyInstaller, descarga verificada de FFmpeg y Deno, ZIP, instalador), `smoke_test.py` (arranca el paquete con un `PATH` sin Python, FFmpeg ni Deno; descarga real con `--online`) y `test_installer.ps1` (instala, prueba y desinstala).
- GitHub Actions: `ci.yml` construye y prueba el paquete en cada PR; `release.yml` lo construye al empujar un tag `v*` y lo adjunta al release (como borrador si no existe); `canary.yml` lo reconstruye cada semana con el yt-dlp más nuevo y avisa si algo se rompió.
- Opciones `--no-browser`, `--port N` y `--no-window` en `sifon.exe`; cierre ordenado con `Ctrl+C`, `Ctrl+Break`, cierre de la ventana de consola o un archivo `stop.request`.

### Seguridad (revisión independiente del actualizador, el lanzador y los flujos)

- El actualizador comparaba la versión como texto: yt-dlp escribe `2026.08.19` y PyPI informa `2026.8.19`, así que habría descartado casi todas las actualizaciones; ahora se compara numéricamente.
- Una versión hostil en la respuesta del índice ya no puede usarse como ruta (borrado o reemplazo fuera de la carpeta de actualizaciones), ni apuntar a otro host o a `http`; las redirecciones también se validan y cada descarga tiene un plazo total.
- Preferencias dañadas o con tipos raros ya no rompen la búsqueda diaria; escritura atómica; un reloj movido no la apaga.
- Una actualización que no importa deja de contar como usable aunque ya exista su carpeta `.bad`; nunca se borra la carpeta de la que corre el proceso.
- Instancia única con un mutex de Windows (dos dobles clics seguidos ya no levantan dos servidores); `instance.json` solo lo borra su dueño; el chequeo de salud no sigue redirecciones y exige la forma de la respuesta de sifón; `--port` se valida; el reinicio conserva las opciones.
- `release.yml`: el nombre del tag llega a los scripts solo por variable de entorno y debe ser `vX.Y.Z`; el commit etiquetado debe estar en `main`; compila con permisos de solo lectura y un job aparte, mínimo, adjunta los archivos a un borrador y se niega a reemplazar los de un release publicado.
- Acciones de GitHub fijadas por SHA; Inno Setup y Deno con hash fijo; las descargas de la compilación son atómicas y un archivo que no verifica se borra.
- El test del instalador se niega a correr fuera de GitHub Actions sin un interruptor explícito (reemplaza la entrada de desinstalación real y borra los datos de sifón).

### Cambiado

- Con el ejecutable, todo lo que se escribe va a `%LOCALAPPDATA%\sifon` (registro `jobs.log` incluido), no junto al programa.
- Un test de higiene impide versionar binarios o la salida de la compilación.

### Arreglado

- El chequeo de salud del arranque ignora las variables de proxy: el servidor las apunta a su proxy de salida, que bloquea `127.0.0.1`, y el programa se quedaba esperando a sí mismo.

### Límites conocidos

- El instalador no está firmado: Windows muestra el aviso de SmartScreen.
- Windows 10 y un Windows recién instalado no se probaron en una máquina real (sí en el runner de GitHub Actions).

## [0.1.0] - 2026-10-02

Primera versión pensada para que otra persona la instale en su Windows. Detalle de requisitos, pruebas y problemas conocidos: [`docs/release-notes-v0.1.0.md`](docs/release-notes-v0.1.0.md).

### Agregado

- `install.cmd`: comprueba Python, FFmpeg, FFprobe y Deno, crea el entorno virtual, instala las dependencias y verifica el resultado. Se detiene con un mensaje claro y no toca configuraciones globales.
- `run.cmd`: detecta dependencias ausentes y puertos ocupados, muestra la dirección y abre el navegador cuando el servidor responde.
- `update.cmd`: actualiza `yt-dlp[default,curl-cffi]` (incluido `yt-dlp-ejs`) y solo informa éxito tras `pip check` y la comprobación de que `yt-dlp-ejs` coincide con lo que pide yt-dlp.
- Límites configurables (`SIFON_MAX_CONCURRENT`, `SIFON_MAX_QUEUE`, `SIFON_MAX_FILESIZE_MB`, `SIFON_MAX_DURATION_MIN`, `SIFON_MIN_FREE_DISK_MB`, `SIFON_TTL_MINUTES`, `SIFON_MAX_MEMORY_MB`) y códigos de error `TOO_LARGE`, `TOO_LONG`, `QUEUE_FULL`, `DISK_FULL`.
- Cancelación: `DELETE /api/jobs/{id}` y botón **Cancelar descarga** en la interfaz.
- `GET /api/health` informa también la versión de sifón, FFprobe, el motor de JavaScript y los límites activos.
- Uso de Node.js como motor de JavaScript cuando no hay Deno.
- Licencia MIT, `THIRD_PARTY.md`, `SECURITY.md`, plantilla de reporte de errores, `.gitattributes` y `.gitignore` completo.
- GitHub Actions: `ci.yml` (tests, contrato, navegador, instalación desde cero) y `evals.yml` (sitios reales, manual o semanal, no bloquea merges).

### Seguridad (revisión independiente)

- Tope de bytes por conexión en el proxy de salida (32 MB para `/api/info`, `SIFON_MAX_FILESIZE_MB` para descargas) y tope de memoria del proceso (`SIFON_MAX_MEMORY_MB`): una página que no termina ya no agota la RAM.
- ffmpeg ya no puede saltarse el proxy: se ignoran `NO_PROXY` y `ALL_PROXY` mientras corre el servidor y ffmpeg recibe una lista de protocolos permitidos sin `httpproxy://`.
- `is_blocked_ip` bloquea también IPv4 embebida en `::/96`, `64:ff9b::/96` y SIIT, `fec0::/10`, `192.88.99.0/24` y `5f00::/16`.
- `Origin` debe coincidir con el `Host` (mismo puerto); un `Host` mal formado se rechaza.
- El barrido de carpetas temporales solo toca `sifon-<número>` que contienen el archivo de latido; las carpetas que Windows no deja borrar se reintentan.

### Cambiado

- Seguridad: todo el tráfico de yt-dlp pasa por un proxy interno en `127.0.0.1` que resuelve cada nombre una vez y rechaza destinos no públicos. Cierra el límite conocido de versiones anteriores: las redirecciones y los cambios de DNS ya no pueden llegar a redes privadas (`BLOCKED_ADDRESS`).
- Una descarga fallida o cancelada borra sus archivos parciales de inmediato (antes esperaba el TTL).
- La carpeta temporal pasa a `%TEMP%\sifon-<pid>` y una ejecución nueva borra las que dejó una ejecución muerta (por latido).
- Descargas simultáneas por defecto: 2 (antes 3).
- El eval de sitios reales usa el mismo camino que la aplicación (con el proxy de salida).

### Problemas conocidos

Ver `docs/release-notes-v0.1.0.md`.
