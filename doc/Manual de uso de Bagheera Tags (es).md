# Manual de uso de Bagheera Tags

## 1. Introducción

**Bagheera Tags** edita las etiquetas de uno o varios archivos. Es el editor
de etiquetas de Bagheera Image Viewer (la pestaña **Etiquetas** de su panel
**Metadatos**) convertido en una aplicación propia: lo abres sobre unos
cuantos archivos, desde Dolphin o desde la línea de órdenes, cambias sus
etiquetas y lo cierras, sin abrir el visor.

Las etiquetas se escriben en los propios archivos, en el atributo extendido
`user.xdg.tags`. Es el mismo atributo que usan Dolphin, Baloo y Bagheera Image
Viewer, así que una etiqueta añadida aquí la ven todos ellos, y **Bagheera
Search** la encuentra en cuanto **Baloo** indexa el cambio.

La ventana tiene dos pestañas:

* **Etiquetas**: el árbol de etiquetas, con las etiquetas de los archivos
  marcados.
* **Archivos**: la lista de archivos, cada uno con su casilla. La pestaña
  **Etiquetas** trabaja solo con los archivos marcados.

No se escribe nada hasta que pulsas **Aplicar** o **Aceptar**.

---

## 2. Cómo abrir Bagheera Tags

### 2.1. Desde Dolphin

Selecciona uno o varios archivos en Dolphin, abre el menú contextual y elige
**Editar etiquetas con Bagheera**. La entrada está arriba del todo del menú,
no dentro del submenú **Acciones**.

La entrada viene con la suite cuando se instala como paquete. En una
instalación en un entorno virtual, copia el menú de servicio y hazlo
ejecutable (KIO solo ejecuta los menús de servicio ejecutables fuera de las
carpetas del sistema), y comprueba que `bagheeratags` está en el `PATH`:

```bash
install -Dm755 data/servicemenus/bagheeratags.desktop \
    ~/.local/share/kio/servicemenus/bagheeratags.desktop
```

### 2.2. Desde la línea de órdenes

```bash
bagheeratags [--config-dir DIR] [--data-dir DIR] [ARCHIVO ...]
```

* `ARCHIVO`: los archivos cuyas etiquetas se editan, como rutas (relativas,
  absolutas o con `~`) o URL `file://`. Un archivo indicado dos veces aparece
  una sola vez.
* `--config-dir DIR`: la carpeta de configuración de Bagheera, cuando
  Bagheera Image Viewer usa otra (su propia opción `--config-dir`).
* `--data-dir DIR`: la carpeta de datos de Bagheera, donde se guardan la
  información de las etiquetas y los alias, cuando Bagheera Image Viewer usa
  otra.
* `--version`: muestra la versión y termina.

**Ejemplos:**

```bash
# Las fotos de una carpeta.
bagheeratags ~/Imágenes/2026/*.jpg

# Dos archivos, uno de ellos como URL.
bagheeratags foto1.jpg "file:///home/usuario/Imágenes/foto%202.jpg"
```

Los archivos que no existen no se añaden: se muestran en el terminal y en el
diálogo **Archivos no encontrados**. Si se abre sin archivos, la ventana
aparece vacía y puedes añadirlos con **Añadir archivos…** (ver
[Pestaña Archivos](#4-pestaña-archivos)).

Con muchos archivos en un disco lento, la ventana no los espera a todos:
muestra primero las etiquetas que tiene de cada archivo el índice de
**Baloo**, y las corrige mientras se leen los archivos. El cursor lo indica
mientras tanto. Ya puedes trabajar: los cambios se hacen siempre sobre las
etiquetas que tiene cada archivo al aplicarlos.

El botón **…**, a la derecha de las pestañas, abre **Manual de Bagheera Tags**
(**F1**), este manual en el idioma de la aplicación, y **Acerca de Bagheera
Tags**, que muestra su versión. Las
secciones del manual están en un árbol a la izquierda, y el campo de arriba
busca en su texto, aunque lo escribas sin acentos: **Intro** o **F3** va a la
siguiente coincidencia y **Mayús+F3**, a la anterior.

---

## 3. Pestaña Etiquetas

![Bagheera Tags - Pestaña Etiquetas](BagheeraTags%20-%20tags%20(es).png)

En la captura están marcados cinco de los siete archivos de la lista. Todos
tienen etiquetas `Travel/Portugal/…`, pero solo algunos tienen `Lisbon`,
`Sintra`, `Architecture`, `Family`, `Food` o `Sunset`, y por eso aparecen en
*cursiva*. `Friends` se acaba de marcar: aparece en azul porque todavía no se
ha escrito, y **Aplicar** o **Aceptar** la añadirán a los cinco archivos.

### 3.1. El árbol de etiquetas

El árbol muestra cada etiqueta como una ruta de niveles:
`Travel/Portugal/Lisbon` aparece como **Travel** > **Portugal** > **Lisbon**.
Tiene dos ramas:

* **⭐ ETIQUETAS USADAS**: las etiquetas de los archivos marcados.
* **📂 TODAS LAS ETIQUETAS**: todas las etiquetas del índice de **Baloo**, más
  las de los archivos marcados. Se puede limitar con las expresiones
  regulares de etiquetas visibles del ámbito de biblioteca activo de Bagheera
  Image Viewer.

La casilla de una etiqueta indica si los archivos marcados la tienen, y su
letra da más información:

* **Letra normal, marcada**: todos los archivos marcados tienen la etiqueta.
* **Letra *cursiva*, marcada**: solo algunos de los archivos marcados la
  tienen.
* **Texto azul**: la etiqueta se ha cambiado y el cambio todavía no se ha
  escrito.
* **Texto subrayado**: la etiqueta tiene información (ver
  [Información de la etiqueta](#35-información-de-la-etiqueta)).

### 3.2. Cambiar las etiquetas

* **Haz clic en una etiqueta sin marcar** para añadirla a todos los archivos
  marcados.
* **Haz clic en una etiqueta marcada** para quitarla de todos los archivos
  marcados, también cuando solo algunos la tienen.
* **Vuelve a hacer clic** para deshacer el cambio: la etiqueta vuelve a estar
  como estaba y deja de estar en azul.
* **Ctrl+clic** fuerza un cambio. Úsalo para añadir una etiqueta en *cursiva*
  a todos los archivos marcados: un clic normal solo la quitaría.

Un cambio en una rama se ve también en la otra.

### 3.3. Barra de búsqueda y botones

* **Buscar etiquetas...**: muestra solo las etiquetas que contienen el texto.
  No distingue mayúsculas, acentos (*Kono* encuentra *Kōno*) ni katakana de
  hiragana, y también encuentra las etiquetas por sus alias.
* **`+` (Crear una nueva etiqueta)**: pide el nombre de una etiqueta nueva y
  la marca para todos los archivos marcados. Usa `/` para crear una etiqueta
  dentro de otra, por ejemplo `Nature/Beach`; si hay una etiqueta resaltada en
  el árbol, su ruta ya aparece escrita y solo tienes que añadir el nuevo
  nivel. Una etiqueta no puede contener una coma.
* **Refrescar (Refrescar etiquetas disponibles desde el base de datos de
  Baloo)**: vuelve a leer las etiquetas del índice de **Baloo**. Los cambios
  sin aplicar se conservan.

### 3.4. Menú contextual de una etiqueta

Haz clic derecho en una etiqueta para abrir su menú contextual:

* **Renombrar etiqueta en todos los archivos**: renombra la etiqueta en todos
  los archivos del índice de **Baloo** que la tienen, no solo en los de la
  lista.
* **Renombrar etiqueta sólo en los archivos seleccionados**: la renombra solo
  en los archivos marcados.
* **Añadir alias...**: da otro nombre a la etiqueta (ver [Alias](#36-alias)).
* **Marcar como nombre real**: aparece cuando la etiqueta tiene alias; marca
  su propio nombre como el real.
* **Convertir en alias de...**: une la etiqueta con otra y conserva su nombre
  como alias de esa etiqueta.
* **Editar la información de la etiqueta**: abre el editor de información de
  la etiqueta.
* **Mostrar en Bagheera Manager**: abre Bagheera Manager en la persona vinculada
  a la etiqueta o, si no hay ninguna, en la etiqueta.

El diálogo **Renombrar Etiqueta** muestra cuántos archivos tienen la etiqueta
y ofrece **Conservar el nombre anterior como alias**. Renombrar a una
etiqueta que ya existe une las dos; cuando las dos tienen información
distinta, eliges cuál conservar o las juntas. El cambio de nombre se escribe
al aceptar el diálogo, sin **Aplicar**, y se vuelven a leer las etiquetas de
la lista; los demás cambios sin aplicar se conservan. Si la etiqueta no se
puede renombrar en algún archivo, un aviso lo indica. Cuando no se pueden
buscar los archivos con la etiqueta, por ejemplo porque no se puede leer el
índice de **Baloo**, el diálogo lo dice y la etiqueta no se puede renombrar.
Las búsquedas guardadas en los marcadores, el historial y los diseños de Bagheera
Image Viewer, y las que recuerda Bagheera Search, también pasan a tener el nombre
nuevo.

Las acciones del visor que necesitan su ventana (buscar por una etiqueta,
agrupar por una etiqueta y las etiquetas rápidas) no se ofrecen en Bagheera
Tags.

### 3.5. Información de la etiqueta

Una etiqueta puede tener un texto: una descripción, una biografía, enlaces…
Lo guarda Bagheera, no se escribe en los archivos, y es la misma información
que muestra y edita Bagheera Image Viewer.

Ábrela con **Editar la información de la etiqueta** en el menú contextual, o
con doble clic en una etiqueta que ya tiene información (su nombre aparece
subrayado).

Su botón **Wikipedia** copia el resumen de un artículo, y la flecha del botón
abre una lista con tus plugins, programas propios que buscan el nombre en otros
sitios. El
[manual de Bagheera Image Viewer](Manual%20de%20uso%20de%20Bagheera%20Image%20Viewer%20(es).md#plugins-de-la-información-de-la-etiqueta)
explica cómo hacerlos.

### 3.6. Alias

Cualquier etiqueta puede tener otros nombres: un apodo, un nombre anterior,
un nombre en otra escritura, sinónimos… Son alias de la etiqueta. Bagheera
los guarda; no se escriben en los archivos.

* Aparecen debajo de su etiqueta, tras **↪** y en cursiva atenuada. **★**
  marca el nombre elegido como nombre real. Marcar un alias marca su
  etiqueta.
* El menú contextual de un alias ofrece **Renombrar alias...**, **Eliminar
  alias**, **Marcar como nombre real**, **Usar como nombre de la
  etiqueta...** (renombra la etiqueta al alias y conserva el nombre anterior
  como alias) y **Editar la información de la etiqueta**.
* Bagheera Search y Bagheera Image Viewer encuentran una etiqueta por
  cualquiera de sus alias.
* Si la etiqueta está vinculada a una persona en Bagheera Manager, las dos
  tienen los mismos alias: los que añades o eliminas aquí cambian también en
  la persona.

Los alias y la información de las etiquetas se comparten con Bagheera Image
Viewer: las dos aplicaciones los leen de la misma carpeta de datos.

---

## 4. Pestaña Archivos

![Bagheera Tags - Pestaña Archivos](BagheeraTags%20-%20files%20(es).png)

El título de la pestaña muestra el número de archivos marcados y el de
archivos de la lista: **Archivos (5/7)** en la captura.

La lista siempre está ordenada por ruta. Sus columnas son la casilla, la ruta
del archivo y sus etiquetas, tal como están en el archivo. Las rutas y las
listas de etiquetas largas se acortan por el medio; deja el ratón encima para
leerlas enteras, o ensancha la columna **Etiquetas**.

### 4.1. Marcar archivos

Todos los archivos se marcan al añadirlos. La pestaña **Etiquetas** muestra y
cambia solo las etiquetas de los archivos marcados, y sigue las marcas en
cuanto cambian.

* **Casilla**: marca o desmarca un archivo.
* **Doble clic en una fila**: hace lo mismo.
* **Espacio**: marca o desmarca las filas resaltadas. Clic, Mayús+clic y
  Ctrl+clic resaltan varias filas.
* **Seleccionar todo**, **No seleccionar nada** e **Invertir selección** (los
  botones de la izquierda) marcan todos los archivos, ninguno, o solo los que
  no estaban marcados.

**Los cambios sin aplicar se conservan** cuando cambian los archivos
marcados, y se aplican a los archivos marcados en ese momento. Por ejemplo,
marca `Friends` con las fotos del primer día marcadas y marca después también
las del segundo día: **Aplicar** añade `Friends` a todas.

### 4.2. Añadir y quitar archivos

* **Añadir archivos…** (el botón `+` de la derecha): abre un diálogo para
  elegir uno o varios archivos. Se abre en la carpeta de los últimos archivos
  añadidos. Los archivos que ya están en la lista no se vuelven a añadir.
* **Arrastrar y soltar**: los archivos arrastrados desde Dolphin u otra
  aplicación y soltados en la lista se añaden a ella, marcados. Los que ya
  están en la lista no se vuelven a añadir y conservan su marca como estaba.
  Las carpetas se ignoran.
* **Quitar** (el botón de la derecha, o la tecla **Supr**): saca de la lista
  los archivos resaltados. No los borra ni cambia sus etiquetas.

---

## 5. Aplicar los cambios

Los botones de la parte inferior actúan sobre los archivos marcados:

* **Aplicar**: escribe los cambios en los archivos marcados y deja la ventana
  abierta. La columna **Etiquetas** de la pestaña **Archivos** muestra las
  etiquetas nuevas.
* **Aceptar**: escribe los cambios y cierra la ventana.
* **Cancelar**, **Escape** o cerrar la ventana: la cierra sin escribir los
  cambios que no se han aplicado. No pide confirmación.

**Aplicar** está desactivado cuando no hay ningún archivo marcado, y
**Aceptar** te avisa si hay cambios sin aplicar. El texto de la izquierda
indica cuántos archivos están marcados: *5 de 7 archivos seleccionados*.

Solo se escriben las etiquetas que se han cambiado: un archivo conserva las
etiquetas que no has tocado, también las que no tienen los demás archivos.

Cuando no se puede escribir un archivo (es de solo lectura, o su sistema de
archivos no admite atributos extendidos), un aviso lo indica y la ventana
sigue abierta para que puedas volver a intentarlo.

---

## 6. Configuración

Bagheera Tags no tiene opciones propias:

* **Idioma**: el idioma elegido en Bagheera Image Viewer, o el del sistema.
  La variable de entorno `BAGHEERA_LANG` elige otro (`en`, `es` o `gl`).
* **Etiquetas de TODAS LAS ETIQUETAS**: las expresiones regulares de
  etiquetas visibles del ámbito de biblioteca activo de Bagheera Image Viewer.
* **Ventana**: su tamaño y posición, y la carpeta de **Añadir archivos…**, se
  guardan en `~/.config/iserantes/bagheera/bagheeratagsrc`, o en
  `bagheeratagsrc` dentro de la carpeta de `--config-dir` si se indica.

---

## 7. Atajos de teclado

| Tecla | Dónde | Acción |
| --- | --- | --- |
| F1 | En cualquier sitio | Abre este manual. |
| Escape | En cualquier sitio | Cierra la ventana sin escribir los cambios sin aplicar. |
| Ctrl+clic | Árbol de etiquetas | Fuerza el cambio de una etiqueta. |
| Doble clic | Árbol de etiquetas | Abre la información de una etiqueta que tiene información. |
| Espacio | Pestaña Archivos | Marca o desmarca los archivos resaltados. |
| Supr | Pestaña Archivos | Saca de la lista los archivos resaltados. |
| Doble clic | Pestaña Archivos | Marca o desmarca un archivo. |

---

## 8. Solución de problemas

### Dolphin no muestra *Editar etiquetas con Bagheera*

Comprueba que el menú de servicio está instalado (ver
[Desde Dolphin](#21-desde-dolphin)), que es ejecutable cuando está fuera de
las carpetas del sistema y que la orden `bagheeratags` funciona en un
terminal. Reinicia Dolphin después de instalarlo.

### TODAS LAS ETIQUETAS está vacía o le falta una etiqueta

**TODAS LAS ETIQUETAS** muestra las etiquetas del índice de **Baloo**.
Comprueba que **Baloo** está activado y ha terminado de indexar
(`balooctl6 status`) y pulsa el botón de refrescar. Las etiquetas de los
archivos marcados siempre aparecen en **ETIQUETAS USADAS**, estén indexadas o
no.

### Las etiquetas no se guardan

El archivo debe poder escribirse y su sistema de archivos debe admitir
atributos extendidos. La mayoría de los sistemas de archivos de Linux los
admiten; las unidades FAT y exFAT, y algunas carpetas de red, no.
