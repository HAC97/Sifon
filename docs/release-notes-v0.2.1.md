# sifón v0.2.1

**Sifón ahora es una aplicación de escritorio**: la página se abre en su propia ventana (WebView2, el motor que ya trae Windows 11), con ícono en la bandeja y avisos de Windows al terminar. El archivo terminado va directo a tu carpeta de Descargas, sin pasar por el navegador.

## Descargar

Desde los archivos de esta versión:

- `sifon-0.2.1-setup.exe`: instalador. No pide administrador, crea un acceso en el menú Inicio y se desinstala desde *Configuración > Aplicaciones*.
- `sifon-0.2.1-windows-portable.zip`: sin instalar, descomprimí y ejecutá `sifon.exe`.
- `SHA256SUMS.txt`: hashes para comprobar la descarga (`Get-FileHash .\sifon-0.2.1-setup.exe -Algorithm SHA256`).

**El instalador no está firmado.** Windows puede mostrar "Windows protegió su PC": elegí *Más información > Ejecutar de todas formas*. Algún antivirus puede marcar por error un ejecutable nuevo y sin firmar.

## Qué trae

- **Ventana propia**: al abrir sifón aparece su ventana con la página adentro. Cerrarla con la X la esconde en la bandeja (ícono cerca del reloj) y las descargas siguen; ahí se elige **Abrir sifón** o **Cerrar sifón**. Abrir sifón de nuevo trae la ventana al frente. Si falta el runtime WebView2 de Edge (o con `--browser`), abre la página en el navegador y queda la ventana chica de control de siempre.
- **Descargas a tu carpeta de Descargas**: el archivo terminado se guarda ahí (o en `SIFON_OUTPUT_DIR`) y la página ofrece **Abrir carpeta**; ya no depende de que el navegador baje la copia.
- **Avisos de Windows**: la casilla *Avisarme cuando terminen* hace que sifón muestre una notificación del sistema al terminar o fallar una descarga; un clic abre el archivo.
- **Varias descargas a la vez** en una lista **Descargas**, con progreso, **Cancelar**, **Reintentar** y **Quitar**.
- **Más opciones**: video en MKV (para AV1/VP9 con Opus), elección de subtítulos e idioma del audio, nombre del archivo, **modo suave**, listas de reproducción, cola automática cuando el servidor está lleno y preferencias recordadas (también por sitio).
- **Sesión del navegador**: para sitios que piden inicio de sesión se pueden usar las cookies del perfil más reciente de Zen/Firefox, si lo pedís.
- **Preferencias e historial** guardados por sifón en `%LOCALAPPDATA%\sifon\ui`, no en el navegador; el historial sigue siendo opcional y se borra solo a los 7, 30 o 90 días.
- **yt-dlp se actualiza solo**, igual que en 0.2.0.

Todo el detalle está en [`CHANGELOG.md`](../CHANGELOG.md).

## Qué se probó (2026-12-14, Windows 11 Home)

| Prueba | Resultado |
|---|---|
| Tests locales (sin red) | 643 pasaron. Los 6 que fallaron son del entorno de prueba, no del código: el FFmpeg incluido en el paquete 0.2.0 que había instalado en la máquina no trae libx264 (4 tests de `test_mp4_repair.py`) y git bloqueado por permisos (2 tests de `test_repo_hygiene.py`); el CI los corre con el FFmpeg nuevo que baja al construir |
| Tests de navegador (Playwright) | no se corrieron en la máquina (sin navegador instalado) |
| Paquete construido a mano (`packaging/build.py --skip-tools`) | arranca, abre su ventana con la página, cerrarla la esconde en la bandeja (proceso vivo, `/api/health` responde), `/api/app/focus` la devuelve y una segunda ejecución sale sin abrir el navegador |
| Smoke offline del paquete, con el `bin/` de 0.2.0 | 29 de 31; las 2 fallas son `licenses/FFmpeg-LICENSE.txt` y `licenses/Deno-LICENSE.md`, que se bajan al construir sin `--skip-tools` |
| Notificación de Windows (winotify) | aviso real mostrado por el sistema |
| Suite del CI del tag (build, smoke offline + descarga real, instalador) | la corre `.github/workflows/release.yml` al empujar el tag |

## Problemas conocidos

- El instalador no está firmado (SmartScreen).
- En la ventana de sifón no están los botones de *buscar actualización de yt-dlp* / *reiniciar para aplicar*: la actualización se aplica la próxima vez que abrís sifón y el aviso automático se apaga con `SIFON_NO_AUTO_UPDATE=1`.
- **Cerrar sifón** desde la bandeja corta las descargas en curso sin preguntar, y es posible que en vez de salir solo esconda la ventana; en ese caso, terminá `sifon.exe` desde el Administrador de tareas. Corregido en el código para la próxima versión.
- Si la bandeja no pudo iniciarse, cerrar la ventana con la X termina sifón y también corta las descargas.
- Windows solo probado en Windows 11 Home; el runtime WebView2 es requisito para la ventana propia (sin él se usa el navegador).
- Los problemas conocidos de 0.2.0 siguen vigentes: solo YouTube, SoundCloud, archive.org y Dailymotion probados; Vimeo pide inicio de sesión; sin autenticación (no exponer a internet).

Reportar problemas: plantilla de Issues del repositorio, **sin cookies ni credenciales**. Vulnerabilidades: `SECURITY.md`.
