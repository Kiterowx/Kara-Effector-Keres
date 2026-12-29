# Kara Effector Keres

Keres reemplaza a [Kara Effector Yuzu](https://github.com/Kiterowx/Kara-Effector-Keres/tree/452aaf2b32d3dfbd8f930fc42987b6a8fc630751), su precursor. En Yuzu me centré en la interfaz para crear efectos de karaoke en Aegisub. Con Keres también busco reducir el tiempo de renderizado. La opción **Optimizar resultados nuevos** permite unir bloques de etiquetas ASS y quitar líneas vacías o sin duración.

## Instalación

Necesitas Aegisub con Automation 4 Lua y permiso para ejecutar programas locales. Descarga el ZIP de tu sistema en [**Releases**](https://github.com/Kiterowx/Kara-Effector-Keres/releases/latest) y cierra Aegisub. Copia la carpeta `automation` del ZIP en tu perfil y combina las carpetas que ya existan.

- **Windows x64**. Usa `%APPDATA%\Aegisub\` o la carpeta de `aegisub.exe` si tienes la versión portátil.
- **Linux x64**. El perfil suele estar en `~/.config/aegisub/` o `~/.aegisub/`. Si el motor pierde el permiso de ejecución, abre una terminal en el perfil y ejecuta `chmod +x automation/include/kite/ke-k`.

### Si vienes de Yuzu

Con Aegisub cerrado, mueve `Kara-Effector-Yuzu.lua` fuera de `automation/autoload`. Conserva `Kara-Effector-Yuzu.ini` y `Kara-Effector-Yuzu-effects.lua` en `?user/config/`.

Si aún no existe `?user/Kara-Effector-Keres.kfx` ni su copia `.bak`, Keres lee tus preferencias y efectos de Yuzu sin modificar los originales. Revisa tus efectos en **Biblioteca**. Al guardar un efecto personal o aplicar una configuración, Keres crea su propia biblioteca. Si ya tienes una, usa **Biblioteca > Más > Importar**.

## Primer karaoke

1. Selecciona una línea ASS con tiempos de karaoke. Para un diálogo de dos segundos, prueba con `{\k50}Ka{\kf50}ra{\ko50}o{\K50}ke`.
2. Abre **Automation > Kara Effector Keres**, elige **Keres · Aurora** y pulsa **Cargar flujo**.
3. Pulsa **Probar 1 línea** y revisa el resultado en el video. Usa **Deshacer** para quitar la prueba antes de pulsar **Aplicar**.

## Compilación

El motor está en [Blood 0.0.24](https://github.com/anomalyco/blood/blob/v0.0.24/README.md), que sigue en fase **pre-alpha**. Los paquetes ya incluyen el motor compilado.

Para compilarlo necesitas Python 3.10 o posterior, Blood 0.0.24 y Zig 0.14.1. La primera compilación descarga la dependencia de [package.lock](keres/engine/package.lock). Desde la raíz del repositorio, ejecuta el comando de tu plataforma.

```sh
python keres/release.py windows-x64 --out dist
python3 keres/release.py linux-x64 --out dist
```

El ZIP de `dist/` contiene el macro Lua, el motor y el catálogo `effects.kfx`.

## Créditos y licencias

Desarrollé Yuzu a partir de [Kara Effector 3.6](https://github.com/KaraEffect0r/Kara_Effector), de Vict8r, Karalaura, NatsuoKE e Itachi Akatsuki.

Publico mi código y mis efectos originales de Keres y Yuzu bajo la [licencia MIT](LICENSE). El [código y los efectos de terceros](keres/NOTICE) conservan sus licencias y atribuciones originales.
