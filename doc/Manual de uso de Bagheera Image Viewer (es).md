# Manual de usuario de Bagheera Image Viewer

## 1. Introducción

¡Bienvenido a Bagheera Image Viewer! Esta aplicación está diseñada para ayudarte a explorar, organizar y gestionar tu colección de imágenes de forma ágil y eficiente, destacando por su integración nativa con Baloo (el servicio de indexación de archivos de KDE). Bagheera ofrece una cuadrícula de miniaturas virtualizada, filtros avanzados, detección de duplicados y un completo visor de imágenes integrado.

### Características principales:

* **Cuadrícula de miniaturas**: Navega por grandes colecciones de imágenes mediante una vista fluida y de alto rendimiento.
* **Filtros avanzados**: Filtra imágenes por nombre de archivo, extensión y etiquetas (incluyendo estructuras jerárquicas).
* **Integración con Baloo**: Aprovecha la indexación de Baloo para gestionar etiquetas y metadatos al instante.
* **Detección de duplicados**: Localiza y gestiona imágenes repetidas utilizando distintos algoritmos de comparación.
* **Diseños de interfaz personalizados**: Guarda y recupera la disposición de tus ventanas y paneles.
* **Visor de imágenes avanzado**: Entorno dedicado con herramientas de navegación, zoom, presentación de diapositivas y edición básica de imágenes.
* **Detección de regiones**: Identifica y etiqueta automáticamente rostros y mascotas. También permite añadir regiones personalizadas de forma manual (cuerpos, objetos, puntos de interés, etc.).
* **Reconocimiento de personas**: Reconoce a personas en tus fotografías mediante vectores de reconocimiento facial (*embeddings*) y ofrece herramientas sencillas para etiquetar rostros.
* **Atajos de teclado**: Atajos completamente configurables para agilizar tu flujo de trabajo.
* **Supervisión del sistema de archivos**: Actualiza la vista de miniaturas automáticamente cuando se añaden, modifican o eliminan archivos de forma externa.

## 2. Descripción general de la interfaz principal

La ventana principal de Bagheera Image Viewer se divide en las siguientes áreas:

### 2.1. Barra de búsqueda

Ubicada en la parte superior, te permite:

* **Realizar búsquedas**: Introduce palabras clave, etiquetas (por ejemplo, `tags=landscape`) o sintaxis específica de Bagheera.
* **Navegar por rutas**: Escribe directamente la ruta de una carpeta para escanearla o de un archivo para abrirlo en el visor.
* **Botón Explorar**: Abre el selector de archivos del sistema para elegir una imagen o directorio.

Al introducir una ruta o imagen en la barra, seleccionarla con el botón
Explorar o pasarla como parámetro, la agrupación inicial es **Plana**. Después
puedes elegir otra agrupación. Las búsquedas y los layouts no cambian por ello.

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
  (`person`, `julia`, `roberts`), no las etiquetas enteras, así que
  `tags="Person/Julia"` encuentra también `Person/Julia Roberts`. Añade `HAVING tags="Person/Julia"` para quedarte solo con esa etiqueta.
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
  búsqueda no es una shell: escribe `tags="Iori Io"` tal cual, sin las
  comillas exteriores que necesita una terminal
  (`bagheerasearch tags='"Iori Io"'`). Quita las comillas de una palabra
  entera entre comillas, como hace la shell: para una frase sin propiedad
  escribe `perfect_face`.
* **AND y OR**: Baloo va de izquierda a derecha (`a OR b AND c` es
  `(a OR b) AND c`), mientras que `HAVING` da prioridad a `AND`. Escribe
  paréntesis cuando los mezcles.

El [manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(es).md#11-limitaciones-de-baloo-y-cómo-superarlas)
explica cada limitación de Baloo con más ejemplos.

### 2.2. Cuadrícula de miniaturas

El espacio central muestra tus imágenes como miniaturas. Esta vista está virtualizada, lo que permite manejar miles de archivos sin resentir la fluidez de la aplicación.

* **Selección de elementos**: Haz clic en una miniatura para seleccionarla. Utiliza `Ctrl+Clic` para seleccionar múltiples imágenes o `Mayús+Clic` para seleccionar un rango continuo.
* **Doble clic**: Al hacer doble clic en una miniatura, esta se abre a tamaño completo en el visor dedicado.
* **Navegación por carpetas**: Si estableces el valor de `Nivel máximo de escaneo` en `0` dentro de los Ajustes, la búsqueda en modo **Plana** (*Flat*) mostrará los subdirectorios inmediatos junto a las imágenes de la carpeta actual (sin escanear el contenido interno de dichas subcarpetas). La opción de carpeta superior permite subir de nivel en el árbol de directorios. Los elementos de tipo directorio no se ven afectados por los filtros de imagen y se ocultan cuando se activa cualquier modo de agrupación. Haz doble clic o pulsa `Intro` sobre una carpeta para abrirla dentro del mismo flujo de búsqueda.
* **Miniaturas de archivos RAW**: Si el archivo RAW contiene una vista previa JPEG integrada, Bagheera la utiliza para generar la miniatura rápidamente antes de decodificar el archivo RAW completo.
* **Menú contextual**: Haz clic con el botón derecho sobre una miniatura o sobre el encabezado de un grupo para desplegar un menú de acciones rápidas (ver Sección 5).

### 2.3. Barra de estado

Situada en el borde inferior de la ventana, informa sobre la actividad de la aplicación:

* **Estado actual**: Muestra mensajes informativos como "Listo", "Cargando...", "Hecho" o avisos de error.
* **Barra de progreso**: Muestra la evolución de tareas en segundo plano, como el escaneo de imágenes o la búsqueda de duplicados.
* **Indicador de supervisión de archivos**: Un pequeño icono de carpeta indica si el sistema está monitoreando activamente los cambios en el disco.
* **Contador de elementos filtrados**: Muestra el número de imágenes visibles tras aplicar los filtros de búsqueda.

### 2.4. Barra de controles inferiores

Junto a la barra de estado se encuentran los siguientes controles para gestionar la cuadrícula:

* **Cargar más imágenes**: (Visible cuando hay más resultados) Carga el siguiente bloque de imágenes del escaneo en curso.
* **Cargar todas las imágenes**: (Visible cuando hay más resultados) Carga de forma continua todo el contenido restante del escaneo.
* **Cancelar duplicados**: (Visible durante el análisis de duplicados) Detiene la búsqueda de coincidencias.
* **Modo de vista (Desplegable)**: Cambia la agrupación de las miniaturas en la cuadrícula:
  * **Plana**: Sin grupos; muestra todas las imágenes en una lista continua.
  * **Separar por carpeta**: Agrupa las imágenes según la carpeta en la que están guardadas.
  * **Separar por Día/Semana/Mes/Año**: Agrupa las imágenes por su fecha de modificación.
  * **Separar por valoración**: Agrupa las imágenes según su puntuación por estrellas.
* **Ordenación (Desplegable)**: Define el criterio de ordenación:
  * **Nombre ↑ / Nombre ↓**: Ordena alfabéticamente por nombre de archivo (ascendente o descendente).
  * **Fecha ↑ / Fecha ↓**: Ordena por fecha de modificación (de más antiguas a más recientes o viceversa). En las vistas agrupadas por fecha, **Fecha ↑** muestra los grupos en orden cronológico ascendente; el resto de opciones sitúa los grupos más recientes al principio.
* **Deslizador de tamaño**: Cambia la escala visual de las miniaturas.
* **Indicador de tamaño**: Muestra la dimensión actual de las miniaturas en píxeles.

## 3. Paneles laterales (Docks)

La aplicación incluye un panel lateral acoplable (oculto por defecto) que da acceso a herramientas avanzadas. Puedes activar o desactivar su visibilidad desde el menú principal o mediante atajos de teclado.

Las pestañas del panel lateral se organizan en: **Metadatos** (Etiquetas, Información), **Explorar** (Filtro, Marcadores, Historial), **Diseños** y **Mapas**. Los diseños se pueden guardar y restaurar en X11 o KDE Wayland. Sus atajos de acceso directo son: `Ctrl+Shift+T` (Etiquetas), `Ctrl+Shift+I` (Información), `Ctrl+Shift+F` (Filtro), `Ctrl+Shift+B` (Marcadores), `Ctrl+Shift+H` (Historial), `Ctrl+Shift+L` (Diseños) y `Ctrl+Shift+M` (Mapas).

### 3.1. Pestaña Metadatos

Contiene las secciones **Etiquetas** e **Información**.

#### Etiquetas

Permite consultar y modificar las etiquetas asignadas a las imágenes seleccionadas.

![Bagheera Image Viewer - Pestaña Etiquetas](BagheeraView%20-%20tags.png)

* **Resumen visual**: En la captura superior se aprecia la pestaña **Etiquetas** dentro del panel lateral de **Metadatos**. Tras aplicar el filtro `tags=Travel AND tags=Xapón` en la cuadrícula principal, se han seleccionado varias imágenes. En el árbol de la derecha se muestra la jerarquía de etiquetas (`Travel > Xapón > Kyoto`). Las casillas marcadas indican etiquetas asignadas; cuando una etiqueta solo está presente en algunas de las imágenes seleccionadas, se muestra en *texto en cursiva* (como *Fushimi Inari* o *Kynkakuji*). Al hacer clic en "Aplicar cambios", se guardan los cambios pendientes.

* **Árbol de etiquetas**: Estructura jerárquica con el catálogo de etiquetas.
  * **⭐ ETIQUETAS USADAS**: Muestra las etiquetas asociadas a las imágenes seleccionadas.
  * **📂 TODAS LAS ETIQUETAS**: Muestra las etiquetas indexadas por Baloo,
    filtrables mediante las expresiones regulares de etiquetas visibles del
    ámbito activo de la biblioteca (ver [Biblioteca](#77-biblioteca)). Si se
    oculta una etiqueta padre, también se ocultan sus descendientes. Al cambiar
    de ámbito, el árbol se actualiza al momento.
* **Buscador de etiquetas**: Filtra las etiquetas disponibles en el árbol.
* **Añadir etiqueta (`+`)**: Abre un cuadro de diálogo para crear una nueva etiqueta. Puedes crear estructuras jerárquicas usando la barra diagonal (por ejemplo, `Naturaleza/Animales`).
* **Actualizar etiquetas**: Recarga la lista de etiquetas desde la base de datos de Baloo.
* **Aplicar cambios**: Guarda en el archivo las modificaciones de etiquetas realizadas.
* **Ctrl+Clic en una casilla**: Fuerza el cambio del estado de una casilla, permitiendo marcar o desmarcar una etiqueta aunque los archivos seleccionados tengan estados mixtos.
* **Menú contextual de etiqueta**: Al hacer clic derecho sobre una etiqueta del árbol se ofrecen las siguientes opciones:
  * **Buscar por esta etiqueta**: Inicia una búsqueda filtrando por dicha etiqueta.
  * **Añadir a la búsqueda con AND**: Añade la etiqueta a la búsqueda activa exigiendo que se cumpla junto a los criterios actuales.
  * **Añadir a la búsqueda con OR**: Añade la etiqueta a la búsqueda activa como alternativa opcional.
* **Códigos de formato e indicación visual**:
  * *Texto en cursiva*: Indica una asignación parcial (la etiqueta no está presente en todos los archivos seleccionados).
  * Texto en azul: Indica que la etiqueta se ha modificado localmente pero los cambios aún no se han guardado en el archivo.
* **Alias de etiquetas**: Cualquier etiqueta puede tener otros nombres: el apodo de una persona, su nombre anterior o artístico o su nombre en otro alfabeto, el nombre oficial y el común de un lugar (Kinkaku-ji y Rokuon-ji), sinónimos... Los demás nombres son alias de la etiqueta: los guarda Bagheera y no se escriben en las imágenes.
  * Aparecen debajo de su etiqueta, tras **↪** y en cursiva atenuada. **★** marca el nombre elegido como nombre real, en la etiqueta o en uno de sus alias. Marcar un alias aplica su etiqueta.
  * La barra de búsqueda encuentra las etiquetas por cualquiera de sus nombres, sin distinguir mayúsculas, acentos (*Kono* encuentra *Kōno*) ni katakana de hiragana.
  * Menú de una etiqueta: **Añadir alias...**, **Marcar como nombre real** (si la etiqueta tiene alias) y **Convertir en alias de...**, que fusiona la etiqueta con otra y conserva su nombre como alias. Menú de un alias: **Renombrar alias...**, **Eliminar alias**, **Marcar como nombre real** y **Usar como nombre de la etiqueta...**, que renombra la etiqueta al alias y conserva el nombre anterior como alias.
  * Al renombrar una etiqueta se ofrece **Conservar el nombre anterior como alias**. Renombrar sobre una etiqueta que ya existe fusiona las dos; si ambas tienen información distinta, se elige cuál conservar o se unen.
  * **Editar la información de la etiqueta** muestra los alias, separados por punto y coma, y el nombre real encima del texto. Las búsquedas en la web y en Wikipedia pueden usar cualquiera de los nombres.
  * Al nombrar una cara, escribir un alias da su etiqueta, y la lista ofrece *alias → nombre*. La pestaña **Regiones** y Bagheera Search también encuentran las etiquetas por sus alias.
  * En las búsquedas, los alias de una etiqueta valen también para sus subetiquetas: si `Travel/Xapón` tiene el alias `Nihon`, `tags=Nihon` encuentra las imágenes con la etiqueta `Travel/Xapón/Kyoto`. Un alias sustituye un nombre completo, no un nivel de una ruta: `tags:"Travel/Nihon/Kyoto"` no las encuentra.

#### Información

Permite consultar y editar los datos generales de las imágenes seleccionadas.

* **Valoración**: Asigna una puntuación de 0 a 5 estrellas. Haz clic en las estrellas para cambiar el estado (Sin valoración -> Completa -> Media -> Sin valoración).
* **Comentario**: Campo de texto para añadir o editar observaciones.
* **Aplicar cambios**: Guarda la valoración o los comentarios modificados. El botón solo se muestra cuando hay cambios pendientes.

### 3.2. Pestaña Explorar

Agrupa las pestañas **Filtro**, **Marcadores**, **Historial** y **Regiones**.

#### Filtro

Permite acotar los resultados mostrados en la cuadrícula de miniaturas.

![Bagheera Image Viewer - Pestaña Filtro](BagheeraView%20-%20filter.png)

* **Resumen visual**: La imagen muestra la sección **Filtro** dentro del panel **Explorar**. En la parte superior es posible activar o desactivar formatos específicos (`.jpg`, `.nef`, `.nrw`). En la lista inferior se han seleccionado etiquetas concretas (`Travel/Xapón/Kyoto/Fushimi Inari` y `Travel/Xapón/Kyoto/Kynkakuji`), lo que reduce la vista central a 324 imágenes de un total de 5.767, como confirma la barra de estado ("5474 elementos ocultos, 324 elementos mostrados").

* **Filtrar por nombre de archivo**: Campo para buscar archivos por texto (no distingue entre mayúsculas y minúsculas).
* **Filtrar por extensión**: Muestra las extensiones detectadas durante el escaneo. Puedes desmarcar formatos para ocultarlos de la vista.
* **Buscador de etiquetas**: Filtra el listado de etiquetas de la parte inferior.
* **Modo de combinación de etiquetas (AND/OR)**:
  * **AND**: Muestra únicamente las imágenes que contengan **todas** las etiquetas seleccionadas.
  * **OR**: Muestra las imágenes que contengan **al menos una** de las etiquetas seleccionadas.
  * Los filtros de nombre, extensión y etiqueta actúan de forma acumulativa (una imagen debe cumplir todos los criterios activos para mostrarse).
* **Invertir**: Invierte la selección de las casillas de etiquetas.
* **Limpiar**: Restablece los filtros de etiquetas y vuelve a activar todas las extensiones.
* **Estadísticas del filtro**: Muestra cuántas imágenes quedan ocultas por los filtros activos.
* **Tabla de etiquetas**: Listado con las etiquetas detectadas en la colección.
  * **Columna Etiqueta**: Marca la casilla para incluir imágenes con esta etiqueta.
  * **Columna NOT**: Marca la casilla para **excluir** imágenes que tengan esta etiqueta (activar una casilla desmarca automáticamente la opuesta).
  * **Clic derecho sobre una etiqueta de región** (una etiqueta bajo las etiquetas raíz de un tipo de región, como `Person/Juan`): la opción **Mostrar regiones de '...'** abre las miniaturas de las regiones de esa etiqueta.

#### Marcadores

Permite guardar y administrar búsquedas frecuentes.

* **Buscador**: Filtra la lista de marcadores guardados.
* **Tabla de marcadores**: Muestra tus búsquedas guardadas junto con su descripción, la sintaxis utilizada y su atajo de teclado asignado.
* **Cargar**: Ejecuta la búsqueda del marcador seleccionado.
* **Añadir**: Guarda la búsqueda actual de la barra superior como un nuevo marcador (solicita un comentario descriptivo).
* **Renombrar**: Modifica el comentario del marcador seleccionado.
* **Atajo**: Asigna una combinación de teclas rápida para activar el marcador.
* **Eliminar**: Borra el marcador seleccionado.
* **Subir / Bajar**: Reordena la posición de los marcadores en la lista.

#### Historial

Guarda un registro de las búsquedas y carpetas abiertas recientemente.

* **Tabla de historial**: Muestra el historial con las consultas ejecutadas y la fecha de acceso.
* **Doble clic**: Vuelve a ejecutar la búsqueda del historial seleccionada.
* **Borrar todo**: Vacía el historial por completo.
* **Eliminar seleccionado**: Elimina el registro seleccionado.
* **Eliminar anteriores**: Elimina la entrada seleccionada y todos los registros más antiguos.

#### Regiones

Muestra como miniaturas las regiones (rostros, mascotas, cuerpos, objetos y lugares) guardadas en las imágenes de la carpeta o búsqueda actual, en lugar de las miniaturas de las imágenes. Solo se usan las imágenes que pasan los filtros activos.

* **Solo en las imágenes mostradas**: Marcada por defecto, las regiones salen de las imágenes de la carpeta o búsqueda actual, como se describe arriba. Si se desmarca, se muestran las regiones de todas las imágenes de la biblioteca: las de su ámbito activo (ver [Biblioteca](#77-biblioteca)), con los archivos y carpetas ocultos solo si lo indican las opciones del Escáner. Las carpetas se recorren de nuevo cada vez que se desmarca la opción, cambia el ámbito activo o cambian esas opciones; la opción se recuerda entre sesiones.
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

Los diseños se pueden guardar, editar y restaurar en X11 o KDE Wayland. En Wayland, KWin proporciona la geometría real del marco de cada ventana al guardar y los scripts de KWin la aplican al restaurar. Las coordenadas guardadas con otra configuración de pantallas o servidor gráfico pueden requerir ajustes manuales.

* **Tabla de diseños**: Lista los diseños guardados con su nombre y fecha de edición.
* **Cargar**: Aplica la disposición de ventanas seleccionada.
* **Crear**: Guarda la disposición de ventanas actual con un nuevo nombre.
* **Guardar**: Actualiza el diseño seleccionado con la disposición de ventanas actual.
* **Renombrar**: Cambia el nombre del diseño seleccionado.
* **Copiar**: Duplica el diseño seleccionado con otro nombre.
* **Eliminar**: Elimina el archivo del diseño.

### 3.4. Pestaña Mapas

Muestra en un mapa interactivo la ubicación GPS de las imágenes seleccionadas. Requiere QtWebEngine y conexión a Internet.

![Bagheera Image Viewer - Pestaña Mapas](BagheeraView%20-%20maps.png)

* **Resumen visual**: En la imagen se observa la pestaña **Mapas** en funcionamiento. Al buscar "Kinkakuji" en la barra del mapa, este se centra en las coordenadas encontradas mostrando un marcador azul. Las marcas rojas indican la posición geográfica de las fotos seleccionadas en la cuadrícula central.

* **Campo de búsqueda de mapas**: Acepta coordenadas decimales (`38.199083, 128.466750`), coordenadas sexagesimales DMS (`38°11'56.7"N 128°28'00.3"E`), códigos Google Plus Code o nombres de lugares (mediante la API de Nominatim). Pulsa `Intro` o el botón de la lupa para buscar.
* **Marcador de resultado**: Las búsquedas añaden un marcador temporal en el mapa. Haz clic sobre él para eliminarlo. Si la edición de ubicación no está activa, hacer clic en cualquier punto del mapa creará también un marcador temporal.
* **Abrir en Google Maps**: Abre la ubicación en la web de Google Maps. Si las imágenes seleccionadas tienen coordenadas distintas, se mostrará un diálogo para elegir cuál abrir.
* **Asignar / editar ubicación**: Permite asignar la ubicación marcada en el mapa a todas las imágenes seleccionadas mediante un clic.
* **Copiar ubicación**: Copia la posición de una imagen o marcador temporal hacia otras imágenes seleccionadas (pudiendo elegir si aplicar los cambios a todas o solo a las fotos sin coordenadas GPS).
* **Borrar ubicación GPS**: Elimina los datos de geolocalización de la foto seleccionada.

Si existe un marcador temporal, se puede utilizar como origen para copiar coordenadas. Al buscar una ubicación, el mapa se reencuadra a un radio aproximado de 1 km (únicamente si la vista actual era más amplia, evitando alejar el zoom si ya estabas más cerca).

## 4. Visor de imágenes

El visor se abre en una ventana independiente al hacer doble clic sobre cualquier miniatura o al abrir una imagen directamente.

### 4.1. Navegación

* **Imagen anterior / siguiente**: Utiliza las teclas de dirección, la rueda del ratón o los botones en pantalla para desplazarte por la lista de imágenes.
* **Primera / Última imagen**: Salta directamente al inicio o al final del catálogo actual.

### 4.2. Zoom

* **Acercar / Alejar**: Utiliza los atajos `+` / `-`, la rueda del ratón junto con la tecla `Ctrl`, o las opciones del menú.
* **Restablecer zoom**: Ajusta la imagen al 100% de su tamaño real o la encuadra en la pantalla.

### 4.3. Pantalla completa

Activa el modo a pantalla completa para visualizar las imágenes sin elementos de interfaz que distraigan.

### 4.4. Presentación de diapositivas

* **Iniciar / Detener presentación**: Avanza automáticamente por las imágenes según el intervalo configurado.
* **Presentación en orden inverso**: Reproduce la secuencia de imágenes hacia atrás.
* **Configurar intervalo**: Ajusta el tiempo de permanencia de cada imagen en pantalla.

### 4.5. Tira de miniaturas (Filmstrip)

Panel flotante con miniaturas situadas en el borde inferior, superior o lateral del visor que muestra las fotos contiguas.

* **Mostrar / Ocultar tira**: Activa o desactiva la visibilidad de la franja.
* **Posición**: Define su ubicación desde el menú de Ajustes.

### 4.6. Detección de regiones

Permite identificar y marcar áreas de interés dentro de la fotografía.

* **Detectar rostros y mascotas**: Analiza la imagen y detecta caras o animales automáticamente.
* **Escaneo por lotes de regiones**: Con la opción de imágenes mostradas activada, al iniciarse toma una copia de esa lista; los cambios posteriores de vista no alteran el lote en curso. Omite las imágenes que ya contienen una región del tipo seleccionado (rostro o mascota).
* **Añadir región manualmente**: Permite delimitar y etiquetar áreas concretas (rostros, mascotas, cuerpos, objetos o puntos de interés).
* **Mostrar / Ocultar regiones**: Muestra u oculta los rectángulos delimitadores de las regiones detectadas.
* **Renombrar región**: Cambia la etiqueta asignada a una región.
* **Eliminar región**: Borra una marca de región.
* **Mostrar todas las regiones de '...'**: Abre en la ventana principal las miniaturas de las regiones de la etiqueta de la región (ver [Regiones](#regiones)).
* **Ampliar la región resaltada** (Mayús+Z): Cuando el visor se abrió desde las miniaturas de regiones, amplía y centra la vista en la región resaltada.
* **Eliminar datos de reconocimiento de personas** (solo rostros): Elimina el registro asociado a la región. Si no está vinculado directamente, vuelve a identificar el rostro y solo lo elimina si coincide con el nombre asignado.

### 4.7. Edición y manipulación

* **Rotar a la izquierda / derecha**: Gira la orientación visual de la imagen 90° (sin modificar los píxeles del archivo en disco).
* **Volteado horizontal / vertical**: Invierte la imagen en su eje horizontal o vertical.
* **Modo recorte**: Permite seleccionar una zona para recortar la imagen. Mantén pulsada la tecla `Mayús` mientras arrastras con el ratón para conservar la relación de aspecto.
* **Guardar recorte**: Guarda el área seleccionada como una nueva imagen independiente.
* **Buscar imágenes similares**: En el menú contextual de la selección, busca utilizando solo el área seleccionada. Su vector de búsqueda se calcula cada vez y no se guarda.

### 4.8. Operaciones con archivos

* **Renombrar**: Cambia el nombre del archivo de la imagen actual.
* **Mover a la papelera**: Envía el archivo a la papelera de reciclaje del sistema.
* **Eliminar permanentemente**: Elimina el archivo del disco de forma definitiva.
* **Copiar imagen**: Copia la imagen al portapapeles del sistema.
* **Copiar ruta**: Copia la ruta absoluta del archivo en el portapapeles.
* **Abrir con otra aplicación**: Despliega un menú para abrir la imagen con un programa externo.

### 4.9. Diálogo de propiedades

Muestra una ventana detallada con la información del archivo, metadatos y etiquetas EXIF, permitiendo además editar atributos extendidos (*xattr*).

En la pestaña **General**, si la fecha de modificación del archivo no coincide
con la fecha de captura EXIF, puedes ajustar la fecha y hora y pulsar **Assign
exiv date** para aplicarla al archivo.

## 5. Menús contextuales

### 5.1. Menú contextual de miniaturas (Clic derecho sobre una miniatura)

* **Ver**: Abre la imagen en el visor dedicado.
* **Submenú Selección**:
  * **Seleccionar todo**: Selecciona todas las miniaturas visibles.
  * **Deseleccionar todo**: Limpia la selección actual.
  * **Invertir selección**: Invierte los elementos seleccionados.
* **Submenú Abrir**:
  * **Abrir a pantalla completa**: Abre la imagen en el visor a pantalla completa.
  * **Abrir con otra aplicación...**: Muestra las aplicaciones compatibles con el tipo de archivo.
* **Abrir y buscar ubicación**: Escanea la carpeta contenedora y la establece como la búsqueda activa.
* **Abrir ubicación con Dolphin**: Abre la carpeta de la imagen en el gestor de archivos.
* **Búsqueda inversa de imágenes**: Envía la imagen directamente a todos los motores disponibles o a Bing, Google, TinEye o Yandex, y abre sus resultados en el navegador, sin pasar por ningún alojamiento intermedio. Google Lens recibe la imagen desde el propio navegador, mediante una pequeña página local. Está disponible en los menús contextuales de miniaturas y del visor.
* **Renombrar...**: Permite cambiar el nombre del archivo.
* **Mover a...**: Traslada la imagen a otra carpeta.
* **Copiar a...**: Duplica la imagen en otra ubicación.
* **Submenú Rotar**:
  * **Izquierda**: Gira la imagen 90° en sentido contrario a las agujas del reloj.
  * **Derecha**: Gira la imagen 90° en el sentido de las agujas del reloj.
* **Mover a la papelera**: Envía el archivo a la papelera.
* **Eliminar**: Borra el archivo de forma permanente.
* **Submenú Portapapeles**:
  * **Copiar imagen al portapapeles**: Copia el contenido de la imagen.
  * **Copiar ruta del archivo**: Copia la ruta del archivo.
  * **Copiar ruta de la carpeta**: Copia la ruta de la carpeta contenedora.
* **Regenerar miniatura**: Fuerza la recreación de la miniatura de la imagen.
* **Propiedades**: Abre el panel de información y metadatos.

### 5.2. Menú contextual de grupo (Clic derecho sobre el encabezado de un grupo)

* **Contraer / Expandir grupo**: Muestra u oculta las miniaturas pertenecientes a ese grupo.

## 6. Menú principal

Se accede mediante el icono de menú (tres puntos o barras horizontales) situado en la barra de herramientas superior.

### 6.1. Gestión de caché

* **Borrar caché**: Elimina todas las miniaturas guardadas en memoria RAM y en el disco duro. Esta acción no se puede deshacer.
* **Mantenimiento de caché**: Elimina miniaturas huérfanas de archivos que han sido borrados o movidos fuera de la aplicación, junto con los datos antiguos de metadatos y carpetas. Se hace en segundo plano, con el progreso en la barra de estado. Se conservan las entradas de archivos en carpetas no disponibles, como una unidad desconectada.

### 6.2. Detección de duplicados

*(Requiere que la librería `imagehash` esté instalada en el sistema)*

* **Detectar en la búsqueda actual**: Analiza únicamente las imágenes visibles en la cuadrícula en ese momento.
* **Forzar análisis completo de la búsqueda**: Recalcula todas las huellas digitales de las imágenes visibles, ignorando los datos guardados en caché.
* **Detectar en todo**: Busca duplicados en las imágenes de la biblioteca (su ámbito activo, ver [Biblioteca](#77-biblioteca)).
* **Forzar análisis completo de todo**: Recalcula las huellas de todas las imágenes de la biblioteca.
* **Revisar ignorados**: Abre una ventana para gestionar las parejas de duplicados marcadas previamente como "ignoradas".
* **Mantenimiento de huellas**: Elimina registros antiguos de la base de datos de duplicados y reconstruye el árbol de búsqueda interno (*BK-Tree*). Se hace en segundo plano, con el progreso en la barra de estado. Se conservan los registros de archivos en carpetas no disponibles, como una unidad desconectada.
* **Borrar base de datos de huellas**: Elimina por completo los datos de análisis de duplicados guardados. Esta acción no se puede deshacer.

### 6.2.1. Gestor de duplicados

Cuando se abre la ventana de resolución de duplicados, la interfaz ofrece dos modos de comparación:

* **Lado a lado** (*Side by Side*): Muestra las dos imágenes en paneles paralelos con zoom y desplazamiento sincronizados si el botón **Vincular paneles** está activo (se puede alternar con la tecla `L`).
* **Superposición** (*Overlay*): Muestra ambas imágenes integradas en la misma vista mediante 4 sub-modos:
  * **Alternar** (*Toggle*): Muestra una imagen a la vez; pulsa `Tab` o haz doble clic para alternar entre ellas.
  * **Dividir** (*Split*): Un separador vertical arrastrable permite revelar una imagen a cada lado.
  * **Diferencia** (*Difference*): Resalta en tiempo real la diferencia de píxeles entre ambas tomas.
  * **Opacidad** (*Opacity*): Un deslizador controla la transparencia de la capa superior (0-100%).

Controles en el modo superposición:
* **Rueda del ratón / Arrastrar**: Desplaza ambas imágenes al mismo tiempo.
* **Mayús + Rueda / Arrastrar**: Desplaza solo la imagen superior.
* **Ctrl + Rueda / Arrastrar**: Desplaza solo la imagen inferior.
* **Doble clic**: Alterna entre ajustar a la ventana y ver a tamaño real (escala 1:1).
* **Tecla Z**: Restablece la vista (vuelve a centrar la barra divisoria o ajusta la opacidad al 50%).
* **Tecla S**: Intercambia la posición de las dos capas (superior/inferior).

Barra de acciones inferior:
* **Enviar izquierda/derecha a la papelera** (`U` / `I`): Envía la imagen del panel correspondiente a la papelera.
* **Sobrescribir** (`W`): Sustituye un archivo por el otro renombrándolo (pide confirmación previa mostrando ambas rutas). El archivo sustituido se envía siempre a la papelera antes de mover el otro, por lo que puede recuperarse.
* **Conservar ambas** (`O`) y **Omitir** (`P`): Dan por resuelta la pareja de imágenes actual y avanzan a la siguiente. *Conservar ambas* marca la pareja como ignorada para que no vuelva a aparecer en próximos análisis.
  * **Ctrl + clic** en *Conservar ambas*: ignora de una vez todas las parejas de la lista.
  * **Ignorados deducidos**: si se conservan dos parejas que comparten una imagen (A-B y B-C), la tercera pareja (A-C) también se ignora, siempre que no sea más parecida que las otras dos ni un duplicado exacto. Cuentan también las parejas ignoradas en sesiones anteriores y las deducciones se encadenan. Un aviso bajo la lista indica cuántas parejas se han deducido; *Deshacer* las revierte junto con la pareja que las provocó. Se puede desactivar en Ajustes (ver sección 7.6).
* **Mantener grupo** (`G`): ignora de una vez todas las parejas del grupo de la pareja actual que estén visibles con el filtro de tipo activo. Solo está activo si el grupo tiene más de una pareja.
* **Deshacer** (`Retroceso`), en el menú desplegable del botón *Omitir*: revierte la última acción realizada mientras la ventana sigue abierta, y puede repetirse para revertir las anteriores. La entrada del menú indica qué acción va a revertir. Las parejas vuelven a la lista en su sitio:
  * **Omitir**: la pareja vuelve a la lista.
  * **Conservar ambas / Mantener grupo** (incluidas las parejas deducidas y todo un bloque ignorado con Ctrl + clic): las parejas se retiran de ignorados y vuelven a quedar pendientes.
  * **Enviar a la papelera** (botones o menú contextual): la imagen se recupera de la papelera a su carpeta original y vuelven todas las parejas de las que formaba parte. Una imagen borrada permanentemente no se puede recuperar.
  * **Sobrescribir**: la imagen renombrada recupera su nombre anterior (si se usó una copia, la copia se elimina) y la imagen sustituida se recupera de la papelera.
  * **Eliminar de ignorados** (modo *Revisar ignorados*): la pareja vuelve a quedar ignorada.

  **Mayús + clic** en *Conservar ambas* también deshace la última acción. La ventana sigue abierta al resolver la última pareja, para que también esa acción se pueda deshacer.

La columna **Grupo** reúne las imágenes parecidas entre sí (A-B, B-C, A-C...) en grupos numerados, ordenados por su pareja más parecida, y mantiene juntas en la lista las parejas de cada grupo. Las parejas que no forman parte de un grupo mayor muestran un guion. Los grupos se limitan a 20 imágenes (`duplicate_group_max_size` en el fichero de configuración, 0 = sin límite), uniendo primero las parejas más parecidas, para que una cadena de imágenes ligeramente distintas no acabe en un único grupo enorme.

Las etiquetas de resolución y tamaño muestran en distinto color cuál de los dos archivos ofrece mejor calidad en cada apartado.

### 6.3. Regiones

* **Buscar personas y mascotas**: Abre el diálogo de detección por lotes, que detecta regiones de rostros y mascotas en varias imágenes a la vez: las mostradas o, si se desmarca **Buscar solo en las imágenes mostradas**, las de la biblioteca (su ámbito activo).
* **Mantenimiento del reconocimiento de personas**: Revisa las caras de referencia del reconocimiento de personas (las caras con nombre que se usan para reconocer a la gente) y propone eliminar las que pertenecen a imágenes que ya no existen, por ejemplo porque se borraron o se movieron con otro programa. Las caras de imágenes en carpetas no disponibles, como una unidad desconectada, se indican aparte y se conservan salvo que elijas eliminarlas también. La comprobación se hace en segundo plano y no se elimina nada sin confirmación. Al renombrar, mover o borrar imágenes desde Bagheera, sus caras de referencia se actualizan solas.

### 6.4. Ámbito de la biblioteca

Elige el ámbito activo de la biblioteca (ver [Biblioteca](#77-biblioteca)): **Biblioteca completa** o uno de los ámbitos con nombre. El cambio se aplica al momento, sin reiniciar: la detección de duplicados, la detección de regiones, el navegador de regiones y la búsqueda de imágenes similares usan el nuevo ámbito, y el editor de etiquetas muestra sus etiquetas visibles. El trabajo que ya esté en marcha conserva la biblioteca con la que empezó. **Editar ámbitos de la biblioteca...** abre los Ajustes en la pestaña Biblioteca.

### 6.5. Ajustes

Abre el panel de configuración general (ver Sección 7).

### 6.6. Idioma

Permite cambiar el idioma de la aplicación. Requiere reiniciar Bagheera para aplicar los cambios de forma completa.

### 6.7. Acerca de

Muestra la versión de la aplicación y la información del autor.

## 7. Configuración y Ajustes

El cuadro de diálogo de Ajustes permite personalizar el funcionamiento de la aplicación:

### 7.1. Escáner

* **Nivel máximo de escaneo**: Profundidad máxima de subcarpetas que se explorarán al escanear de forma recursiva.
* **Tamaño del lote de escaneo**: Cantidad de imágenes que se procesan por cada bloque durante la lectura de directorios.
* **Escaneo completo al iniciar**: Inicia automáticamente la lectura de todas las imágenes al abrir la aplicación.
* **Hilos de generación**: Número máximo de núcleos de procesador dedicados simultáneamente a crear miniaturas.
* **Motor de búsqueda de archivos**: Permite elegir entre el motor interno de Bagheera (`BagheeraSearch`) o el motor del sistema (`baloosearch`).

### 7.2. Etiquetas

Configura las etiquetas rápidas (las usadas recientemente). Las etiquetas
visibles del árbol de **TODAS LAS ETIQUETAS** se configuran para cada ámbito de
la biblioteca en la pestaña [Biblioteca](#77-biblioteca).

### 7.3. Regiones

Configuración para la detección de rostros, mascotas, cuerpos u objetos:

* **Etiquetas de [Tipo de Región]**: Etiquetas asignadas por defecto al detectar una región (por ejemplo, `Person` para rostros).
* **Motor de detección**: Librería utilizada para procesar la imagen. MediaPipe se prefiere para rostros cuando está disponible; las regiones detectadas automáticamente (rostros, mascotas y cuerpos) con menos de 126 píxeles de ancho o alto se descartan para reducir falsos positivos. También puedes cambiar el motor aquí.
* **Color del cuadro**: Color del marco con el que se resaltan las regiones detectadas.
* **Historial de nombres**: Número de nombres recientes guardados en el autocompletado.
* **Usar último nombre por defecto**: Rellena el cuadro de nombre automáticamente con la última etiqueta utilizada.
* **Restablecer a 'Rostro' tras asignar**: Vuelve al modo predeterminado de selección de rostros tras haber añadido manualmente otro tipo de región (mascota, objeto, etc.).
* **Margen de las miniaturas de región**: Espacio añadido alrededor de cada región en las miniaturas de la pestaña Regiones, como porcentaje del tamaño de la región (0 % por defecto). Al cambiarlo se vuelven a crear las miniaturas de las regiones.
* **Descargar modelo**: Botón para descargar los modelos de IA necesarios para MediaPipe.

### 7.4. Miniaturas

* **Tiempo de refresco (ms)**: Pausa de espera antes de redibujar las miniaturas al cambiar la escala.
* **Color de fondo de la cuadrícula**: Color del tapiz sobre el que se muestran las miniaturas.
* **Color de texto**: Colores personalizados para los nombres de archivo, etiquetas e indicadores de puntuación.
* **Tamaño de letra**: Tamaño de la tipografía del texto bajo las miniaturas.
* **Líneas de texto**: Ajusta cuántas líneas de texto se permiten para mostrar el nombre del archivo y las etiquetas.
* **Estilo de globos informativos**: Personalización del fondo y color de texto de los mensajes flotantes (*tooltips*).
* **Elementos visibles**: Casillas para activar u ocultar la valoración, el nombre o las etiquetas bajo cada miniatura.

### 7.5. Visor de imágenes

* **Velocidad del zoom con la rueda**: Sensibilidad del desplazamiento con el ratón al hacer zoom.
* **Ajustar ventana al hacer zoom**: Redimensiona la ventana de la aplicación de forma automática para amoldarse a la escala de la imagen.
* **Posición de la tira de miniaturas**: Define la ubicación por defecto del panel flotante de miniaturas (Inferior, Izquierda, Superior o Derecha).

### 7.6. Duplicados

* **Algoritmo de análisis**: Permite elegir entre **Histograma + Hashes** o **ResNet (Basado en IA)**. *(ResNet requiere librerías adicionales de IA)*.
* **Umbral de similitud por Hash**: Ajusta la tolerancia del análisis de duplicados (del 50% al 100%). Cuanto más alto sea el porcentaje, más idénticas deberán ser las imágenes.
* **Similitud mediante IA**: Activa la comparación visual basada en modelos de IA (MediaPipe/FAISS).
* **Umbral de similitud IA**: Tolerancia del modelo de inteligencia artificial (del 70% al 100%).
* **Confirmar borrado**: Pide confirmación antes de enviar un archivo duplicado a la papelera.
* **Deducir parejas ignoradas**: Si se conservan A-B y B-C, ignora también A-C salvo que sea más parecida que ellas o un duplicado exacto (activado por defecto).
* **Enviar a la papelera por defecto**: Define si la tecla `Supr` mueve las fotos a la papelera o las elimina definitivamente del disco duro.

Las carpetas que usa **Detectar en todo** son las de la biblioteca (ver [Biblioteca](#77-biblioteca)).

### 7.7. Biblioteca

La biblioteca es el conjunto de carpetas que usan la detección de duplicados (**Detectar en todo**), la detección de regiones por lotes, el navegador de regiones (con **Solo en las imágenes mostradas** desmarcada) y la búsqueda de imágenes similares. Un **ámbito de la biblioteca** la limita a una parte de tus imágenes, por ejemplo un viaje o el archivo familiar, y puede mostrar otras etiquetas en el editor de etiquetas. Todos los ámbitos comparten las cachés, así que cambiar de ámbito no vuelve a calcular nada.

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

## 8. Atajos de teclado

Puedes consultar y editar los atajos de teclado de la aplicación desde el menú principal (`Menú > Configurar atajos de teclado...`).

Los atajos están divididos en dos categorías: **Globales** (afectan a la ventana principal) y **Visor** (afectan al visor de imágenes).

### 8.1. Personalizar atajos

1. Haz doble clic sobre la acción que desees modificar.
2. Pulsa la nueva combinación de teclas en tu teclado.
3. Si la combinación entra en conflicto con otra función, se mostrará un aviso que te permitirá reasignarla o cancelar.

## 9. Uso desde la línea de comandos

Bagheera Image Viewer se puede iniciar directamente desde la consola pasando parámetros de ruta o búsqueda:

```bash
bagheeraview [file:/ruta_al_archivo | file:/directorio | search:/consulta]
bagheeraview --x11 [file:/ruta_al_archivo | file:/directorio | search:/consulta] # Fuerza el servidor X11 (necesario para guardar diseños)
bagheeraview --resolution 1920x1080 [file:/ruta_al_archivo | file:/directorio | search:/consulta] # Establece una resolución de ventana fija
bagheeraview --library NOMBRE [...]   # Empieza en un ámbito de la biblioteca
bagheeraview --config-dir RUTA [...]  # Usa otra carpeta de configuración
bagheeraview --data-dir RUTA [...]    # Usa otra carpeta de datos
```

* **`--library NOMBRE`** (o `--library=NOMBRE`): Empieza en un ámbito de la biblioteca (ver [Biblioteca](#77-biblioteca)). El nombre tiene que coincidir exactamente o, si no hay ninguno así, sin distinguir mayúsculas; un nombre vacío es la biblioteca completa. Solo vale para esa ejecución: el ámbito activo guardado no cambia salvo que se elija otro durante la sesión. Con un nombre desconocido termina mostrando los ámbitos disponibles.
* **`--config-dir RUTA`** y **`--data-dir RUTA`**: Eligen la carpeta de la configuración y la de las cachés y los datos (miniaturas, huellas, regiones, información de etiquetas...), para tener configuraciones separadas, por ejemplo una con una biblioteca más pequeña. Las variables de entorno `BAGHEERA_CONFIG_DIR` y `BAGHEERA_DATA_DIR` hacen lo mismo; las opciones las establecen, así que las herramientas de alias de Bagheera Search usan las mismas carpetas. Los modelos de detección descargados se quedan en la carpeta de datos por defecto y los comparten todas las configuraciones.

Por defecto la configuración se guarda en `$XDG_CONFIG_HOME/iserantes/bagheeraview` (`~/.config/iserantes/bagheeraview`) y los datos en `$XDG_DATA_HOME/iserantes/bagheeraview` (`~/.local/share/iserantes/bagheeraview`). Si `XDG_DATA_HOME` apunta a otro sitio, se sigue usando una carpeta `~/.local/share/iserantes/bagheeraview` existente hasta que exista la de `XDG_DATA_HOME`.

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
usarlo, elige el motor de búsqueda de archivos «Baloo» en Ajustes > Escáner.
Ejecuta `baloosearch` en su propio proceso, pero no admite la sintaxis de
consultas de Bagheera (cláusulas `HAVING`, alias de personas).
