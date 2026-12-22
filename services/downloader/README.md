# Servicio downloader

Backend FastAPI + yt-dlp. Sirve también la interfaz de `web/`. Escucha solo en `127.0.0.1`. Instalación y uso: README de la raíz.

## Ejecutable de Windows

`app/desktop.py` es lo que ejecuta `sifon.exe`: elige un puerto libre (desde 8000), levanta el servidor (`server_app`) en un hilo, escribe `instance.json` en la carpeta de datos (una segunda ejecución la lee, comprueba `/api/health` y le pide a la instancia que traiga su ventana al frente con `POST /api/app/focus`; solo si no tiene ventana abre el navegador), muestra la ventana de `app/desktop_ui.py` (tkinter) o corre sin ventana (`--no-window`), busca actualizaciones de yt-dlp en segundo plano y cierra en orden (señal de interrupción, `SIGBREAK`, cierre de la ventana o el archivo `stop.request`). El foco viaja como una bandera (`WindowFocus`): el hilo del servidor solo la levanta y el refresco de la ventana, que ya corre cada 800 ms, hace el trabajo de Tk.

- `app/paths.py`: rutas en desarrollo y empaquetado (la carpeta del programa es de solo lectura; todo lo que se escribe va a `%LOCALAPPDATA%\sifon`, o a `SIFON_DATA_DIR`). El paquete antepone su `bin/` (ffmpeg, ffprobe, deno) al `PATH`.
- `app/destination.py`: dónde termina el archivo terminado. Sin `SIFON_OUTPUT_DIR` (o vacía) va a la carpeta `Downloads` del usuario; con la variable, a esa carpeta; con `SIFON_OUTPUT_DIR=off`, se queda en la carpeta temporal y el navegador baja la copia, como antes. `JobManager._save` lo mueve al terminar (`move_into`: toma el nombre de forma exclusiva, así dos descargas que terminan a la vez no eligen el mismo, y nunca pisa lo que ya está ahí; en otra unidad copia primero a un `.sifon-*.part` propio) y el navegador ya no baja nada. Si el movimiento falla, el archivo se queda en temporal y el trabajo informa `saved: false` y `delivery: "failed"` con su `expires_at`: una descarga nunca se pierde por no poder guardarla.
- `app/app_window.py`: la ventana propia de sifón — la misma página, dentro de WebView2, sin navegador. `available()` pide pywebview instalado y el runtime WebView2 (se busca en el registro: clave por máquina bajo `WOW6432Node` o por usuario en `HKCU`; `pv = 0.0.0.0` cuenta como ausente). `show(desktop)` crea la ventana (`create_window("sifón", url, 1100×780, text_select=True)`), corre la bandeja (`Tray`, ver abajo), corre `webview.start(gui="edgechromium", private_mode=False, storage_path=<datos>/webview)` — el `localStorage` de la página se conserva entre ejecuciones — y devuelve el control cuando sifón se cierra del todo. Cerrar la ventana la **esconde** (`window.events.closing` devuelve `False` y llama a `hide()`) si la bandeja arrancó; el ítem **Abrir sifón** hace `restore()+show()` y **Cerrar sifón** pasa por `Quit`: si quedan descargas (del servidor o en la fila de la página, `waiting.length`) pregunta entre salir al terminar, cancelarlas y salir, o seguir; recién entonces marca `leaving` y llama a `destroy()`, que vuelve a disparar `closing`. Sin pystray/Pillow no hay bandeja y cerrar la ventana hace lo mismo que **Cerrar sifón**. `ALLOW_DOWNLOADS` está activado: sin eso WebView2 ignora «Guardar una copia». `serve_focus_requests` (hilo propio, `start(func=...)`) atiende `POST /api/app/focus` con `restore()`/`show()`; un fallo se registra y el hilo sigue. Si el runtime falta, `desktop.choose_window` devuelve `None` y se usa la ruta del navegador (`--browser` también la fuerza). En modo ventana no se muestra la ventana tkinter de control: la ventana *es* la página.
- `app/tray.py`: el ícono de la bandeja (`Tray(on_open, on_quit, image=None)`; `start(pystray=..., image=...)` crea `pystray.Icon("sifon", …)` con dos ítems, **Abrir sifón** (predeterminado, doble clic) y **Cerrar sifón**, y corre su bucle con `run_detached()`; `stop()` lo saca). `icon_image(path)` usa el `sifon.ico` del paquete si se puede leer y, si no, dibuja un cuadrado azul con una flecha blanca (64×64); sin Pillow devuelve `None` y no hay bandeja.
- `app/notify.py`: la notificación de Windows al terminar (`winotify`). `toast_for(job)` arma título y cuerpo (`Descarga lista` / `Falló la descarga`) con el nombre del archivo o el título del video, **nunca la URL**; `announce(job)` manda el aviso con el archivo como destino (clic = abrirlo); `listener(notifier, wants)` es el gancho de `JobManager(on_finish=…)` y solo avisa si la página pidió los avisos (`prefs.notify === true`); `in_background` lo corre en un hilo porque la notificación lanza PowerShell. Si `winotify` falta o falla, devuelve `False` sin romper nada. La página ya no usa `new Notification` ni pide permisos: la casilla solo guarda la preferencia.
- `app/user_state.py`: las preferencias y el historial de la página, dos JSON en `<datos>/ui` (`prefs.json`, `history.json`). Reemplazo atómico, tope de 512 KB, un archivo corrupto o de tipo equivocado se lee como vacío, y uno que no se puede leer es un error (`503`), nunca un vacío. Cada documento tiene una revisión (`none` si nunca se guardó); escribir sobre una vieja da `Conflict`. El historial apagado se borra y no acepta entradas, y lo vencido sale del disco al leerlo.
- `app/file_actions.py`: `reveal` (Explorador con el archivo seleccionado, `open -R` en macOS, `xdg-open` en Linux) y `open_default` (el programa asociado), detrás de los endpoints `/reveal` y `/open`. Reciben el `spawn`/`start` por parámetro para poder probarlos sin abrir ventanas.
- `app/ytdlp_update.py`: descarga de PyPI la versión nueva de yt-dlp y la de `yt-dlp-ejs` que fija, verifica el SHA-256, extrae con límites, prueba en un subproceso (`sifon.exe --selftest-ytdlp <carpeta> <versión>`) y la deja en `<datos>\ytdlp\<versión>`. `packaging/sifon_entry.py` la antepone a `sys.path` **antes** de importar yt-dlp (en el ejecutable congelado, una carpeta en `sys.path` tiene prioridad sobre la copia incluida; lo comprueba `packaging/smoke_test.py`). Una actualización que no se importa se renombra `.bad` y se usa la incluida; una más vieja que la incluida se ignora.
- `app/mp4_repair.py`: al terminar una descarga de video, si el archivo `.mp4` no empieza con la caja `ftyp` pero contiene MPEG-TS (algunos sitios HLS anteponen un PNG falso de 1×1, ffprobe lo ve como `png_pipe` y el arreglo propio de yt-dlp no corre), lo remuxa con ffmpeg sin recodificar. Sin esto Google Drive rechaza el archivo. No depende de ffprobe. Pruebas: `tests/test_mp4_repair.py`.
- Seguridad del actualizador y del lanzador: ver `SECURITY.md` y `tests/test_ytdlp_update_hardening.py` / `tests/test_desktop_hardening.py` (regresiones de la revisión independiente). Instancia única: mutex nombrado de Windows por carpeta de datos (`SingleInstance`); `instance.json` es solo una pista para la segunda ejecución.
- Construcción y pruebas: `python packaging/build.py [--installer]` (PyInstaller, ffmpeg LGPL y Deno con hash verificado, ZIP portable, Inno Setup), `python packaging/smoke_test.py dist/sifon --ytdlp-src <site-packages> [--online]` (arranca el programa con un `PATH` sin Python, ffmpeg ni deno) y `packaging/test_installer.ps1` (instala, prueba y desinstala).
- Una excepción sin capturar en una app de ventana de PyInstaller abre un diálogo modal que bloquea al proceso: por eso `sifon_entry.py` captura todo, escribe `logs\crash.log` y solo muestra su propio aviso si hay ventana.

## Endpoints

Contrato completo en `contracts/api.openapi.json` (generado; un test falla si se desactualiza). Resumen:

- `GET /api/health`: `ok`, versión de sifón y de yt-dlp, si hay ffmpeg, ffprobe y motor de JavaScript (`deno`, `node` o `null`), los límites activos, `browser_session` (`Zen`, `Firefox`… o `null`: de qué navegador se puede usar la sesión) y `saves_to_disk` / `output_dir` (si hay carpeta de destino y cuál es: ver `SIFON_OUTPUT_DIR`).
- `POST /api/info` y `POST /api/jobs` aceptan `referer` (la página donde se encontró el video; se manda como encabezado *Referer*; solo `http(s)` sin espacios ni saltos de línea, hasta 2040 caracteres) y `use_browser_cookies` (usa las cookies del perfil de Zen/Firefox más reciente; `NO_BROWSER_SESSION` si no hay). `POST /api/jobs` acepta además `title` (hasta 200 caracteres): nombra el archivo, para streams sueltos que no tienen título propio.
- `POST /api/info`: `kind` `video` (título, miniatura, duración, autor, alturas, `subtitles` con `code`/`name`/`automatic` y `audio_languages` con `code`/`original`) o `playlist` (título, autor y `entries` con `url`/`title`/`duration`, hasta 200; extracción plana, sin abrir cada video). Un enlace a un video dentro de una lista es ese video.
- `POST /api/jobs`: crea una descarga. `mode` `video` (con `height` `best` o una altura en píxeles, `container` `mp4` por defecto o `mkv`, y `subtitles`, un idioma a incrustar) o `audio` (con `audio_format`). Para los dos: `audio_lang` (idioma de la pista de audio; si el sitio no la tiene, la de siempre), `name_template` (`title_id` por defecto, `title`, `uploader_title`, `date_title`) y `gentle` (pausas entre pedidos). Los idiomas se validan como etiqueta (`es`, `en-US`, `pt_BR`) porque terminan en filtros de yt-dlp. Devuelve `job_id` (202). Errores previos al trabajo: `400` (URL, red bloqueada), `429` `QUEUE_FULL`, `507` `DISK_FULL`.
- `GET /api/jobs/{id}`: estado (`queued`, `downloading`, `processing`, `done`, `error`, `cancelled`), porcentaje de la pista en curso (0 si no se sabe el tamaño), `track` (`video`/`audio` cuando vienen separadas), nombre de archivo, `path` (ruta absoluta del archivo terminado, esté donde esté) y `saved` (`true` si el archivo se movió a la carpeta de destino), `delivery` (`saved`, `temp` si no hay carpeta de destino, `failed` si no se pudo mover), `expires_at` (cuándo se borra lo que quedó en temporal), `warning` (`INCOMPLETE` si yt-dlp salteó fragmentos del stream, `CONTAINER` si el archivo no entra en el contenedor pedido), código y mensaje de error.
- `DELETE /api/jobs/{id}`: cancela un trabajo en cola o en curso. Si ya terminó, lo descarta junto con su archivo temporal (el que se guardó en la carpeta de destino **no** se borra). `404` si no existe.
- `GET /api/jobs/{id}/file`: baja el archivo terminado.
- `POST /api/jobs/{id}/reveal` y `POST /api/jobs/{id}/open`: muestran el archivo terminado en el explorador con el archivo seleccionado, o lo abren con el programa que Windows usa para él (`app/file_actions.py`). `404` si el trabajo no existe, `409` si todavía no terminó. No necesitan navegador: son la razón por la que la ventana propia puede prescindir de él.
- `POST /api/app/focus`: trae la ventana al frente. `ok: false` si no hay ventana que mostrar (corriendo con `--no-window`, o un servidor sin ventana como el de los tests); la segunda ejecución del programa lo usa y solo abre el navegador si le dicen que no hay ventana.
- `GET`/`PUT /api/prefs` (objeto) y `GET`/`PUT /api/history` (lista): lo que la página recuerda entre sesiones, guardado por el servidor en `<datos>/ui/prefs.json` y `history.json` (`app/user_state.py`, reemplazo atómico, tope de 512 KB → `413`, tipo equivocado → `422`). La respuesta trae la revisión en `ETag`; un `PUT` con `If-Match` viejo, o un historial con entradas mientras `prefs.history` no es `true`, da `412`. Antes vivía solo en `localStorage`, atado al origen (puerto incluido): si cambiaba el puerto se perdía. La página trabaja con una copia en memoria: ante un `412` relee los dos documentos y vuelve a aplicar el cambio (`updateDoc`). `localStorage` solo se lee para migrar una vez lo de versiones viejas (`syncState`).

Códigos de error (`error_code`): `INVALID_URL`, `UNSUPPORTED_SITE`, `LOGIN_REQUIRED`, `NO_BROWSER_SESSION`, `GEO_BLOCKED`, `RATE_LIMITED` (HTTP 429 o el "not a bot" de YouTube), `DRM`, `FFMPEG_MISSING`, `NETWORK`, `BLOCKED_ADDRESS`, `TOO_LARGE`, `TOO_LONG`, `QUEUE_FULL`, `DISK_FULL`, `CANCELLED`, `UNKNOWN`.

Regenerar el contrato (desde la raíz del repo):

```powershell
.\services\downloader\.venv\Scripts\python.exe scripts\gen_contract.py
```

## Límites

Variables `SIFON_*` leídas al crear la app (`app/config.py`); valores y efecto en el README de la raíz. Un valor inválido hace fallar el arranque con el nombre de la variable. Dónde se aplica cada uno:

- Cola y concurrencia: `JobManager.create` (el conteo y el alta se hacen bajo un mismo lock, así que pedidos simultáneos no superan el tope) y el pool de hilos.
- Tamaño y espacio libre: el hook de progreso de yt-dlp (`JobManager._check_limits`) aborta la descarga en curso; el espacio libre se vuelve a medir como mucho cada 2 s y también al crear el trabajo.
- Duración y transmisiones en vivo: `match_filter` de yt-dlp en `ytdlp_runner.run_download`, antes de bajar nada.
- Memoria: `SIFON_MAX_MEMORY_MB` fija un tope de memoria al proceso del servidor con un Job Object de Windows (`app/hardening.py`, solo lo aplica `server_app`, el punto de entrada de `run.cmd`; los tests no). yt-dlp guarda en memoria las páginas que descarga al extraer y una página que no termina nunca no pasa por ningún otro límite: al llegar al tope, el hilo de la descarga recibe `MemoryError` y el trabajo falla, en lugar de congelar el equipo. Además, el proxy de salida corta cada conexión al superar un tope de bytes (`SIFON_MAX_FILESIZE_MB` para descargas, 32 MB para `/api/info`).
- Cancelación: `JobManager.cancel` marca el trabajo; el hook de progreso lanza `CANCELLED` en el siguiente evento. Un trabajo en cola nunca arranca. Si se cancela mientras ffmpeg convierte, el resultado se descarta al terminar.

## Archivos temporales

`%TEMP%\sifon-<pid>` (ver `create_app`). Un trabajo fallido o cancelado borra su carpeta al terminar; uno completado, `SIFON_TTL_MINUTES` después (barrido cada 60 s); `shutdown()` deja de aceptar trabajos, cancela los activos, los espera hasta 10 s y borra todo; si alguno sigue (una conversión no se puede cortar) deja la carpeta para el próximo inicio. El registro de un archivo ya guardado no vence, así «Abrir carpeta» funciona mientras sifón esté abierto. Si Windows no deja borrar una carpeta porque un cliente todavía lee el archivo, se recuerda y se reintenta en cada barrido. La ejecución toca `.alive` al crearse y cada 60 s; al arrancar, `create_app` borra solo las carpetas llamadas `sifon-<número>` que **contienen** ese archivo y cuyo latido tiene más de 10 minutos: son de una ejecución que murió sin limpiar. Una carpeta sin `.alive` nunca se borra.

Con `SIFON_OUTPUT_DIR` el archivo terminado sale de esa carpeta apenas termina (`app/destination.py`), así que el TTL ya no lo alcanza y `DELETE` tampoco lo borra: solo se descarta la carpeta temporal del trabajo.

## Tests

Tres carriles, desde la raíz del repo (necesitan `.\install.cmd -Dev`):

| Carril | Comando | Notas |
|---|---|---|
| gate | `.\services\downloader\.venv\Scripts\python.exe -m pytest services\downloader\tests -q` | Local, sin internet. Incluye el proxy de salida, los límites con un servidor local y yt-dlp real, y el contrato. |
| e2e | `.\services\downloader\.venv\Scripts\python.exe -m pytest services\downloader\tests\e2e -m e2e -q` | Navegador real, necesita `.\services\downloader\.venv\Scripts\python.exe -m playwright install chromium` (una vez). |
| eval | `.\services\downloader\.venv\Scripts\python.exe -m pytest services\downloader\evals -m eval -s -q` | Usa la red y baja archivos reales de sitios reales. Umbral 80%. Necesita ffprobe. |

En GitHub Actions: `.github/workflows/ci.yml` corre el gate, el contrato, e2e y una instalación desde cero en Windows; `.github/workflows/evals.yml` corre el eval a mano o una vez por semana y **no bloquea** merges, porque depende de sitios externos.

### Cómo puntúa el eval

Cada uno de los 11 casos termina en uno de cuatro tipos, y se imprimen todos:

- `PASS`: el archivo es válido (ffprobe, códec y duración).
- `FAIL`: falla del producto (archivo incorrecto, un error que no es de red, cualquier otra excepción).
- `NETWORK`: error de red, timeout o `LOGIN_REQUIRED`. Se reintenta una vez; si vuelve a fallar, se registra así. Las URLs del eval son públicas, así que un login ahí es el sitio bloqueando a esa máquina (el "confirm you're not a bot" de YouTube en las IPs de GitHub Actions), no una falla del producto.
- `KNOWN_DEAD`: los dos casos de Vimeo (el video ya no existe y los demás piden login). Se corren y se imprimen, pero no cuentan. Si uno pasa, el eval imprime `PROMOTE` y falla para que lo muevas de vuelta a los casos activos.

Tasa = `PASS / (PASS + FAIL)` sobre los casos activos (`NETWORK` y `KNOWN_DEAD` no cuentan). Si los `NETWORK` son más del 25% de los casos activos, el veredicto es `INCONCLUSIVE` y el eval falla con un mensaje claro (nunca pasa en silencio ni se saltea). Si no, pasa cuando la tasa es de al menos 80%. El puntaje de cada caso queda en `evals/results/last_run.json` (ignorado por git), con su `kind`. URLs y cómo se verificaron: `evals/URL_VERIFICATION.md`. Los resultados por versión están en `CHANGELOG.md`.

## jobs.log

`services/downloader/jobs.log` (ignorado por git). Una línea JSON por job con `ts`, `job_id`, `mode`, `status`, `duration_s`, `error_code` y `host`. Nunca guarda la URL completa.

## Seguridad

La API no tiene autenticación. **No está preparada para exponerse directamente a internet ni a una red compartida**: quien llegue al puerto puede iniciar descargas en la máquina. Escucha solo en `127.0.0.1` (el lanzador lo fija; no cambies `--host`). Defensas, de afuera hacia adentro:

1. **Host y Origin** (middleware en `app/main.py`). El `Host` tiene que ser `127.0.0.1`, `localhost` o `[::1]` (sin importar puerto ni mayúsculas); si no, `403` `{"detail": "host not allowed"}`. Esto bloquea las páginas con DNS rebinding. En los métodos que no son GET, HEAD ni OPTIONS (incluido `DELETE`), si viene un `Origin`, su host tiene que ser uno de esos; si no, `403` `{"detail": "origin not allowed"}`. Un pedido sin `Origin` (curl, navegación directa) pasa. `create_app(..., allowed_hosts=...)` cambia la lista.
2. **Validación de la URL** (`app/urlcheck.py`). Esquema `http` o `https`, sin espacios, hasta 2048 caracteres, y el host no puede resolver a una dirección no pública (loopback, privada, link-local, reservada, multicast). Da un error rápido y claro, pero **no es la defensa**: resuelve una vez y después yt-dlp resuelve de nuevo.
3. **Proxy de salida** (`app/egress_proxy.py`), la defensa real. Todo pedido de yt-dlp (información y descarga, con cualquiera de sus clientes HTTP: urllib, requests y curl-cffi) sale por un proxy HTTP/CONNECT que escucha solo en `127.0.0.1`, en un puerto efímero. Para cada conexión resuelve el nombre **una vez**, rechaza (`403`, motivo `sifon-blocked-address`, código `BLOCKED_ADDRESS`) si **alguna** dirección resuelta no es pública, y conecta a la dirección que comprobó, sin resolver otra vez. Como cada salto de una redirección es una conexión nueva por el proxy, una URL pública que redirige a `192.168.x.x` o `127.0.0.1` también se bloquea, y un nombre que cambia de respuesta entre la comprobación y la conexión (DNS rebinding) no sirve. Si el proxy no arranca, la app no arranca.

Cubierto por tests (`tests/test_egress_proxy.py`, `tests/test_limits_integration.py`): redirección público → privado, respuesta DNS mixta, una sola resolución por conexión, IP literal privada, CONNECT, y la aplicación ensamblada con yt-dlp real.

4. **Entorno y ffmpeg.** `ffmpeg` es un proceso hijo con su propia red. El servidor (`server_app`) apunta `HTTP_PROXY`, `HTTPS_PROXY` y sus versiones en minúscula al proxy interno y elimina `NO_PROXY` y `ALL_PROXY` mientras corre (con `NO_PROXY=127.0.0.1` los manejadores `urllib` y `curl-cffi` de yt-dlp y el propio ffmpeg se saltaban el proxy: lo encontró la revisión de seguridad). Además a ffmpeg se le pasa una lista de protocolos permitidos (`-protocol_whitelist http,https,tls,tcp,crypto,data`, `app/formats.py`) que excluye `httpproxy://`, con el que un manifiesto HLS público podía hacer que ffmpeg se conectara directo a una dirección privada. **Costo:** cuando es ffmpeg quien baja los segmentos (poco frecuente: HLS con SAMPLE-AES y algunas transmisiones en vivo), los segmentos `https` fallan en lugar de arriesgar una conexión directa.

Cubierto además por `tests/test_review_regressions.py` (tope de bytes, entorno, ffmpeg con un manifiesto hostil, borrado reintentado), `tests/test_blocked_ip.py` (formas IPv6 con IPv4 embebida, rangos obsoletos) y `tests/test_api.py` (Origin con el mismo puerto que el `Host`, `Host` mal formado).

Lo que no cubre:

- Un proxy de empresa para salir a internet no se respeta (el tráfico de yt-dlp va solo por el proxy interno).
- El proxy reenvía a cualquier puerto de una dirección pública (también 22 o 25), no tiene autenticación y lo puede usar cualquier proceso local; solo escucha en `127.0.0.1` y nunca hacia redes privadas.
- Los límites de tamaño y de espacio libre se miden durante la descarga de cada flujo, no durante la fusión final de ffmpeg: un video con audio separado puede ocupar hasta cerca del doble del límite más el archivo fusionado. La duración solo se puede exigir si el sitio la informa.
- Los trabajos sí están limitados, pero `POST /api/info` no se encola: varias consultas simultáneas son posibles (cada una con el tope de 32 MB).
- Los clientes HTTP de yt-dlp son de terceros: un cliente nuevo que ignore la opción `proxy` evadiría el control. Los tres actuales se probaron; un cambio grande de yt-dlp justifica volver a correr los tests.
- No hay autenticación, límites por usuario ni cuotas: los límites son del equipo, no de quien llama.

## Limitaciones conocidas

- Sin login propio: los videos privados fallan con `LOGIN_REQUIRED`, salvo que el pedido traiga `use_browser_cookies` (cookies del perfil de Zen/Firefox, leídas con `cookiesfrombrowser` de yt-dlp; ver `app/browser_cookies.py`).
- yt-dlp se rompe cuando un sitio cambia: actualizarlo con `update.cmd`.
- Si falla cualquier consulta de progreso en la interfaz (no solo la primera), deja de mostrarse el avance, pero la descarga sigue en el servidor. Si el servidor se reinicia, la página muestra un mensaje genérico.
- El límite de tamaño es por archivo bajado; un video con audio separado puede acercarse al doble.
- Solo Windows está probado.
