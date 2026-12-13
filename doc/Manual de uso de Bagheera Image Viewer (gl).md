# Manual de usuario de Bagheera Image Viewer

## 1. Introdución

Benvido a Bagheera Image Viewer! Esta aplicación está deseñada para axudarche a explorar, organizar e xestionar a túa colección de imaxes de forma áxil e eficiente, e destaca pola súa integración nativa con Baloo (o servizo de indexación de ficheiros de KDE). Bagheera ofrece unha grella de miniaturas virtualizada, filtros avanzados, detección de duplicados e un completo visor de imaxes integrado.

### Características principais:

* **Grella de miniaturas**: Navega por grandes coleccións de imaxes cunha vista fluída e de alto rendemento.
* **Filtros avanzados**: Filtra as imaxes por nome de ficheiro, extensión e etiquetas (incluídas as estruturas xerárquicas).
* **Integración con Baloo**: Aproveita a indexación de Baloo para xestionar etiquetas e metadatos ao momento.
* **Detección de duplicados**: Localiza e xestiona imaxes repetidas con distintos algoritmos de comparación.
* **Deseños de interface personalizados**: Garda e recupera a disposición das túas xanelas e paneis.
* **Visor de imaxes avanzado**: Contorno dedicado con ferramentas de navegación, zoom, presentación de diapositivas e edición básica de imaxes.
* **Detección de rexións**: Identifica e etiqueta automaticamente rostros e mascotas. Tamén permite engadir rexións personalizadas de forma manual (corpos, obxectos, puntos de interese, etc.).
* **Recoñecemento de persoas**: Recoñece as persoas das túas fotografías mediante vectores de recoñecemento facial (*embeddings*) e ofrece ferramentas sinxelas para etiquetar rostros.
* **Atallos de teclado**: Atallos completamente configurables para axilizar o teu fluxo de traballo.
* **Supervisión do sistema de ficheiros**: Actualiza a vista de miniaturas automaticamente cando se engaden, modifican ou eliminan ficheiros de forma externa.

## 2. Descrición xeral da interface principal

A xanela principal de Bagheera Image Viewer divídese nas seguintes áreas:

### 2.1. Barra de busca

Situada na parte superior, permíteche:

* **Facer buscas**: Introduce palabras clave, etiquetas (por exemplo, `tags=landscape`) ou sintaxe específica de Bagheera.
* **Navegar por rutas**: Escribe directamente a ruta dun cartafol para escanealo ou dun ficheiro para abrilo no visor.
* **Botón Explorar**: Abre o selector de ficheiros do sistema para escoller unha imaxe ou un directorio.

Ao introducir unha ruta ou imaxe na barra, seleccionala co botón Explorar ou
pasala como parámetro, a agrupación inicial é **Plana**. Despois podes escoller
outra agrupación. As buscas e os deseños non cambian por iso.

Co motor de busca Bagheera pódense empregar as cláusulas `HAVING` e
`SUBQUERY`, e os operadores `AND`, `AND NOT`, `OR`, `OR NOT` e `OR EXCLUSIVE`
entre subconsultas. Por exemplo:
`tags=album HAVING rating=5 SUBQUERY tags=cat OR SUBQUERY tags=dog --type image`.
Unha `SUBQUERY` baleira busca o contido dos cartafoles seleccionados; un
`HAVING` baleiro ignórase. Con subconsultas, `--type`, `--year`, `--month` e
`--day` filtran só os elementos atopados dentro deses cartafoles.
Consulta o [manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(gl).md)
para coñecer a sintaxe completa e a precedencia dos operadores. Estas
cláusulas requiren o motor Bagheera; o motor Baloo externo usa a súa propia
sintaxe de busca. A vista ordena os resultados pola súa conta, así que Baloo
só os ordena cando a busca leva `--sort`, `--limit` ou `--offset`: cun límite
ou un desprazamento, a súa orde decide que imaxes se amosan.

Mentres escribes, a barra de busca suxire o que pode vir a continuación: propiedades,
operadores de comparación, `AND`, `OR`, as cláusulas, tipos de ficheiro,
expresións de data como `MODIFICADO HOXE` e buscas anteriores. Escolle unha suxestión coas frechas e **Intro**, ou co rato; **Tabulador**
completa a palabra coa primeira. Se non hai ningunha seleccionada, **Intro** busca.
**Ctrl+Espazo** abre as suxestións e **Esc** péchaas. A consulta dun marcador tamén as
ten ao editalo. Co motor Baloo non se suxiren `HAVING`, `SUBQUERY`, as expresións de data nin as propiedades que
só ten Bagheera (`folder`, `resolution`, `person` e `musician`). O
[manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(gl).md#suxestións-ao-escribir)
explícaas.

Algunhas buscas non se poden escribir coa sintaxe de Baloo, pero si coas
cláusulas de Bagheera. Escríbeas na barra de busca tal como se amosan, sen
comiñas adicionais:

* **Excluír unha etiqueta**: Baloo non ten `NOT` (en `type:Image NOT tags:Work`
  buscaría a palabra "not" en vez de excluír ficheiros, así que Bagheera
  detén a busca e amosa o erro nunha xanela e na barra de estado). Usa
  `type:Image HAVING tags!=Work`, `type:Image HAVING NOT tags=Work` ou
  `SUBQUERY type:Image AND NOT SUBQUERY tags:Work`.
* **Unha etiqueta exacta**: buscar unha etiqueta tamén atopa as etiquetas
  máis longas que a conteñen. Baloo garda as palabras das etiquetas
  (`person`, `julia`, `roberts`), non as etiquetas enteiras, así que
  `tags="Person/Julia"` atopa tamén `Person/Julia Roberts`. Engade `HAVING tags="Person/Julia"` para quedar só con esa etiqueta.
* **Imaxes sen valoración ou sen etiquetas**: `type:Image HAVING rating=""`,
  `type:Image HAVING tags=""`.
* **Por nome de cartafol**: Baloo non mira os nomes dos cartafoles.
  `type:Image HAVING vacacións` conserva as imaxes cuxa ruta contén
  `vacacións`; `vacacións SUBQUERY type:Image` busca dentro dos cartafoles
  que coinciden con `vacacións`.
* **Comparar dúas propiedades ou usar a data de cambio**:
  `type:Image HAVING width>height`, `type:Image HAVING changed>=2024-01-01`
  (`changed` é o día do último cambio do ficheiro, o seu nome ou as súas
  etiquetas; Baloo non garda a data de creación).
* **Textos con espazos**: Baloo busca un texto entre comiñas dobres, ou coas
  súas palabras unidas por `_`, como unha frase (`usercomment:"perfect face"` ou
  `usercomment:perfect_face`), pero toma as comiñas simples como palabras
  soltas en calquera sitio. Bagheera envía tamén como frases os textos
  entre comiñas simples, cos dous motores de busca. A barra de busca non é
  unha shell: escribe `tags="Iori Io"` tal cal, sen as comiñas exteriores que
  precisa un terminal (`bagheerasearch tags='"Iori Io"'`). Quita as comiñas
  dunha palabra enteira entre comiñas, como fai a shell: para unha frase sen
  propiedade escribe `perfect_face`.
* **AND e OR**: Baloo vai de esquerda a dereita (`a OR b AND c` é
  `(a OR b) AND c`), mentres que `HAVING` dálle prioridade a `AND`. Escribe
  parénteses cando os mestures.

O [manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(gl).md#11-limitacións-de-baloo-e-como-superalas)
explica cada limitación de Baloo con máis exemplos.

### 2.2. Grella de miniaturas

O espazo central amosa as túas imaxes como miniaturas. Esta vista está virtualizada, o que permite manexar miles de ficheiros sen que se resinta a fluidez da aplicación.

* **Selección de elementos**: Fai clic nunha miniatura para seleccionala. Usa `Ctrl+Clic` para seleccionar varias imaxes ou `Maiús+Clic` para seleccionar un intervalo continuo.
* **Dobre clic**: Ao facer dobre clic nunha miniatura, ábrese a tamaño completo no visor dedicado.
* **Navegación por cartafoles**: Se estableces o valor de `Nivel máximo de escaneo` en `0` nos Axustes, a busca en modo **Plana** (*Flat*) amosará os subdirectorios inmediatos xunto ás imaxes do cartafol actual (sen escanear o contido interno deses subcartafoles). A opción de cartafol superior permite subir de nivel na árbore de directorios. Os elementos de tipo directorio non se ven afectados polos filtros de imaxe e ocúltanse cando se activa calquera modo de agrupación. Fai dobre clic ou preme `Intro` sobre un cartafol para abrilo dentro do mesmo fluxo de busca.
* **Miniaturas de ficheiros RAW**: Se o ficheiro RAW contén unha vista previa JPEG integrada, Bagheera úsaa para xerar a miniatura rapidamente antes de descodificar o ficheiro RAW completo.
* **Menú contextual**: Fai clic co botón dereito sobre unha miniatura ou sobre a cabeceira dun grupo para despregar un menú de accións rápidas (ver Sección 5).

### 2.3. Barra de estado

Situada no bordo inferior da xanela, informa sobre a actividade da aplicación:

* **Estado actual**: Amosa mensaxes informativas como "Listo", "Cargando...", "Feito" ou avisos de erro.
* **Barra de progreso**: Amosa a evolución das tarefas en segundo plano, como o escaneo de imaxes ou a busca de duplicados.
* **Indicador de supervisión de ficheiros**: Unha pequena icona de cartafol indica se o sistema está a vixiar activamente os cambios no disco.
* **Contador de elementos filtrados**: Amosa o número de imaxes visibles despois de aplicar os filtros de busca.

### 2.4. Barra de controis inferiores

Xunto á barra de estado atópanse os seguintes controis para xestionar a grella:

* **Cargar máis imaxes**: (Visible cando hai máis resultados) Carga o seguinte bloque de imaxes do escaneo en curso.
* **Cargar todas as imaxes**: (Visible cando hai máis resultados) Carga de forma continua todo o contido restante do escaneo.
* **Cancelar duplicados**: (Visible durante a análise de duplicados) Detén a busca de coincidencias.
* **Modo de vista (Despregable)**: Cambia a agrupación das miniaturas na grella:
  * **Plana**: Sen grupos; amosa todas as imaxes nunha lista continua.
  * **Separar por cartafol**: Agrupa as imaxes segundo o cartafol no que están gardadas.
  * **Separar por Día/Semana/Mes/Ano**: Agrupa as imaxes pola súa data de modificación.
  * **Separar por valoración**: Agrupa as imaxes segundo a súa puntuación en estrelas.
* **Ordenación (Despregable)**: Define o criterio de ordenación:
  * **Nome ↑ / Nome ↓**: Ordena alfabeticamente polo nome de ficheiro (ascendente ou descendente).
  * **Data ↑ / Data ↓**: Ordena pola data de modificación (das máis antigas ás máis recentes ou viceversa). Nas vistas agrupadas por data, **Data ↑** amosa os grupos en orde cronolóxica ascendente; o resto de opcións sitúa os grupos máis recentes ao principio.
* **Control de tamaño**: Cambia a escala visual das miniaturas.
* **Indicador de tamaño**: Amosa a dimensión actual das miniaturas en píxeles.

## 3. Paneis laterais (Docks)

A aplicación inclúe un panel lateral acoplable (oculto por defecto) que dá acceso a ferramentas avanzadas. Podes activar ou desactivar a súa visibilidade desde o menú principal ou mediante atallos de teclado.

As lapelas do panel lateral organízanse en: **Metadatos** (Etiquetas, Información), **Explorar** (Filtro, Marcadores, Historial), **Deseños** e **Mapas**. Os deseños pódense gardar e restaurar en X11 ou KDE Wayland. Os seus atallos de acceso directo son: `Ctrl+Shift+T` (Etiquetas), `Ctrl+Shift+I` (Información), `Ctrl+Shift+F` (Filtro), `Ctrl+Shift+B` (Marcadores), `Ctrl+Shift+H` (Historial), `Ctrl+Shift+L` (Deseños) e `Ctrl+Shift+M` (Mapas).

### 3.1. Lapela Metadatos

Contén as seccións **Etiquetas** e **Información**.

#### Etiquetas

Permite consultar e modificar as etiquetas asignadas ás imaxes seleccionadas.

![Bagheera Image Viewer - Lapela Etiquetas](BagheeraView%20-%20tags.png)

* **Resumo visual**: Na captura superior vese a lapela **Etiquetas** dentro do panel lateral de **Metadatos**. Despois de aplicar o filtro `tags=Travel AND tags=Xapón` na grella principal, seleccionáronse varias imaxes. Na árbore da dereita amósase a xerarquía de etiquetas (`Travel > Xapón > Kyoto`). As caixas marcadas indican etiquetas asignadas; cando unha etiqueta só está presente nalgunhas das imaxes seleccionadas, amósase en *texto en cursiva* (como *Fushimi Inari* ou *Kynkakuji*). Ao facer clic en "Aplicar cambios", gárdanse os cambios pendentes.

* **Árbore de etiquetas**: Estrutura xerárquica co catálogo de etiquetas.
  * **⭐ ETIQUETAS USADAS**: Amosa as etiquetas asociadas ás imaxes seleccionadas.
  * **📂 TÓDALAS ETIQUETAS**: Amosa as etiquetas indexadas por Baloo,
    filtrables mediante as expresións regulares de etiquetas visibles do
    ámbito activo da biblioteca (ver [Biblioteca](#77-biblioteca)). Se se
    oculta unha etiqueta pai, tamén se ocultan as súas descendentes. Ao cambiar
    de ámbito, a árbore actualízase ao momento.
* **Buscador de etiquetas**: Filtra as etiquetas dispoñibles na árbore.
* **Engadir etiqueta (`+`)**: Abre un cadro de diálogo para crear unha etiqueta nova. Podes crear estruturas xerárquicas coa barra inclinada (por exemplo, `Natureza/Animais`).
* **Actualizar etiquetas**: Recarga a lista de etiquetas desde a base de datos de Baloo.
* **Aplicar cambios**: Garda no ficheiro as modificacións de etiquetas feitas.
* **Ctrl+Clic nunha caixa**: Forza o cambio de estado dunha caixa, o que permite marcar ou desmarcar unha etiqueta aínda que os ficheiros seleccionados teñan estados mixtos.
* **Menú contextual de etiqueta**: Ao facer clic dereito sobre unha etiqueta da árbore ofrécense as seguintes opcións:
  * **Buscar por esta etiqueta**: Inicia unha busca filtrando por esa etiqueta.
  * **Engadir á busca con AND**: Engade a etiqueta á busca activa e esixe que se cumpra xunto cos criterios actuais.
  * **Engadir á busca con OR**: Engade a etiqueta á busca activa como alternativa opcional.
* **Códigos de formato e indicación visual**:
  * *Texto en cursiva*: Indica unha asignación parcial (a etiqueta non está presente en todos os ficheiros seleccionados).
  * Texto en azul: Indica que a etiqueta se modificou localmente pero os cambios aínda non se gardaron no ficheiro.
* **Alias de etiquetas**: Calquera etiqueta pode ter outros nomes: o alcume dunha persoa, o seu nome anterior ou artístico ou o seu nome noutro alfabeto, o nome oficial e o común dun lugar (Kinkaku-ji e Rokuon-ji), sinónimos... Os demais nomes son alias da etiqueta: gárdaos Bagheera e non se escriben nas imaxes.
  * Aparecen debaixo da súa etiqueta, tras **↪** e en cursiva atenuada. **★** marca o nome escollido como nome real, na etiqueta ou nun dos seus alias. Marcar un alias aplica a súa etiqueta.
  * A barra de busca atopa as etiquetas por calquera dos seus nomes, sen distinguir maiúsculas, acentos (*Kono* atopa *Kōno*) nin katakana de hiragana.
  * Menú dunha etiqueta: **Engadir alias...**, **Marcar como nome real** (se a etiqueta ten alias) e **Converter en alias de...**, que fusiona a etiqueta con outra e conserva o seu nome como alias. Menú dun alias: **Renomear alias...**, **Eliminar alias**, **Marcar como nome real** e **Usar como nome da etiqueta...**, que renomea a etiqueta ao alias e conserva o nome anterior como alias.
  * Ao renomear unha etiqueta ofrécese **Conservar o nome anterior como alias**. Renomear sobre unha etiqueta que xa existe fusiona as dúas; se ambas teñen información distinta, escóllese cal conservar ou xúntanse.
  * **Editar a información da etiqueta** amosa os alias, separados por punto e coma, e o nome real enriba do texto. As buscas na web e na Wikipedia poden usar calquera dos nomes.
  * Ao nomear unha cara, escribir un alias dá a súa etiqueta, e a lista ofrece *alias → nome*. A lapela **Rexións** e Bagheera Search tamén atopan as etiquetas polos seus alias.
  * Nas buscas, os alias dunha etiqueta valen tamén para as súas subetiquetas: se `Travel/Xapón` ten o alias `Nihon`, `tags=Nihon` atopa as imaxes coa etiqueta `Travel/Xapón/Kyoto`. Un alias substitúe un nome completo, non un nivel dunha ruta: `tags:"Travel/Nihon/Kyoto"` non as atopa.

#### Información

Permite consultar e editar os datos xerais das imaxes seleccionadas.

* **Valoración**: Asigna unha puntuación de 0 a 5 estrelas. Fai clic nas estrelas para cambiar o estado (Sen valoración -> Completa -> Media -> Sen valoración).
* **Comentario**: Campo de texto para engadir ou editar observacións.
* **Aplicar cambios**: Garda a valoración ou os comentarios modificados. O botón só se amosa cando hai cambios pendentes.

### 3.2. Lapela Explorar

Agrupa as lapelas **Filtro**, **Marcadores**, **Historial** e **Rexións**.

#### Filtro

Permite acoutar os resultados amosados na grella de miniaturas.

![Bagheera Image Viewer - Lapela Filtro](BagheeraView%20-%20filter.png)

* **Resumo visual**: A imaxe amosa a sección **Filtro** dentro do panel **Explorar**. Na parte superior pódense activar ou desactivar formatos concretos (`.jpg`, `.nef`, `.nrw`). Na lista inferior seleccionáronse etiquetas concretas (`Travel/Xapón/Kyoto/Fushimi Inari` e `Travel/Xapón/Kyoto/Kynkakuji`), o que reduce a vista central a 324 imaxes dun total de 5.767, como confirma a barra de estado ("5474 elementos ocultos, 324 elementos visibles").

* **Filtrar por nome de ficheiro**: Campo para buscar ficheiros por texto (non distingue entre maiúsculas e minúsculas).
* **Filtrar por extensión**: Amosa as extensións detectadas durante o escaneo. Podes desmarcar formatos para ocultalos da vista.
* **Buscador de etiquetas**: Filtra a listaxe de etiquetas da parte inferior.
* **Modo de combinación de etiquetas (AND/OR)**:
  * **AND**: Amosa unicamente as imaxes que conteñan **todas** as etiquetas seleccionadas.
  * **OR**: Amosa as imaxes que conteñan **polo menos unha** das etiquetas seleccionadas.
  * Os filtros de nome, extensión e etiqueta actúan de forma acumulativa (unha imaxe debe cumprir todos os criterios activos para amosarse).
* **Inverter**: Inverte a selección das caixas de etiquetas.
* **Limpar**: Restablece os filtros de etiquetas e volve activar todas as extensións.
* **Estatísticas do filtro**: Amosa cantas imaxes quedan ocultas polos filtros activos.
* **Táboa de etiquetas**: Listaxe coas etiquetas detectadas na colección.
  * **Columna Etiqueta**: Marca a caixa para incluír as imaxes con esta etiqueta.
  * **Columna NOT**: Marca a caixa para **excluír** as imaxes que teñan esta etiqueta (activar unha caixa desmarca automaticamente a oposta).
  * **Clic dereito sobre unha etiqueta de rexión** (unha etiqueta baixo as etiquetas raíz dun tipo de rexión, como `Person/Xan`): a opción **Amosar rexións de '...'** abre as miniaturas das rexións desa etiqueta.

#### Marcadores

Permite gardar e administrar buscas frecuentes.

* **Buscador**: Filtra a lista de marcadores gardados.
* **Táboa de marcadores**: Amosa as túas buscas gardadas xunto coa súa descrición, a sintaxe empregada e o atallo de teclado asignado.
* **Cargar**: Executa a busca do marcador seleccionado.
* **Engadir**: Garda a busca actual da barra superior como un marcador novo (pide un comentario descritivo).
* **Renomear**: Modifica o comentario do marcador seleccionado.
* **Atallo**: Asigna unha combinación de teclas rápida para activar o marcador.
* **Eliminar**: Borra o marcador seleccionado.
* **Subir / Baixar**: Reordena a posición dos marcadores na lista.

#### Historial

Garda un rexistro das buscas e dos cartafoles abertos recentemente.

* **Táboa de historial**: Amosa o historial coas consultas executadas e a data de acceso.
* **Dobre clic**: Volve executar a busca do historial seleccionada.
* **Borrar todo**: Baleira o historial por completo.
* **Eliminar seleccionado**: Elimina o rexistro seleccionado.
* **Eliminar anteriores**: Elimina a entrada seleccionada e todos os rexistros máis antigos.

#### Rexións

Amosa como miniaturas as rexións (rostros, mascotas, corpos, obxectos e lugares) gardadas nas imaxes do cartafol ou da busca actual, en lugar das miniaturas das imaxes. Só se usan as imaxes que pasan os filtros activos.

* **Só nas imaxes amosadas**: Marcada por defecto, as rexións saen das imaxes do cartafol ou da busca actual, como se describe arriba. Se se desmarca, amósanse as rexións de todas as imaxes da biblioteca: as do seu ámbito activo (ver [Biblioteca](#77-biblioteca)), cos ficheiros e cartafoles ocultos só se o indican as opcións do Escáner. Os cartafoles percórrense de novo cada vez que se desmarca a opción, cambia o ámbito activo ou cambian esas opcións; a opción lémbrase entre sesións.
* **Árbore de rexións**: Amosa cada tipo de rexión co seu número de rexións. Debaixo aparecen as etiquetas ás que pertencen, seguindo a xerarquía de etiquetas, e unha entrada **Sen nome** coas rexións que non teñen nome ou cuxo nome non coincide con ningunha etiqueta da imaxe. A primeira vez as rexións lense en segundo plano e quedan na caché, así que as visitas seguintes son inmediatas; o progreso amósase baixo a árbore.
* **Buscar rexións**: Filtra a árbore por etiqueta.
* **Ao seleccionar unha entrada**, a grella amosa as miniaturas das súas rexións (512 píxeles como máximo, mantendo a proporción). Ao seleccionar un tipo de rexión ou unha etiqueta con etiquetas por debaixo, as rexións agrúpanse por etiqueta. As miniaturas seguen o control de tamaño e a orde da xanela principal; o despregable de agrupación da barra de estado non se lles aplica e queda desactivado.
* **Botón Imaxes / Esc**: Volve amosar as miniaturas das imaxes, coa mesma selección e posición de desprazamento ca antes.
* **Dobre clic ou Intro**: Abre a imaxe da rexión nun visor que amosa a imaxe completa coa rexión resaltada. **Seguinte** e **Anterior** pasan á rexión seguinte ou anterior (unha imaxe con varias rexións aparece unha vez por rexión) e a selección da vista de rexións segue o visor.
* **Menú contextual**: Abrir a imaxe, amosala nas miniaturas de imaxes, renomear a rexión, eliminar as rexións seleccionadas (despois de confirmar) ou copiar a ruta do ficheiro.
* **Teclado**: As frechas, Inicio, Fin, Re Páx e Av Páx percorren as rexións; **F2** renomea a rexión actual e os atallos de seleccionar todo, nada ou inverter actúan sobre as rexións. Mentres se amosan rexións non se poden borrar, mover nin renomear ficheiros.
* **Etiquetas, valoración e comentario das rexións seleccionadas**: Mentres se amosan rexións, as lapelas **Etiquetas** e **Información** (e o mapa) actúan sobre as imaxes das rexións seleccionadas, cada imaxe unha vez, en lugar de sobre a selección de imaxes. Por exemplo, selecciona varias rexións, marca unha etiqueta e preme **Aplicar cambios** para engadila a todas as súas imaxes.
* **Os cambios aplícanse ao momento**: renomear, mover ou eliminar unha rexión (aquí, nun visor ou no diálogo de renomear etiquetas), editar etiquetas ou os cambios feitos por outras aplicacións actualizan só as miniaturas afectadas. Unha rexión renomeada conserva a súa miniatura na caché.

### 3.3. Lapela Deseños

Os deseños pódense gardar, editar e restaurar en X11 ou KDE Wayland. En Wayland, KWin proporciona a xeometría real do marco de cada xanela ao gardar e os scripts de KWin aplícana ao restaurar. As coordenadas gardadas con outra configuración de pantallas ou de servidor gráfico poden requirir axustes manuais.

* **Táboa de deseños**: Lista os deseños gardados co seu nome e data de edición.
* **Cargar**: Aplica a disposición de xanelas seleccionada.
* **Crear**: Garda a disposición de xanelas actual cun nome novo.
* **Gardar**: Actualiza o deseño seleccionado coa disposición de xanelas actual.
* **Renomear**: Cambia o nome do deseño seleccionado.
* **Copiar**: Duplica o deseño seleccionado con outro nome.
* **Eliminar**: Elimina o ficheiro do deseño.

### 3.4. Lapela Mapas

Amosa nun mapa interactivo a localización GPS das imaxes seleccionadas. Require QtWebEngine e conexión a Internet.

![Bagheera Image Viewer - Lapela Mapas](BagheeraView%20-%20maps.png)

* **Resumo visual**: Na imaxe vese a lapela **Mapas** en funcionamento. Ao buscar "Kinkakuji" na barra do mapa, este céntrase nas coordenadas atopadas e amosa un marcador azul. As marcas vermellas indican a posición xeográfica das fotos seleccionadas na grella central.

* **Campo de busca de mapas**: Acepta coordenadas decimais (`38.199083, 128.466750`), coordenadas sesaxesimais DMS (`38°11'56.7"N 128°28'00.3"E`), códigos Google Plus Code ou nomes de lugares (mediante a API de Nominatim). Preme `Intro` ou o botón da lupa para buscar.
* **Marcador de resultado**: As buscas engaden un marcador temporal no mapa. Fai clic sobre el para eliminalo. Se a edición de localización non está activa, facer clic en calquera punto do mapa crea tamén un marcador temporal.
* **Abrir en Google Maps**: Abre a localización na web de Google Maps. Se as imaxes seleccionadas teñen coordenadas distintas, amósase un diálogo para escoller cal abrir.
* **Establecer / editar localización**: Permite asignar a localización marcada no mapa a todas as imaxes seleccionadas cun clic.
* **Copiar localización**: Copia a posición dunha imaxe ou dun marcador temporal a outras imaxes seleccionadas (podendo escoller se aplicar os cambios a todas ou só ás fotos sen coordenadas GPS).
* **Eliminar localización GPS**: Elimina os datos de xeolocalización da foto seleccionada.

Se existe un marcador temporal, pódese usar como orixe para copiar coordenadas. Ao buscar unha localización, o mapa reencádrase a un radio aproximado de 1 km (unicamente se a vista actual era máis ampla, para non afastar o zoom se xa estabas máis preto).

## 4. Visor de imaxes

O visor ábrese nunha xanela independente ao facer dobre clic sobre calquera miniatura ou ao abrir unha imaxe directamente.

### 4.1. Navegación

* **Imaxe anterior / seguinte**: Usa as teclas de frecha, a roda do rato ou os botóns da pantalla para desprazarte pola lista de imaxes.
* **Primeira / Última imaxe**: Salta directamente ao inicio ou ao final do catálogo actual.

### 4.2. Zoom

* **Achegar / Afastar**: Usa os atallos `+` / `-`, a roda do rato xunto coa tecla `Ctrl`, ou as opcións do menú.
* **Restablecer zoom**: Axusta a imaxe ao 100% do seu tamaño real ou encádraa na pantalla.

### 4.3. Pantalla completa

Activa o modo de pantalla completa para ver as imaxes sen elementos de interface que distraian.

### 4.4. Presentación de diapositivas

* **Iniciar / Deter presentación**: Avanza automaticamente polas imaxes segundo o intervalo configurado.
* **Presentación en orde inversa**: Reproduce a secuencia de imaxes cara atrás.
* **Establecer intervalo**: Axusta o tempo que permanece cada imaxe na pantalla.

### 4.5. Tira de miniaturas (Filmstrip)

Panel flotante con miniaturas situado no bordo inferior, superior ou lateral do visor que amosa as fotos contiguas.

* **Amosar / Ocultar tira**: Activa ou desactiva a visibilidade da franxa.
* **Posición**: Define a súa localización desde o menú de Axustes.

### 4.6. Detección de rexións

Permite identificar e marcar áreas de interese dentro da fotografía.

* **Detectar rostros e mascotas**: Analiza a imaxe e detecta caras ou animais automaticamente.
* **Escaneo por lotes de rexións**: Coa opción de imaxes amosadas activada, ao iniciarse toma unha copia desa lista; os cambios posteriores de vista non alteran o lote en curso. Omite as imaxes que xa conteñen unha rexión do tipo seleccionado (rostro ou mascota).
* **Engadir rexión manualmente**: Permite delimitar e etiquetar áreas concretas (rostros, mascotas, corpos, obxectos ou puntos de interese).
* **Amosar / Ocultar rexións**: Amosa ou oculta os rectángulos delimitadores das rexións detectadas.
* **Renomear rexión**: Cambia a etiqueta asignada a unha rexión.
* **Eliminar rexión**: Borra unha marca de rexión.
* **Amosar todas as rexións de '...'**: Abre na xanela principal as miniaturas das rexións da etiqueta da rexión (ver [Rexións](#rexións)).
* **Ampliar a rexión resaltada** (Maiús+Z): Cando o visor se abriu desde as miniaturas de rexións, amplía e centra a vista na rexión resaltada.
* **Eliminar datos de recoñecemento de persoas** (só rostros): Elimina o rexistro asociado á rexión. Se non está vinculado directamente, volve identificar o rostro e só o elimina se coincide co nome asignado.

### 4.7. Edición e manipulación

* **Xirar á esquerda / dereita**: Xira a orientación visual da imaxe 90° (sen modificar os píxeles do ficheiro no disco).
* **Volteo horizontal / vertical**: Inverte a imaxe no seu eixe horizontal ou vertical.
* **Modo recorte**: Permite seleccionar unha zona para recortar a imaxe. Mantén premida a tecla `Maiús` mentres arrastras co rato para conservar a relación de aspecto.
* **Gardar recorte**: Garda a área seleccionada como unha imaxe nova independente.
* **Buscar imaxes similares**: No menú contextual da selección, busca usando só a área seleccionada. O seu vector de busca calcúlase cada vez e non se garda.

### 4.8. Operacións con ficheiros

* **Renomear**: Cambia o nome do ficheiro da imaxe actual.
* **Mover á papeleira**: Envía o ficheiro á papeleira do sistema.
* **Eliminar permanentemente**: Elimina o ficheiro do disco de forma definitiva.
* **Copiar imaxe**: Copia a imaxe ao portapapeis do sistema.
* **Copiar ruta**: Copia a ruta absoluta do ficheiro no portapapeis.
* **Abrir con outra aplicación**: Desprega un menú para abrir a imaxe cun programa externo.

### 4.9. Diálogo de propiedades

Amosa unha xanela detallada coa información do ficheiro, os metadatos e as etiquetas EXIF, e permite ademais editar atributos estendidos (*xattr*).

Na lapela **Xeral**, se a data de modificación do ficheiro non coincide coa
data de captura EXIF, podes axustar a data e a hora e premer **Assign exiv
date** para aplicala ao ficheiro.

## 5. Menús contextuais

### 5.1. Menú contextual de miniaturas (Clic dereito sobre unha miniatura)

* **Ver**: Abre a imaxe no visor dedicado.
* **Submenú Selección**:
  * **Seleccionar todo**: Selecciona todas as miniaturas visibles.
  * **Non seleccionar nada**: Limpa a selección actual.
  * **Inverter selección**: Inverte os elementos seleccionados.
* **Submenú Abrir**:
  * **Abrir a pantalla completa**: Abre a imaxe no visor a pantalla completa.
  * **Abrir con outra aplicación...**: Amosa as aplicacións compatibles co tipo de ficheiro.
* **Abrir e buscar na localización**: Escanea o cartafol que a contén e establéceo como a busca activa.
* **Abrir localización con Dolphin**: Abre o cartafol da imaxe no xestor de ficheiros.
* **Busca inversa de imaxes**: Envía a imaxe directamente a todos os motores dispoñibles ou a Bing, Google, TinEye ou Yandex, e abre os seus resultados no navegador, sen pasar por ningún aloxamento intermedio. Google Lens recibe a imaxe desde o propio navegador, mediante unha pequena páxina local. Está dispoñible nos menús contextuais de miniaturas e do visor.
* **Renomear...**: Permite cambiar o nome do ficheiro.
* **Mover a...**: Traslada a imaxe a outro cartafol.
* **Copiar a...**: Duplica a imaxe noutra localización.
* **Submenú Xirar**:
  * **Esquerda**: Xira a imaxe 90° en sentido contrario ás agullas do reloxo.
  * **Dereita**: Xira a imaxe 90° no sentido das agullas do reloxo.
* **Mover á papeleira**: Envía o ficheiro á papeleira.
* **Eliminar**: Borra o ficheiro de forma permanente.
* **Submenú Portapapeis**:
  * **Copiar imaxe ao portapapeis**: Copia o contido da imaxe.
  * **Copiar ruta do ficheiro**: Copia a ruta do ficheiro.
  * **Copiar ruta do cartafol**: Copia a ruta do cartafol que a contén.
* **Rexenerar miniatura**: Forza a recreación da miniatura da imaxe.
* **Propiedades**: Abre o panel de información e metadatos.

### 5.2. Menú contextual de grupo (Clic dereito sobre a cabeceira dun grupo)

* **Contraer / Expandir grupo**: Amosa ou oculta as miniaturas que pertencen a ese grupo.

## 6. Menú principal

Accédese mediante a icona de menú (tres puntos ou barras horizontais) situada na barra de ferramentas superior.

### 6.1. Xestión da caché

* **Borrar caché**: Elimina todas as miniaturas gardadas na memoria RAM e no disco duro. Esta acción non se pode desfacer.
* **Mantemento de caché**: Elimina as miniaturas orfas de ficheiros que se borraron ou se moveron fóra da aplicación, xunto cos datos antigos de metadatos e cartafoles. Faise en segundo plano, co progreso na barra de estado. Consérvanse as entradas de ficheiros en cartafoles non dispoñibles, como unha unidade desconectada.

### 6.2. Detección de duplicados

*(Require que a libraría `imagehash` estea instalada no sistema)*

* **Detectar na busca actual**: Analiza unicamente as imaxes visibles na grella nese momento.
* **Forzar análise completa da busca**: Recalcula todas as pegadas dixitais das imaxes visibles, ignorando os datos gardados na caché.
* **Detectar en todo**: Busca duplicados nas imaxes da biblioteca (o seu ámbito activo, ver [Biblioteca](#77-biblioteca)).
* **Forzar análise completa de todo**: Recalcula as pegadas de todas as imaxes da biblioteca.
* **Revisar ignorados**: Abre unha xanela para xestionar as parellas de duplicados marcadas previamente como "ignoradas".
* **Mantemento de hashes**: Elimina rexistros antigos da base de datos de duplicados e reconstrúe a árbore de busca interna (*BK-Tree*). Faise en segundo plano, co progreso na barra de estado. Consérvanse os rexistros de ficheiros en cartafoles non dispoñibles, como unha unidade desconectada.
* **Borrar a base de datos de pegadas**: Elimina por completo os datos de análise de duplicados gardados. Esta acción non se pode desfacer.

### 6.2.1. Xestor de duplicados

Cando se abre a xanela de resolución de duplicados, a interface ofrece dous modos de comparación:

* **Lado a lado** (*Side by Side*): Amosa as dúas imaxes en paneis paralelos con zoom e desprazamento sincronizados se o botón **Vincular paneis** está activo (pódese alternar coa tecla `L`).
* **Superposición** (*Overlay*): Amosa ambas as imaxes integradas na mesma vista mediante 4 submodos:
  * **Alternar** (*Toggle*): Amosa unha imaxe de cada vez; preme `Tab` ou fai dobre clic para alternar entre elas.
  * **Dividir** (*Split*): Un separador vertical que se pode arrastrar permite descubrir unha imaxe a cada lado.
  * **Diferenza** (*Difference*): Resalta en tempo real a diferenza de píxeles entre as dúas tomas.
  * **Opacidade** (*Opacity*): Un control desprazable regula a transparencia da capa superior (0-100%).

Controis no modo superposición:
* **Roda do rato / Arrastrar**: Despraza as dúas imaxes ao mesmo tempo.
* **Maiús + Roda / Arrastrar**: Despraza só a imaxe superior.
* **Ctrl + Roda / Arrastrar**: Despraza só a imaxe inferior.
* **Dobre clic**: Alterna entre axustar á xanela e ver a tamaño real (escala 1:1).
* **Tecla Z**: Restablece a vista (volve centrar a barra divisoria ou axusta a opacidade ao 50%).
* **Tecla S**: Intercambia a posición das dúas capas (superior/inferior).

Barra de accións inferior:
* **Enviar esquerda/dereita á papeleira** (`U` / `I`): Envía a imaxe do panel correspondente á papeleira.
* **Sobrescribir** (`W`): Substitúe un ficheiro polo outro renomeándoo (pide confirmación previa amosando as dúas rutas). O ficheiro substituído envíase sempre á papeleira antes de mover o outro, polo que se pode recuperar.
* **Conservar ambas** (`O`) e **Omitir** (`P`): Dan por resolta a parella de imaxes actual e avanzan á seguinte. *Conservar ambas* marca a parella como ignorada para que non volva aparecer en análises posteriores.
  * **Ctrl + clic** en *Conservar ambas*: ignora dunha vez todas as parellas da lista.
  * **Ignorados deducidos**: se se conservan dúas parellas que comparten unha imaxe (A-B e B-C), a terceira parella (A-C) tamén se ignora, sempre que non sexa máis parecida que as outras dúas nin un duplicado exacto. Contan tamén as parellas ignoradas en sesións anteriores e as deducións encadéanse. Un aviso baixo a lista indica cantas parellas se deduciron; *Desfacer* revérteas xunto coa parella que as provocou. Pódese desactivar nos Axustes (ver sección 7.6).
* **Manter grupo** (`G`): ignora dunha vez todas as parellas do grupo da parella actual que estean visibles co filtro de tipo activo. Só está activo se o grupo ten máis dunha parella.
* **Desfacer** (`Retroceso`), no menú despregable do botón *Omitir*: reverte a última acción feita mentres a xanela segue aberta, e pódese repetir para reverter as anteriores. A entrada do menú indica que acción vai reverter. As parellas volven á lista no seu sitio:
  * **Omitir**: a parella volve á lista.
  * **Conservar ambas / Manter grupo** (incluídas as parellas deducidas e todo un bloque ignorado con Ctrl + clic): as parellas retíranse de ignorados e volven quedar pendentes.
  * **Enviar á papeleira** (botóns ou menú contextual): a imaxe recupérase da papeleira ao seu cartafol orixinal e volven todas as parellas das que formaba parte. Unha imaxe borrada permanentemente non se pode recuperar.
  * **Sobrescribir**: a imaxe renomeada recupera o seu nome anterior (se se usou unha copia, a copia elimínase) e a imaxe substituída recupérase da papeleira.
  * **Eliminar de ignorados** (modo *Revisar ignorados*): a parella volve quedar ignorada.

  **Maiús + clic** en *Conservar ambas* tamén desfai a última acción. A xanela segue aberta ao resolver a última parella, para que tamén esa acción se poida desfacer.

A columna **Grupo** reúne as imaxes parecidas entre si (A-B, B-C, A-C...) en grupos numerados, ordenados pola súa parella máis parecida, e mantén xuntas na lista as parellas de cada grupo. As parellas que non forman parte dun grupo maior amosan un guión. Os grupos limítanse a 20 imaxes (`duplicate_group_max_size` no ficheiro de configuración, 0 = sen límite), unindo primeiro as parellas máis parecidas, para que unha cadea de imaxes lixeiramente distintas non acabe nun único grupo enorme.

As etiquetas de resolución e tamaño amosan con distinta cor cal dos dous ficheiros ofrece mellor calidade en cada apartado.

### 6.3. Rexións

* **Buscar persoas e mascotas**: Abre o diálogo de detección por lotes, que detecta rexións de rostros e mascotas en varias imaxes á vez: as amosadas ou, se se desmarca **Buscar só nas imaxes mostradas**, as da biblioteca (o seu ámbito activo).
* **Mantemento do recoñecemento de persoas**: Revisa as caras de referencia do recoñecemento de persoas (as caras con nome que se usan para recoñecer a xente) e propón eliminar as que pertencen a imaxes que xa non existen, por exemplo porque se borraron ou se moveron con outro programa. As caras de imaxes en cartafoles non dispoñibles, como unha unidade desconectada, indícanse á parte e consérvanse salvo que escollas eliminalas tamén. A comprobación faise en segundo plano e non se elimina nada sen confirmación. Ao renomear, mover ou borrar imaxes desde Bagheera, as súas caras de referencia actualízanse soas.

### 6.4. Ámbito da biblioteca

Escolle o ámbito activo da biblioteca (ver [Biblioteca](#77-biblioteca)): **Biblioteca completa** ou un dos ámbitos con nome. O cambio aplícase ao momento, sen reiniciar: a detección de duplicados, a detección de rexións, o navegador de rexións e a busca de imaxes similares usan o novo ámbito, e o editor de etiquetas amosa as súas etiquetas visibles. O traballo que xa estea en marcha conserva a biblioteca coa que empezou. **Editar ámbitos da biblioteca...** abre os Axustes na lapela Biblioteca.

### 6.5. Axustes

Abre o panel de configuración xeral (ver Sección 7).

### 6.6. Idioma

Permite cambiar o idioma da aplicación. Require reiniciar Bagheera para aplicar os cambios de forma completa.

### 6.7. Acerca de

Amosa a versión da aplicación e a información do autor.

## 7. Configuración e Axustes

O cadro de diálogo de Axustes permite personalizar o funcionamento da aplicación:

### 7.1. Escáner

* **Nivel máximo de escaneo**: Profundidade máxima de subcartafoles que se exploran ao escanear de forma recursiva.
* **Tamaño do lote de escaneo**: Cantidade de imaxes que se procesan en cada bloque durante a lectura de directorios.
* **Escaneo completo ao iniciar**: Inicia automaticamente a lectura de todas as imaxes ao abrir a aplicación.
* **Fíos de xeración**: Número máximo de núcleos de procesador dedicados simultaneamente a crear miniaturas.
* **Motor de busca de ficheiros**: Permite escoller entre o motor interno de Bagheera (`BagheeraSearch`) ou o motor do sistema (`baloosearch`).

### 7.2. Etiquetas

Configura as etiquetas rápidas (as usadas recentemente). As etiquetas visibles
da árbore de **TÓDALAS ETIQUETAS** configúranse para cada ámbito da biblioteca
na lapela [Biblioteca](#77-biblioteca).

### 7.3. Rexións

Configuración para a detección de rostros, mascotas, corpos ou obxectos:

* **Etiquetas de [Tipo de Rexión]**: Etiquetas asignadas por defecto ao detectar unha rexión (por exemplo, `Person` para rostros).
* **Motor de detección**: Libraría usada para procesar a imaxe. MediaPipe prefírese para rostros cando está dispoñible; as rexións detectadas automaticamente (rostros, mascotas e corpos) con menos de 126 píxeles de largo ou de alto descártanse para reducir os falsos positivos. Tamén podes cambiar o motor aquí.
* **Cor do cadro**: Cor do marco co que se resaltan as rexións detectadas.
* **Historial de nomes**: Número de nomes recentes gardados no autocompletado.
* **Usar o último nome por defecto**: Enche o cadro de nome automaticamente coa última etiqueta usada.
* **Volver a 'Cara' despois da selección**: Volve ao modo predeterminado de selección de rostros despois de engadir manualmente outro tipo de rexión (mascota, obxecto, etc.).
* **Marxe das miniaturas de rexión**: Espazo engadido arredor de cada rexión nas miniaturas da lapela Rexións, como porcentaxe do tamaño da rexión (0 % por defecto). Ao cambialo vólvense crear as miniaturas das rexións.
* **Descargar modelo**: Botón para descargar os modelos de IA que necesita MediaPipe.

### 7.4. Miniaturas

* **Intervalo de refresco (ms)**: Pausa de espera antes de redebuxar as miniaturas ao cambiar a escala.
* **Cor de fondo da grella**: Cor do fondo sobre o que se amosan as miniaturas.
* **Cor do texto**: Cores personalizadas para os nomes de ficheiro, as etiquetas e os indicadores de puntuación.
* **Tamaño da fonte**: Tamaño da letra do texto baixo as miniaturas.
* **Liñas de texto**: Axusta cantas liñas de texto se permiten para amosar o nome do ficheiro e as etiquetas.
* **Estilo das axudas emerxentes**: Personalización do fondo e da cor do texto das mensaxes flotantes (*tooltips*).
* **Elementos visibles**: Caixas para activar ou ocultar a valoración, o nome ou as etiquetas baixo cada miniatura.

### 7.5. Visor de imaxes

* **Velocidade do zoom coa roda**: Sensibilidade do desprazamento co rato ao facer zoom.
* **Redimensionar xanela automaticamente**: Redimensiona a xanela da aplicación de forma automática para adaptarse á escala da imaxe.
* **Posición da tira de miniaturas**: Define a localización por defecto do panel flotante de miniaturas (Inferior, Esquerda, Superior ou Dereita).

### 7.6. Duplicados

* **Algoritmo de análise**: Permite escoller entre **Histograma + Hashing** ou **ResNet (Baseado en IA)**. *(ResNet require librarías adicionais de IA)*.
* **Umbral de similitude por hash**: Axusta a tolerancia da análise de duplicados (do 50% ao 100%). Canto máis alta sexa a porcentaxe, máis idénticas deberán ser as imaxes.
* **Similitude mediante IA**: Activa a comparación visual baseada en modelos de IA (MediaPipe/FAISS).
* **Umbral de similitude IA**: Tolerancia do modelo de intelixencia artificial (do 70% ao 100%).
* **Confirmar borrado**: Pide confirmación antes de enviar un ficheiro duplicado á papeleira.
* **Deducir parellas ignoradas**: Se se conservan A-B e B-C, ignora tamén A-C salvo que sexa máis parecida ca elas ou un duplicado exacto (activado por defecto).
* **Enviar á papeleira por defecto**: Define se a tecla `Supr` move as fotos á papeleira ou as elimina definitivamente do disco duro.

Os cartafoles que usa **Detectar en todo** son os da biblioteca (ver [Biblioteca](#77-biblioteca)).

### 7.7. Biblioteca

A biblioteca é o conxunto de cartafoles que usan a detección de duplicados (**Detectar en todo**), a detección de rexións por lotes, o navegador de rexións (con **Só nas imaxes amosadas** desmarcada) e a busca de imaxes similares. Un **ámbito da biblioteca** limítaa a unha parte das túas imaxes, por exemplo unha viaxe ou o arquivo familiar, e pode amosar outras etiquetas no editor de etiquetas. Todos os ámbitos comparten as cachés, así que cambiar de ámbito non volve calcular nada.

* **Ámbito da biblioteca**: Escolle o ámbito cuxos axustes se amosan: **Biblioteca completa** ou un ámbito con nome. O ámbito escollido pasa a ser o activo ao aceptar o diálogo. Os botóns do lado crean un ámbito novo (empeza cos cartafoles amosados), renomean o escollido e elimínano (os seus cartafoles non se tocan). O ámbito activo tamén se pode cambiar desde o menú principal (ver [Ámbito da biblioteca](#64-ámbito-da-biblioteca)) ou coa opción `--library`.

A sublapela **Cartafoles** configura os cartafoles do ámbito amosado:

* **Lista branca (cartafoles a incluír)**: Cartafoles que forman a biblioteca. Dentro deles aplícanse as opcións de cartafoles e ficheiros ocultos do Escáner. Un cartafol posto expresamente na lista branca percórrese aínda que estea oculto; os cartafoles ocultos que conteña e os ficheiros ocultos seguen as súas opcións.
* **Lista negra (cartafoles a excluír)**: Cartafoles de dentro da lista branca que quedan fóra da biblioteca.
* **Como se combinan as dúas listas**: Para cada imaxe decide o cartafol máis próximo de calquera das dúas listas: se é da lista branca inclúese e se é da lista negra exclúese. Por exemplo, con `/fotos` na lista branca, `/fotos/vellas` na lista negra e `/fotos/vellas/mellores` outra vez na lista branca, inclúense as imaxes de `/fotos/vellas/mellores` e non o resto de `/fotos/vellas`. Un cartafol que estea nas dúas listas exclúese. Todas as funcións que usan a biblioteca seguen esta regra.
* Debaixo das listas cóntanse en segundo plano as imaxes dos cartafoles amosados.

A sublapela **Etiquetas visibles** configura as expresións regulares (unha por liña) que filtran a árbore de **TÓDALAS ETIQUETAS** do editor de etiquetas:

* Unha lista branca baleira inclúe todas as etiquetas; se contén expresións, cada etiqueta debe coincidir con polo menos unha.
* As coincidencias da lista negra exclúense. Unha lista negra baleira non exclúe ningunha etiqueta.
* As expresións compáranse coa ruta xerárquica completa. Se se oculta unha etiqueta pai, tamén se ocultan as súas descendentes.
* **ETIQUETAS USADAS** amosa sempre todas as etiquetas asignadas ás imaxes seleccionadas, sen aplicar estes filtros.
* Un ámbito con nome escolle como filtra as etiquetas en **Etiquetas visibles**: **Usar as da biblioteca completa** (por defecto; amósanse sen poder editalas), **Engadir estas ás da biblioteca completa** ou **Usar só estas**.

## 8. Atallos de teclado

Podes consultar e editar os atallos de teclado da aplicación desde o menú principal (`Menú > Configurar atallos de teclado...`).

Os atallos están divididos en dúas categorías: **Globais** (afectan á xanela principal) e **Visor** (afectan ao visor de imaxes).

### 8.1. Personalizar atallos

1. Fai dobre clic sobre a acción que queiras modificar.
2. Preme a nova combinación de teclas no teu teclado.
3. Se a combinación entra en conflito con outra función, amósase un aviso que che permite reasignala ou cancelar.

## 9. Uso desde a liña de comandos

Bagheera Image Viewer pódese iniciar directamente desde a consola pasando parámetros de ruta ou de busca:

```bash
bagheeraview [file:/ruta_ao_ficheiro | file:/directorio | search:/consulta]
bagheeraview --x11 [file:/ruta_ao_ficheiro | file:/directorio | search:/consulta] # Forza o servidor X11 (necesario para gardar deseños)
bagheeraview --resolution 1920x1080 [file:/ruta_ao_ficheiro | file:/directorio | search:/consulta] # Establece unha resolución de xanela fixa
bagheeraview --library NOME [...]     # Empeza nun ámbito da biblioteca
bagheeraview --config-dir RUTA [...]  # Usa outro cartafol de configuración
bagheeraview --data-dir RUTA [...]    # Usa outro cartafol de datos
```

* **`--library NOME`** (ou `--library=NOME`): Empeza nun ámbito da biblioteca (ver [Biblioteca](#77-biblioteca)). O nome ten que coincidir exactamente ou, se non hai ningún así, sen distinguir maiúsculas; un nome baleiro é a biblioteca completa. Só vale para esa execución: o ámbito activo gardado non cambia salvo que se escolla outro durante a sesión. Cun nome descoñecido remata amosando os ámbitos dispoñibles.
* **`--config-dir RUTA`** e **`--data-dir RUTA`**: Escollen o cartafol da configuración e o das cachés e os datos (miniaturas, pegadas, rexións, información de etiquetas...), para ter configuracións separadas, por exemplo unha cunha biblioteca máis pequena. As variables de contorno `BAGHEERA_CONFIG_DIR` e `BAGHEERA_DATA_DIR` fan o mesmo; as opcións establéceas, así que as ferramentas de alias de Bagheera Search usan os mesmos cartafoles. Os modelos de detección descargados quedan no cartafol de datos por defecto e compárteos todas as configuracións.

Por defecto a configuración gárdase en `$XDG_CONFIG_HOME/iserantes/bagheeraview` (`~/.config/iserantes/bagheeraview`) e os datos en `$XDG_DATA_HOME/iserantes/bagheeraview` (`~/.local/share/iserantes/bagheeraview`). Se `XDG_DATA_HOME` apunta a outro sitio, séguese usando un cartafol `~/.local/share/iserantes/bagheeraview` existente ata que exista o de `XDG_DATA_HOME`.

As mensaxes da liña de comandos amósanse no idioma da aplicación; as de `--config-dir` e `--data-dir` seguen `BAGHEERA_LANG` ou o idioma do sistema, porque se amosan antes de ler a configuración.

## 10. Solución de problemas

### 10.1. Peches inesperados tras unha actualización do sistema

PySide6 usa interfaces privadas de Qt, así que só funciona coa versión exacta
de Qt para a que se compilou. As distribucións de actualización continua ás
veces actualizan Qt antes ca PySide6 (por exemplo, Qt 6.12.1 con PySide6
6.12.0), e entón Bagheera péchase ao chou cun fallo de segmentación. Comproba
que as dúas versións coinciden:

```bash
python3 -c "import PySide6; from PySide6.QtCore import qVersion; print('PySide6', PySide6.__version__, '- Qt', qVersion())"
```

Se non coinciden, volve actualizar o sistema cando a distribución publique o
PySide6 correspondente (en openSUSE: `zypper se -s python313-pyside6`).

Instalar PySide6 desde PyPI (`pip install PySide6`) non é unha solución: trae o
seu propio Qt, que non se pode mesturar nun mesmo proceso co Qt do sistema que
usa o wrapper de Baloo, e o motor de busca «Bagheera» falla cun erro como
``version `Qt_6.12.1_PRIVATE_API' not found``. Se mentres tanto precisas
usalo, escolle o motor de busca de ficheiros «Baloo» en Axustes > Escáner.
Executa `baloosearch` no seu propio proceso, pero non admite a sintaxe de
consultas de Bagheera (cláusulas `HAVING`, alias de persoas).
