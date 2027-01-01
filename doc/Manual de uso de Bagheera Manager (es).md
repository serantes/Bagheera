# Manual de uso de Bagheera Manager

## 1. Introducción

**Bagheera Manager** muestra las personas, grupos y álbumes que aparecen en los
metadatos de tus archivos (los autores de los libros, los compositores de la
música…), y tus etiquetas. Con él puedes:

* Ver quién aparece en tus archivos, en cuántos y cuáles son.
* Unir las formas de escribir a una misma persona, como *H. G. Wells* y
  *Wells, H. G.*
* Dar a un nombre otros nombres (alias), un tipo, una ficha y enlaces.
* Vincular una persona con su etiqueta, para encontrar juntos sus libros y sus
  fotos.

**Bagheera Search** aprovecha lo que haces aquí: `author:"Julio Verne"`
encuentra los libros de *Jules Verne* en cuanto el primer nombre es un alias del
segundo.

**Tus archivos no se modifican.** Bagheera guarda aparte los alias, los vínculos
y las fichas. La única excepción es renombrar una etiqueta, que escribe la
etiqueta nueva en los archivos.

Los nombres salen del índice de **Baloo**, así que un archivo solo aparece
cuando **Baloo** lo ha indexado y tiene metadatos.

---

## 2. Cómo abrir Bagheera Manager

Abre **Gestor Bagheera** desde el menú de aplicaciones, o desde la línea de
órdenes:

```bash
bagheeramanager [--config-dir DIR] [--data-dir DIR] [--no-read] [--tag ETIQUETA]
```

* `--config-dir DIR`: la carpeta de configuración de Bagheera, cuando Bagheera
  Image Viewer usa otra (su propia opción `--config-dir`).
* `--data-dir DIR`: la carpeta de datos de Bagheera, donde se guardan los
  nombres, los alias y las fichas, cuando Bagheera Image Viewer usa otra.
* `--no-read`: no lee los nombres de los archivos al iniciar.
* `--tag ETIQUETA`: muestra la persona vinculada a esta etiqueta o, si no hay
  ninguna, la etiqueta. La usa el menú de una etiqueta en Bagheera Image Viewer
  y Bagheera Tags.
* `--version`: muestra la versión y termina.

Mientras arranca, una ventana de inicio muestra lo que se está haciendo, y sigue
hasta que la ventana se ve con todos sus datos. La primera vez se leen los
nombres de todo el índice, lo que puede tardar varios segundos en una biblioteca
grande. El resultado se guarda, y las siguientes veces solo se vuelve a leer el
índice si ha cambiado. Para leerlo en cualquier momento, pulsa **F5** o elige
**Archivo > Volver a leer los nombres de los archivos**; mientras tanto puedes
usar la ventana.

**Ayuda > Manual de Bagheera Manager** (**F1**) abre este manual en el idioma de
la aplicación, y **Ayuda > Acerca de Bagheera Manager** muestra su versión. Las
secciones del manual están en un árbol a la izquierda, y el campo de arriba
busca en su texto, aunque lo escribas sin acentos: **Intro** o **F3** va a la
siguiente coincidencia y **Mayús+F3**, a la anterior.

---

## 3. La ventana

![Bagheera Manager - Pestaña Personas](BagheeraManager%20-%20persons%20(es).png)

A la izquierda están los nombres, en cinco pestañas. A la derecha, lo que se sabe
del nombre seleccionado: su **Información** y sus **Archivos**.

En la captura, *Jules Verne* es el autor de 34 archivos, y otros 4 tienen la
etiqueta `People/Writers/Jules Verne`, que está vinculada a él: 38 en total.

### 3.1. Las pestañas

| Pestaña | Qué muestra | Columnas |
| --- | --- | --- |
| **Personas** | Todas las personas, hagan lo que hagan, con sus etiquetas vinculadas | Como autor, Como músico, Etiquetados, Total de archivos |
| **Autores** | Los autores | Una por cada clase de archivo (audio, documentos, vídeos…), Archivos |
| **Músicos** | Artistas, compositores, letristas, directores… | Una por cada propiedad encontrada, Archivos |
| **Álbumes** | Los álbumes | Artista del álbum, Año, Pistas |
| **Etiquetas** | El árbol de etiquetas (ver [Pestaña Etiquetas](#8-pestaña-etiquetas)) | |

* Una persona es la misma en todas las pestañas: un alias añadido en **Autores**
  vale también en **Músicos** y en **Personas**.
* En **Total de archivos**, cada archivo se cuenta una sola vez, aunque la persona
  sea su autora y además tenga su etiqueta.
* Dos álbumes con el mismo título y distinto artista son dos álbumes. Si no hay
  artista, los distingue la carpeta de sus archivos, y su nombre aparece
  atenuado en lugar del artista.
* Haz clic en el título de una columna para ordenar por ella. Haz clic derecho
  en los títulos para mostrar u ocultar columnas.

### 3.2. Los nombres que hay debajo de un nombre

Despliega un nombre para ver sus otros nombres:

* **↪ en cursiva atenuada**: un alias, o un nombre tomado de Wikidata.
* **Letra normal, con un número**: otra forma de escribirlo encontrada en los
  archivos.
* **Una ruta como `People/Writers/Jules Verne`**: una etiqueta vinculada.

**★** marca el nombre real. Un nombre subrayado tiene ficha. **💡** marca un
nombre que quizá sea el mismo que otro (ver [Unir nombres](#5-unir-nombres)).

### 3.3. Encontrar un nombre

* **Filtrar…** muestra los nombres que contienen el texto. Busca en todos los
  nombres de cada persona y no distingue mayúsculas ni acentos.
* **La lista de tipos**, en **Personas**, elige qué se muestra. Al principio es
  **Todos**. **Personas y sin tipo** deja fuera los grupos y las organizaciones,
  y **Etiquetas de personas sin vincular** muestra etiquetas en lugar de nombres
  (ver [Personas y etiquetas](#7-personas-y-etiquetas)).
* **💡** muestra solo los nombres que quizá sean el mismo que otro.

---

## 4. Información y archivos

### 4.1. Pestaña Información

Empieza con un resumen: el nombre, el nombre real si es otro, el tipo, dónde
aparece, sus etiquetas vinculadas y sus enlaces a Wikipedia, Wikidata y otros
sitios. Debajo están:

* **Alias**: los otros nombres, separados por punto y coma.
* **Nombre real**: cuál de los nombres es el real.
* **La ficha**: un texto libre en Markdown, con lo que quieras escribir.

Los botones de arriba son los de la información de las etiquetas en Bagheera
Image Viewer:

* **Nuevo**: vacía la ficha, o la empieza a partir de una plantilla.
* **Guardar** (Ctrl+S): guarda la ficha, los alias y el nombre real. Su menú
  guarda el texto como plantilla.
* **Borrar**: borra la ficha. Su menú borra plantillas.
* **Buscar**: usa la ficha de una etiqueta que ya la tiene.
* **Editar** (el lápiz): cambia entre leer la ficha y escribirla.
* **Buscar en la web**: busca el nombre en la web; su menú elige el buscador y
  cuál de los nombres se busca.
* **Wikipedia**: busca en Wikipedia y copia el resumen de un artículo en la
  ficha. Su flecha abre una lista con tus plugins, programas propios que buscan el
  nombre en otros sitios: el
  [manual de Bagheera Image Viewer](Manual%20de%20uso%20de%20Bagheera%20Image%20Viewer%20(es).md#plugins-de-la-información-de-la-etiqueta)
  explica cómo hacerlos.

Si seleccionas otro nombre o cambias los nombres sin guardar, Bagheera Manager
pregunta qué hacer con los cambios de la ficha.

### 4.2. Pestaña Archivos

![Bagheera Manager - Pestaña Archivos](BagheeraManager%20-%20files%20(es).png)

Muestra los archivos del nombre seleccionado **según la pestaña de la
izquierda**. En la captura, **Músicos** muestra los 27 archivos compuestos por
*Richard Wagner*. El libro que escribió está en **Autores**, y **Personas** los
muestra todos.

* La búsqueda empieza al abrir esta pestaña. La línea de arriba es la consulta,
  que puedes copiar para usarla en Bagheera Search.
* **Abrir en Bagheera Search** abre la misma búsqueda en la ventana de Bagheera
  Search, donde puedes añadir más condiciones. La flecha del botón tiene además
  **Abrir en Bagheera View**, que la abre en Bagheera Image Viewer: solo se
  muestran las imágenes.
* Haz doble clic en un archivo para abrirlo.
* El menú contextual tiene **Abrir**, **Abrir la carpeta contenedora**,
  **Información de Baloo…** (lo que el índice sabe del archivo, con un botón para
  volver a indexarlo) y **Copiar ruta**.
* Muestra 5000 archivos como máximo; el título de la pestaña es entonces
  **Archivos (5000+)**. **Abrir** abre los 20 primeros archivos seleccionados.

Selecciona varios nombres, con Ctrl o Mayús, para ver los archivos de cualquiera
de ellos. Con más de 200 nombres, la búsqueda empieza al pulsar **Buscar sus
archivos**.

---

## 5. Unir nombres

Los archivos vienen de muchos sitios, y la misma persona puede estar escrita de
varias formas. Los nombres que solo se diferencian en mayúsculas, acentos o
letras como *ł* y *l* ya son uno solo. Los demás los unes tú.

![Bagheera Manager - Nombres que quizá sean el mismo](BagheeraManager%20-%20suggestions%20(es).png)

1. Pulsa **💡** para ver solo los nombres que quizá sean el mismo que otro:
   invertidos (*Wells, H. G.*), o con iniciales y sin ellas. Pasa el ratón por
   encima de un nombre para ver a cuál se parece.
2. Selecciona los nombres con Ctrl+clic.
3. Pulsa **Unir como la misma entidad…**, a la derecha o en el menú contextual.
4. Elige el nombre que se conserva. Los demás pasan a ser alias suyos.

![Bagheera Manager - Elegir el nombre](BagheeraManager%20-%20join%20(es).png)

Las sugerencias son solo sugerencias: no se une nada sin ti. También puedes unir
nombres que no se sugieren, por ejemplo un seudónimo.

Para unir un solo nombre con otro, usa **Es alias de…** en su menú contextual y
elige el otro en la lista.

Los álbumes no se pueden unir.

---

## 6. Otras acciones sobre un nombre

Haz clic derecho en un nombre:

* **Añadir alias…**: añade otro nombre.
* **Tipo**: persona, grupo, organización o sin tipo. La lista de tipos de
  **Personas** filtra por él.
* **Vincular etiqueta…** y **Desvincular etiqueta**: ver
  [Personas y etiquetas](#7-personas-y-etiquetas).
* **Partir créditos…**: ver más abajo.
* **Identificar en Wikidata…**: ver más abajo.
* **Olvidar alias y vínculos…**: borra todo lo que Bagheera guarda de ese nombre,
  después de preguntar. Los nombres encontrados en los archivos vuelven a
  aparecer por separado. Las etiquetas vinculadas conservan sus alias, salvo los
  tomados de Wikidata.

En el menú de un alias o de otra forma de escribirlo, debajo de un nombre, están
además:

* **Usar como nombre**: pasa a ser el nombre principal, y el anterior un alias.
* **Marcar como nombre real**: lo marca con **★**.
* **Quitar alias**: solo para los alias que has añadido tú.

Estos cambios se guardan al momento y se pueden deshacer con **Ctrl+Z** (ver
[Deshacer, exportar e importar](#9-deshacer-exportar-e-importar)).

### 6.1. Partir créditos

Un mismo valor puede acreditar a varias personas. Bagheera Manager lo parte solo
en los casos habituales:

* **Autores**: por ` & ` y `;`. *Jacob Grimm & Wilhelm Grimm* son dos personas.
* **Músicos**: por `;`, *feat.*, *ft.* y *featuring*. El ` & ` no se parte, porque
  suele formar parte del nombre de un grupo.

Cuando el resultado no es correcto, usa **Partir créditos…**: elige el valor,
escribe los nombres separados por punto y coma y acepta. **Ignorar** hace que el
valor no acredite a nadie, como ya pasa con *Varios artistas*, y
**Predeterminado** vuelve a la partición automática. El valor no cambia en los
archivos.

Los archivos del valor se suman a los nombres en que se parte; los que no
existían aparecen en las listas. El nombre original, cuando ya no lo usa ningún
archivo, desaparece, aunque le hubieras puesto un tipo. Si tiene alias,
etiquetas, ficha o datos de Wikidata se conserva, sin archivos, y la barra de
estado lo indica.

Olvidar uno de esos nombres no deshace la partición. Para deshacerla más tarde,
abre **Partir créditos…** desde cualquiera de ellos, elige el valor y pulsa
**Predeterminado**.

Los valores ignorados no están en ninguna lista: **Editar > Valores ignorados…**
los muestra, también los que se ignoran automáticamente, para cambiar cómo se
parten.

### 6.2. Identificar un nombre en Wikidata

![Bagheera Manager - Identificar en Wikidata](BagheeraManager%20-%20wikidata%20(es).png)

**Identificar en Wikidata…** busca el nombre en
[Wikidata](https://www.wikidata.org) y muestra lo que encuentra. Elige el
correcto, con la ayuda de su descripción o de **Abrir en el navegador**, y
acepta. Bagheera añade al nombre:

* Sus otros nombres, que Bagheera Search también usa. Son además alias de sus
  etiquetas vinculadas.
* Su tipo, si no tenía, y una descripción breve.
* Sus enlaces: Wikipedia, Wikidata y otros sitios.

Tus alias y tu ficha no cambian.

**Privacidad:** necesita conexión a Internet. El nombre se envía a Wikidata en
cuanto se abre el diálogo, y después el elemento que elijas. No se envía nada
sobre tus archivos.

### 6.3. Comprobar los nombres

Los alias, las particiones y los nombres de Wikidata pueden contradecirse, y
entonces los archivos se acreditan al nombre equivocado, o a dos. Bagheera Manager
los comprueba después de cada cambio. Cuando encuentra algo, aparece en la barra
de estado un botón como **3 problemas**, que abre la misma lista que **Editar >
Comprobar nombres…**.

Los problemas más graves van primero. Algunos de ellos:

* **El mismo nombre en varias entidades**: dos personas tienen el mismo alias, o
  Wikidata dio a una un nombre de la otra. Los archivos se cuentan en las dos.
* **Identificados como el mismo elemento de Wikidata**: son el mismo, o uno está
  mal identificado.
* **Nombres que se parten o se ignoran**: un alias, o un nombre antiguo, igual a
  un valor que ahora acredita a otros nombres. No encuentra archivos.
* **Particiones en nombres que también se parten**, y **en nombres sin relación**.
* **Nombres con una letra distinta**: un nombre escrito en una partición es casi
  igual que otro. Puede ser una errata.
* **Nombres dudosos de Wikidata**: archivos con un nombre de una sola palabra,
  como *Asimov*, que se acreditan solo porque Wikidata da ese nombre.
* Vínculos con etiquetas que ya no existen, fichas que faltan o que nadie usa, y
  registros dañados.

Selecciona un problema para leer qué significa:

* **Mostrar** selecciona el nombre en la ventana.
* **Corregir** muestra las soluciones posibles: unir los nombres, quitar un alias,
  desvincular una etiqueta, cambiar una partición… No se cambia nada hasta que
  eliges una, y se puede deshacer como las demás acciones. Se pueden corregir a la
  vez varios problemas del mismo tipo. De los registros dañados y las fichas de
  nadie solo se avisa.
* **Descartar** oculta un problema que está bien como está. **Mostrar los
  descartados** lo recupera.

Los problemas marcados como información son inofensivos y no se cuentan en la
barra de estado. La comprobación no envía nada a Wikidata, así que no puede saber
si el elemento que elegiste es el correcto.

---

## 7. Personas y etiquetas

Muchas personas solo aparecen en etiquetas: la familia y los amigos de tus fotos.
Otras aparecen en los dos sitios, como un escritor cuyo retrato has etiquetado.
Cuando una etiqueta está **vinculada** a una persona:

* Al buscar a la persona con `person:` en Bagheera Search se encuentran también
  los archivos con la etiqueta.
* Las dos comparten la ficha.
* Las dos tienen los mismos alias y el mismo nombre real (ver
  [Alias compartidos](#74-alias-compartidos)).

### 7.1. Vincular una etiqueta

* Desde la persona: **Vincular etiqueta…** en el menú contextual.
* Desde la etiqueta, en la pestaña **Etiquetas**: **Vincular a persona…**.

Si la etiqueta y la persona tienen fichas distintas, eliges cuál se conserva, o
unes las dos.

### 7.2. Crear personas desde etiquetas

![Bagheera Manager - Crear personas desde etiquetas](BagheeraManager%20-%20create%20persons%20(es).png)

Para crear muchas a la vez, elige **Etiquetas de personas sin vincular** en la
lista de tipos de **Personas**, selecciona las etiquetas y pulsa **Crear personas
para las etiquetas…**. O bien, en la pestaña **Etiquetas**, haz clic derecho en
una etiqueta como `People/Family` y elige **Crear personas para las
subetiquetas…**.

El diálogo dice qué se hará con cada etiqueta:

* **Persona nueva**: todavía nadie tiene ese nombre.
* **Vincular a…**: ya hay alguien que se llama así, y la etiqueta se vincula a esa
  persona.
* **Varias personas se llaman…**: no se puede marcar. Vincula esa etiqueta a mano.

Desmarca las que no quieras y pulsa **Crear**.

Las etiquetas de personas son las que están dentro de las **Etiquetas de persona**
de la configuración de Bagheera Image Viewer (pestaña **Regiones**), y dentro de
las habituales, como `People` o `Person`. Solo el último nivel es una persona: en
`People/Family/Ana`, lo es *Ana*.

### 7.3. Crear una persona a mano

**Editar > Nueva persona…** (Ctrl+N), o el botón con una persona y un `+`, crea
una persona que todavía no está en ningún archivo.

No se puede distinguir a dos personas diferentes con el mismo nombre: si el nombre
ya existe, Bagheera Manager ofrece mostrar a esa persona.

### 7.4. Alias compartidos

Mientras una etiqueta no está vinculada a nadie, sus alias son solo suyos. Al
vincularla se juntan con los de la persona, y desde entonces lo que añades o quitas
en una cambia también en la otra, en cualquier aplicación de Bagheera:

* Si cada una tenía un nombre real distinto, queda el de la persona.
* Si la persona se llama de otra forma que la etiqueta, su nombre pasa a ser un alias
  de la etiqueta. Puedes quitarlo de ella sin que la persona cambie de nombre.
* Los nombres con `/`, `,` o `;` se quedan solo en la persona: una etiqueta no puede
  tenerlos como alias.
* Los nombres tomados de Wikidata también son alias de la etiqueta. Si vuelves a
  identificar a la persona, cambian en las dos. Si quitas uno de la etiqueta, la
  persona también lo pierde.
* Al desvincularlas, cada una conserva los alias que compartían y vuelve a gestionar
  los suyos. Los de Wikidata se quedan solo en la persona.
* Una etiqueta vinculada a varias personas no comparte sus alias, para no mezclar los
  nombres de unas con los de otras.

---

## 8. Pestaña Etiquetas

Es el árbol de etiquetas de Bagheera Image Viewer y de Bagheera Tags, sin
casillas: selecciona una etiqueta para ver su información y sus archivos.

Haz clic derecho en una etiqueta para:

* **Renombrar etiqueta en todos los archivos**: escribe el nombre nuevo en
  **todos los archivos** que tienen la etiqueta.
* **Convertir en alias de…**: une la etiqueta con otra, cuyo nombre se escribe en
  los archivos, y conserva el nombre antiguo como alias.
* **Añadir alias…** y **Marcar como nombre real**: no cambian los archivos.
* **Editar la información de la etiqueta**: abre su ficha en la pestaña
  **Información**.
* **Crear persona desde la etiqueta**, **Crear personas para las subetiquetas…** y
  **Vincular a persona…**: ver [Personas y etiquetas](#7-personas-y-etiquetas).
* **Desvincular de…** y **Mostrar…**, cuando está vinculada a alguien.

**Renombrar cambia tus archivos, y Deshacer no lo deshace.** Además de las dos
primeras acciones, también renombra **Usar como nombre de la etiqueta…**, en el
menú de un alias.

El [manual de Bagheera Tags](Manual%20de%20uso%20de%20Bagheera%20Tags%20(es).md#36-alias)
explica los alias de las etiquetas.

---

## 9. Deshacer, exportar e importar

* **Editar > Deshacer** (Ctrl+Z) y **Rehacer** (Ctrl+Mayús+Z) actúan sobre los
  cambios hechos en los nombres desde que se abrió la ventana.
* **Esto no se puede deshacer**, y además vacía la lista de cambios por deshacer:
  guardar una ficha, renombrar una etiqueta, y unir, vincular u olvidar nombres
  cuando eso afecta a sus fichas. La lista también se vacía cuando otra
  aplicación de Bagheera cambia los nombres.
* Deshacer solo devuelve a su estado los nombres a los que afectó el cambio. Si otra
  ventana los ha cambiado después, Bagheera Manager avisa y los deja como están.
* **Archivo > Exportar nombres…** escribe los nombres, alias, vínculos y créditos
  partidos en un archivo JSON, como copia de seguridad o para llevarlos a otro
  ordenador. **Las fichas no se incluyen.**
* **Archivo > Importar nombres…** añade a los tuyos los nombres de uno de esos
  archivos. Un nombre que viene de la misma exportación se sustituye, pero conserva
  su ficha y los alias de sus etiquetas.

### Copias de seguridad

**Archivo > Hacer copia de seguridad…** guarda en un archivo `.tar.gz` todo lo que se
perdería porque no se recupera leyendo los archivos de nuevo:

* los nombres, con sus alias, vínculos, créditos partidos y datos de Wikidata;
* los alias, nombres reales y fichas de las etiquetas, y las plantillas de las fichas;
* los problemas descartados en **Comprobar nombres**;
* de Bagheera Image Viewer: marcadores, disposiciones, historial, parejas ignoradas
  de duplicados y las caras de referencia con las que reconoce a las personas;
* la configuración de las aplicaciones;
* los plugins de las fichas, con los demás archivos de su carpeta.

No se incluye lo que ya sabe Baloo (los archivos, sus etiquetas y sus metadatos), ni
las miniaturas, los hashes y las demás cachés.

Dentro hay archivos de texto: listas en JSON y cada ficha en su propio archivo
Markdown. Se pueden leer y modificar: extraiga el archivo, edite lo que quiera y vuelva
a comprimir la carpeta con `tar czf backup.tar.gz bagheera-backup`. Su `README.txt`
explica qué hay en cada archivo. También contiene la configuración y las rutas de sus
imágenes: téngalo en cuenta antes de dárselo a alguien.

**Archivo > Restaurar copia de seguridad…** pregunta qué se restaura:

* Lo que hay en la copia reemplaza a lo que hay ahora. Lo añadido después se conserva,
  salvo que marque **Eliminar lo que no está en la copia**.
* Antes se hace otra copia de lo que hay ahora, en
  `~/.local/share/iserantes/bagheera/backups`: la restauración no se puede anular con
  **Deshacer**, pero esa copia sí se puede restaurar. Estos archivos nunca se borran solos.
* Los plugins son programas, así que solo se restauran si los marca.
* **Cierre primero las demás aplicaciones de Bagheera.** Al cerrarse reemplazan la
  configuración y el historial.

Al terminar, un registro dice qué se ha hecho con cada elemento y, si algo no se ha
podido restaurar, por qué. También se guarda junto a esa copia. Además de lo **no
restaurado**, muestra lo **restaurado que no está en los archivos indexados por Baloo**:
nombres, etiquetas o créditos partidos que ahora no tiene ningún archivo. Quedan
guardados, y se vuelven a usar si los archivos vuelven. Una pareja ignorada solo se restaura
si sus dos imágenes están en el mismo sitio y tienen el mismo tamaño; la siguiente
búsqueda de duplicados lee esas imágenes una vez.

---

## 10. Buscar los nombres en Bagheera Search

```bash
# Por cualquiera de los nombres de la persona.
bagheerasearch 'author:"Julio Verne"'

# En cualquier propiedad de música: artista, compositor, director…
bagheerasearch 'musician:"Richard Wagner"'

# Como autor, como músico o en las etiquetas vinculadas.
bagheerasearch 'person:"Jules Verne"'

# El nombre tal como está escrito, sin sus alias.
bagheerasearch --no-aliases 'author:"Julio Verne"'
```

Funcionan igual en la ventana de Bagheera Search y en KRunner.

---

## 11. Configuración

Bagheera Manager no tiene opciones propias:

* **Idioma**: el elegido en Bagheera Image Viewer, o el del sistema. La variable de
  entorno `BAGHEERA_LANG` elige otro (`en`, `es` o `gl`).
* **Ventana**: su tamaño y sus columnas se guardan en
  `~/.config/iserantes/bagheera/bagheeramanagerrc`, o en
  `bagheeramanagerrc` dentro de la carpeta de `--config-dir` si se indica.

---

## 12. Atajos de teclado

| Tecla | Acción |
| --- | --- |
| F1 | Abre este manual. |
| F5 | Vuelve a leer los nombres de los archivos. |
| Ctrl+N | Crea una persona. |
| Ctrl+S | Guarda la ficha, los alias y el nombre real. |
| Ctrl+Z | Deshace el último cambio de los nombres. |
| Ctrl+Mayús+Z | Lo rehace. |
| Ctrl+Q | Sale. |
| Ctrl+clic, Mayús+clic | Selecciona varios nombres. |

---

## 13. Solución de problemas

### No hay nombres, o falta alguno

Los nombres salen del índice de **Baloo**. Comprueba que **Baloo** está activado y
ha terminado de indexar (`balooctl6 status`), y pulsa **F5**. Si falta un archivo,
comprueba que sus metadatos tienen el nombre: **Información de Baloo…** muestra lo
que el índice sabe de él.

Si un nombre falta solo en **Personas**, comprueba que en la lista de tipos está
elegido **Todos**.

### La pestaña Archivos muestra menos archivos que el número del nombre

**Baloo** 6.32 y posteriores no encuentran una frase en una propiedad con varios
valores, como los artistas de un dúo. Esos archivos se cuentan, pero la búsqueda
no los encuentra. El
[manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(es).md#no-se-encuentra-una-frase-en-una-propiedad-con-varios-valores)
explica cómo buscarlos.

Los archivos modificados después de leer los nombres también causan diferencias:
pulsa **F5**.

### No se pudo leer Wikidata

Comprueba la conexión a Internet e inténtalo de nuevo. Todo lo demás funciona sin
ella.
