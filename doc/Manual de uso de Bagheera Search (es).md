# Manual de usuario de Bagheera Search

## 1. Introducción

**Bagheera Search** es una utilidad y una biblioteca de búsqueda de alto rendimiento que mejora la búsqueda estándar de **KDE Baloo**. Permite localizar archivos combinando los metadatos de los archivos, etiquetas jerárquicas y expresiones lógicas avanzadas.

Se puede usar desde la [línea de comandos](#2-interfaz-de-línea-de-comandos-cli), en su [propia ventana](#3-interfaz-gráfica), en la barra de búsqueda de Bagheera Image Viewer (con su motor de búsqueda Bagheera), en [Dolphin](#búsqueda-de-dolphin) y en [KRunner](../README.MD#krunner). La sintaxis de las consultas es la misma en todos.

## 2. Interfaz de línea de comandos (CLI)

La forma principal de usar el motor de búsqueda es la orden `bagheerasearch`.

### Uso básico

```bash
bagheerasearch "términos de la consulta" [opciones]
```

### Opciones globales

Qué se busca:

- `-d`, `--directory [carpeta]`: Busca solo en esa carpeta y en las que contiene.
  Admite `~` y rutas relativas.
- `-t`, `--type [tipo]`: Filtra los resultados por tipo de archivo, como `image`,
  `video` o `audio` (ver [Tipos admitidos](#7-tipos-admitidos)).
- `--year [AAAA]`: Filtra los resultados por el año en que se modificaron.
- `--month [MM]`: Filtra los resultados por el mes en que se modificaron (requiere
  `--year`).
- `--day [DD]`: Filtra los resultados por el día en que se modificaron (requiere
  `--year` y `--month`).
- `--no-aliases`: Busca las etiquetas y los nombres tal como se escriben, no por
  sus alias (ver [Alias de etiquetas](#alias-de-etiquetas) y
  [Personas, grupos y álbumes](#personas-grupos-y-álbumes)).

Qué resultados se muestran:

- `-s`, `--sort [orden]`: Ordena los resultados: `auto` (primero los últimos
  modificados, como sin la opción), `modified` (primero los más antiguos),
  `filename` (por nombre), `size` (primero los más grandes) o `none` (tal como se
  encuentran).
- `-l`, `--limit [N]`: Muestra como máximo N resultados (ninguno con 0).
- `-o`, `--offset [N]`: Se salta los N primeros resultados.

Cómo se muestran:

- `-i`, `--id`: Añade a cada resultado el ID del documento en Baloo.
- `-k`, `--konsole`: Muestra los archivos con el protocolo `file:/` y entre
  comillas.
- `-0`, `--null`: Termina cada resultado con un carácter nulo en lugar de un
  salto de línea y lo escribe en cuanto lo encuentra, para los programas que
  leen los resultados, como `xargs -0` o la búsqueda de Dolphin. Los errores y
  avisos van a la salida de error estándar.
- `-v`, `--verbose`: Muestra también la consulta, con los alias que se han
  añadido, las opciones, cuántos archivos se encontraron y cuánto se tardó.

Ayuda:

- `-h`, `--help`: Muestra un resumen de todas las opciones.
- `--help-query`: Muestra la ayuda detallada de la sintaxis de consulta admitida.
- `--version`: Muestra la versión de **Bagheera Search**.

Para los guiones, el código de salida es 0 cuando la búsqueda termina, aunque no
haya resultados; 2 cuando una opción o una fecha es incorrecta; 130 cuando se
detiene con `Ctrl+C`, así que la lista no está completa; y 1 con cualquier otro
error.

```bash
# Las 20 imágenes más grandes de las modificadas en junio de 2025.
bagheerasearch --type image --year 2025 --month 6 --sort size --limit 20
```

Sin subconsultas, los filtros de tipo y de fecha se aplican a la búsqueda
principal. Con subconsultas, se aplican solo a los elementos encontrados dentro
de las carpetas seleccionadas.

### Búsqueda de Dolphin

Dolphin busca en el contenido de los archivos con el script
`kio-filenamesearch-grep` de kio-extras, en `/usr/share/kio_filenamesearch/`,
que ejecuta un programa externo como ripgrep. Con el siguiente script en su
lugar, Dolphin busca con Bagheera Search: el texto de la barra de búsqueda es
una consulta de Bagheera Search, con `HAVING` y `SUBQUERY`, y los resultados
son los archivos indexados de la carpeta y sus subcarpetas.

Guárdalo como `~/.local/share/kio_filenamesearch/kio-filenamesearch-grep` y
hazlo ejecutable (`chmod +x`). Esa copia tiene prioridad sobre la del sistema,
y las actualizaciones de kio-extras no la sobrescriben. Bórrala para recuperar
la búsqueda de Dolphin como estaba.

```sh
#!/bin/sh
# Búsqueda de Dolphin con Bagheera Search: el texto buscado es una consulta
# de Bagheera Search sobre los archivos indexados de la carpeta y sus subcarpetas.
set -ef

case $1 in
    --check)
        # Sin bagheerasearch --null, Dolphin usa su propia búsqueda.
        bagheerasearch --help 2>/dev/null | grep -q -- '--null' || exit 127
        ;;
    --run)
        exec bagheerasearch --null -d "$PWD" -- "$2"
        ;;
    *)
        echo "Invalid argument: $1" >&2
        exit 1
        ;;
esac
```

- Dolphin usa el script cuando busca en el contenido de los archivos sin el
  indexador de archivos.
- Solo las carpetas que indexa Baloo tienen resultados: en las demás la
  búsqueda no encuentra nada.
- El script requiere la opción `--null` de `bagheerasearch`. Sin ella, Dolphin
  usa su propia búsqueda.
- Dolphin comprueba el texto como expresión regular antes de la búsqueda: una
  consulta con un paréntesis sin cerrar se rechaza como "Invalid search query".
- Dolphin muestra los errores de la consulta, como una expresión `HAVING`
  incorrecta.

---

## 3. Interfaz gráfica

**Bagheera Search GUI** hace las mismas búsquedas en una ventana. Abre **Buscador
Bagheera** desde el menú de aplicaciones, o ejecuta `bagheeragui`.

![Bagheera Search GUI - Una búsqueda](BagheeraGui%20-%20search%20(es).png)

La captura muestra las fotos apaisadas de la carpeta `Viajes` con la etiqueta
`Portugal`, con una valoración de 8 o más (4 estrellas) y modificadas este año. El
texto va en la barra de búsqueda, y lo demás se elige con los controles.

### Buscar

1. Escribe la consulta en la barra de búsqueda. Admite toda la
   [sintaxis de las consultas](#4-sintaxis-de-las-consultas), con `HAVING` y
   `SUBQUERY`. Mientras escribes,
   [sugiere](#sugerencias-al-escribir) lo que puede venir a continuación.
2. Elige los filtros que necesites. Todos son opcionales.
3. Pulsa **Intro** o **Buscar**. Mientras busca, el botón pasa a ser **Cancelar**.

La barra que hay bajo los resultados indica cuántos se muestran y avisa de lo que
puede explicarlos: un nombre de la consulta o de **Having** que no es una propiedad,
un valor que la propiedad no puede tener o una carpeta que no está en el índice de Baloo. Al cambiar la consulta o un filtro se vuelve a la
primera página, y las flechas de las páginas se desactivan hasta que busques de nuevo.

| Control | Qué hace |
| --- | --- |
| **Directorio** | Busca solo en esa carpeta y en las que contiene. Mientras escribes, propone carpetas. El botón **...** la elige. |
| **Tipo** | Muestra un solo tipo de archivo. Para los tipos que no están en la lista, escribe `type:` en la consulta. |
| **Orden** | Qué resultados van primero (ver más abajo). |
| **Ocultar iconos** | Oculta las miniaturas, que entonces no se leen. |
| **Having** | Añade un filtro a la consulta principal (ver [Having](#9-having)). Escríbelo sin comillas exteriores: `NOT tags=Trabajo`. |
| **Máx Resultados** | Cuántos resultados tiene cada página: 100, si no lo cambias. Con 0 se muestran todos. |
| **Desplazamiento** | Cuántos resultados se saltan. Las flechas de al lado van a la página anterior y a la siguiente. |
| **Año**, **Mes**, **Día** | Muestran solo los archivos modificados entonces. El mes necesita un año, y el día un mes. |

Las opciones de la línea de comandos, como `--type image`, no se pueden escribir en
la barra de búsqueda: usa los controles.

**Orden** tiene estas opciones:

* **Automático**: primero los últimos modificados.
* **Modificado**: al revés, primero los que llevan más tiempo sin modificarse.
* **Nombre de archivo**: por nombre, de la A a la Z, sea cual sea la carpeta. `IMG_9`
  va antes que `IMG_10`.
* **Tamaño**: primero los más grandes. Los tamaños se leen del disco, así que una
  búsqueda con muchos resultados en un disco lento o en una carpeta de red tarda más.
* **Ninguno**: tal como se encuentran.

Ordena todos los resultados, no solo los de la página. Al hacer clic en el título de
una columna se ordena solo la página que se ve, y las de las búsquedas siguientes,
hasta que elijas otro **Orden**.

Los botones que hay junto a los campos:

* **Ayuda de sintaxis**: muestra ejemplos de lo que se puede escribir ahí.
* **Borrar valor**: vacía el campo, o devuelve una lista a su primera opción.
* **Limpiar historial** (la escoba): olvida los valores anteriores de ese campo,
  después de preguntar. Cada campo guarda los últimos 25.
* **Limpiar**, junto a **Buscar**: vacía todos los campos y los resultados. No borra
  los historiales.

Si se renombra una etiqueta en otra aplicación de la suite, los campos y sus valores
anteriores pasan a tener el nombre nuevo.

Al cerrar la ventana, sus campos se guardan para la próxima vez. Una búsqueda abierta
desde Bagheera Manager o KRunner no usa los filtros de la última vez, solo su límite y
su orden.

### Subconsultas en la ventana

![Bagheera Search GUI - Subconsultas](BagheeraGui%20-%20subqueries%20(es).png)

Una [subconsulta](#10-subconsultas) busca dentro de las carpetas que encuentra la
consulta principal. Puedes escribirla en la barra de búsqueda o usar los controles:

1. Escribe en la barra de búsqueda lo que deben cumplir las **carpetas**.
2. Marca **Activar Subconsulta**.
3. Escribe en **Subconsulta** lo que deben cumplir los **archivos** que contienen. Si
   está vacía, se encuentran todos.
4. Pulsa **+ Añadir subconsulta** para combinarla con otra, y elige su **Operador**.
   El botón **-** la quita.

La captura busca en las carpetas llamadas `Portugal` las imágenes con la etiqueta
`Atardecer` y una valoración de 8 o más, y quita (**AND NOT**) las que tienen la
etiqueta `Familia`, que está en la segunda subconsulta. En la barra de búsqueda sería:

```text
filename:Portugal SUBQUERY tags:Atardecer HAVING rating>=8 AND NOT SUBQUERY tags:Familia
```

* El **Operador** de la primera subconsulta no tiene efecto, salvo si lleva **NOT**:
  entonces se buscan los archivos que no la cumplen.
* Cada subconsulta tiene su propio **Having**. El de arriba, en **Avanzado**, es el de
  la consulta principal.
* Los filtros de tipo y de fecha se aplican a los archivos, no a las carpetas.
* Las subconsultas de los controles se añaden después de las de la barra de búsqueda,
  en el orden en que se ven.
* Al desmarcar **Activar Subconsulta** no se borran.

### Resultados

* Haz **doble clic** en un resultado para abrirlo.
* Las **miniaturas** son las de la caché del escritorio, que también usan Dolphin y otros
  programas, incluidas las de vídeos y documentos. Si falta la de una imagen, se crea y
  se añade a esa caché, salvo en los volúmenes cifrados: se podría ver con el volumen
  cerrado.
* Las **rutas largas** se acortan por el centro. Pasa el ratón por encima de una para
  leerla entera.
* La línea de abajo dice qué resultados se muestran, o por qué falló la búsqueda.
* El último botón de la barra de búsqueda (**…**) abre un menú con **Exportar a
  CSV…**, que guarda en un archivo la ruta y el tipo de los resultados de la
  página; **Manual de Bagheera Search** (**F1**), que abre este manual en el
  idioma de la aplicación; y **Acerca de Bagheera Search**, que muestra su
  versión. Las
  secciones del manual están en un árbol a la izquierda, y el campo de arriba
  busca en su texto, aunque lo escribas sin acentos: **Intro** o **F3** va a la
  siguiente coincidencia y **Mayús+F3**, a la anterior.

El menú contextual de un resultado tiene:

* **Abrir**: con la aplicación predeterminada o con otra, cuyo programa se elige en
  el disco.
* **Abrir ubicación**: muestra el archivo en su carpeta, en Dolphin.
* **Información de Baloo…**: ver más abajo.
* **Portapapeles**: copia la ruta del archivo, la de su carpeta o su URL.

Si el archivo ya no existe, o su unidad no está montada, el menú indica **Archivo no
encontrado** y solo tiene **Portapapeles**.

### Información de Baloo

![Bagheera Search GUI - Información de Baloo](BagheeraGui%20-%20baloo%20information%20(es).png)

**Información de Baloo…** muestra lo que el índice de **Baloo** sabe del archivo, lo
mismo que `balooshow6 -x`. Sirve para averiguar por qué no se encuentra un archivo: lo
que no está aquí no se puede buscar.

* **Nombre interno** es el nombre de la propiedad en las consultas, como `width`.
* **Propiedades guardadas** son sus metadatos, e **Información interna**, más abajo,
  los términos por los que se encuentra: su nombre, sus etiquetas y su texto.
* Selecciona una fila para leer debajo su valor completo.
* **Ctrl+C** copia las filas seleccionadas, y **Copiar todo** la tabla entera.

**Reindexar** hace que Baloo vuelva a leer el archivo y reemplace toda su información,
como harían `balooctl6 clear` y `balooctl6 index`, pero sin sacar el archivo del índice
mientras tanto. Úsalo cuando la información sea antigua o esté incompleta.

* Tarda alrededor de un segundo, o unos pocos más si el archivo se modificó o se
  reindexó en los últimos dos minutos.
* Baloo tiene que estar en marcha e indexar la carpeta, y el archivo tiene que ser
  tuyo.
* El contenido del archivo y su fecha de modificación no cambian. Su fecha de cambio
  (`changed`) pasa a ser la actual.

Bagheera Manager tiene la misma ventana en el menú contextual de su pestaña
**Archivos**.

### Sugerencias al escribir

La barra de búsqueda y los campos **Having** y **Subconsulta** sugieren lo que se puede
escribir donde está el cursor, con una breve descripción:

* **Propiedades**, y después de ellas los operadores de comparación. Después de `type:`,
  los tipos de archivo.
* **AND**, **OR**, `HAVING` y `SUBQUERY` después de una palabra o de una condición.
* `!=`, `!:`, `changed` y las condiciones con `NOT` solo en una expresión `HAVING`,
  porque la consulta no los admite.
* **Expresiones de fecha** como `MODIFICADO HOY`, en el idioma del sistema o en el que estés
  escribiendo. Escribe un número para ver más: `MODIFICADO HACE 2` ofrece días, semanas,
  meses y años.
* **Búsquedas anteriores** que contienen lo escrito. Reemplazan todo el texto.

Elige una sugerencia con las flechas e **Intro**, o con el ratón. **Tabulador** completa
la palabra con la primera sugerencia. Si no hay ninguna seleccionada, **Intro** busca.
**Ctrl+Espacio** abre las sugerencias en cualquier momento, y **Esc** las cierra.

### Atajos de teclado

| Tecla | Acción |
| --- | --- |
| Intro | Busca, desde la barra de búsqueda o desde cualquier filtro que se escriba. |
| Ctrl+F | Va a la barra de búsqueda. |
| Ctrl+Espacio | Muestra las sugerencias. |
| Ctrl+Inicio | Vuelve a la primera página de resultados. |

### Configuración

El idioma es el del sistema. La variable de entorno `BAGHEERA_LANG` elige otro (`en`,
`es` o `gl`). Los campos y los historiales se guardan en
`~/.config/iserantes/bagheera/bagheeraguirc`.

## 4. Sintaxis de las consultas

**Bagheera** Search admite la completa sintaxis de consultas de Baloo para buscar palabras clave. Además, la cláusula `HAVING` admite una sintaxis aún más avanzada para filtrar con precisión.

```text
consulta [HAVING expresión] [[operador] SUBQUERY [consulta] [HAVING expresión]]...
```

Cada `HAVING` filtra la búsqueda que tiene justo delante; un `HAVING` vacío se
ignora y varias cláusulas `HAVING` en una búsqueda se unen con `AND`, cada una
como un todo: `HAVING "a OR b" HAVING c` es `(a OR b) AND c`.
Una `SUBQUERY` vacía busca todos los elementos de las carpetas seleccionadas por
la consulta principal. Los nombres de las cláusulas y los operadores se
escriben en mayúsculas. Las opciones se pueden intercalar con la consulta:
después de una opción y su valor, el texto continúa en la sección actual.
También se puede pasar toda la consulta como un único argumento entre comillas.
Conserva las comillas interiores cuando hagan falta para valores literales y
pon entre comillas los operadores de la shell como `>` y `(`. Por ejemplo,
`bagheerasearch 'filename="HAVING" SUBQUERY'` busca el valor literal `HAVING`
en la consulta principal. Las antiguas opciones `--having`, `--subquery` y
`--subquery-having` y sus alias cortos ya no se admiten.

Un apóstrofo que no se cierra forma parte de la palabra: `rock '90s HAVING
rating>=8`. Una comilla doble que no se cierra antes de un `HAVING` o un
`SUBQUERY` detiene la búsqueda con un error.

### Operadores lógicos

Combina varios criterios con operadores lógicos en mayúsculas:

- `AND`: Se deben cumplir las dos condiciones.
- `OR`: Se debe cumplir al menos una condición.
- `NOT`: Invierte la condición siguiente (solo disponible en `HAVING`).
  **Baloo** no tiene `NOT`: una consulta o subconsulta con `NOT` se detiene con
  un error en vez de no encontrar nada. Usa `HAVING "NOT tags=Trabajo"` (o
  `HAVING tags!=Trabajo`) o `AND NOT SUBQUERY` para dejar fuera archivos.
- `(...)`: Usa paréntesis para agrupar expresiones y definir el orden de evaluación.

**Baloo** evalúa `AND` y `OR` de izquierda a derecha, sin precedencia:
`a OR b AND c` es `(a OR b) AND c`. `HAVING`, en cambio, sigue la precedencia
habitual (ver [Having](#9-having)); usa paréntesis en caso de duda.

**Ejemplo:** `bagheerasearch 'type:Image AND modified>=2025-01-01 AND (tags:vacaciones OR tags:verano) HAVING NOT (tags:trabajo OR tags:oficina)'`

### Filtros por propiedad

Filtra por metadatos concretos del archivo con la sintaxis `propiedad <operador> valor`. En `HAVING` también puedes usar `propiedad <operador> propiedad` para comparar dos campos de metadatos distintos.

| Propiedad  | Descripción                                                                         |
| ---------- | ----------------------------------------------------------------------------------- |
| `tags`     | Palabras clave o etiquetas asignadas al archivo.                                    |
| `rating`   | Valoración del archivo, de 1 a 10. Cada estrella son 2: `rating=8` son 4 estrellas. |
| `filename` | El nombre del archivo.                                                              |
| `height`   | Alto de la imagen o del vídeo en píxeles.                                           |
| `width`    | Ancho de la imagen o del vídeo en píxeles.                                          |
| `type`     | El tipo **Baloo** del archivo (ver [Tipos admitidos](#7-tipos-admitidos)).          |
| `mimetype` | El tipo MIME del archivo (por ejemplo, `jpeg`).                                     |

La lista completa está en [Propiedades de búsqueda admitidas](#8-propiedades-de-búsqueda-admitidas).

**Baloo** no encuentra nada si el nombre no es una propiedad, como en
`artits:Queen` o `Alien: Romulus`. La búsqueda da un aviso, y un texto entre
comillas busca sus palabras: `"Alien: Romulus"`.

Tampoco encuentra nada con un valor que la propiedad no puede tener. La búsqueda da
un aviso con lo que tiene que ser:

| Propiedades | Valores | Estos no |
| --- | --- | --- |
| `rating`, `width`, `duration`... | Números enteros | `rating:alta`, `width>1920px`, `tracknumber=08` |
| `photofnumber`, `framerate`... | Números, con punto | `photofnumber>2,8` |
| `type` | Uno de los [tipos admitidos](#7-tipos-admitidos) | `type:Imagen`, `type:jpeg` (eso es `mimetype:jpeg`) |
| `modified` | Fechas completas | `modified:2025`, `modified>2025-6-1` |
| `imagedatetime`, `photodatetimeoriginal`, `creationdate` | Un año con `:`, o fechas completas con `>`, `>=`, `<` y `<=` | `imagedatetime:2025-06-10`: usa `imagedatetime>=2025-06-10 imagedatetime<2025-06-11` |

Un número con decimales encuentra los archivos que lo muestran, tenga las cifras que
tenga en el índice: `photofnumber=3.3` encuentra las fotos con esa apertura, que allí es
3.299999952316284. El índice de **Baloo** no guarda el signo: en una consulta,
`photoexposurebiasvalue=-1.5` encuentra también 1.5, y `photogpslongitude<0` no encuentra
el oeste. Usa `HAVING` con los números negativos.

Lo que solo tiene `HAVING` (`NOT`, `!=`, `!:`, `changed`, `path` y la comparación
de dos propiedades) detiene una consulta o subconsulta con un error en vez de no
encontrar nada.

### Operadores de comparación

**Bagheera** admite varias formas de comparar valores:

- `=`: Igual.
- `==`: Igualdad estricta (distingue mayúsculas), disponible solo en `HAVING`. En la consulta de **Baloo** es lo mismo que `=`.
- `!=`: Distinto, disponible solo en `HAVING`.
- `>` / `<`/ `>=`/ `<=`: Mayor que, menor que, mayor o igual que, menor o igual que (para valores numéricos y fechas). Con una fecha, **Baloo** compara con el comienzo de ese día: `modified>2025-06-10` también encuentra los archivos de ese día y `modified<=2025-06-10` los deja fuera. Usa `>=` y `<`: `modified>=2025-06-10 modified<2025-06-11` es ese día.
- `:`: Contiene o empieza por (no distingue mayúsculas). En la consulta de **Baloo** busca palabras, no un texto dentro del valor (ver [No se encuentra una frase en una propiedad con varios valores](#no-se-encuentra-una-frase-en-una-propiedad-con-varios-valores)).
- `!:`: No contiene, disponible solo en `HAVING`.

**Ejemplos:**

- **Buscar imágenes grandes**: `bagheerasearch "width > 1920" AND "height > 1080"`
- **Buscar una valoración concreta**: `bagheerasearch rating = 5`
- **Comparación entre propiedades**: `bagheerasearch --type image HAVING "width > height"` (encuentra las imágenes apaisadas).

---

## 5. Análisis avanzado de fechas

Una de las características más destacadas de **Bagheera** es su **analizador de fechas en lenguaje natural**, que permite filtrar archivos por su fecha de modificación con expresiones legibles.

### Expresiones admitidas

La primera palabra de una expresión (`MODIFIED`) se debe escribir en mayúsculas.

- `MODIFIED TODAY` o `MODIFIED THIS DAY`: Archivos modificados hoy.
- `MODIFIED YESTERDAY` o `MODIFIED LAST DAY`: Archivos modificados durante el día anterior.
- `MODIFIED THIS WEEK`, `MODIFIED THIS MONTH`, `MODIFIED THIS YEAR`: Archivos modificados desde el inicio de la semana (lunes), el mes o el año en curso.
- `MODIFIED LAST WEEK`, `MODIFIED LAST MONTH`, `MODIFIED LAST YEAR`: Archivos modificados durante la semana, el mes o el año naturales anteriores.
- `MODIFIED LAST [N] DAYS`: Archivos modificados en los últimos N días, hoy incluido (por ejemplo, `MODIFIED LAST 7 DAYS`). `WEEKS` cuenta N × 7 días de la misma forma. `MONTHS` y `YEARS` empiezan el mismo día de N meses o años atrás (por ejemplo, el 2026-12-09, `MODIFIED LAST 2 MONTHS` va del 2026-10-09 a hoy).
- `MODIFIED [N] DAYS AGO`: Archivos modificados ese día. Con `WEEKS`, `MONTHS` o `YEARS`, archivos modificados durante esa semana, ese mes o ese año naturales (por ejemplo, `MODIFIED 1 YEAR AGO` es todo el año anterior).
- **Conversión de números**: Puedes usar palabras de ONE a TWENTY en lugar de cifras (por ejemplo, `MODIFIED LAST TWO DAYS`).

### Castellano y gallego

Las mismas expresiones se pueden escribir en castellano y en gallego, sea cual sea el idioma del sistema, así que una búsqueda guardada funciona en todas partes. La primera palabra, `MODIFICADO`, se escribe en mayúsculas; los acentos y los artículos son opcionales (`MODIFICADO ULTIMOS 7 DIAS`, `MODIFICADO SEMANA PASADA`).

| Inglés | Castellano | Gallego |
| --- | --- | --- |
| `MODIFIED TODAY` | `MODIFICADO HOY` | `MODIFICADO HOXE` |
| `MODIFIED YESTERDAY` | `MODIFICADO AYER` | `MODIFICADO ONTE` |
| `MODIFIED THIS WEEK` | `MODIFICADO ESTA SEMANA` (`ESTE DÍA`, `ESTE MES`, `ESTE AÑO`) | `MODIFICADO ESTA SEMANA` (`ESTE DÍA`, `ESTE MES`, `ESTE ANO`) |
| `MODIFIED LAST WEEK` | `MODIFICADO LA SEMANA PASADA` (`EL DÍA/MES/AÑO PASADO`) | `MODIFICADO A SEMANA PASADA` (`O DÍA/MES/ANO PASADO`) |
| `MODIFIED LAST 7 DAYS` | `MODIFICADO LOS ÚLTIMOS 7 DÍAS` (`LAS ÚLTIMAS 2 SEMANAS`) | `MODIFICADO OS ÚLTIMOS 7 DÍAS` (`AS ÚLTIMAS 2 SEMANAS`) |
| `MODIFIED 3 DAYS AGO` | `MODIFICADO HACE 3 DÍAS` | `MODIFICADO HAI 3 DÍAS` |
| `ONE` … `TWENTY` | `UNO`/`UN`/`UNA` … `VEINTE` | `UN`/`UNHA` … `VINTE` |

Las palabras numéricas solo son números dentro de una expresión: `One Direction MODIFIED TODAY` sigue buscando `One Direction`.

---

## 6. Gestión de etiquetas

**Bagheera** trata las etiquetas con gran precisión, incluidas las etiquetas jerárquicas que se usan a menudo en KDE/Dolphin.

### Etiquetas jerárquicas

Las etiquetas se guardan con una estructura de ruta (por ejemplo, `People/Julia`).

- **Búsqueda**: Usa `tags=Julia` para encontrar todo lo etiquetado con "Julia", sea cual sea la categoría padre.
- **Coincidencia explícita**: `tags="People/Julia"` busca las palabras de la ruta en ese orden. **Baloo** compara las palabras de las etiquetas, no las etiquetas enteras, así que también encuentra `People/Julia Roberts`. Para una coincidencia exacta, filtra con `HAVING`: `HAVING 'tags="People/Julia"'`.

### Comportamientos conocidos y consejos

- **Espacios**: Para buscar etiquetas con espacios (por ejemplo, "María Callas"), pon el valor entre comillas, `tags:"María Callas"`, o usa guiones bajos: `tags=María_Callas`. Las dos formas encuentran las palabras juntas y en ese orden (ver [Frases](#frases-comillas-y-guiones-bajos)). También puedes buscar las partes por separado: `tags:Maria AND tags:Callas`.
- **Normalización**: Tanto **Baloo** como **Bagheera** tratan automáticamente los acentos y los signos diacríticos. Buscar `tags:vacacion` encuentra "Vacación".

### Alias de etiquetas

**Bagheera Image Viewer**, **Bagheera Tags** y **Bagheera Manager** permiten dar
alias a cualquier etiqueta: otros nombres de una persona (un apodo, un nombre
anterior o artístico, el nombre en otro alfabeto), el nombre oficial y el común
de un lugar (Kinkaku-ji y Rokuon-ji), sinónimos... **Bagheera Search** los lee y
encuentra una etiqueta por cualquiera de sus nombres:

- Un término `tags:` o `tags=` cuyo valor es un alias busca también las
  etiquetas con ese alias: `tags:Anita` pasa a ser
  `(tags:Anita OR tags="People/Ana García")`. Un alias de varias personas las
  encuentra a todas. La comparación no distingue mayúsculas, acentos ni
  katakana de hiragana.
- En `HAVING`, los alias de las etiquetas de un archivo cuentan como etiquetas
  del archivo: `HAVING "tags=Anita"` conserva los archivos etiquetados
  `People/Ana García`.
- Los alias de una etiqueta valen también para sus subetiquetas: si
  `Travel/Japón` tiene el alias `Nihon`, `tags=Nihon` encuentra los archivos
  etiquetados `Travel/Japón/Kyoto`, tanto en la consulta como en `HAVING`.
- Un alias sustituye un nombre completo, no un nivel de una ruta:
  `tags:"Travel/Nihon/Kyoto"` no encuentra `Travel/Japón/Kyoto`.
- `-v` muestra la consulta con los alias, y `--no-aliases` busca las etiquetas
  tal como se escriben.
- Los alias se leen de la carpeta de datos de Bagheera Image Viewer. Si este
  usa otra (su opción `--data-dir`), pon la misma carpeta en la variable de
  entorno `BAGHEERA_DATA_DIR` para buscar con sus alias.

---

## 7. Tipos admitidos

Se admiten los siguientes tipos, para usarlos en la opción `--type` o en la propiedad `type`:

- Archive
- Folder
- Audio
- Video
- Image
- Document
  - Spreadsheet
  - Presentation
- Text

Un archivo puede tener varios tipos: una hoja de cálculo es `Spreadsheet` y
`Document`, y un archivo de texto, `Text` y casi siempre `Document`. Se encuentra
por cualquiera de ellos.

---

## 8. Propiedades de búsqueda admitidas

Las propiedades se agrupan por tipo de archivo para consultarlas más fácilmente.

### Todos los archivos

- filename
- mimetype (Un tipo entero, como `mimetype:image/jpeg`, o una de sus palabras, como `mimetype:jpeg`. **Baloo** tarda minutos en encontrar un tipo entero que tienen muchos archivos, así que **Bagheera** busca entonces sus palabras: con miles de archivos, `mimetype:application/zip` puede encontrar también los de `application/epub+zip`)
- modified (Con el formato aaaa-MM-dd. `=` encuentra los archivos modificados ese día, a cualquier hora; un mes o un año solos, como `modified=2025-06`, no encuentran nada)
- rating
- tags
- type
- userComment (Nota: pon entre comillas los textos con espacios, como `userComment:"perfect face"`, o usa guiones bajos: `userComment:perfect_face`)

### Audio

- Album
- AlbumArtist
- Artist
- BitRate
- Channels
- Comment
- Composer
- Duration (Valor en segundos; por ejemplo, `'duration > 300'` para archivos de más de 5 minutos)
- Genre
- Lyricist
- ReleaseYear
- SampleRate
- TrackNumber

### Documentos

- Author
- Copyright
- CreationDate (Una fecha y hora, como `2024-04-02T10:30:00`. Nota: `=`, `==` y `:` con un día no encuentran nada; usa `>=` y `<`, como `creationdate>=2024-04-02 creationdate<2024-04-03`, o `:` con un año: `creationdate:2024`. Para `HAVING`, consulta la observación **Fechas** en [Having](#9-having)).
- Generator
- Keywords
- Language
- LineCount
- PageCount
- Publisher
- Subject
- Title
- WordCount

### Multimedia

- AspectRatio
- FrameRate
- Height
- Width

### Imágenes

- ImageDateTime (Una fecha y hora, como `2024-04-02T10:30:00+02:00`. Nota: `=`, `==` y `:` con un día no encuentran nada; usa `>=` y `<`, como `imagedatetime>=2024-04-02 imagedatetime<2024-04-03`, o `:` con un año: `imagedatetime:2024`. Para `HAVING`, consulta la observación **Fechas** en [Having](#9-having)).
- ImageOrientation
- Manufacturer (La marca de la cámara)
- Model (El modelo de la cámara)
- PhotoApertureValue
- PhotoDateTimeOriginal (Una fecha y hora, como ImageDateTime)
- PhotoExposureBiasValue
- PhotoExposureTime
- PhotoFlash
- PhotoFNumber
- PhotoFocalLength
- PhotoFocalLengthIn35mmFilm
- PhotoGpsAltitude
- PhotoGpsLatitude
- PhotoGpsLongitude
- PhotoISOSpeedRatings
- PhotoMeteringMode
- PhotoPixelXDimension
- PhotoPixelYDimension
- PhotoSaturation
- PhotoSharpness
- PhotoWhiteBalance

### Otras propiedades disponibles

La documentación de **Baloo** no incluye estas propiedades, pero también se pueden buscar. Solo encuentran algo si **Baloo** lee ese dato de tus archivos:

- Arranger
- AssistiveDescription
- AudioCodec
- ColorSpace
- Compilation
- Conductor
- Description
- DiscNumber
- Ensemble
- Label
- License
- Location
- Lyrics
- Opus
- OriginUrl
- OriginEmailSubject
- OriginEmailSender
- OriginEmailMessageId
- Performer
- PixelFormat
- ReplayGainAlbumPeak
- ReplayGainAlbumGain
- ReplayGainTrackPeak
- ReplayGainTrackGain
- TranslationUnitsTotal
- TranslationUnitsWithTranslation
- TranslationUnitsWithDraftTranslation
- TranslationLastAuthor
- TranslationLastUpDate
- TranslationTemplateDate
- VideoCodec

### Atajos de Bagheera

Estas dos propiedades no existen en **Baloo**: **Bagheera** las escribe con
otras. Funcionan en la consulta principal, en `SUBQUERY` y en `HAVING`.

| Atajo | Equivale a | Encuentra |
| ----- | ---------- | --------- |
| `folder:Fotos` | `(type:folder AND filename:Fotos)` | Las carpetas con esa palabra en su nombre, no los archivos que contienen. |
| `resolution>=1920x1080` | `(width>=1920 AND height>=1080)` | Las imágenes y los vídeos de al menos ese ancho y ese alto. |

- `folder` admite `:`, `=` y `==`, y `resolution` también `>`, `<`, `>=` y `<=`.
  En `resolution`, `:` es lo mismo que `=`.
- `resolution` compara los dos lados: `resolution>=1920x1080` deja fuera una foto
  vertical de 1080x1920.
- `!=` y `!:` solo funcionan en `HAVING`: `HAVING resolution!=1920x1080`.
- Una resolución que no sea `ANCHOxALTO` detiene la búsqueda con un error.

```bash
# Las imágenes de al menos 1920x1080 de las carpetas llamadas "Vacaciones".
bagheerasearch 'folder:Vacaciones SUBQUERY type:Image resolution>=1920x1080'
```

### Personas, grupos y álbumes

Una persona, un grupo o un álbum se encuentra por cualquiera de los nombres que
tiene en [Bagheera Manager](Manual%20de%20uso%20de%20Bagheera%20Manager%20(es).md):
si *Julio Verne* es un alias de *Jules Verne*, `author:"Julio Verne"` encuentra los
libros de los dos nombres. Vale para `author`, `artist`, `albumartist`, `composer`,
`lyricist`, `performer`, `ensemble`, `arranger`, `conductor` y `album`.

Además, **Bagheera** tiene dos propiedades que buscan en varias a la vez:

| Propiedad | Busca en |
| --------- | -------- |
| `musician:Wagner` | Todas las propiedades de música de la lista anterior, es decir, todas menos `author` y `album`. |
| `person:Verne` | Las mismas, `author` y las etiquetas vinculadas a esa persona en Bagheera Manager. |

- Funcionan también sin Bagheera Manager, pero solo con el nombre que escribas.
- En la consulta admiten `:`, `=` y `==`. En `HAVING`, también los demás operadores.
- En `HAVING`, `album` solo compara el título que está en el archivo.
- `--no-aliases` busca el nombre tal como se escribe.
- Un nombre de varias palabras puede no encontrarse en los archivos con varios
  artistas o autores (ver [No se encuentra una frase en una propiedad con varios
  valores](#no-se-encuentra-una-frase-en-una-propiedad-con-varios-valores)).

```bash
# La música en la que participa Richard Wagner, como compositor o como otra cosa.
bagheerasearch 'musician:"Richard Wagner"'
```

---

## 9. Having

La cláusula `HAVING` permite filtrar los resultados que devuelve **Baloo**. Admite la sintaxis estándar de **Baloo** más el operador `NOT`. Una palabra sin propiedad se busca en la ruta del archivo: `HAVING "NOT pdf"` descarta los archivos cuya ruta contiene `pdf`. Pon entre comillas o escapa los operadores de la shell como `>`, `>=`, `<` o `<=`.

Además, puedes usar:

- `==` (igualdad que distingue mayúsculas; no se comporta igual que '==' en Baloo)
- `!=` (distinto)
- `!:` (no contiene)
- Comparación entre propiedades (por ejemplo, `width > height`).
- `changed`: Una propiedad **propia de Bagheera** con el día del último cambio del archivo o de sus atributos: su contenido, nombre, permisos o etiquetas (el `ctime` que guarda **Baloo**, con el formato `aaaa-MM-dd`). No es la fecha de creación, que **Baloo** no guarda.

### Observaciones importantes

- **Precedencia**: `NOT` es el que más liga, después `AND` y después `OR`, y las condiciones escritas una detrás de otra se unen con `AND`: `a OR b c` es `a OR (b AND c)`. No es el orden de **Baloo**, que va de izquierda a derecha. `AND`, `OR` y `NOT` se escriben en mayúsculas, y solo son valores entre comillas: `tags="NOT"`.
- **Mayúsculas y acentos**: Las comparaciones de texto ignoran las mayúsculas y los acentos, como **Baloo**, salvo con `==`: `author=jose` encuentra "José", y `author==José` solo eso. `<` y `>` también los ignoran. La puntuación cuenta: `subject="Ciencia Ficción"` no encuentra "Ciencia-Ficción", mientras que **Baloo** encuentra las dos.
- **Números**: `=`, `!=`, `>`, `<`, `>=` y `<=` comparan números cuando los dos valores son números: `rating=05` encuentra los archivos con valoración 5 y `width=1920.0` las imágenes de 1920 píxeles de ancho. Como en **Baloo**, `:` busca el número, no sus cifras: `rating:1` no encuentra los archivos con valoración 10. En las propiedades con decimales, tres caracteres o más encuentran también los números que empiezan por ellos: `framerate:29.9` encuentra 29.97. Un número con decimales es el que se muestra: `photofnumber=3.3` encuentra también 3.299999952316284. Los demás valores se comparan como textos: `width>1920px` encuentra también las imágenes de 300 píxeles de ancho, así que un valor que no es un número da un aviso. También lo dan un tipo o una fecha que ningún archivo puede tener.
- **Fechas**: Las fechas se comparan como textos, lo que respeta su orden. `modified` y `changed` son días locales (`aaaa-MM-dd`), así que `=` encuentra un día y `:` un mes o un año (`modified:2025-06`). Las fechas de los metadatos (ImageDateTime, PhotoDateTimeOriginal, CreationDate...) llevan también la hora (`2024-04-02T10:30:00`): `=` y `==` con un día nunca coinciden con ellas y `<=` deja fuera ese día. Usa `:` (`imagedatetime:2024-04-02`, `imagedatetime:2024-04`) o `>=` y `<`.
- **Valores vacíos**: Puedes comprobar si hay o no un valor con comillas vacías. Por ejemplo, `tags!=""` encuentra cualquier archivo con al menos una etiqueta, y `tags=""` los archivos sin etiquetas.
- **Valores que faltan**: Un archivo sin una propiedad (un archivo sin valorar no tiene `rating`) solo cumple las comparaciones `!=` y `!:` con un valor. Por ejemplo, `rating<4` no encuentra los archivos sin valorar: usa `rating=""` para encontrarlos, `NOT rating>0` para encontrar los archivos sin valorar o con valoración 0, o `rating<4 OR rating=""` para incluirlos.
- **Niveles de las etiquetas**: Las comparaciones se hacen con la ruta completa de la etiqueta, con cada uno de sus niveles y con cada una de sus palabras. Un archivo etiquetado `People/María Callas` coincide con `People`, `María Callas`, `Maria`, `María`, `Callas` y la ruta completa, también con los espacios cambiados por guiones bajos (`María_Callas`, `People/María_Callas`). Una ruta no coincide con sus subetiquetas: `tags=Travel/Japan` no encuentra `Travel/Japan/Kyoto`, pero `tags:Travel/Japan` sí.
- **Tipos MIME**: `mimetype=image/jpeg` compara el tipo entero, y `mimetype=jpeg` una de sus palabras. Con `:` el tipo tiene todas las palabras, la última quizá sin terminar: `mimetype:application/zip` encuentra también `application/epub+zip`, y `=` no.
- **Listas de valores**: Con las etiquetas de un archivo, o con varios artistas o autores, `=`, `:` y las demás comparaciones positivas se cumplen cuando coincide uno de los valores; `!=` y `!:` se cumplen cuando no coincide ninguno. `tags!=Urgente` es lo mismo que `NOT tags=Urgente`: descarta todos los archivos etiquetados `Urgente`, tengan las demás etiquetas que tengan. Es igual cuando los dos lados son propiedades: `albumartist=artist` se cumple cuando el artista del álbum es uno de los artistas.
- **Valores y propiedades**: Un valor entre comillas es siempre un texto: `tags="Location"` busca esa etiqueta. Un nombre de propiedad sin comillas compara las dos propiedades (`width > height`), y con las etiquetas es también una etiqueta: `tags=Model` encuentra los archivos etiquetados `Model`. Un archivo sin la segunda propiedad no cumple `>`, `<`, `>=` ni `<=`. Los números y las fechas sin comillas son siempre valores.
- **Límite de caracteres**: A diferencia de **Baloo**, en `HAVING` no se aplica el mínimo de 3 caracteres para los valores de texto.
- **Comillas**: Los valores con espacios, paréntesis, operadores o alguno de `,` `;` `|` `*` `?` deben ir entre comillas: `HAVING 'tags="Ciencia ficción"'`. Las letras de cualquier alfabeto y los demás símbolos no necesitan comillas: `HAVING 'tags=マリア tags=María'`, `HAVING 'tags=AT&T'`, `HAVING "artist=O'Brien"`.
- **Otros nombres**: Como en **Baloo**, `kind`, `mtime` y `tag` son `type`, `modified` y `tags`. `content`, `metadata`, `includefolder` y `embeddedrating` solo funcionan en la consulta: `HAVING` da un aviso.
- **Errores de sintaxis**: Una cláusula `HAVING` con un error de sintaxis detiene la búsqueda con un mensaje de error. Una propiedad mal escrita (`artits:Queen`) no la detiene, pero da un aviso.
- **Velocidad**: Las condiciones que **Baloo** puede buscar por sí mismo se envían también a **Baloo**, así que la expresión se evalúa sobre muchos menos archivos, o sobre ninguno cuando **Baloo** encuentra justo los archivos de toda la expresión, como con `width>=1920 height>=1080`. Los resultados son los mismos. Están enumeradas en el [resumen](#resumen) de las limitaciones de **Baloo**.

---

## 10. Subconsultas

La consulta principal selecciona carpetas; cada `SUBQUERY` busca dentro de esas
carpetas. Sin consulta principal, buscan en todo el directorio global, o en
todos los archivos indexados. El directorio global restringe la consulta principal, mientras que
`--type`, `--year`, `--month` y `--day` filtran solo los resultados de las
subconsultas, no las carpetas seleccionadas por la consulta principal. La
primera subconsulta inicia el conjunto de resultados: un `AND`, `OR` u
`OR EXCLUSIVE` delante de ella se ignora, pero `NOT` toma el complemento de sus
resultados. Los resultados siguientes se combinan por el ID del archivo:

- `SUBQUERY` o `AND SUBQUERY`: intersección.
- `AND NOT SUBQUERY`: diferencia.
- `OR SUBQUERY`: unión.
- `OR NOT SUBQUERY`: unión con el complemento de la subconsulta.
- `OR EXCLUSIVE SUBQUERY`: diferencia simétrica (XOR).

Con un `--type` distinto de `Folder`, los directorios se excluyen aunque el
índice de Baloo los clasifique por error como de ese tipo.

El complemento lo forman los elementos indexados de las carpetas seleccionadas
que cumplen los filtros de tipo y de fecha de la subconsulta y no están en los
resultados filtrados de esa subconsulta. Si la consulta principal no selecciona
ninguna carpeta, el resultado está vacío. `AND` y `AND NOT` tienen precedencia
sobre `OR EXCLUSIVE`, que tiene precedencia sobre `OR` y `OR NOT`. Los
operadores con la misma precedencia se evalúan de izquierda a derecha. Cada
búsqueda puede tener su propio `HAVING`. Las carpetas que selecciona la
consulta principal no son resultados, solo lo que contienen (una carpeta
seleccionada dentro de otra sí lo es). Los resultados se ordenan por fecha de
modificación, de la más reciente a la más antigua, como ordena Baloo una
búsqueda, salvo que `--sort` pida otro orden; con `--sort none` conservan el
orden en que las búsquedas los encuentran por primera vez. `--offset` y
`--limit` se aplican después de las operaciones de conjuntos y de la ordenación.

**Ejemplo:** Buscar documentos modificados la semana pasada dentro de carpetas que coinciden con "Proyecto".

```bash
bagheerasearch --type Document Proyecto SUBQUERY "MODIFICADO LA SEMANA PASADA"
```

---

## 11. Limitaciones de Baloo y cómo superarlas

**Bagheera Search** envía la consulta a **Baloo** y después trabaja con lo que
**Baloo** devuelve. Algunas búsquedas no se pueden escribir con la sintaxis de
**Baloo**, y otras dan resultados distintos de lo que cabría esperar. La
sintaxis ampliada de **Bagheera** (`HAVING`, `SUBQUERY` y las expresiones de
fecha) las cubre. Esta sección enumera cada limitación con un ejemplo y la
forma de conseguir la búsqueda que quieres.

Cómo trabajan juntas las dos partes:

- La **consulta** (todo lo que va antes de `HAVING` o `SUBQUERY`) va a
  **Baloo**, con su sintaxis y sus límites. Debe acotar la búsqueda todo lo
  posible: un tipo, una carpeta (`--directory`), una etiqueta o una fecha.
- `HAVING` lee el índice de cada archivo que devolvió **Baloo** y conserva los
  que cumplen la expresión. Tiene su propia sintaxis, más rica (ver
  [Having](#9-having)).
- `SUBQUERY` lanza búsquedas independientes de **Baloo** dentro de las carpetas
  que selecciona la consulta principal y combina sus resultados como conjuntos
  (ver [Subconsultas](#10-subconsultas)).

### No hay NOT

**Baloo** no tiene el operador `NOT`. Toma `NOT` como una palabra más que
buscar, así que una consulta como esta no deja nada fuera: encuentra solo las
imágenes que además contienen la palabra "not" (a menudo ninguna), sin dar
error:

```bash
bagheerasearch 'type:Image NOT tags:Trabajo'    # Sintaxis de Baloo: busca la palabra "not"
```

**Bagheera** detiene una consulta así con un error en lugar de devolver un
resultado vacío. Para dejar fuera archivos, usa una de estas formas:

```bash
# HAVING con NOT: las imágenes sin la etiqueta Trabajo.
bagheerasearch type:Image HAVING NOT tags=Trabajo

# Lo mismo con "distinto".
bagheerasearch type:Image HAVING tags!=Trabajo

# Restar los resultados de una segunda búsqueda con AND NOT SUBQUERY.
bagheerasearch --directory ~/Imágenes SUBQUERY type:Image AND NOT SUBQUERY tags:Trabajo
```

`HAVING` compara exactamente las etiquetas de cada archivo: `tags!=Trabajo`
deja fuera los archivos con la etiqueta `Trabajo`, un nivel `Trabajo`
(`Proyectos/Trabajo`) o una palabra `Trabajo` (`Trabajo Final`), pero conserva
`Trabajos`. Con varias palabras, la etiqueta o uno de sus niveles tiene que ser
el valor completo: `tags!="Julia Roberts"` deja fuera `People/Julia Roberts`.
`AND NOT SUBQUERY tags:Trabajo` resta lo que **Baloo** encuentra
para `tags:Trabajo`, y **Baloo** encuentra también las palabras que empiezan
por `Trabajo`, así que deja fuera también `Trabajos`. Usa `HAVING` cuando
necesites la regla exacta y `SUBQUERY` cuando quieras el significado de
**Baloo** de la búsqueda restada, o para restar una búsqueda entera con sus
propias condiciones.

### No hay "distinto" ni "no contiene"

**Baloo** tampoco tiene `!=` ni `!:`: una consulta que los lleve se detiene con un
error. `HAVING` tiene los dos:

```bash
# Imágenes cuyo título no contiene "borrador".
bagheerasearch type:Image HAVING 'title!:borrador'

# Imágenes cuyo modelo de cámara no es "Pixel 7" (entre comillas: tiene un espacio).
bagheerasearch type:Image HAVING 'model!="Pixel 7"'
```

### AND y OR no tienen precedencia en Baloo

**Baloo** evalúa `AND` y `OR` de izquierda a derecha, sin dar a `AND`
precedencia sobre `OR`:

```bash
# Baloo lo lee como (tags:Familia OR tags:Viajes) AND rating>=4:
bagheerasearch 'tags:Familia OR tags:Viajes AND rating>=4'

# Escribe los paréntesis para obtener Familia, o Viajes con valoración 4 o más:
bagheerasearch 'tags:Familia OR (tags:Viajes AND rating>=4)'
```

`HAVING` sigue la precedencia habitual (`NOT`, después `AND`, después `OR`),
así que el mismo texto significa otra cosa allí:

```bash
# HAVING lo lee como tags=Familia OR (tags=Viajes AND rating>=4):
bagheerasearch type:Image HAVING 'tags=Familia OR tags=Viajes AND rating>=4'
```

Usa paréntesis en los dos sitios siempre que mezcles `AND` y `OR`.

### Buscar una etiqueta encuentra también las etiquetas más largas que la contienen

**Baloo** no guarda las etiquetas tal como las escribiste para buscar en
ellas, sino las palabras que las forman: para un archivo etiquetado
`People/Julia Roberts` guarda las palabras `people`, `julia` y `roberts` (en
minúsculas y sin acentos). Una búsqueda de `tags="People/Julia"` encuentra los
archivos con una etiqueta que tiene las palabras `people` y `julia`, en ese
orden, así que encuentra también las etiquetas más largas que las contienen:

| Etiqueta del archivo | ¿La encuentra `tags="People/Julia"`? |
| --- | --- |
| `People/Julia` | Sí |
| `People/Julia Roberts` | Sí: tiene las palabras `people` y `julia` |
| `People/Julia Child` | Sí, por el mismo motivo |
| `People/Juliana` | No: `juliana` es otra palabra (entre comillas, las palabras deben ser enteras) |

`HAVING` compara las etiquetas tal como las escribiste, así que conserva solo
la etiqueta exacta:

```bash
# Encuentra People/Julia, pero también People/Julia Roberts y People/Julia Child.
bagheerasearch 'tags="People/Julia"'

# Solo los archivos etiquetados exactamente People/Julia:
bagheerasearch 'tags="People/Julia"' HAVING 'tags="People/Julia"'

# Ciencia, pero no Ciencia ficción:
bagheerasearch tags=Ciencia HAVING 'tags!="Ciencia ficción"'
```

Conserva el término de **Baloo** antes de `HAVING`: hace que **Baloo** devuelva
pocos archivos, y `HAVING` solo tiene que revisar esos.

### Las palabras parciales necesitan tres caracteres

**Baloo** encuentra las palabras que empiezan por un texto solo cuando el texto
tiene tres caracteres o más. Los textos más cortos tienen que ser palabras
enteras:

```bash
bagheerasearch tags:Jo     # Sintaxis de Baloo: solo una palabra de etiqueta que sea exactamente "Jo"
bagheerasearch tags:Joh    # Sintaxis de Baloo: John, Johnson...
```

`HAVING` busca cualquier texto dentro del valor, sea cual sea su longitud:

```bash
# Imágenes con una etiqueta que contiene "jo": Jo, John, Mejor...
bagheerasearch type:Image HAVING tags:jo
```

### No se buscan los nombres de las carpetas

Las palabras que **Baloo** encuentra para un archivo salen de su nombre y de su
contenido, no de las carpetas en las que está. Una foto `IMG_1234.jpg` de la
carpeta `Vacaciones 2024` no se encuentra con la palabra `vacaciones`:

```bash
bagheerasearch vacaciones    # Sintaxis de Baloo: la carpeta y los archivos llamados "vacaciones", no las fotos que contiene
```

**Bagheera** tiene tres formas de buscar por carpeta:

```bash
# Una palabra sin propiedad en HAVING se busca en toda la ruta.
bagheerasearch type:Image HAVING vacaciones

# Las carpetas que coinciden con "vacaciones" y después las imágenes que contienen.
bagheerasearch vacaciones SUBQUERY type:Image

# Una carpeta conocida: restringe la búsqueda a ella.
bagheerasearch --directory '~/Imágenes/Vacaciones 2024' type:Image
```

### No se pueden encontrar los archivos sin un valor

**Baloo** no tiene ningún término para un valor que un archivo no tiene: un
archivo sin valorar no tiene valoración, así que `rating=0` no encuentra nada,
y no hay forma de pedir los archivos sin etiquetas. `HAVING` comprueba si hay
un valor con comillas vacías:

```bash
# Imágenes sin valoración.
bagheerasearch type:Image HAVING 'rating=""'

# Imágenes sin etiquetas, e imágenes con al menos una etiqueta.
bagheerasearch type:Image HAVING 'tags=""'
bagheerasearch type:Image HAVING 'tags!=""'

# Con valoración inferior a 3, incluidas las que no tienen valoración.
bagheerasearch type:Image HAVING 'rating<3 OR rating=""'
```

### No se pueden comparar dos propiedades

**Baloo** compara una propiedad solo con un valor: una consulta con
`width>height` se detiene con un error. En `HAVING`, un nombre de propiedad sin comillas a la derecha es el valor
de esa propiedad:

```bash
# Imágenes apaisadas.
bagheerasearch type:Image HAVING 'width>height'

# Imágenes cuyo nombre, permisos o etiquetas cambiaron después que su contenido.
bagheerasearch type:Image HAVING 'changed>modified'
```

### No hay fecha de cambio

**Baloo** guarda la fecha del último cambio de cada archivo (`ctime`: contenido,
nombre, permisos o etiquetas), pero no busca por ella: una consulta con `changed`
se detiene con un error. `HAVING` sí la tiene (no hay fecha de creación: **Baloo** no la guarda):

```bash
# Imágenes cuyo nombre, permisos, etiquetas o contenido cambiaron en 2024 o después.
bagheerasearch type:Image HAVING 'changed>=2024-01-01'
```

### Las comparaciones de texto no distinguen mayúsculas

**Baloo** no tiene ninguna comparación que distinga mayúsculas. En `HAVING`,
`==` compara el texto exacto:

```bash
# La etiqueta escrita "NASA", no "Nasa" ni "nasa".
bagheerasearch tags:nasa HAVING tags==NASA
```

### Fechas relativas

**Baloo** solo entiende fechas fijas. **Bagheera** convierte las expresiones de
fecha en los intervalos de fechas que entiende **Baloo**, en la consulta, en
`HAVING` y en las subconsultas (ver
[Análisis avanzado de fechas](#5-análisis-avanzado-de-fechas)):

```bash
bagheerasearch type:Image MODIFIED LAST WEEK
bagheerasearch type:Image HAVING MODIFICADO ESTE AÑO
```

### Combinar búsquedas distintas

Una sola consulta de **Baloo** no puede combinar dos búsquedas como conjuntos:
no tiene diferencia ni "una u otra pero no las dos". Con subconsultas, cada
búsqueda se lanza por separado (con su propio `HAVING`) y se combinan sus
resultados:

```bash
# Etiquetadas Familia o Viajes, pero no las dos (diferencia simétrica).
bagheerasearch --directory ~/Imágenes SUBQUERY tags:Familia OR EXCLUSIVE SUBQUERY tags:Viajes

# Cada búsqueda con su propio HAVING: Familia con valoración 5, o Viajes con 4 o más.
bagheerasearch --directory ~/Imágenes --type Image SUBQUERY tags:Familia HAVING rating=5 OR SUBQUERY tags:Viajes HAVING 'rating>=4'

# Modificadas este mes y sin las etiquetas Trabajo ni Borrador.
bagheerasearch --directory ~/Imágenes SUBQUERY MODIFIED THIS MONTH AND NOT SUBQUERY tags:Trabajo AND NOT SUBQUERY tags:Borrador
```

La consulta principal selecciona las carpetas en las que buscan las
subconsultas. Aquí está vacía, así que buscan en todo `--directory`, incluidas
sus subcarpetas.

### Frases: comillas y guiones bajos

**Baloo** busca un texto entre comillas dobles como una frase: sus palabras
juntas y en ese orden. Las palabras unidas por `_` son la misma frase, en
cualquier propiedad (`tags`, `usercomment`, `title`, `generator`...) y en el
texto de los archivos. Estas dos encuentran los mismos archivos:

```bash
bagheerasearch 'usercomment:"perfect face"'
bagheerasearch usercomment:perfect_face
```

**Baloo** no conoce las comillas simples: en `usercomment:'perfect face'` busca
las dos palabras en cualquier sitio, así que encuentra otros archivos, o
ninguno (`generator:'Adobe Photoshop'` no encuentra nada), y no encuentra nada
con un tipo, un número o una fecha (`type:'Image'`, `width>'1920'`).
**Bagheera** envía cualquier texto entre comillas, simples o dobles, con
comillas dobles y sus palabras unidas con `_`, así que las dos comillas
funcionan con cualquier valor. Bagheera Image Viewer hace lo mismo con sus dos
motores de búsqueda.

La shell quita las comillas antes de que **Bagheera** las vea. En
`bagheerasearch usercomment:"perfect face"` recibe `usercomment:perfect face`:
la palabra `perfect` en el comentario, y `face` en cualquier sitio. Pon
comillas simples alrededor del término o de toda la consulta, para que la shell
las quite y conserve las comillas dobles, o une las palabras con `_`:

```bash
bagheerasearch usercomment:"perfect face"        # la shell quita las comillas: dos palabras
bagheerasearch usercomment:'"perfect face"'      # una frase
bagheerasearch 'usercomment:"perfect face"'      # una frase
bagheerasearch usercomment:perfect_face          # una frase
bagheerasearch tags='"Utada Hikaru"' type:Image  # una frase en un término de la consulta
```

La barra de búsqueda de Bagheera Image Viewer no es una shell: escribe la
consulta sin las comillas exteriores que necesita la shell,
`tags="Utada Hikaru"` o `tags=Utada_Hikaru` (las comillas simples,
`tags='Utada Hikaru'`, también funcionan). Conserva las comillas después de una
propiedad, pero las quita de una palabra entera entre comillas, como hace la
shell: para una frase sin propiedad escribe `perfect_face`.

En `HAVING`, `_` es un carácter como los demás, salvo en las etiquetas, que
también se comparan con sus espacios cambiados por `_`. Un comentario de
usuario se compara palabra a palabra: **Baloo** guarda sus palabras, no el
texto, así que `HAVING 'usercomment=perfect usercomment=face'` funciona, pero
ni `usercomment:perfect_face` ni `'usercomment:"perfect face"'` encuentran nada
allí. Busca una frase de un comentario en la consulta, antes de `HAVING`.

### No se encuentra una frase en una propiedad con varios valores

Un archivo puede tener varios valores en una propiedad: los autores de un libro
escrito por dos personas, o los artistas de un dúo. Desde la versión 6.32,
**Baloo** no encuentra una frase en esa propiedad, ni con `:` ni con `=`, ni
entre comillas ni con `_`. No encuentra el archivo por ninguno de sus valores,
aunque sí cada una de sus palabras: una canción de `"Joliet" Jake Blues` y
`Ray Charles` no la encuentra ni `artist:"Joliet Jake Blues"` ni
`artist:"Ray Charles"`. Así, buscar un autor o un artista por su nombre completo
puede dejar fuera archivos solo porque el campo tiene más nombres. Las etiquetas
y el texto de los archivos no tienen este problema.

Con varias palabras, `:` y `=` son la misma búsqueda en **Baloo**: las palabras
juntas y en ese orden. **Baloo** guarda las palabras de un valor, no su texto
(ver [Buscar una etiqueta encuentra también las etiquetas más largas que la
contienen](#buscar-una-etiqueta-encuentra-también-las-etiquetas-más-largas-que-la-contienen)),
así que `:` no busca un texto dentro del valor. Solo se diferencia de `=` con
una sola palabra, que también encuentra al principio de palabras más largas
(ver [Las palabras parciales necesitan tres
caracteres](#las-palabras-parciales-necesitan-tres-caracteres)).

**Bagheera** busca también como frases los nombres de personas que conoce,
los que muestra Bagheera Manager, con cada forma en que aparecen en los
archivos, así que tiene el mismo límite. Un **Baloo** con esto corregido
encuentra con `artist:"Lionel Richie"` las canciones que Lionel Richie
comparte con otros artistas. Mientras tanto, busca cada palabra en la
propiedad y añade `HAVING` para quedarte solo con los archivos en los que uno
de los valores es ese nombre, porque las palabras pueden venir de nombres
distintos (`artist:Lionel artist:Richie` encuentra también «Richie Lionel»):

```bash
# Cada palabra en los artistas: encuentra también las canciones con más artistas.
bagheerasearch artist:Lionel artist:Richie

# Solo los archivos con el artista Lionel Richie, solo o con otros.
bagheerasearch 'artist:Lionel artist:Richie HAVING artist="Lionel Richie"'
```

### Comillas

Escribe la consulta de forma que la shell pase la expresión de `HAVING` sin sus
comillas exteriores. Estas dos formas son iguales:

```bash
bagheerasearch type:Image HAVING 'tags!="Ciencia ficción"'
bagheerasearch 'type:Image HAVING tags!="Ciencia ficción"'
```

En Bash, escribe las condiciones con `!:` entre comillas simples, como
`'title!:borrador'`. Sin comillas, o entre comillas dobles, Bash toma `!:` por una
orden del historial y da un error. Y sin comillas, `>` y `<` escriben o leen un
archivo: `HAVING width>height` crea uno llamado `height`.

Pero unas comillas alrededor de toda la expresión de `HAVING` dentro de una
consulta que ya va entre comillas la convierten en un texto que buscar en la
ruta: en `bagheerasearch 'type:Image HAVING "NOT tags=Trabajo"'`, `HAVING`
conserva los archivos cuya ruta contiene `NOT tags=Trabajo`. La barra de
búsqueda de Bagheera Image Viewer quita las comillas exteriores de cada palabra,
como hace la shell, así que allí `type:Image HAVING "NOT tags=Trabajo"`
funciona. La barra de búsqueda y los campos **Having** de Bagheera Search GUI
las conservan, así que escribe allí la expresión sin comillas exteriores:
`NOT tags=Trabajo`.

### Resumen

| Quieres | Baloo | Bagheera |
| --- | --- | --- |
| Dejar fuera una etiqueta | No es posible (`NOT` se busca como palabra) | `HAVING tags!=Trabajo`, `HAVING NOT tags=Trabajo` o `AND NOT SUBQUERY tags:Trabajo` |
| Una frase | `"a b"` o `a_b` (`'a b'` busca las palabras en cualquier sitio) | `"a b"`, `'a b'` o `a_b` |
| Un nombre entre varios valores de una propiedad | Cada palabra: `artist:Lionel artist:Richie` (la frase no encuentra el archivo) | Lo mismo que **Baloo**: `artist:Lionel artist:Richie HAVING artist="Lionel Richie"` |
| Distinto, no contiene | No es posible | `HAVING title!=x`, `HAVING 'title!:x'` |
| `AND` antes que `OR` | De izquierda a derecha: escribe paréntesis | `HAVING` da precedencia a `AND` |
| Una etiqueta exacta | Encuentra también etiquetas más largas | `HAVING 'tags="People/Julia"'` |
| Parte de una palabra de 1 o 2 caracteres | No es posible | `HAVING tags:jo` |
| Archivos dentro de carpetas por el nombre de la carpeta | No es posible | `HAVING vacaciones`, `vacaciones SUBQUERY type:Image` |
| Archivos sin un valor | No es posible | `HAVING 'rating=""'`, `HAVING 'tags=""'` |
| Comparar dos propiedades | No es posible | `HAVING 'width>height'` |
| Fecha de cambio (`ctime`) | No es posible | `HAVING 'changed>=2024-01-01'` |
| Texto que distingue mayúsculas | No es posible | `HAVING tags==NASA` |
| Fechas relativas | No es posible | `MODIFICADO LA SEMANA PASADA` |
| Diferencia, XOR de búsquedas | No es posible | `AND NOT SUBQUERY`, `OR EXCLUSIVE SUBQUERY` |

`HAVING` lee el índice de cada archivo que devuelve **Baloo**, así que es más
lento que un término de **Baloo**: da a **Baloo** una consulta que acote la
búsqueda. **Bagheera** ya envía a **Baloo** las condiciones de `HAVING` que
puede buscar por sí mismo, así que `HAVING 'rating>=4'` es tan rápido como el
término de **Baloo**. Son estas:

- Números: `rating`, `width`, `height`, `duration`, `releaseYear`,
  `trackNumber` y similares frente a un número, salvo con `!=`.
- Fechas: `modified` frente a una fecha, salvo con `!=`.
- Etiquetas: una palabra, un nivel o la etiqueta completa (`tags=paris`,
  `tags="Julia Roberts"`) o una parte de una etiqueta (`tags:paris`).
- Tipos: `type=Image`, y el tipo MIME o una palabra suya (`mimetype=png`).
- Textos: `title`, `album`, `genre`, `model`, `subject` y similares, y el
  nombre completo del archivo, con `=` o `==` (`model="NIKON D90"`,
  `filename=playa.jpg`). No con `:`, que encuentra cualquier parte del texto,
  ni los nombres de personas (`artist`, `author`...), que `HAVING` encuentra
  también por sus otros nombres.

Pueden ir unidas con `AND`, y con `OR` si **Baloo** puede buscar todas las
condiciones del `OR`; las que llevan `NOT` no se envían.

---

## 12. Ejemplos

Estos son algunos ejemplos prácticos de cómo usar **Bagheera Search**:

```bash
# Imágenes modificadas hoy.
bagheerasearch --type image MODIFICADO HOY

# Apaisadas y sin la etiqueta "Trabajo".
bagheerasearch --type image HAVING "width > height AND NOT tags:Trabajo"

# Archivos con valoración alta modificados el año pasado.
bagheerasearch "rating >= 9 AND MODIFICADO HACE 1 AÑO"

# Búsqueda compleja con varios criterios.
bagheerasearch "(tags:cosplay OR tags:retrato) AND width < 1000 AND rating > 0"

# Archivos que coinciden con Baloo dentro de carpetas que coinciden con KDE en "~/Documentos".
bagheerasearch --directory '~/Documentos' KDE SUBQUERY Baloo

# Presentaciones que coinciden con Baloo o Bagheera dentro de carpetas que coinciden con KDE.
bagheerasearch --directory '~/Documentos' KDE SUBQUERY Baloo OR SUBQUERY Bagheera --type Presentation

# Archivos etiquetados "Ciencia" sin la etiqueta "Ficción".
bagheerasearch tags=Ciencia HAVING "NOT tags=Ficción"
```

---

## 13. Solución de problemas

### Resultados incorrectos o que faltan

1. Comprueba con `balooctl6 status` que **Baloo** está en marcha y ha terminado de
   indexar: el estado del indexador tiene que ser *Inactivo*. Si está desactivado,
   actívalo con `balooctl6 enable`.
2. Comprueba que **Baloo** indexa la carpeta del archivo, en las Preferencias del
   sistema de Plasma. Bagheera solo encuentra lo que está en el índice de **Baloo**
   (`~/.local/share/baloo/index`).
3. Mira lo que **Baloo** sabe del archivo, con
   [Información de Baloo](#información-de-baloo) o con `balooshow6 -x archivo`. Si la
   información es antigua, usa **Reindexar**.
4. Comprueba con `-v` la consulta que se busca, y lee
   [Limitaciones de Baloo y cómo superarlas](#11-limitaciones-de-baloo-y-cómo-superarlas):
   muchas búsquedas que parecen correctas significan otra cosa para **Baloo**.

### Problemas de dependencias

Bagheera necesita la biblioteca `libbaloo_wrapper.so`, que se compila al
instalarlo. Si la búsqueda falla porque no la encuentra ("Baloo wrapper … not
found"), instala los paquetes de desarrollo que enumera el
[README](../README.MD#-requirements) y vuelve a instalar Bagheera.