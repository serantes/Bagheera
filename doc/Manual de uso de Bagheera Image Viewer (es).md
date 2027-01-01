# Manual de usuario de Bagheera Image Viewer

## 1. Introducción

¡Bienvenido a Bagheera Image Viewer! Esta aplicación está diseñada para ayudarte a explorar, organizar y gestionar tu colección de imágenes de forma ágil y eficiente, destacando por su integración nativa con Baloo (el servicio de indexación de archivos de KDE). Bagheera ofrece una cuadrícula de miniaturas virtualizada, filtros avanzados, detección de duplicados y un completo visor de imágenes integrado.

### Características principales:

* **Cuadrícula de miniaturas**: Navega por grandes colecciones de imágenes mediante una vista fluida y de alto rendimiento.
* **Filtros avanzados**: Filtra imágenes por nombre de archivo, extensión y etiquetas (incluyendo estructuras jerárquicas).
* **Marcadores e historial**: Guarda las búsquedas frecuentes, con su agrupación, su orden y un atajo de teclado.
* **Integración con Baloo**: Aprovecha la indexación de Baloo para gestionar etiquetas y metadatos al instante.
* **Detección de duplicados**: Localiza y gestiona imágenes repetidas utilizando distintos algoritmos de comparación.
* **Imágenes similares**: Encuentra, a partir de una imagen o de un recorte, las que más se le parecen.
* **Comparación de imágenes**: Muestra dos, tres o cuatro imágenes a la vez en el visor, con el zoom y el desplazamiento vinculados.
* **Mapas**: Muestra dónde se tomaron las fotos y permite asignarles una ubicación.
* **Diseños de interfaz personalizados**: Guarda y recupera la disposición de tus ventanas y paneles.
* **Visor de imágenes avanzado**: Entorno dedicado con herramientas de navegación, zoom, presentación de diapositivas, recorte y valoración.
* **Detección de regiones**: Identifica y etiqueta automáticamente rostros y mascotas. También permite añadir regiones personalizadas de forma manual (cuerpos, objetos, puntos de interés, etc.).
* **Reconocimiento de personas**: Reconoce a personas en tus fotografías mediante vectores de reconocimiento facial (*embeddings*) y ofrece herramientas sencillas para etiquetar rostros.
* **Atajos de teclado**: Atajos completamente configurables para agilizar tu flujo de trabajo.
* **Supervisión del sistema de archivos**: Actualiza la vista de miniaturas automáticamente cuando se añaden, modifican o eliminan archivos de forma externa.

## 2. Descripción general de la interfaz principal

![Bagheera Image Viewer - Ventana principal](BagheeraView%20-%20main%20window%20(es).png)

La ventana principal se divide en las siguientes áreas:

1. **Barra de búsqueda**, con los botones de navegación a la izquierda (sección 2.1).
2. **Menú principal** (sección 6).
3. **Cuadrícula de miniaturas** (sección 2.2).
4. **Línea de tiempo de grupos**, en las vistas agrupadas (sección 2.2).
5. **Barra de estado** (sección 2.3).
6. **Controles inferiores**: agrupación, orden y tamaño de las miniaturas (sección 2.4).
7. **Panel lateral** (sección 3).

Al iniciarse sin parámetros, la aplicación vuelve a la última búsqueda o carpeta. Si se inicia directamente con una imagen, abre el visor con la ventana principal oculta (`Ctrl+H` la muestra), selecciona la pestaña **Información** y usa la vista **Plano** ordenada por nombre ascendente, sean cuales sean los valores guardados.

### 2.1. Barra de búsqueda

Ubicada en la parte superior, te permite:

* **Realizar búsquedas**: Introduce palabras clave, etiquetas (por ejemplo, `tags=landscape`) o sintaxis específica de Bagheera, y pulsa **Intro** o el botón **Buscar**.
* **Navegar por rutas**: Escribe directamente la ruta de una carpeta para escanearla o de un archivo para abrirlo en el visor.
* **Cargar un diseño**: `layout:/nombre` restaura el diseño guardado con ese nombre (ver [Diseños](#33-pestaña-diseños)).
* **Repetir una búsqueda anterior**: La flecha del final de la barra despliega el historial de búsquedas, carpetas y diseños.

Los botones que la rodean son:

* **Búsqueda anterior / Búsqueda siguiente**: Recorren las búsquedas, carpetas y diseños visitados en la sesión. Cada uno recupera también su agrupación, su orden y sus filtros. Las repeticiones seguidas cuentan como una sola, una búsqueda nueva después de retroceder descarta las siguientes, y navegar no cambia el orden del historial.
* **Refrescar búsqueda actual** (`F5`): Repite la búsqueda o el escaneo actual. `Ctrl+F5` la recarga por completo: vuelve a leer las carpetas y a crear las miniaturas.
* **Seleccionar**: Abre el selector de archivos del sistema para elegir una imagen, que se abre en el visor; la cuadrícula muestra su carpeta. Para abrir una carpeta, escribe su ruta en la barra.

Al introducir una ruta o imagen en la barra, elegirla con el botón **Seleccionar** o pasarla como parámetro, la agrupación inicial es **Plano**. Después puedes elegir otra agrupación. Las búsquedas y los diseños no cambian por ello.

Con el motor de búsqueda Bagheera se pueden utilizar las cláusulas `HAVING` y
`SUBQUERY`, y los operadores `AND`, `AND NOT`, `OR`, `OR NOT` y `OR EXCLUSIVE`
entre subconsultas. Por ejemplo:
`tags=album HAVING rating=5 SUBQUERY tags=cat OR SUBQUERY tags=dog --type image`.
Una `SUBQUERY` vacía busca el contenido de las carpetas seleccionadas; un
`HAVING` vacío se ignora. Con subconsultas, `--type`, `--year`, `--month` y
`--day` filtran solo los elementos encontrados dentro de esas carpetas.
Consulta el [manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(es).md)
para conocer la sintaxis completa y la precedencia de los operadores. Estas
cláusulas requieren el motor Bagheera; el motor Baloo externo utiliza su propia
sintaxis de búsqueda. La vista ordena los resultados por su cuenta, así que
Baloo solo los ordena cuando la búsqueda lleva `--sort`, `--limit` u
`--offset`: con un límite o un desplazamiento, su orden decide qué imágenes se
muestran.

![Bagheera Image Viewer - Sugerencias de la barra de búsqueda](BagheeraView%20-%20query%20suggestions%20(es).png)

Mientras escribes, la barra de búsqueda sugiere lo que puede venir a continuación:
propiedades, operadores de comparación, `AND`, `OR`, las cláusulas, tipos de archivo,
expresiones de fecha como `MODIFICADO HOY` y búsquedas anteriores. Elige una sugerencia con las flechas e **Intro**, o con el ratón;
**Tabulador** completa la palabra con la primera. Si no hay ninguna seleccionada,
**Intro** busca. **Ctrl+Espacio** abre las sugerencias y **Esc** las cierra. La consulta
de un marcador también las tiene al editarlo. Con el motor Baloo no se sugieren `HAVING`,
`SUBQUERY`, las expresiones de fecha ni las propiedades que solo tiene Bagheera (`folder`, `resolution`, `person` y
`musician`). El [manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(es).md#sugerencias-al-escribir)
las explica.

Algunas búsquedas no se pueden escribir con la sintaxis de Baloo, pero sí con
las cláusulas de Bagheera. Escríbelas en la barra de búsqueda tal como se
muestran, sin comillas adicionales:

* **Excluir una etiqueta**: Baloo no tiene `NOT` (en `type:Image NOT tags:Work`
  buscaría la palabra "not" en vez de excluir archivos, así que Bagheera
  detiene la búsqueda y muestra el error en una ventana y en la barra de
  estado). Usa
  `type:Image HAVING tags!=Work`, `type:Image HAVING NOT tags=Work` o
  `SUBQUERY type:Image AND NOT SUBQUERY tags:Work`.
* **Una etiqueta exacta**: buscar una etiqueta también encuentra las etiquetas
  más largas que la contienen. Baloo guarda las palabras de las etiquetas
  (`people`, `julia`, `roberts`), no las etiquetas enteras, así que
  `tags="People/Julia"` encuentra también `People/Julia Roberts`. Añade `HAVING tags="People/Julia"` para quedarte solo con esa etiqueta.
* **Imágenes sin valoración o sin etiquetas**: `type:Image HAVING rating=""`,
  `type:Image HAVING tags=""`.
* **Por nombre de carpeta**: Baloo no mira los nombres de las carpetas.
  `type:Image HAVING vacaciones` conserva las imágenes cuya ruta contiene
  `vacaciones`; `vacaciones SUBQUERY type:Image` busca dentro de las carpetas
  que coinciden con `vacaciones`.
* **Comparar dos propiedades o usar la fecha de cambio**:
  `type:Image HAVING width>height`, `type:Image HAVING changed>=2024-01-01`
  (`changed` es el día del último cambio del archivo, su nombre o sus
  etiquetas; Baloo no guarda la fecha de creación).
* **Textos con espacios**: Baloo busca un texto entre comillas dobles, o con
  sus palabras unidas por `_`, como una frase (`usercomment:"perfect face"` o
  `usercomment:perfect_face`), pero toma las comillas simples como palabras
  sueltas en cualquier sitio. Bagheera envía también como frases los textos
  entre comillas simples, con los dos motores de búsqueda. La barra de
  búsqueda no es una shell: escribe `tags="Utada Hikaru"` tal cual, sin las
  comillas exteriores que necesita una terminal
  (`bagheerasearch tags='"Utada Hikaru"'`). Quita las comillas de una palabra
  entera entre comillas, como hace la shell: para una frase sin propiedad
  escribe `perfect_face`.
* **AND y OR**: Baloo va de izquierda a derecha (`a OR b AND c` es
  `(a OR b) AND c`), mientras que `HAVING` da prioridad a `AND`. Escribe
  paréntesis cuando los mezcles.

El [manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(es).md#11-limitaciones-de-baloo-y-cómo-superarlas)
explica cada limitación de Baloo con más ejemplos.

### 2.2. Cuadrícula de miniaturas

El espacio central muestra tus imágenes como miniaturas. Esta vista está virtualizada, lo que permite manejar miles de archivos sin resentir la fluidez de la aplicación.

* **Selección de elementos**: Haz clic en una miniatura para seleccionarla. Utiliza `Ctrl+Clic` para seleccionar múltiples imágenes o `Mayús+Clic` para seleccionar un rango continuo. `Ctrl+A` selecciona todo, `Ctrl+Mayús+A` nada y `Ctrl+I` invierte la selección.
* **Doble clic o Intro**: Abre la imagen en el visor dedicado (sección 4).
* **Teclado**: Las flechas, `Inicio`, `Fin`, `Re Pág` y `Av Pág` recorren las miniaturas; `+` y `-` cambian su tamaño.
* **Valorar sin abrir**: Las teclas `1` a `9` y `0` asignan a las imágenes seleccionadas una valoración de 1 a 10 (medias estrellas: `7` son tres estrellas y media, `0` son cinco). `Ctrl+0` la elimina.
* **Indicador de ubicación**: Un icono en la esquina de la miniatura señala las imágenes con datos GPS.
* **Arrastrar y soltar**: Arrastra las miniaturas seleccionadas a otra aplicación para abrir o copiar los archivos.
* **Navegación por carpetas**: Si estableces el valor de **Nivel Máximo de Escaneo** en `0` dentro de las Opciones, la búsqueda en modo **Plano** mostrará los subdirectorios inmediatos junto a las imágenes de la carpeta actual (sin escanear el contenido interno de dichas subcarpetas). La opción de carpeta superior permite subir de nivel en el árbol de directorios. Los elementos de tipo directorio no se ven afectados por los filtros de imagen y se ocultan cuando se activa cualquier modo de agrupación. Haz doble clic o pulsa `Intro` sobre una carpeta para abrirla dentro del mismo flujo de búsqueda. Su menú contextual permite abrirla con otra aplicación, buscar en ella o abrirla con Dolphin. El menú de la carpeta superior tiene, en lugar de la búsqueda, **Subir de carpeta** (`Ctrl+Mayús+Arriba`), que la abre y selecciona en ella la carpeta de la que vienes, y además **Carpeta siguiente** (`Ctrl+Mayús+Derecha`) y **Carpeta anterior** (`Ctrl+Mayús+Izquierda`), que abren las carpetas contiguas a la actual, en el orden de la vista; si no hay más, se vuelve a abrir la actual. Estos atajos no hacen nada cuando la carpeta superior no aparece en la vista. Una carpeta con una imagen elegida como icono en Dolphin (la entrada `Icon` de su fichero `.directory`) se muestra con esa imagen, si el fichero existe.
* **Miniaturas de archivos RAW**: Si el archivo RAW contiene una vista previa JPEG integrada, Bagheera la utiliza para generar la miniatura rápidamente antes de decodificar el archivo RAW completo.
* **Grupos**: En las vistas agrupadas, cada grupo tiene un encabezado con su nombre y su número de imágenes. Sus botones lo contraen o expanden (también con un doble clic) y saltan al grupo anterior o siguiente.
* **Línea de tiempo de grupos**: Barra situada a la derecha de la cuadrícula en las vistas agrupadas, con una marca por grupo. Haz clic o arrastra sobre ella para saltar a otra fecha, carpeta o etiqueta. Se puede ocultar en las Opciones.
* **Menú contextual**: Haz clic con el botón derecho sobre una miniatura o sobre el encabezado de un grupo para desplegar un menú de acciones rápidas (ver Sección 5).

### 2.3. Barra de estado

Situada en el borde inferior de la ventana, informa sobre la actividad de la aplicación:

* **Estado actual**: Muestra mensajes informativos como "Listo", "Cargando...", "Hecho: 39 imágenes" o avisos de error. También indica cuántos archivos y carpetas no se muestran porque su nombre no es UTF-8, como puede ocurrir con los copiados de un disco antiguo: cámbiales el nombre para verlos.
* **Progreso**: Un indicador circular muestra la evolución de las tareas en segundo plano, como el escaneo de imágenes, la búsqueda de duplicados o el mantenimiento de las cachés. Se vuelve verde al terminar y rojo si la búsqueda ha fallado.
* **Indicador de supervisión de archivos**: Un pequeño icono de carpeta indica que se están vigilando los cambios en el disco.
* **Contador de elementos filtrados**: Número de imágenes visibles tras aplicar los filtros de la pestaña **Filtro**. Sin filtros activos muestra "Filtrados: 0".

### 2.4. Barra de controles inferiores

Junto a la barra de estado se encuentran los siguientes controles para gestionar la cuadrícula:

* **Cargar más imágenes** (`Ctrl+D`): (Visible cuando hay más resultados) Carga el siguiente bloque de imágenes del escaneo en curso.
* **Cargar todas las imágenes** (`Ctrl+Mayús+D`): (Visible cuando hay más resultados) Carga de forma continua todo el contenido restante. Púlsalo otra vez para detener la carga.
* **Cancelar duplicados**: (Visible durante el análisis de duplicados) Detiene la búsqueda de coincidencias.
* **Modo de vista (Desplegable)**: Cambia la agrupación de las miniaturas en la cuadrícula:
  * **Plano**: Sin grupos; muestra todas las imágenes en una lista continua.
  * **Separar por Carpeta**: Agrupa las imágenes según la carpeta en la que están guardadas.
  * **Separar por Día/Semana/Mes/Año**: Agrupa las imágenes por su fecha de modificación.
  * **Separar por Valoración**: Agrupa las imágenes por estrellas completas.
  * **Separar por Persona/Mascota/Cuerpo/Objeto/Lugar**: Agrupa las imágenes por las etiquetas que cuelgan de las etiquetas raíz de ese tipo de región (ver [Regiones](#74-regiones)). Una imagen con varias de ellas aparece en el grupo de esa combinación, y las que no tienen ninguna, en **Sin clasificar**, al final.
  * **Separar por la etiqueta '...'**: Aparece al elegir **Separar por esta etiqueta** en el menú de una etiqueta y agrupa del mismo modo por las etiquetas que cuelgan de ella.
* **Ordenación (Desplegable)**: Define el criterio de ordenación:
  * **Nombre ↑ / Nombre ↓**: Ordena alfabéticamente por nombre de archivo (ascendente o descendente).
  * **Fecha ↑ / Fecha ↓**: Ordena por fecha de modificación (de más antiguas a más recientes o viceversa). En las vistas agrupadas por fecha, **Fecha ↑** muestra los grupos en orden cronológico ascendente; el resto de opciones sitúa los grupos más recientes al principio.
* **Deslizador de tamaño**: Cambia el tamaño de las miniaturas, de 64 a 512 píxeles. El valor actual se muestra a su lado.

## 3. Paneles laterales (Docks)

La aplicación incluye un panel lateral acoplable que da acceso a herramientas avanzadas. Ábrelo por la pestaña que necesites desde el menú principal o con su atajo de teclado, y ciérralo con el botón de su esquina. Se puede arrastrar al otro lado de la ventana o dejarlo flotando.

| Pestaña | Contiene | Atajos |
| --- | --- | --- |
| **Metadatos** | Etiquetas, Información | `Ctrl+Mayús+T`, `Ctrl+Mayús+I` |
| **Explorar** | Filtro, Marcadores, Historial, Regiones | `Ctrl+Mayús+F`, `Ctrl+Mayús+B`, `Ctrl+Mayús+H`, `Ctrl+Mayús+R` |
| **Diseños** (solo en X11 o Wayland) | | `Ctrl+Mayús+L` |
| **Mapas** | | `Ctrl+Mayús+M` |

### 3.1. Pestaña Metadatos

Contiene las secciones **Etiquetas** e **Información**.

#### Etiquetas

Permite consultar y modificar las etiquetas asignadas a las imágenes seleccionadas.

![Bagheera Image Viewer - Pestaña Etiquetas](BagheeraView%20-%20tags%20(es).png)

En la captura hay cuatro imágenes seleccionadas. Las etiquetas en *cursiva* solo están en algunas de ellas, y las que aparecen en azul tienen cambios que se guardarán al pulsar **Aplicar Cambios**.

* **Árbol de etiquetas**: Estructura jerárquica con el catálogo de etiquetas.
  * **⭐ ETIQUETAS USADAS**: Muestra las etiquetas asociadas a las imágenes seleccionadas.
  * **📂 TODAS LAS ETIQUETAS**: Muestra las etiquetas indexadas por Baloo,
    filtrables mediante las expresiones regulares de etiquetas visibles del
    ámbito activo de la biblioteca (ver [Biblioteca](#76-biblioteca)). Si se
    oculta una etiqueta padre, también se ocultan sus descendientes. Al cambiar
    de ámbito, el árbol se actualiza al momento.
* **Buscador de etiquetas**: Filtra las etiquetas disponibles en el árbol.
* **Añadir etiqueta (`+`)**: Abre un cuadro de diálogo para crear una nueva etiqueta. Puedes crear estructuras jerárquicas usando la barra diagonal (por ejemplo, `Naturaleza/Animales`). Si hay una etiqueta seleccionada en el árbol, se propone como etiqueta padre.
* **Actualizar etiquetas**: Recarga la lista de etiquetas desde la base de datos de Baloo.
* **Aplicar Cambios**: Guarda en los archivos las modificaciones de etiquetas realizadas.
* **Ctrl+Clic en una casilla**: Fuerza el cambio del estado de una casilla, permitiendo marcar o desmarcar una etiqueta aunque los archivos seleccionados tengan estados mixtos.
* **Menú contextual de etiqueta**: Al hacer clic derecho sobre una etiqueta del árbol se ofrecen las siguientes opciones:
  * **Buscar por esta etiqueta** y **Buscar por esta etiqueta en una nueva sesión**: Inician una búsqueda con dicha etiqueta, en esta ventana o en otra.
  * **Añadir AND esta etiqueta a la búsqueda**: Añade la etiqueta a la búsqueda activa exigiendo que se cumpla junto a los criterios actuales.
  * **Añadir OR esta etiqueta a la búsqueda**: Añade la etiqueta a la búsqueda activa como alternativa opcional.
  * **Separar por esta etiqueta**: Agrupa las miniaturas por las etiquetas que cuelgan de ella (ver sección 2.4).
  * **Añadir etiqueta a accesos rápidos** / **Eliminar etiqueta de accesos rápidos**: Añade o quita la etiqueta del menú **Etiquetas rápidas** (ver sección 4.11).
  * **Renombrar etiqueta en todos los archivos** / **sólo en archivos visibles**: Cambia el nombre en todas las imágenes indexadas que la tienen o solo en las que se están mostrando.
  * **Editar la información de la etiqueta**: Abre la ficha de la etiqueta, un texto con notas sobre ella. Un doble clic en una etiqueta que ya tiene ficha también la abre.
  * **Mostrar en Bagheera Manager**: Abre Bagheera Manager en la persona vinculada a la etiqueta o, si no hay ninguna, en la etiqueta.
  * Las opciones de alias, descritas más abajo.
* **Códigos de formato e indicación visual**:
  * *Texto en cursiva*: Indica una asignación parcial (la etiqueta no está presente en todos los archivos seleccionados).
  * Texto en azul: Indica que la etiqueta se ha modificado localmente pero los cambios aún no se han guardado en el archivo.
* **Alias de etiquetas**: Cualquier etiqueta puede tener otros nombres: el apodo de una persona, su nombre anterior o artístico o su nombre en otro alfabeto, el nombre oficial y el común de un lugar (Kinkaku-ji y Rokuon-ji), sinónimos... Los demás nombres son alias de la etiqueta: los guarda Bagheera y no se escriben en las imágenes.
  * Aparecen debajo de su etiqueta, tras **↪** y en cursiva atenuada. **★** marca el nombre elegido como nombre real, en la etiqueta o en uno de sus alias. Marcar un alias aplica su etiqueta.
  * La barra de búsqueda encuentra las etiquetas por cualquiera de sus nombres, sin distinguir mayúsculas, acentos (*Kono* encuentra *Kōno*) ni katakana de hiragana.
  * Menú de una etiqueta: **Añadir alias...**, **Marcar como nombre real** o **Desmarcar como nombre real** (si la etiqueta tiene alias) y **Convertir en alias de...**, que fusiona la etiqueta con otra y conserva su nombre como alias. Menú de un alias: **Renombrar alias...**, **Eliminar alias**, **Marcar como nombre real** y **Usar como nombre de la etiqueta...**, que renombra la etiqueta al alias y conserva el nombre anterior como alias. Desde un alias también se puede buscar y editar la información de su etiqueta.
  * Al renombrar una etiqueta se ofrece **Conservar el nombre anterior como alias**. Renombrar sobre una etiqueta que ya existe fusiona las dos; si ambas tienen información distinta, se elige cuál conservar o se unen.
  * Las búsquedas de los marcadores, del historial y de los diseños, y las que recuerda Bagheera Search, pasan a tener el nombre nuevo de una etiqueta renombrada. Una que solo tiene el final del nombre (`tags=Ana` por *Person/Ana*) no cambia si otras etiquetas también lo tienen.
  * **Editar la información de la etiqueta** muestra los alias, separados por punto y coma, y el nombre real encima del texto. Las búsquedas en la web y en Wikipedia, y tus [plugins](#plugins-de-la-información-de-la-etiqueta), pueden usar cualquiera de los nombres.
  * Al nombrar una cara, escribir un alias da su etiqueta, y la lista ofrece *alias → nombre*. La pestaña **Regiones** y Bagheera Search también encuentran las etiquetas por sus alias.
  * En las búsquedas, los alias de una etiqueta valen también para sus subetiquetas: si `Travel/Japón` tiene el alias `Nihon`, `tags=Nihon` encuentra las imágenes con la etiqueta `Travel/Japón/Kyoto`. Un alias sustituye un nombre completo, no un nivel de una ruta: `tags:"Travel/Nihon/Kyoto"` no las encuentra.
  * Si la etiqueta está vinculada a una persona en Bagheera Manager, las dos tienen los mismos alias: los que añades o eliminas aquí cambian también en la persona.

#### Plugins de la información de la etiqueta

El botón **Wikipedia** de la ficha busca el nombre en Wikipedia. Su flecha abre una lista con Wikipedia y tus plugins: programas propios, en cualquier lenguaje, que buscan el nombre en otros sitios.

Un plugin es un archivo de la carpeta `~/.local/share/iserantes/bagheera/plugins`. Si la carpeta no existe, créala; con `--data-dir`, es la carpeta `plugins` de la que elijas. El archivo debe tener permiso de ejecución (`chmod +x`): un script sin él aparece en la lista, pero no se puede elegir. La primera línea de un script debe decir con qué se ejecuta, como `#!/usr/bin/env python3`. No hace falta reiniciar.

* **Nombre**: el del archivo sin su extensión. `Open Library.sh` aparece como *Open Library*.
* **Entrada**: el nombre que se busca, como único argumento. Es el mismo que usa **Buscar en la web**.
* **Salida estándar**: el texto para la ficha, en Markdown y UTF-8. Las imágenes con una dirección `https://` se muestran.
* **Salida de errores**: los errores y cualquier otro mensaje.
* **Código de salida**: 0 si todo ha ido bien. Con cualquier otro, el plugin ha fallado y su texto no se usa.

Un plugin se ejecuta en la carpeta de los plugins. Los archivos que necesite pueden estar en una subcarpeta, donde no se buscan plugins.

Al elegir un plugin se abre una ventana que lo ejecuta y muestra lo que encuentra. En ella se puede detener, o cambiar el nombre y volver a buscar. No hay límite de tiempo, así que un plugin puede abrir su propia ventana, por ejemplo con `kdialog`, para elegir entre varios resultados. **Aceptar** copia el texto en la ficha, que no se guarda hasta que la guardes.

Por ejemplo, este es `Open Library.sh`, que busca a un escritor y necesita `curl` y `jq`:

```bash
#!/bin/bash
set -o pipefail
curl -fsSG https://openlibrary.org/search/authors.json --data-urlencode "q=$1" -d limit=1 |
jq -r '.docs[0] // empty | "# \(.name)\n\n\(.birth_date // "")\n\n" +
       "Obra principal: *\(.top_work)*\n\n" +
       "[Open Library](https://openlibrary.org/authors/\(.key))"'
```

Este ejemplo usa siempre el primer resultado. Las [plantillas](#plantillas-de-plugins) dejan elegir y explican los errores.

Un plugin puede hacer todo lo que puedas hacer tú: instala solo los que sean de confianza.

#### Plantillas de plugins

Para hacer tu plugin, parte de una de estas plantillas. Las dos hacen lo mismo y funcionan tal como están: buscan a un escritor en Open Library, dejan elegir si hay varios y avisan de los errores.

* [plugin_template.py](plugins/plugin_template.py), en Python. No necesita nada más.
* [plugin_template.sh](plugins/plugin_template.sh), en Bash. Necesita `curl` y `jq`.

1. Guarda una copia en la carpeta de los plugins, con el nombre que quieras ver en la lista, como `Open Library.py`.
2. Dale permiso de ejecución: `chmod +x "Open Library.py"`.
3. Cambia su primera parte, que tiene todo lo que depende del sitio: la dirección, la función `search`, que busca el nombre y da los resultados, y la función `card`, que da el texto del elegido. La segunda parte sirve para cualquier plugin.

Para probarlo, abre una terminal en esa carpeta y ejecuta `./"Open Library.py" "Arthur C. Clarke"`. Después, `echo $?` muestra el código de salida.

Esto es lo que debe hacer un plugin en cada caso, y lo que hacen las plantillas:

| Qué ocurre | Qué hace el plugin | Código de salida | Qué muestra Bagheera |
| --- | --- | --- | --- |
| Hay un resultado | Escribe su texto | 0 | El texto |
| Hay varios | Abre una ventana de `kdialog` y escribe el texto del elegido | 0 | El texto |
| Hay varios y falta `kdialog` | Escribe el texto del primero, y un aviso en la salida de errores | 0 | El texto y el aviso |
| No se elige ninguno | Escribe solo un mensaje en la salida de errores | 0 | «Sin resultados» y el mensaje |
| No hay ninguno | No escribe nada | 0 | «Sin resultados» |
| No hay conexión, el sitio tarda demasiado o da un error, o su respuesta no es la esperada | Escribe el motivo en la salida de errores | 1 | Que ha fallado, y el motivo |
| `kdialog` falla o, en Bash, falta `curl` o `jq` | Escribe el motivo en la salida de errores | 1 | Que ha fallado, y el motivo |
| Se ejecuta en una terminal sin un nombre | Escribe cómo se usa en la salida de errores | 2 | Nada: Bagheera siempre da un nombre |

Al detener un plugin, él y los programas que haya abierto reciben la señal `SIGTERM`, y `SIGKILL` si siguen 2 segundos después. Si el tuyo crea archivos temporales, bórralos al recibir la primera.

#### Información

Permite consultar y editar los datos generales de las imágenes seleccionadas.

![Bagheera Image Viewer - Pestaña Información](BagheeraView%20-%20information%20(es).png)

* **Puntuación**: Asigna una valoración de 0 a 5 estrellas, con medias estrellas. Cada clic en una estrella cambia su estado (Completa -> Media -> Sin valoración).
* **Comentario**: Campo de texto para añadir o editar observaciones.
* **Aplicar Cambios**: Guarda la valoración o los comentarios modificados. El botón solo se muestra cuando hay algo que guardar.
* **Valores distintos**: Si las imágenes seleccionadas tienen valoraciones o comentarios diferentes, el nombre del campo se muestra en rojo. Al aplicar, todas reciben el valor mostrado.

### 3.2. Pestaña Explorar

Agrupa las pestañas **Filtro**, **Marcadores**, **Historial** y **Regiones**.

#### Filtro

Permite acotar los resultados mostrados en la cuadrícula de miniaturas.

![Bagheera Image Viewer - Pestaña Filtro](BagheeraView%20-%20filter%20(es).png)

En la captura se muestran las imágenes con la etiqueta de atardecer y se excluyen las de playa con la columna **NO**. Debajo se indica cuántos elementos quedan ocultos y cuántos visibles.

* **Filtrar por nombre de archivo**: Campo para buscar archivos por texto (no distingue entre mayúsculas y minúsculas).
* **Mostrar archivos por extensión**: Muestra las extensiones detectadas durante el escaneo. Puedes desmarcar formatos para ocultarlos de la vista.
* **Buscador de etiquetas**: Filtra el listado de etiquetas de la parte inferior.
* **Modo de combinación de etiquetas (Y / O)**:
  * **Y**: Muestra únicamente las imágenes que contengan **todas** las etiquetas seleccionadas.
  * **O**: Muestra las imágenes que contengan **al menos una** de las etiquetas seleccionadas.
  * Los filtros de nombre, extensión y etiqueta actúan de forma acumulativa (una imagen debe cumplir todos los criterios activos para mostrarse).
* **Invertir**: Invierte las casillas de inclusión de las etiquetas. No cambia las de la columna **NO**.
* **Limpiar**: Restablece los filtros de etiquetas y vuelve a activar todas las extensiones. El texto del filtro por nombre no se borra.
* **Estadísticas del filtro**: Muestra cuántas imágenes quedan ocultas por los filtros activos.
* **Tabla de etiquetas**: Listado con las etiquetas de las imágenes mostradas y su número de imágenes.
  * **Columna Etiqueta**: Marca la casilla para incluir imágenes con esta etiqueta.
  * **Columna NO**: Marca la casilla para **excluir** imágenes que tengan esta etiqueta (activar una casilla desmarca automáticamente la opuesta).
  * **Clic derecho sobre una etiqueta**: **Añadir etiqueta a los archivos** y **Quitar etiqueta de los archivos** añaden la etiqueta a todos los archivos mostrados o la quitan de ellos. Los archivos ocultos por los filtros o en grupos plegados no cambian. **Añadir etiqueta a los archivos seleccionados** y **Quitar etiqueta de los archivos seleccionados** hacen lo mismo solo con los seleccionados. Mientras se muestran las miniaturas de regiones, los archivos son las imágenes de esas regiones. Estos cambios no se pueden deshacer: las dos primeras opciones indican el número de archivos y piden confirmación antes de cambiarlos.
  * **Clic derecho sobre una etiqueta de región** (una etiqueta bajo las etiquetas raíz de un tipo de región, como `People/Juan`): la opción **Mostrar regiones de '...'** abre las miniaturas de las regiones de esa etiqueta.

#### Marcadores

Permite guardar y administrar búsquedas frecuentes.

![Bagheera Image Viewer - Pestaña Marcadores](BagheeraView%20-%20bookmarks%20(es).png)

* **Buscador**: Filtra los marcadores por su comentario y por el nombre de sus carpetas. De una carpeta encontrada se muestra todo el contenido.
* **Árbol de marcadores**: Muestra el comentario, la consulta, el atajo de teclado, la agrupación y el orden de cada marcador. Un doble clic lo carga. Los marcadores se pueden agrupar en carpetas, también dentro de otras: arrastra un marcador o una carpeta sobre otra para meterlo en ella, o entre dos elementos para cambiarlo de sitio. Si arrastras una carpeta junto a otra con el mismo nombre, se unen. Las carpetas plegadas se recuerdan entre sesiones.
* **Cargar**: Ejecuta la búsqueda del marcador seleccionado, con su agrupación y su orden.
* **Añadir**: Guarda la búsqueda actual como un nuevo marcador, junto con la agrupación y el orden en uso (solicita un comentario descriptivo). Va a la carpeta seleccionada o a la del marcador seleccionado; para añadirlo fuera de las carpetas, haz clic antes en una zona vacía de la lista.
* **Nueva carpeta**: Crea una carpeta en el mismo sitio donde iría un marcador nuevo.
* **Sobrescribir**: Sustituye la consulta, la agrupación y el orden del marcador seleccionado por los actuales.
* **Editar**: Modifica el comentario, la consulta, el grupo y el orden. Con **(Mantener actual)**, el marcador no cambia esa opción al cargarlo; los marcadores antiguos sin estos datos funcionan igual. Con una carpeta seleccionada, cambia su nombre.
* **Atajo**: Asigna una combinación de teclas para cargar el marcador desde cualquier ventana de la aplicación.
* **Eliminar**: Borra el marcador seleccionado, o la carpeta seleccionada con todo lo que contiene; si no está vacía, pregunta antes.
* **Subir / Bajar**: Reordena los marcadores y las carpetas dentro de su carpeta.

#### Historial

Guarda un registro de las búsquedas y carpetas abiertas recientemente.

* **Tabla de historial**: Muestra el historial con las consultas ejecutadas y la fecha de acceso.
* **Doble clic**: Vuelve a ejecutar la búsqueda del historial seleccionada.
* **Limpiar Todo**: Vacía el historial por completo.
* **Eliminar Seleccionados**: Elimina la entrada seleccionada. También está en el menú contextual.
* **Eliminar Antiguos**: Elimina la entrada seleccionada y todas las más antiguas.

#### Regiones

Muestra como miniaturas las regiones (rostros, mascotas, cuerpos, objetos y lugares) guardadas en las imágenes de la carpeta o búsqueda actual, en lugar de las miniaturas de las imágenes. Solo se usan las imágenes que pasan los filtros activos.

![Bagheera Image Viewer - Pestaña Regiones](BagheeraView%20-%20regions%20(es).png)

* **Solo en las imágenes mostradas**: Marcada por defecto, las regiones salen de las imágenes de la carpeta o búsqueda actual, como se describe arriba. Si se desmarca, se muestran las regiones de todas las imágenes de la biblioteca: las de su ámbito activo (ver [Biblioteca](#76-biblioteca)), con los archivos y carpetas ocultos solo si lo indican las opciones del Escáner. Las carpetas se recorren de nuevo cada vez que se desmarca la opción, cambia el ámbito activo o cambian esas opciones; la opción se recuerda entre sesiones.
* **Árbol de regiones**: Muestra cada tipo de región con su número de regiones. Debajo aparecen las etiquetas a las que pertenecen, siguiendo la jerarquía de etiquetas, y una entrada **Sin nombre** con las regiones que no tienen nombre o cuyo nombre no coincide con ninguna etiqueta de la imagen. La primera vez las regiones se leen en segundo plano y quedan en la caché, así que las siguientes visitas son inmediatas; el progreso se muestra bajo el árbol.
* **Buscar regiones**: Filtra el árbol por etiqueta.
* **Al seleccionar una entrada**, la cuadrícula muestra las miniaturas de sus regiones (512 píxeles como máximo, manteniendo la proporción). Al seleccionar un tipo de región o una etiqueta con etiquetas por debajo, las regiones se agrupan por etiqueta. Las miniaturas siguen el control de tamaño y el orden de la ventana principal; el desplegable de agrupación de la barra de estado no se aplica a ellas y queda desactivado.
* **Botón Imágenes / Esc**: Vuelve a mostrar las miniaturas de las imágenes, con la misma selección y posición de desplazamiento que antes.
* **Doble clic o Intro**: Abre la imagen de la región en un visor que muestra la imagen completa con la región resaltada. **Siguiente** y **Anterior** pasan a la región siguiente o anterior (una imagen con varias regiones aparece una vez por región) y la selección de la vista de regiones sigue al visor.
* **Menú contextual**: Abrir la imagen, mostrarla en las miniaturas de imágenes, renombrar la región, eliminar las regiones seleccionadas (tras confirmar) o copiar la ruta del archivo.
* **Teclado**: Las flechas, Inicio, Fin, Re Pág y Av Pág recorren las regiones; **F2** renombra la región actual y los atajos de seleccionar todo, nada o invertir actúan sobre las regiones. Mientras se muestran regiones no se pueden borrar, mover ni renombrar archivos.
* **Etiquetas, valoración y comentario de las regiones seleccionadas**: Mientras se muestran regiones, las pestañas **Etiquetas** e **Información** (y el mapa) actúan sobre las imágenes de las regiones seleccionadas, cada imagen una vez, en lugar de sobre la selección de imágenes. Por ejemplo, selecciona varias regiones, marca una etiqueta y pulsa **Aplicar cambios** para añadirla a todas sus imágenes.
* **Los cambios se aplican al momento**: renombrar, mover o eliminar una región (aquí, en un visor o en el diálogo de renombrar etiquetas), editar etiquetas o los cambios hechos por otras aplicaciones actualizan solo las miniaturas afectadas. Una región renombrada conserva su miniatura en caché.

### 3.3. Pestaña Diseños

Un diseño guarda el tamaño y la posición de la ventana principal y de los visores abiertos, con la búsqueda y las imágenes que mostraban. Se pueden guardar, editar y restaurar en X11 o KDE Wayland. En Wayland, KWin proporciona la geometría real del marco de cada ventana al guardar y los scripts de KWin la aplican al restaurar. Las coordenadas guardadas con otra configuración de pantallas o servidor gráfico pueden requerir ajustes manuales.

![Bagheera Image Viewer - Pestaña Diseños](BagheeraView%20-%20layouts%20(es).png)

* **Tabla de diseños**: Lista los diseños guardados con su nombre y fecha de modificación.
* **Cargar**: Aplica el diseño seleccionado.
* **Crear**: Guarda la disposición de ventanas actual con un nuevo nombre.
* **Guardar**: Actualiza el diseño seleccionado con la disposición de ventanas actual, tras confirmar.
* **Renombrar el diseño seleccionado**, **Copiar** y **Eliminar**: Cambian el nombre del diseño, lo duplican con otro nombre o lo borran.

Sin abrir la pestaña, `S` guarda la disposición actual (pide un nombre, nuevo o existente) y `L` abre una lista para cargar un diseño, que se puede ordenar por último uso, nombre o fecha de creación. También se puede cargar escribiendo `layout:/nombre` en la barra de búsqueda o en la línea de comandos.

### 3.4. Pestaña Mapas

Muestra en un mapa interactivo la ubicación GPS de las imágenes seleccionadas. Requiere QtWebEngine y conexión a Internet.

![Bagheera Image Viewer - Pestaña Mapas](BagheeraView%20-%20maps%20(es).png)

Las marcas rojas indican dónde se tomaron las fotos seleccionadas en la cuadrícula. Un clic en una marca selecciona su foto. Encima del mapa se indica cuántas de las fotos seleccionadas tienen datos GPS y debajo, cuáles no los tienen.

* **Campo de búsqueda de mapas**: Acepta coordenadas decimales (`38.199083, 128.466750`), coordenadas sexagesimales DMS (`38°11'56.7"N 128°28'00.3"E`), códigos Google Plus Code o nombres de lugares (mediante la API de Nominatim). Pulsa `Intro` o el botón del marcador para buscar.
* **Marcador de resultado**: Las búsquedas añaden un marcador temporal en el mapa. Haz clic sobre él para eliminarlo. Si la edición de ubicación no está activa, hacer clic en cualquier punto del mapa creará también un marcador temporal.
* **Abrir en Google Maps**: Abre la ubicación en la web de Google Maps. Si las imágenes seleccionadas tienen coordenadas distintas, se mostrará un diálogo para elegir cuál abrir.
* **Establecer / editar ubicación**: Activa la edición: haz clic en el mapa para asignar ese punto a todas las imágenes seleccionadas, o clic derecho para cancelar. Requiere la librería `exiv2`. Si una foto se mueve más de 100 metros, se quitan los datos del lugar anterior, como la altitud; los nombres del lugar, si los tiene, no cambian.
* **Copiar ubicación**: Copia la posición de una imagen o marcador temporal hacia otras imágenes seleccionadas (pudiendo elegir si aplicar los cambios a todas o solo a las fotos sin coordenadas GPS).
* **Eliminar ubicación GPS**: Elimina todos los datos GPS de la foto. Si tiene también los nombres del lugar, como la ciudad y el país, pregunta si quieres quitarlos. Actúa sobre una sola foto seleccionada.

Si existe un marcador temporal, se puede utilizar como origen para copiar coordenadas. Al buscar una ubicación, el mapa se reencuadra a un radio aproximado de 1 km (únicamente si la vista actual era más amplia, evitando alejar el zoom si ya estabas más cerca).

## 4. Visor de imágenes

El visor se abre en una ventana independiente al hacer doble clic sobre cualquier miniatura o al abrir una imagen directamente. Se pueden tener varios visores abiertos a la vez; `Mayús+Q` los cierra todos.

![Bagheera Image Viewer - Visor con regiones y tira de imágenes](BagheeraView%20-%20viewer%20(es).png)

Casi todas las funciones están en su menú contextual (clic derecho sobre la imagen) y tienen un atajo de teclado, que se puede cambiar (ver [Atajos de teclado](#8-atajos-de-teclado)).

![Bagheera Image Viewer - Menú contextual del visor](BagheeraView%20-%20viewer%20menu%20(es).png)

La barra de estado inferior muestra la posición en la lista, las dimensiones de la imagen, el zoom y las etiquetas. `F3` la muestra u oculta.

### 4.1. Navegación

* **Imagen siguiente / anterior**: `Espacio` y `Retroceso`, `Av Pág` y `Re Pág`, o la rueda del ratón. La selección de la cuadrícula sigue a la imagen mostrada.
* **Primera / Última imagen**: `Inicio` y `Fin`.
* **Desplazar la imagen**: Cuando no cabe en la ventana, arrástrala con el ratón.
* **Pausar animación** (`Mayús+P`): Detiene o reanuda las imágenes animadas.
* **Mostrar/ocultar ventana principal** (`Ctrl+H`): Útil cuando el visor se abrió directamente con una imagen.

### 4.2. Zoom

* **Acercar / Alejar**: Utiliza los atajos `+` / `-`, la rueda del ratón junto con la tecla `Ctrl`, o las opciones del menú **Zoom**.
* **Restablecer zoom** (`Z`): Muestra la imagen al 100 % de su tamaño real.
* **Ajustar a Pantalla / Tamaño Real**: En el menú **Zoom**, alterna entre encuadrar la imagen completa y su tamaño real.
* **Doble clic sobre una región**: Amplía y centra esa región.

### 4.3. Pantalla completa

`F11`, o un doble clic sobre la imagen fuera de una región, activa y desactiva la pantalla completa. El cursor y la barra de estado se ocultan tras unos segundos de inactividad. `Esc` sale de la pantalla completa y, si no está activa, cierra el visor.

### 4.4. Presentación de diapositivas

* **Iniciar Presentación** (`F6`): Avanza automáticamente por las imágenes según el intervalo configurado. El título de la ventana muestra **[Presentación]**.
* **Iniciar Presentación Inversa** (`Mayús+F6`): Recorre las imágenes hacia atrás.
* **Establecer Intervalo...**: Ajusta el tiempo de cada imagen en pantalla, de 1 a 3600 segundos (3 por defecto).

Durante la presentación solo funcionan las teclas que la detienen, la pantalla completa y `Esc`. Espera mientras hay un menú o un diálogo abierto. No está disponible al comparar varias imágenes.

### 4.5. Tira de miniaturas (Filmstrip)

Franja de miniaturas en un borde del visor con las imágenes de la lista. Haz clic en una para mostrarla, o arrástrala a otra aplicación. Al abrir una imagen directamente, la tira se completa con las demás de su carpeta.

* **Mostrar Tira de Imágenes** (`F4`): Activa o desactiva la franja.
* **Menú contextual**: Copia al portapapeles la imagen o su ruta.
* **Posición**: Se elige en las Opciones (Abajo, Izquierda, Arriba o Derecha) y se aplica a los visores que se abran después.

### 4.6. Detección de regiones

Una región es un recuadro con nombre sobre una cara, una mascota, un cuerpo, un objeto o un lugar. Su nombre es una etiqueta de la imagen, y las regiones se guardan en los metadatos del archivo (requiere la librería `exiv2`).

**Mostrar y detectar**

* **Mostrar Rostros y otras regiones** (`F8`; `F7` desde la ventana principal): Muestra u oculta los recuadros y sus nombres. El color depende del tipo de región.
* **Detectar caras** (`F`) y **Detectar mascotas** (`P`): Analizan la imagen y añaden las regiones encontradas.
* **Nombre de las regiones detectadas**: Con el reconocimiento de personas activado, una cara conocida recibe su etiqueta sin preguntar. Para las demás se pide un nombre o se asigna la etiqueta de persona no reconocida, según las Opciones. Al nombrar una cara, Bagheera la aprende para las siguientes imágenes.

**Añadir a mano**

* **Arrastrar con el botón izquierdo**, con las regiones a la vista: Dibuja una región. El tipo es **Cara**, salvo que elijas antes **Añadir mascota**, **Añadir cuerpo**, **Añadir objeto** o **Añadir lugar** en el menú **Gestión de regiones**; la barra de estado indica el tipo de la próxima región.
* **Arrastrar con el botón central**, en cualquier momento: Dibuja una región y pregunta el tipo. Con `Ctrl` pulsado también se pregunta al usar el botón izquierdo.
* **`Mayús` al dibujar**: Reutiliza el último nombre, sin preguntar.

**Modificar**

* **Mover o cambiar el tamaño**: Arrastra la región o sus bordes.
* **Renombrar región**: Cambia la etiqueta asignada a una región. También se abre con un clic en su nombre.
* **Eliminar región**: Borra la región.
* **Mostrar todas las regiones de '...'**: Abre en la ventana principal las miniaturas de las regiones de esa etiqueta (ver [Regiones](#regiones)).
* **Eliminar datos de reconocimiento de personas** (solo rostros): Elimina el registro asociado a la región. Si no está vinculado directamente, vuelve a identificar el rostro y solo lo elimina si coincide con el nombre asignado.
* **Ampliar la región resaltada** (`Mayús+Z`): Cuando el visor se abrió desde las miniaturas de regiones, amplía y centra la vista en la región resaltada.

Para detectar regiones en muchas imágenes a la vez, usa **Buscar personas y mascotas** en el menú principal (ver sección 6.3).

### 4.7. Edición y manipulación

* **Girar a la izquierda / derecha** (`Ctrl+-` / `Ctrl++`) y **Voltear** en horizontal o vertical: En el menú **Manipular vista**. Solo cambian la imagen en pantalla, no el archivo. Para modificar el archivo, usa **Modificar imagen** en el menú de las miniaturas (sección 5.1).
* **Modo Recorte** (`C`): Permite seleccionar una zona de la imagen arrastrando con el ratón. La selección se puede mover y ajustar con sus tiradores; mantén pulsada la tecla `Mayús` para conservar la relación de aspecto. La barra de estado muestra **[RECORTE]**.

![Bagheera Image Viewer - Modo recorte](BagheeraView%20-%20crop%20(es).png)

Haz clic derecho sobre la selección para elegir:

* **Guardar Selección...** (`Ctrl+S`): Guarda el área seleccionada como una nueva imagen independiente.
* **Buscar imágenes similares**: Busca utilizando solo el área seleccionada (ver sección 5.3). Su vector de búsqueda se calcula cada vez y no se guarda.
* **Cerrar**: Sale del modo recorte.

### 4.8. Operaciones con archivos

* **Ver**: Abre la imagen actual en otro visor.
* **Abrir**: Muestra las aplicaciones instaladas para este tipo de archivo.
* **Abrir ubicación con Dolphin**: Abre la carpeta en el gestor de archivos con la imagen seleccionada.
* **Búsqueda inversa de imágenes**: Como en el menú de las miniaturas (sección 5.1).
* **Renombrar** (`F2`): Cambia el nombre del archivo de la imagen actual.
* **Portapapeles**: Copia la imagen, la ruta del archivo o la de su carpeta.
* **Mover a la papelera** (`Supr`) y **eliminar permanentemente** (`Mayús+Supr`): No están en el menú. Borran la imagen que muestra el visor (al comparar varias, la del panel activo), aunque en la ventana principal haya otras seleccionadas.

### 4.9. Diálogo de propiedades

Se abre con `Alt+Intro` y tiene tres pestañas:

![Bagheera Image Viewer - Propiedades de una imagen](BagheeraView%20-%20properties%20(es).png)

* **General**: Nombre, ubicación, tamaño, fechas, dimensiones, formato y otros datos del archivo. Si la fecha de modificación no coincide con la fecha de captura EXIF, puedes ajustar la fecha y la hora y pulsar **Asignar fecha EXIF** para aplicarla al archivo.
* **Metadatos**: Atributos extendidos del archivo (*xattr*), como las etiquetas, la valoración y el comentario.
* **EXIF**: Metadatos EXIF, XMP e IPTC incluidos en la imagen (requiere la librería `exiv2`).

En **Metadatos** y **EXIF**, un doble clic edita un valor, y los botones añaden una propiedad, eliminan las seleccionadas, las borran todas, guardan los cambios o los cancelan. Solo se escribe lo que has cambiado.

* Una propiedad con varios valores, como las palabras clave, los muestra separados por comas. Pon entre comillas un valor que contenga una coma: `"mar, sol", playa`.
* Los atributos que no son texto, como los que guarda Samba, se pueden eliminar, pero no editar.

### 4.10. Comparar imágenes

El visor puede mostrar dos, tres o cuatro imágenes a la vez: la actual y las siguientes de la lista. Si no hay suficientes siguientes, los demás paneles muestran las anteriores y, si no hay más imágenes, se repite la actual. Las imágenes se ajustan a sus paneles. Para cambiar la de un panel, haz clic en él y pasa a la siguiente o a la anterior.

![Bagheera Image Viewer - Comparación de cuatro imágenes](BagheeraView%20-%20compare%20(es).png)

* **Vista única** (`Alt+F1`), **Comparar 2 imágenes** (`Alt+F2`), **Comparar 3 imágenes** (`Alt+F3`) y **Comparar 4 imágenes** (`Alt+F4`): Cambian el número de paneles, empezando por la imagen del panel activo, el último en el que hayas hecho clic. Los atajos y el menú actúan sobre ese panel. Si el escritorio usa esas teclas (en KDE Plasma, `Alt+F4` cierra la ventana y `Alt+F3` abre su menú), `Alt+1` a `Alt+4` hacen lo mismo.
* **Vincular Paneles** (`Alt+L`): El zoom y el desplazamiento se aplican a todos los paneles a la vez. La barra de estado muestra **[Vinculado]** o **[Desvinculado]**.

### 4.11. Etiquetas rápidas y valoración

* **Etiquetas rápidas** (`T`): Abre un menú con las etiquetas usadas recientemente y las añadidas a los accesos rápidos. Las que ya tiene la imagen aparecen marcadas. Un clic o `Espacio` las pone o las quita y el menú sigue abierto para elegir varias. **Añadir etiqueta** (`A`) permite escribir otra.
* **Valoración**: Las teclas `1` a `9` y `0` asignan de 1 a 10 (medias estrellas) y `Ctrl+0` la elimina. También está en el menú contextual.

## 5. Menús contextuales

### 5.1. Menú contextual de miniaturas (Clic derecho sobre una miniatura)

![Bagheera Image Viewer - Menú contextual de miniaturas](BagheeraView%20-%20context%20menu%20(es).png)

**Renombrar**, **Mover a**, **Copiar a**, **Mover a la Papelera**, **Eliminar**, **Etiquetas rápidas** y **Exportar metadatos a las imágenes** actúan sobre todas las imágenes seleccionadas; las demás acciones, sobre la primera de ellas.

* **Ver**: Abre la imagen en el visor, que permite recorrer todas las de la cuadrícula.
* **Submenú Seleccionar**: **Seleccionar Todo** (`Ctrl+A`), **No Seleccionar Nada** (`Ctrl+Mayús+A`) e **Invertir Selección** (`Ctrl+I`).
* **Submenú Abrir**: Muestra las aplicaciones instaladas para el tipo de archivo.
* **Abrir con Visor a Pantalla Completa**: Abre la imagen en el visor a pantalla completa.
* **Abrir y buscar en ubicación**: Escanea la carpeta contenedora y la establece como la búsqueda activa.
* **Abrir ubicación con Dolphin**: Abre la carpeta en el gestor de archivos con la imagen seleccionada.
* **Búsqueda inversa de imágenes**: Envía la imagen directamente a todos los motores disponibles o a Bing, Google, TinEye o Yandex, y abre sus resultados en el navegador, sin pasar por ningún alojamiento intermedio. Antes pide confirmación, porque los buscadores pueden conservar la imagen. Google Lens recibe la imagen desde el propio navegador, mediante una pequeña página local. Está disponible en los menús contextuales de miniaturas y del visor.
* **Etiquetas rápidas**: Pone o quita las etiquetas usadas recientemente (ver sección 4.11).
* **Comparar**: Solo aparece con exactamente dos imágenes seleccionadas. Ver sección 5.4.
* **Buscar imágenes similares**: Ver sección 5.3.
* **Renombrar...** (`F2`): Cambia el nombre del archivo. Con varias imágenes seleccionadas, lo pide para cada una.
* **Mover a...** y **Copiar a...**: Trasladan o duplican las imágenes en otra carpeta.
* **Submenú Modificar imagen**: **Rotar** a la izquierda o a la derecha y **Voltear** en horizontal o vertical. Cambian el archivo en disco. Funciona con archivos JPEG (requiere `exiftool`), PNG, BMP y TIFF, no con RAW; si no es seguro modificar una imagen, se avisa y no se toca. Su fecha de modificación avanza dos segundos, para que otros programas noten que ha cambiado. **Exportar metadatos a las imágenes...**: Ver sección 5.5.
* **Mover a la Papelera** (`Supr`): Envía los archivos a la papelera.
* **Eliminar** (`Mayús+Supr`): Borra los archivos de forma permanente, tras confirmar.
* **Submenú Portapapeles**: Copia la imagen, la ruta del archivo o la ruta de su carpeta.
* **Regenerar Miniatura**: Fuerza la recreación de la miniatura de la imagen.
* **Propiedades**: Abre el diálogo de propiedades (ver sección 4.9).

Al renombrar, mover o copiar sobre un archivo que ya existe, se pregunta antes de sobrescribirlo.

### 5.2. Menú contextual de grupo (Clic derecho sobre el encabezado de un grupo)

* **Contraer/Expandir Grupo**: Muestra u oculta las miniaturas pertenecientes a ese grupo.
* **Seleccionar Todo**, **No Seleccionar Nada** e **Invertir Selección**: Actúan solo sobre las imágenes del grupo, sin cambiar la selección de los demás.

### 5.3. Buscar imágenes similares

Busca las imágenes que más se parecen a la elegida según un modelo de IA. Se abre desde el menú de una miniatura o, para buscar solo con una parte de la imagen, desde el menú del recorte del visor. Necesita las librerías `faiss` y `mediapipe`; la primera vez se descarga el modelo.

![Bagheera Image Viewer - Imágenes similares](BagheeraView%20-%20similar%20images%20(es).png)

* **Umbral de similitud**: Parecido mínimo de los resultados, del 40 al 100 % (65 % por defecto). Pulsa **Buscar de nuevo** tras cambiarlo.
* **Buscar de nuevo**: Repite la búsqueda. Si has seleccionado otra imagen en la ventana principal, busca las similares a esa; si no, vuelve a usar la misma imagen o el mismo recorte. El título de la ventana muestra la imagen buscada.
* **Buscar solo en las imágenes mostradas**: Marcada por defecto, busca en las imágenes de la cuadrícula. Si se desmarca, busca en la biblioteca (su ámbito activo, ver [Biblioteca](#76-biblioteca)).
* **Resultados**: La tabla muestra el porcentaje de similitud de cada imagen. Al seleccionar una se ve a la derecha; los nombres largos se acortan y se muestran enteros al pasar el ratón.
* **Menú contextual**: Ver o abrir la imagen, abrir su ubicación, compararla con la imagen buscada (ver sección 5.4), etiquetas rápidas, valoración, regiones, portapapeles, papelera, eliminar y propiedades.
* **Zoom**: `+`, `-` o `Ctrl` + rueda; `Z` lo restablece y `Ctrl+Z` alterna el ajuste a la pantalla.

Los vectores calculados se guardan, así que las búsquedas siguientes sobre las mismas imágenes son mucho más rápidas.

### 5.4. Comparar dos imágenes

**Comparar** abre una ventana con dos imágenes: las seleccionadas en la cuadrícula o, desde la ventana de imágenes similares, la imagen buscada y el resultado seleccionado. Requiere la librería `imagehash`.

Funciona como el gestor de duplicados (ver sección 6.2.1), con las mismas vistas, acciones y atajos, pero sin la lista de parejas, *Mantener Ambas*, *Mantener Grupo* ni *Omitir*. La imagen más reciente queda a la izquierda.

* **Deshacer** (`Retroceso`): ocupa el lugar del botón *Omitir* y revierte la última acción hecha en esta ventana. La pareja solo vuelve a quedar pendiente o ignorada si ya lo estaba antes.

### 5.5. Exportar metadatos a las imágenes

Bagheera guarda las etiquetas, la valoración y el comentario en los atributos extendidos del archivo, que otros programas pueden no leer y que se pierden al enviar la imagen o copiarla a algunos discos. **Modificar imagen > Exportar metadatos a las imágenes...** los escribe dentro de las imágenes seleccionadas, solo cuando lo pides (requiere la librería `exiv2`). Elige qué escribir:

* **Etiquetas**: Las etiquetas completas, para digiKam y Lightroom (`digiKam:TagsList` y `lr:hierarchicalSubject`), y su último nivel como palabras clave (`dc:subject`), que lee casi cualquier programa. Incluye las etiquetas de personas.
* **Nombres de las personas**: Las personas vinculadas a las etiquetas de la imagen en Bagheera Manager, las de las etiquetas bajo las raíces de caras y cuerpos, y los nombres de las caras (`PersonInImage`). Una persona vinculada a Wikidata lleva también su identificador, que distingue a dos personas con el mismo nombre.
* **Comentario, como descripción**: En `dc:description`.
* **Valoración**: De 1 a 5 estrellas, en `xmp:Rating`. Media estrella cuenta como una.

Si la imagen ya tiene los mismos datos en otros sitios, como las palabras clave de IPTC o las demás listas de digiKam, también se actualizan.

Lo que escribieron otros programas se conserva, y al final se listan las imágenes que tienen algo distinto de Bagheera. Marca **Reemplazar lo que escribieron otros programas** para dejar solo lo que tiene Bagheera, por ejemplo si las imágenes conservan etiquetas a las que has cambiado el nombre. Donde Bagheera no tiene nada, no se reemplaza nada.

Exporta de nuevo después de cambiar las etiquetas: lo que hayas quitado en Bagheera se quita también de las imágenes, y las que no tienen cambios no se escriben. Los archivos conservan su fecha y sus parejas de duplicados ignoradas. Se escriben las imágenes JPEG, PNG, WebP, TIFF y JPEG 2000; las RAW, GIF, BMP y HEIC, no.

Los nombres de las personas van en cada copia de la imagen que compartas.

## 6. Menú principal

Se accede mediante el botón de menú (tres barras horizontales) situado al final de la barra de búsqueda.

![Bagheera Image Viewer - Menú principal](BagheeraView%20-%20main%20menu%20(es).png)

Las primeras opciones abren cada pestaña del panel lateral (sección 3). Las demás se describen a continuación. **Configurar Atajos de Teclado...** se explica en la [sección 8](#8-atajos-de-teclado).

### 6.1. Gestión de caché

* **Limpiar caché (N ítems, N MB, N MB en disco)**: Elimina todas las miniaturas guardadas en memoria RAM y en el disco duro. Esta acción no se puede deshacer. El fichero de la caché se borra en el momento y se crea uno nuevo. No se puede hacer mientras la caché está en uso (se están cargando imágenes, el mantenimiento de caché está en curso o la aplicación está abierta dos veces): un mensaje pide esperar y volver a intentarlo.
* **Mantenimiento de caché**: Elimina miniaturas huérfanas de archivos que han sido borrados o movidos fuera de la aplicación, junto con los datos antiguos de metadatos y carpetas. Se hace en segundo plano, con el progreso en la barra de estado. Se conservan las entradas de archivos en carpetas no disponibles, como una unidad desconectada; las de una carpeta borrada de una unidad que sigue conectada se eliminan. Las entradas de las imágenes borradas desde Bagheera, o con otro programa mientras se muestran, se eliminan solas.

### 6.2. Detección de duplicados

*(Requiere que la librería `imagehash` esté instalada en el sistema)*

* **Detectar en búsqueda actual**: Analiza únicamente las imágenes visibles en la cuadrícula en ese momento.
* **Detectar en búsqueda actual ignorando la caché**: Recalcula todas las huellas digitales (*hashes*) de las imágenes visibles, sin usar los datos guardados.
* **Detectar en todos los archivos**: Busca duplicados en las imágenes de la biblioteca (su ámbito activo, ver [Biblioteca](#76-biblioteca)).
* **Detectar en todos los archivos ignorando la caché**: Recalcula las huellas de todas las imágenes de la biblioteca.
* **Revisar parejas ignoradas**: Abre una ventana para gestionar las parejas marcadas previamente como ignoradas. En ella, el botón *Omitir* pasa a ser **Eliminar de ignorados**.
* **Borrar parejas ignoradas**: Olvida todas las parejas ignoradas, tras confirmar. Se volverán a detectar en el próximo análisis.
* **Mantenimiento de hashes**: Elimina los hashes, las parejas pendientes e ignoradas y los vectores de similitud de imágenes que ya no existen y reconstruye el árbol de búsqueda interno (*BK-Tree*). Si una imagen se movió con otro programa y aún no se ha detectado en su nueva carpeta, sus parejas se volverán a detectar. También vuelve a calcular la similitud de las parejas guardadas al 100 % por versiones anteriores, que pueden ser dos fotos de una ráfaga; las ignoradas que ya no se detectarían (tampoco con la comparación por IA, si está activada) se eliminan solo si lo confirmas. Se hace en segundo plano, con el progreso en la barra de estado. Se conservan los registros de archivos en carpetas no disponibles, como una unidad desconectada; los de una carpeta borrada de una unidad que sigue conectada se eliminan. Si la mayor parte del fichero de la base de datos es espacio libre, se reduce su tamaño.
* **Limpiar hashes (N ítems, N MB en disco)**: Elimina todos los hashes y las parejas pendientes de revisar, que se volverán a calcular en las próximas detecciones. Las parejas ignoradas se conservan. Esta acción no se puede deshacer.

#### 6.2.1. Gestor de duplicados

![Bagheera Image Viewer - Gestor de duplicados, lado a lado](BagheeraView%20-%20duplicates%20(es).png)

La lista de la izquierda muestra las parejas encontradas, con estas columnas: el tipo (**Duplicado** por su huella, **Similar** por IA o **Ambos**), los porcentajes **% Hash** y **% IA**, el **Grupo** y los nombres de los archivos. El desplegable que hay sobre ella la limita a **Solo duplicados**, **Solo similares** o **Confirmados por ambos**. Cada imagen tiene un menú contextual con las acciones habituales.

La interfaz ofrece dos modos de comparación:

* **Lado a lado** (*Side by Side*): Muestra las dos imágenes en paneles paralelos con zoom y desplazamiento sincronizados si el botón **Vincular paneles** está activo (se puede alternar con la tecla `L`).
* **Superposición** (*Overlay*): Muestra ambas imágenes integradas en la misma vista mediante 4 sub-modos:
  * **Alternar** (*Toggle*): Muestra una imagen a la vez; pulsa `Tab` o haz doble clic para alternar entre ellas.
  * **Cortinilla** (*Split*): Un separador vertical arrastrable permite revelar una imagen a cada lado.
  * **Diferencia** (*Difference*): Resalta en tiempo real la diferencia de píxeles entre ambas tomas.
  * **Opacidad** (*Opacity*): Un deslizador controla la transparencia de la capa superior (0-100%).

![Bagheera Image Viewer - Gestor de duplicados, superposición](BagheeraView%20-%20duplicates%20overlay%20(es).png)

Controles en el modo superposición:

* **Rueda del ratón / Arrastrar**: Desplaza ambas imágenes al mismo tiempo.
* **Mayús + Rueda / Arrastrar**: Desplaza solo la imagen superior.
* **Ctrl + Rueda / Arrastrar**: Desplaza solo la imagen inferior.
* **Doble clic**: Alterna entre ajustar a la ventana y ver a tamaño real (escala 1:1).
* **Tecla Z**: Restablece la vista (vuelve a centrar la barra divisoria o ajusta la opacidad al 50%).
* **Tecla S**: Intercambia la posición de las dos capas (superior/inferior).

Barra de acciones inferior:

* **Papelera Izquierda / Papelera Derecha** (`U` / `I`): Envían la imagen del panel correspondiente a la papelera. Sus parejas ignoradas se conservan hasta el próximo mantenimiento de hashes: siguen ignoradas si la imagen se restaura, con *Deshacer* o con otro programa. Las de una imagen borrada desde las miniaturas se olvidan, así que vuelven a aparecer.
* **Sobrescribir** (`W`): La imagen del panel activo (en **Alternar**, la que se ve) toma el nombre de la otra y la sustituye (pide confirmación previa mostrando ambas rutas). El archivo sustituido se envía siempre a la papelera antes de mover el otro, por lo que puede recuperarse.
* **Mantener Ambas (Ignorar)** (`O`) y **Omitir** (`P`): Dan por resuelta la pareja de imágenes actual y avanzan a la siguiente. *Mantener Ambas* marca la pareja como ignorada para que no vuelva a aparecer en próximos análisis.
  * **Ctrl + clic** en *Mantener Ambas*: ignora de una vez todas las parejas de la lista.
  * **Ignorados deducidos**: si se conservan dos parejas que comparten una imagen (A-B y B-C), la tercera pareja (A-C) también se ignora, siempre que no sea más parecida que las otras dos ni un duplicado exacto. Cuentan también las parejas ignoradas en sesiones anteriores y las deducciones se encadenan. Un aviso bajo la lista indica cuántas parejas se han deducido; *Deshacer* las revierte junto con la pareja que las provocó. Se puede desactivar en las Opciones (ver sección 7.7).
* **Mantener Grupo** (`G`): ignora de una vez todas las parejas del grupo de la pareja actual que estén visibles con el filtro de tipo activo. Solo está activo si el grupo tiene más de una pareja.
* **Deshacer** (`Retroceso`), en el menú desplegable del botón *Omitir*: revierte la última acción realizada mientras la ventana sigue abierta, y puede repetirse para revertir las anteriores. La entrada del menú indica qué acción va a revertir. Las parejas vuelven a la lista en su sitio:
  * **Omitir**: la pareja vuelve a la lista.
  * **Mantener Ambas / Mantener Grupo** (incluidas las parejas deducidas y todo un bloque ignorado con Ctrl + clic): las parejas se retiran de ignorados y vuelven a quedar pendientes.
  * **Enviar a la papelera** (botones o menú contextual): la imagen se recupera de la papelera a su carpeta original y vuelven todas las parejas de las que formaba parte. Una imagen borrada permanentemente no se puede recuperar.
  * **Sobrescribir**: la imagen renombrada recupera su nombre anterior (si se usó una copia, la copia se elimina) y la imagen sustituida se recupera de la papelera.
  * **Eliminar de ignorados** (al revisar las parejas ignoradas): la pareja vuelve a quedar ignorada.

  **Mayús + clic** en *Mantener Ambas* también deshace la última acción. La ventana sigue abierta al resolver la última pareja, para que también esa acción se pueda deshacer.

La columna **Grupo** reúne las imágenes parecidas entre sí (A-B, B-C, A-C...) en grupos numerados, ordenados por su pareja más parecida, y mantiene juntas en la lista las parejas de cada grupo. Las parejas que no forman parte de un grupo mayor muestran un guion. Los grupos se limitan a 20 imágenes (`duplicate_group_max_size` en el fichero de configuración, 0 = sin límite), uniendo primero las parejas más parecidas, para que una cadena de imágenes ligeramente distintas no acabe en un único grupo enorme.

Las etiquetas de resolución y tamaño muestran en distinto color cuál de los dos archivos ofrece mejor calidad en cada apartado.

### 6.3. Regiones

![Bagheera Image Viewer - Detección de regiones por lotes](BagheeraView%20-%20batch%20regions%20(es).png)

* **Buscar personas y mascotas**: Abre el diálogo de detección por lotes, que detecta rostros o mascotas en varias imágenes a la vez.
  * **Región**: **Caras** o **Mascotas**.
  * **Buscar solo en las imágenes mostradas**: Si se desmarca, se buscan en la biblioteca (su ámbito activo). Debajo se indica el número de imágenes. Con la opción marcada, el lote usa la lista del momento en que empieza; los cambios posteriores de vista no lo alteran.
  * **Etiqueta forzada**: Nombre que reciben todas las regiones detectadas. Es obligatoria para las mascotas. Sin ella, las caras conocidas se nombran solas y para las demás se pide el nombre o se asigna la etiqueta de persona no reconocida.
  * Se omiten las imágenes que ya tienen una región de ese tipo. Requiere la librería `exiv2`.
* **Mantenimiento del reconocimiento de personas**: Revisa las caras de referencia del reconocimiento de personas (las caras con nombre que se usan para reconocer a la gente) y propone eliminar las que pertenecen a imágenes que ya no existen, por ejemplo porque se borraron o se movieron con otro programa. Las caras de imágenes en carpetas no disponibles, como una unidad desconectada, se indican aparte y se conservan salvo que elijas eliminarlas también. La comprobación se hace en segundo plano y no se elimina nada sin confirmación. Al renombrar, mover o borrar imágenes desde Bagheera, sus caras de referencia se actualizan solas.

### 6.4. Ámbito de la biblioteca

Elige el ámbito activo de la biblioteca (ver [Biblioteca](#76-biblioteca)): **Biblioteca completa** o uno de los ámbitos con nombre. El cambio se aplica al momento, sin reiniciar: la detección de duplicados, la detección de regiones, el navegador de regiones y la búsqueda de imágenes similares usan el nuevo ámbito, y el editor de etiquetas muestra sus etiquetas visibles. El trabajo que ya esté en marcha conserva la biblioteca con la que empezó. **Editar ámbitos de la biblioteca...** abre las Opciones en la pestaña Biblioteca.

### 6.5. Opciones

Abre el diálogo de configuración (ver Sección 7).

### 6.6. Idioma

Cambia el idioma de la aplicación: **Sistema**, English, Español o Galego. Hay que reiniciar Bagheera para aplicar el cambio por completo.

### 6.7. Manual y Acerca de

**Manual** abre este manual en el idioma de la aplicación. Sus secciones están en
un árbol a la izquierda, y el campo de arriba busca en su texto, aunque lo
escribas sin acentos: `Intro` o `F3` va a la siguiente coincidencia y `Mayús+F3`,
a la anterior. **Acerca de** muestra la versión de la aplicación y la información
del autor.

## 7. Opciones

El diálogo **Opciones** permite personalizar el funcionamiento de la aplicación. Sus pestañas son:

### 7.1. Miniaturas

![Bagheera Image Viewer - Opciones, pestaña Miniaturas](BagheeraView%20-%20settings%20thumbnails%20(es).png)

* **Intervalo refresco miniaturas (ms)**: Pausa antes de redibujar las miniaturas al cambiar su tamaño.
* **Color de fondo de miniaturas**: Color del fondo sobre el que se muestran.
* **Color del nombre de fichero**, **de etiquetas** y **de valoración**: Colores de los textos bajo cada miniatura.
* **Tamaño de fuente** del nombre de fichero y de las etiquetas.
* **Líneas** para el nombre de archivo, para el nombre de carpeta y para las etiquetas.
* **Color de fondo** y **de texto del tooltip**: Aspecto de los mensajes flotantes de las miniaturas.
* **Mostrar nombre de archivo**, **valoración** y **etiquetas**: Elementos visibles bajo cada miniatura.
* **Mostrar línea de tiempo de grupos**: Muestra la barra lateral de las vistas agrupadas (sección 2.2).

### 7.2. Visor de imágenes

* **Velocidad de la rueda del ratón en el visor**: Rapidez con la que la rueda cambia de imagen, de 1 a 10.
* **Redimensionar ventana automáticamente**: Adapta la ventana del visor al contenido al hacer zoom o cambiar de imagen.
* **Posición de la Tira de Imágenes**: Abajo, Izquierda, Arriba o Derecha, para los visores que se abran después.

### 7.3. Etiquetas rápidas

* **Máximo número de etiquetas recientes**: Cuántas etiquetas recuerda el menú **Etiquetas rápidas**.
* **Etiquetas planas**: Muestra cada etiqueta del menú **Etiquetas rápidas** con su nombre completo. Si se desmarca, el menú muestra primero las 5 últimas etiquetas usadas que la imagen no tiene, la más reciente primero, que se asignan con las teclas `1` a `5`, y después todas esas etiquetas agrupadas en submenús por sus niveles, en orden alfabético: `tag1/a/c` y `tag1/b` muestran un solo submenú `tag1` con un submenú `a`, que contiene `c`, y la entrada `b`. Siguen **Añadir etiqueta** y las etiquetas de la imagen, por nombre. Marcada por defecto.
* **Lista de etiquetas rápidas**: Permite añadir (**Crear**) y quitar (**Eliminar**) etiquetas de ese menú.

Las etiquetas visibles del árbol de **TODAS LAS ETIQUETAS** se configuran para cada ámbito en la pestaña [Biblioteca](#76-biblioteca).

### 7.4. Regiones

![Bagheera Image Viewer - Opciones, pestaña Regiones](BagheeraView%20-%20settings%20regions%20(es).png)

Hay una subpestaña por tipo de región (**Cara**, **Mascota**, **Cuerpo**, **Objeto** y **Lugar**), con estas opciones cuando corresponden:

* **Etiquetas de persona, de mascota...**: Etiquetas raíz del tipo, separadas por comas. Las etiquetas que cuelgan de ellas (por ejemplo, `People/Juan`) son los nombres de sus regiones. Solo se admiten etiquetas de primer nivel, sin `/`, y cada una puede pertenecer a un único tipo.
* **Motor de detección**: Librería utilizada para procesar la imagen. MediaPipe se prefiere para rostros cuando está disponible; las regiones detectadas automáticamente (rostros y mascotas) con menos de 126 píxeles de ancho o alto se descartan para reducir falsos positivos.
* **Descargar Modelo**: Descarga los modelos de IA que necesita MediaPipe.
* **Color del recuadro**: Color del marco con el que se resaltan las regiones.
* **Máximo historial**: Número de nombres recientes que se ofrecen al nombrar una región.
* **Usar último nombre por defecto**: Rellena el cuadro de nombre con el último utilizado.
* **Activar reconocimiento de personas** (solo **Cara**): Identifica las caras detectadas comparándolas con las que ya tienen nombre.
* **Acción persona no reconocida** y **Tag persona no reconocida** (solo **Cara**): Qué hacer con las caras que no se identifican: **Preguntar** el nombre o **Asignar tag persona no reconocida**.

La subpestaña **Interfaz** contiene:

* **Volver a 'Cara' tras la selección**: Tras añadir una región de otro tipo, la siguiente vuelve a ser una cara.
* **Margen de las miniaturas de región**: Espacio añadido alrededor de cada región en la pestaña Regiones, del 0 al 50 % de su tamaño (0 % por defecto). Al cambiarlo se vuelven a crear esas miniaturas.

### 7.5. Escáner

![Bagheera Image Viewer - Opciones, pestaña Escáner](BagheeraView%20-%20settings%20scanner%20(es).png)

* **Nivel Máximo de Escaneo**: Profundidad de las subcarpetas que se exploran, de 0 a 10. Con `0` solo se muestra la carpeta actual (ver [Navegación por carpetas](#22-cuadrícula-de-miniaturas)).
* **Tamaño de Lote de Escaneo**: Imágenes que se cargan en cada bloque, de 16 a 128.
* **Hilos de generación**: Número máximo de hilos que crean miniaturas a la vez, de 1 a 32.
* **Escanear directorios ocultos** y **Escanear ficheros ocultos**: Incluyen las carpetas y los archivos cuyo nombre empieza por un punto.
* **Motor de búsqueda de archivos**: **Bagheera**, con toda su sintaxis, o **Baloo**, que ejecuta el comando `baloosearch`.

### 7.6. Biblioteca

![Bagheera Image Viewer - Opciones, pestaña Biblioteca](BagheeraView%20-%20settings%20library%20(es).png)

La biblioteca es el conjunto de carpetas que usan la detección de duplicados (**Detectar en todos los archivos**), la detección de regiones por lotes, el navegador de regiones (con **Solo en las imágenes mostradas** desmarcada) y la búsqueda de imágenes similares. Un **ámbito de la biblioteca** la limita a una parte de tus imágenes, por ejemplo un viaje o el archivo familiar, y puede mostrar otras etiquetas en el editor de etiquetas. Todos los ámbitos comparten las cachés, así que cambiar de ámbito no vuelve a calcular nada.

* **Ámbito de la biblioteca**: Elige el ámbito cuyos ajustes se muestran: **Biblioteca completa** o un ámbito con nombre. El ámbito elegido pasa a ser el activo al aceptar el diálogo. Los botones de al lado crean un ámbito nuevo (empieza con las carpetas mostradas), renombran el elegido y lo eliminan (sus carpetas no se tocan). El ámbito activo también se puede cambiar desde el menú principal (ver [Ámbito de la biblioteca](#64-ámbito-de-la-biblioteca)) o con la opción `--library`.

La subpestaña **Carpetas** configura las carpetas del ámbito mostrado:

* **Lista blanca (carpetas a incluir)**: Carpetas que forman la biblioteca. Dentro de ellas se aplican las opciones de carpetas y archivos ocultos del Escáner. Una carpeta puesta expresamente en la lista blanca se recorre aunque esté oculta; las carpetas ocultas que contenga y los archivos ocultos siguen sus opciones.
* **Lista negra (carpetas a excluir)**: Carpetas de dentro de la lista blanca que quedan fuera de la biblioteca.
* **Cómo se combinan las dos listas**: Para cada imagen decide la carpeta más cercana de cualquiera de las dos listas: si es de la lista blanca se incluye y si es de la lista negra se excluye. Por ejemplo, con `/fotos` en la lista blanca, `/fotos/viejas` en la lista negra y `/fotos/viejas/mejores` otra vez en la lista blanca, se incluyen las imágenes de `/fotos/viejas/mejores` y no el resto de `/fotos/viejas`. Una carpeta que esté en las dos listas se excluye. Todas las funciones que usan la biblioteca siguen esta regla.
* Debajo de las listas se cuentan en segundo plano las imágenes de las carpetas mostradas.

La subpestaña **Etiquetas visibles** configura las expresiones regulares (una por línea) que filtran el árbol de **TODAS LAS ETIQUETAS** del editor de etiquetas:

* Una lista blanca vacía incluye todas las etiquetas; si contiene expresiones, cada etiqueta debe coincidir con al menos una.
* Las coincidencias de la lista negra se excluyen. Una lista negra vacía no excluye ninguna etiqueta.
* Las expresiones se comparan con la ruta jerárquica completa. Si se oculta una etiqueta padre, también se ocultan sus descendientes.
* **ETIQUETAS USADAS** siempre muestra todas las etiquetas asignadas a las imágenes seleccionadas, sin aplicar estos filtros.
* Un ámbito con nombre elige cómo filtra las etiquetas en **Etiquetas visibles**: **Usar las de la biblioteca completa** (por defecto; se muestran sin poder editarlas), **Añadir estas a las de la biblioteca completa** o **Usar solo estas**.

### 7.7. Duplicados

![Bagheera Image Viewer - Opciones, pestaña Duplicados](BagheeraView%20-%20settings%20duplicates%20(es).png)

* **Método**: **Histograma + Hashing** o **ResNet (Basado en IA)**. *(ResNet requiere librerías adicionales de IA)*.
* **Umbral de similitud de imágenes duplicadas**: Tolerancia de la comparación de huellas, del 50 al 100 %. Cuanto más alto sea el porcentaje, más idénticas deberán ser las imágenes. Las parejas que encuentra la huella se comprueban con sus colores y sus píxeles, que bajan el porcentaje de las imágenes que solo se parecen a tamaño pequeño, como dos fotos de una ráfaga: el 100 % queda para las copias, aunque estén redimensionadas o recomprimidas. Al cambiarlo se borran los resultados guardados, tras confirmar.
* **Umbral de similitud de imágenes similares**: Valor inicial de la búsqueda de imágenes similares (sección 5.3), del 40 al 100 %.
* **Usar similitud por IA (FAISS/MediaPipe) para la detección de duplicados**: Añade la comparación visual basada en modelos de IA.
* **Umbral de similitud IA**: Tolerancia de esa comparación, del 70 al 100 %.
* **Confirmar antes de borrar duplicados**: Pide confirmación antes de enviar un archivo duplicado a la papelera.
* **Deducir parejas ignoradas**: Si se conservan A-B y B-C, ignora también A-C salvo que sea más parecida que ellas o un duplicado exacto (activado por defecto).
* **La tecla Supr envía a la papelera por defecto**: Si se desmarca, `Supr` elimina las imágenes definitivamente.

Las carpetas que usa **Detectar en todos los archivos** son las de la biblioteca (ver [Biblioteca](#76-biblioteca)).

## 8. Atajos de teclado

Puedes consultar y editar los atajos de teclado de la aplicación desde el menú principal (**Configurar Atajos de Teclado...**).

![Bagheera Image Viewer - Atajos de teclado](BagheeraView%20-%20shortcuts%20(es).png)

Los atajos están organizados en categorías: los de la ventana principal, los del visor, los del gestor de duplicados y los de las imágenes similares. El buscador de la parte superior filtra la lista. Los atajos de una sola tecla no actúan mientras escribes en un campo ni cuando el teclado está en un árbol o una lista.

### 8.1. Personalizar atajos

1. Haz doble clic sobre la acción que desees modificar.
2. Pulsa la nueva combinación de teclas en tu teclado.
3. Si la combinación ya está asignada a otra acción, se muestra un aviso y no se cambia nada. Elige otra, o cambia antes la de la otra acción.

Los atajos del gestor de duplicados y de las imágenes similares solo entran en conflicto con los de su misma categoría. Los de los marcadores se asignan en su pestaña (ver [Marcadores](#marcadores)); al repetir uno ya usado, se pregunta si quieres sustituirlo.

### 8.2. Atajos por defecto

**Ventana principal**

| Acción | Atajo |
| --- | --- |
| Salir de la aplicación | `Ctrl+Q` |
| Mostrar/ocultar la ventana principal | `Ctrl+H` |
| Cerrar todos los visores | `Mayús+Q` |
| Cargar más imágenes / todas las imágenes | `Ctrl+D`, `Ctrl+Mayús+D` |
| Guardar / cargar disposición | `S`, `L` |
| Abrir la carpeta en el gestor de archivos | `Ctrl+F` |
| Mover a la papelera / eliminar permanentemente | `Supr`, `Mayús+Supr` |
| Renombrar | `F2` |
| Actualizar contenido / recargar por completo | `F5`, `Ctrl+F5` |
| Primera / última imagen | `Inicio`, `Fin` |
| Página anterior / siguiente | `Re Pág`, `Av Pág` |
| Subir de carpeta (con la carpeta superior en la vista) | `Ctrl+Mayús+Arriba` |
| Carpeta anterior / siguiente (con la carpeta superior en la vista) | `Ctrl+Mayús+Izquierda`, `Ctrl+Mayús+Derecha` |
| Aumentar / reducir las miniaturas | `+`, `-` |
| Valorar de 1 a 10 / eliminar valoración | `1`...`9`, `0` / `Ctrl+0` |
| Mostrar caras | `F7` |
| Pestañas Etiquetas, Información, Filtro, Marcadores | `Ctrl+Mayús+T`, `Ctrl+Mayús+I`, `Ctrl+Mayús+F`, `Ctrl+Mayús+B` |
| Pestañas Historial, Regiones, Diseños, Mapas | `Ctrl+Mayús+H`, `Ctrl+Mayús+R`, `Ctrl+Mayús+L`, `Ctrl+Mayús+M` |
| Seleccionar todo / nada / invertir | `Ctrl+A`, `Ctrl+Mayús+A`, `Ctrl+I` |

**Visor**

| Acción | Atajo |
| --- | --- |
| Cerrar el visor / salir de pantalla completa | `Esc` |
| Imagen siguiente / anterior | `Espacio`, `Retroceso` |
| Pantalla completa | `F11` |
| Barra de estado / tira de miniaturas | `F3`, `F4` |
| Presentación / presentación inversa | `F6`, `Mayús+F6` |
| Mostrar caras y otras regiones | `F8` |
| Detectar caras / mascotas | `F`, `P` |
| Etiquetas rápidas | `T` |
| Valorar de 1 a 10 / eliminar valoración | `1`...`9`, `0` / `Ctrl+0` |
| Girar a la derecha / izquierda | `Ctrl++`, `Ctrl+-` |
| Acercar / alejar / 100 % | `+`, `-`, `Z` |
| Ampliar la región resaltada | `Mayús+Z` |
| Pausar/reanudar animación | `Mayús+P` |
| Modo recorte / guardar recorte | `C`, `Ctrl+S` |
| Vista única / comparar 2 / comparar 3 / comparar 4 | `Alt+F1`, `Alt+F2`, `Alt+F3`, `Alt+F4` (o `Alt+1` a `Alt+4`) |
| Vincular paneles | `Alt+L` |
| Renombrar | `F2` |
| Propiedades | `Alt+Intro` |
| Mostrar/ocultar la ventana principal | `Ctrl+H` |
| Copiar imagen / copiar ruta | Sin asignar |

**Gestor de duplicados**

| Acción | Atajo |
| --- | --- |
| Papelera izquierda / derecha | `U`, `I` |
| Mantener ambas / mantener grupo | `O`, `G` |
| Omitir | `P` |
| Sobrescribir | `W` |
| Deshacer la última acción | `Retroceso` |
| Acercar / alejar / restablecer zoom | `+`, `-`, `Z` |
| Alternar ajuste / 1:1 | `Ctrl+Z` |
| Intercambiar capas superpuestas | `S` |
| Vincular paneles | `L` |

La ventana que compara dos imágenes usa los mismos atajos, salvo los de *Mantener ambas*, *Mantener grupo* y *Omitir*.

En la ventana de imágenes similares: `+`, `-`, `Z` y `Ctrl+Z`, con el mismo significado.

## 9. Uso desde la línea de comandos

Bagheera Image Viewer se puede iniciar directamente desde la consola pasando parámetros de ruta o búsqueda:

```bash
bagheeraview                              # Vuelve a la última búsqueda
bagheeraview /ruta/a/una/imagen.jpg       # Abre la imagen en el visor
bagheeraview /ruta/a/una/carpeta          # Muestra la carpeta
bagheeraview "search:/tags=landscape"     # Hace una búsqueda
bagheeraview layout:/NOMBRE               # Restaura un diseño guardado
bagheeraview --x11 [...]                  # Usa X11 (XWayland) en una sesión Wayland
bagheeraview --resolution 1920x1080 [...] # Tamaño inicial de la ventana, ANCHOxALTO
bagheeraview --library NOMBRE [...]   # Empieza en un ámbito de la biblioteca
bagheeraview --config-dir RUTA [...]  # Usa otra carpeta de configuración
bagheeraview --data-dir RUTA [...]    # Usa otra carpeta de datos
```

Las rutas también se pueden escribir con el prefijo `file:/`.

* **`--x11`**: No es necesario para guardar diseños en KDE Wayland, que también los admite.
* **`--library NOMBRE`** (o `--library=NOMBRE`): Empieza en un ámbito de la biblioteca (ver [Biblioteca](#76-biblioteca)). El nombre tiene que coincidir exactamente o, si no hay ninguno así, sin distinguir mayúsculas; un nombre vacío es la biblioteca completa. Solo vale para esa ejecución: el ámbito activo guardado no cambia salvo que se elija otro durante la sesión. Con un nombre desconocido termina mostrando los ámbitos disponibles.
* **`--config-dir RUTA`** y **`--data-dir RUTA`**: Eligen la carpeta de la configuración y la de las cachés y los datos (miniaturas, huellas, regiones, información de etiquetas...), para tener configuraciones separadas, por ejemplo una con una biblioteca más pequeña. Las variables de entorno `BAGHEERA_CONFIG_DIR` y `BAGHEERA_DATA_DIR` hacen lo mismo; las opciones las establecen, así que las herramientas de alias de Bagheera Search usan las mismas carpetas. Los modelos de detección descargados se quedan en la carpeta de datos por defecto y los comparten todas las configuraciones.

Por defecto la configuración se guarda en `$XDG_CONFIG_HOME/iserantes/bagheera` (`~/.config/iserantes/bagheera`) y los datos en `$XDG_DATA_HOME/iserantes/bagheera` (`~/.local/share/iserantes/bagheera`). Si `XDG_DATA_HOME` apunta a otro sitio, se sigue usando una carpeta `~/.local/share/iserantes/bagheera` existente hasta que exista la de `XDG_DATA_HOME`.

Todas las aplicaciones de Bagheera comparten estas carpetas, cada una con su propio fichero de configuración. Hasta la versión 1.5 cada aplicación tenía su carpeta (`bagheeraview`, `bagheeragui`...): la primera aplicación que se inicia traslada su contenido a las compartidas. Lo que ya exista en ellas no se reemplaza.

Los mensajes de la línea de comandos se muestran en el idioma de la aplicación; los de `--config-dir` y `--data-dir` siguen `BAGHEERA_LANG` o el idioma del sistema, porque se muestran antes de leer la configuración.

## 10. Solución de problemas

### 10.1. Cierres inesperados tras una actualización del sistema

PySide6 usa interfaces privadas de Qt, así que solo funciona con la versión
exacta de Qt para la que se compiló. Las distribuciones de actualización
continua a veces actualizan Qt antes que PySide6 (por ejemplo, Qt 6.12.1 con
PySide6 6.12.0), y entonces Bagheera se cierra al azar con un fallo de
segmentación. Comprueba que las dos versiones coinciden:

```bash
python3 -c "import PySide6; from PySide6.QtCore import qVersion; print('PySide6', PySide6.__version__, '- Qt', qVersion())"
```

Si no coinciden, vuelve a actualizar el sistema cuando la distribución publique
el PySide6 correspondiente (en openSUSE: `zypper se -s python313-pyside6`).

Instalar PySide6 desde PyPI (`pip install PySide6`) no es una solución: trae su
propio Qt, que no puede mezclarse en un mismo proceso con el Qt del sistema que
usa el wrapper de Baloo, y el motor de búsqueda «Bagheera» falla con un error
como ``version `Qt_6.12.1_PRIVATE_API' not found``. Si mientras tanto necesitas
usarlo, elige el motor de búsqueda de archivos «Baloo» en Opciones > Escáner.
Ejecuta `baloosearch` en su propio proceso, pero no admite la sintaxis de
consultas de Bagheera (cláusulas `HAVING`, alias de personas).
