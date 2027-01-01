# Manual de usuario de Bagheera Image Viewer

## 1. Introdución

Benvido a Bagheera Image Viewer! Esta aplicación está deseñada para axudarche a explorar, organizar e xestionar a túa colección de imaxes de forma áxil e eficiente, e destaca pola súa integración nativa con Baloo (o servizo de indexación de ficheiros de KDE). Bagheera ofrece unha grella de miniaturas virtualizada, filtros avanzados, detección de duplicados e un completo visor de imaxes integrado.

### Características principais:

* **Grella de miniaturas**: Navega por grandes coleccións de imaxes cunha vista fluída e de alto rendemento.
* **Filtros avanzados**: Filtra as imaxes por nome de ficheiro, extensión e etiquetas (incluídas as estruturas xerárquicas).
* **Marcadores e historial**: Garda as buscas frecuentes, coa súa agrupación, a súa orde e un atallo de teclado.
* **Integración con Baloo**: Aproveita a indexación de Baloo para xestionar etiquetas e metadatos ao momento.
* **Detección de duplicados**: Localiza e xestiona imaxes repetidas con distintos algoritmos de comparación.
* **Imaxes similares**: Atopa, a partir dunha imaxe ou dun recorte, as que máis se lle parecen.
* **Comparación de imaxes**: Amosa dúas, tres ou catro imaxes á vez no visor, co zoom e o desprazamento vencellados.
* **Mapas**: Amosa onde se tomaron as fotos e permite asignarlles unha localización.
* **Deseños de interface personalizados**: Garda e recupera a disposición das túas xanelas e paneis.
* **Visor de imaxes avanzado**: Contorno dedicado con ferramentas de navegación, zoom, presentación de diapositivas, recorte e valoración.
* **Detección de rexións**: Identifica e etiqueta automaticamente rostros e mascotas. Tamén permite engadir rexións personalizadas de forma manual (corpos, obxectos, puntos de interese, etc.).
* **Recoñecemento de persoas**: Recoñece as persoas das túas fotografías mediante vectores de recoñecemento facial (*embeddings*) e ofrece ferramentas sinxelas para etiquetar rostros.
* **Atallos de teclado**: Atallos completamente configurables para axilizar o teu fluxo de traballo.
* **Supervisión do sistema de ficheiros**: Actualiza a vista de miniaturas automaticamente cando se engaden, modifican ou eliminan ficheiros de forma externa.

## 2. Descrición xeral da interface principal

![Bagheera Image Viewer - Xanela principal](BagheeraView%20-%20main%20window%20(gl).png)

A xanela principal divídese nas seguintes áreas:

1. **Barra de busca**, cos botóns de navegación á esquerda (sección 2.1).
2. **Menú principal** (sección 6).
3. **Grella de miniaturas** (sección 2.2).
4. **Liña de tempo dos grupos**, nas vistas agrupadas (sección 2.2).
5. **Barra de estado** (sección 2.3).
6. **Controis inferiores**: agrupación, orde e tamaño das miniaturas (sección 2.4).
7. **Panel lateral** (sección 3).

Ao iniciarse sen parámetros, a aplicación volve á última busca ou cartafol. Se se inicia directamente cunha imaxe, abre o visor coa xanela principal agochada (`Ctrl+H` amósaa), selecciona a lapela **Información** e usa a vista **Plano** ordenada por nome ascendente, sexan cales sexan os valores gardados.

### 2.1. Barra de busca

Situada na parte superior, permíteche:

* **Facer buscas**: Introduce palabras clave, etiquetas (por exemplo, `tags=landscape`) ou sintaxe específica de Bagheera, e preme **Intro** ou o botón **Buscar**.
* **Navegar por rutas**: Escribe directamente a ruta dun cartafol para escanealo ou dun ficheiro para abrilo no visor.
* **Cargar un deseño**: `layout:/nome` restaura o deseño gardado con ese nome (ver [Deseños](#33-lapela-deseños)).
* **Repetir unha busca anterior**: A frecha do final da barra desprega o historial de buscas, cartafoles e deseños.

Os botóns que a rodean son:

* **Busca anterior / Busca seguinte**: Percorren as buscas, os cartafoles e os deseños visitados na sesión. Cada un recupera tamén a súa agrupación, a súa orde e os seus filtros. As repeticións seguidas contan como unha soa, unha busca nova despois de retroceder descarta as seguintes, e navegar non cambia a orde do historial.
* **Actualizar busca actual** (`F5`): Repite a busca ou o escaneo actual. `Ctrl+F5` recárgaa por completo: volve ler os cartafoles e crear as miniaturas.
* **Seleccionar**: Abre o selector de ficheiros do sistema para escoller unha imaxe, que se abre no visor; a grella amosa o seu cartafol. Para abrir un cartafol, escribe a súa ruta na barra.

Ao introducir unha ruta ou imaxe na barra, escollela co botón **Seleccionar** ou pasala como parámetro, a agrupación inicial é **Plano**. Despois podes escoller outra agrupación. As buscas e os deseños non cambian por iso.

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

![Bagheera Image Viewer - Suxestións da barra de busca](BagheeraView%20-%20query%20suggestions%20(gl).png)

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
  (`people`, `julia`, `roberts`), non as etiquetas enteiras, así que
  `tags="People/Julia"` atopa tamén `People/Julia Roberts`. Engade `HAVING tags="People/Julia"` para quedar só con esa etiqueta.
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
  unha shell: escribe `tags="Utada Hikaru"` tal cal, sen as comiñas exteriores
  que precisa un terminal (`bagheerasearch tags='"Utada Hikaru"'`). Quita as
  comiñas dunha palabra enteira entre comiñas, como fai a shell: para unha frase
  sen propiedade escribe `perfect_face`.
* **AND e OR**: Baloo vai de esquerda a dereita (`a OR b AND c` é
  `(a OR b) AND c`), mentres que `HAVING` dálle prioridade a `AND`. Escribe
  parénteses cando os mestures.

O [manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(gl).md#11-limitacións-de-baloo-e-como-superalas)
explica cada limitación de Baloo con máis exemplos.

### 2.2. Grella de miniaturas

O espazo central amosa as túas imaxes como miniaturas. Esta vista está virtualizada, o que permite manexar miles de ficheiros sen que se resinta a fluidez da aplicación.

* **Selección de elementos**: Fai clic nunha miniatura para seleccionala. Usa `Ctrl+Clic` para seleccionar varias imaxes ou `Maiús+Clic` para seleccionar un intervalo continuo. `Ctrl+A` selecciona todo, `Ctrl+Maiús+A` nada e `Ctrl+I` inverte a selección.
* **Dobre clic ou Intro**: Abre a imaxe no visor dedicado (sección 4).
* **Teclado**: As frechas, `Inicio`, `Fin`, `Re Páx` e `Av Páx` percorren as miniaturas; `+` e `-` cambian o seu tamaño.
* **Valorar sen abrir**: As teclas `1` a `9` e `0` asignan ás imaxes seleccionadas unha valoración de 1 a 10 (medias estrelas: `7` son tres estrelas e media, `0` son cinco). `Ctrl+0` elimínaa.
* **Indicador de localización**: Unha icona na esquina da miniatura sinala as imaxes con datos GPS.
* **Arrastrar e soltar**: Arrastra as miniaturas seleccionadas a outra aplicación para abrir ou copiar os ficheiros.
* **Navegación por cartafoles**: Se estableces o valor de **Nivel Máximo de Escaneo** en `0` nas Opcións, a busca en modo **Plano** amosará os subdirectorios inmediatos xunto ás imaxes do cartafol actual (sen escanear o contido interno deses subcartafoles). A opción de cartafol superior permite subir de nivel na árbore de directorios. Os elementos de tipo directorio non se ven afectados polos filtros de imaxe e ocúltanse cando se activa calquera modo de agrupación. Fai dobre clic ou preme `Intro` sobre un cartafol para abrilo dentro do mesmo fluxo de busca. O seu menú contextual permite abrilo con outra aplicación, buscar nel ou abrilo con Dolphin. O menú do cartafol superior ten, no canto da busca, **Subir de cartafol** (`Ctrl+Maiús+Arriba`), que o abre e selecciona nel o cartafol do que vés, e ademais **Cartafol seguinte** (`Ctrl+Maiús+Dereita`) e **Cartafol anterior** (`Ctrl+Maiús+Esquerda`), que abren os cartafoles contiguos ao actual, na orde da vista; se non hai máis, vólvese abrir o actual. Estes atallos non fan nada cando o cartafol superior non aparece na vista. Un cartafol cunha imaxe elixida como icona en Dolphin (a entrada `Icon` do seu ficheiro `.directory`) amósase con esa imaxe, se o ficheiro existe.
* **Miniaturas de ficheiros RAW**: Se o ficheiro RAW contén unha vista previa JPEG integrada, Bagheera úsaa para xerar a miniatura rapidamente antes de descodificar o ficheiro RAW completo.
* **Grupos**: Nas vistas agrupadas, cada grupo ten unha cabeceira co seu nome e o seu número de imaxes. Os seus botóns contráeno ou expándeno (tamén cun dobre clic) e saltan ao grupo anterior ou seguinte.
* **Liña de tempo dos grupos**: Barra situada á dereita da grella nas vistas agrupadas, cunha marca por grupo. Fai clic ou arrastra sobre ela para saltar a outra data, cartafol ou etiqueta. Pódese ocultar nas Opcións.
* **Menú contextual**: Fai clic co botón dereito sobre unha miniatura ou sobre a cabeceira dun grupo para despregar un menú de accións rápidas (ver Sección 5).

### 2.3. Barra de estado

Situada no bordo inferior da xanela, informa sobre a actividade da aplicación:

* **Estado actual**: Amosa mensaxes informativas como "Listo", "Cargando...", "Feito: 39 imaxes" ou avisos de erro. Tamén indica cantos ficheiros e cartafoles non se amosan porque o seu nome non é UTF-8, como pode ocorrer cos copiados dun disco antigo: cámbialles o nome para velos.
* **Progreso**: Un indicador circular amosa a evolución das tarefas en segundo plano, como o escaneo de imaxes, a busca de duplicados ou o mantemento das cachés. Vólvese verde ao rematar e vermello se a busca fallou.
* **Indicador de supervisión de ficheiros**: Unha pequena icona de cartafol indica que se están a vixiar os cambios no disco.
* **Contador de elementos filtrados**: Número de imaxes visibles despois de aplicar os filtros da lapela **Filtro**. Sen filtros activos amosa "Filtrados: 0".

### 2.4. Barra de controis inferiores

Xunto á barra de estado atópanse os seguintes controis para xestionar a grella:

* **Cargar máis imaxes** (`Ctrl+D`): (Visible cando hai máis resultados) Carga o seguinte bloque de imaxes do escaneo en curso.
* **Cargar todas as imaxes** (`Ctrl+Maiús+D`): (Visible cando hai máis resultados) Carga de forma continua todo o contido restante. Prémeo outra vez para deter a carga.
* **Cancelar duplicados**: (Visible durante a análise de duplicados) Detén a busca de coincidencias.
* **Modo de vista (Despregable)**: Cambia a agrupación das miniaturas na grella:
  * **Plano**: Sen grupos; amosa todas as imaxes nunha lista continua.
  * **Separar por Cartafol**: Agrupa as imaxes segundo o cartafol no que están gardadas.
  * **Separar por Día/Semana/Mes/Ano**: Agrupa as imaxes pola súa data de modificación.
  * **Separar por Valoración**: Agrupa as imaxes por estrelas completas.
  * **Separar por Persoa/Mascota/Corpo/Obxecto/Lugar**: Agrupa as imaxes polas etiquetas que colgan das etiquetas raíz dese tipo de rexión (ver [Rexións](#74-rexións)). Unha imaxe con varias delas aparece no grupo desa combinación, e as que non teñen ningunha, en **Sen clasificar**, ao final.
  * **Separar pola etiqueta '...'**: Aparece ao escoller **Separar por esta etiqueta** no menú dunha etiqueta e agrupa do mesmo xeito polas etiquetas que colgan dela.
* **Ordenación (Despregable)**: Define o criterio de ordenación:
  * **Nome ↑ / Nome ↓**: Ordena alfabeticamente polo nome de ficheiro (ascendente ou descendente).
  * **Data ↑ / Data ↓**: Ordena pola data de modificación (das máis antigas ás máis recentes ou viceversa). Nas vistas agrupadas por data, **Data ↑** amosa os grupos en orde cronolóxica ascendente; o resto de opcións sitúa os grupos máis recentes ao principio.
* **Control de tamaño**: Cambia o tamaño das miniaturas, de 64 a 512 píxeles. O valor actual amósase ao seu lado.

## 3. Paneis laterais (Docks)

A aplicación inclúe un panel lateral acoplable que dá acceso a ferramentas avanzadas. Ábreo pola lapela que necesites desde o menú principal ou co seu atallo de teclado, e péchao co botón da súa esquina. Pódese arrastrar ao outro lado da xanela ou deixalo flotando.

| Lapela | Contén | Atallos |
| --- | --- | --- |
| **Metadatos** | Etiquetas, Información | `Ctrl+Maiús+T`, `Ctrl+Maiús+I` |
| **Explorar** | Filtro, Marcadores, Historial, Rexións | `Ctrl+Maiús+F`, `Ctrl+Maiús+B`, `Ctrl+Maiús+H`, `Ctrl+Maiús+R` |
| **Deseños** (só en X11 ou Wayland) | | `Ctrl+Maiús+L` |
| **Mapas** | | `Ctrl+Maiús+M` |

### 3.1. Lapela Metadatos

Contén as seccións **Etiquetas** e **Información**.

#### Etiquetas

Permite consultar e modificar as etiquetas asignadas ás imaxes seleccionadas.

![Bagheera Image Viewer - Lapela Etiquetas](BagheeraView%20-%20tags%20(gl).png)

Na captura hai catro imaxes seleccionadas. As etiquetas en *cursiva* só están nalgunhas delas, e as que aparecen en azul teñen cambios que se gardarán ao premer **Aplicar Cambios**.

* **Árbore de etiquetas**: Estrutura xerárquica co catálogo de etiquetas.
  * **⭐ ETIQUETAS USADAS**: Amosa as etiquetas asociadas ás imaxes seleccionadas.
  * **📂 TÓDALAS ETIQUETAS**: Amosa as etiquetas indexadas por Baloo,
    filtrables mediante as expresións regulares de etiquetas visibles do
    ámbito activo da biblioteca (ver [Biblioteca](#76-biblioteca)). Se se
    oculta unha etiqueta pai, tamén se ocultan as súas descendentes. Ao cambiar
    de ámbito, a árbore actualízase ao momento.
* **Buscador de etiquetas**: Filtra as etiquetas dispoñibles na árbore.
* **Engadir etiqueta (`+`)**: Abre un cadro de diálogo para crear unha etiqueta nova. Podes crear estruturas xerárquicas coa barra inclinada (por exemplo, `Natureza/Animais`). Se hai unha etiqueta seleccionada na árbore, proponse como etiqueta pai.
* **Actualizar etiquetas**: Recarga a lista de etiquetas desde a base de datos de Baloo.
* **Aplicar Cambios**: Garda nos ficheiros as modificacións de etiquetas feitas.
* **Ctrl+Clic nunha caixa**: Forza o cambio de estado dunha caixa, o que permite marcar ou desmarcar unha etiqueta aínda que os ficheiros seleccionados teñan estados mixtos.
* **Menú contextual de etiqueta**: Ao facer clic dereito sobre unha etiqueta da árbore ofrécense as seguintes opcións:
  * **Buscar por esta etiqueta** e **Buscar por esta etiqueta en unha nova sesión**: Inician unha busca con esa etiqueta, nesta xanela ou noutra.
  * **Engadir AND esta etiqueta á busca**: Engade a etiqueta á busca activa e esixe que se cumpra xunto cos criterios actuais.
  * **Engadir OR esta etiqueta á busca**: Engade a etiqueta á busca activa como alternativa opcional.
  * **Separar por esta etiqueta**: Agrupa as miniaturas polas etiquetas que colgan dela (ver sección 2.4).
  * **Engadir etiqueta aos accesos rápidos** / **Eliminar etiqueta dos accesos rápidos**: Engade ou quita a etiqueta do menú **Etiquetas rápidas** (ver sección 4.11).
  * **Renomear etiqueta en todos os ficheiros** / **só nos ficheiros visibles**: Cambia o nome en todas as imaxes indexadas que a teñen ou só nas que se están a amosar.
  * **Editar a información da etiqueta**: Abre a ficha da etiqueta, un texto con notas sobre ela. Un dobre clic nunha etiqueta que xa ten ficha tamén a abre.
  * **Amosar en Bagheera Manager**: Abre Bagheera Manager na persoa vinculada á etiqueta ou, se non hai ningunha, na etiqueta.
  * As opcións de alias, descritas máis abaixo.
* **Códigos de formato e indicación visual**:
  * *Texto en cursiva*: Indica unha asignación parcial (a etiqueta non está presente en todos os ficheiros seleccionados).
  * Texto en azul: Indica que a etiqueta se modificou localmente pero os cambios aínda non se gardaron no ficheiro.
* **Alias de etiquetas**: Calquera etiqueta pode ter outros nomes: o alcume dunha persoa, o seu nome anterior ou artístico ou o seu nome noutro alfabeto, o nome oficial e o común dun lugar (Kinkaku-ji e Rokuon-ji), sinónimos... Os demais nomes son alias da etiqueta: gárdaos Bagheera e non se escriben nas imaxes.
  * Aparecen debaixo da súa etiqueta, tras **↪** e en cursiva atenuada. **★** marca o nome escollido como nome real, na etiqueta ou nun dos seus alias. Marcar un alias aplica a súa etiqueta.
  * A barra de busca atopa as etiquetas por calquera dos seus nomes, sen distinguir maiúsculas, acentos (*Kono* atopa *Kōno*) nin katakana de hiragana.
  * Menú dunha etiqueta: **Engadir alias...**, **Marcar como nome real** ou **Desmarcar como nome real** (se a etiqueta ten alias) e **Converter en alias de...**, que fusiona a etiqueta con outra e conserva o seu nome como alias. Menú dun alias: **Renomear alias...**, **Eliminar alias**, **Marcar como nome real** e **Usar como nome da etiqueta...**, que renomea a etiqueta ao alias e conserva o nome anterior como alias. Desde un alias tamén se pode buscar e editar a información da súa etiqueta.
  * Ao renomear unha etiqueta ofrécese **Conservar o nome anterior como alias**. Renomear sobre unha etiqueta que xa existe fusiona as dúas; se ambas teñen información distinta, escóllese cal conservar ou xúntanse.
  * As buscas dos marcadores, do historial e dos deseños, e as que lembra Bagheera Search, pasan a ter o nome novo dunha etiqueta renomeada. Unha que só ten o final do nome (`tags=Ana` por *Person/Ana*) non cambia se outras etiquetas tamén o teñen.
  * **Editar a información da etiqueta** amosa os alias, separados por punto e coma, e o nome real enriba do texto. As buscas na web e na Wikipedia, e os teus [plugins](#plugins-da-información-da-etiqueta), poden usar calquera dos nomes.
  * Ao nomear unha cara, escribir un alias dá a súa etiqueta, e a lista ofrece *alias → nome*. A lapela **Rexións** e Bagheera Search tamén atopan as etiquetas polos seus alias.
  * Nas buscas, os alias dunha etiqueta valen tamén para as súas subetiquetas: se `Travel/Xapón` ten o alias `Nihon`, `tags=Nihon` atopa as imaxes coa etiqueta `Travel/Xapón/Kyoto`. Un alias substitúe un nome completo, non un nivel dunha ruta: `tags:"Travel/Nihon/Kyoto"` non as atopa.
  * Se a etiqueta está vinculada a unha persoa en Bagheera Manager, as dúas teñen os mesmos alias: os que engades ou eliminas aquí cambian tamén na persoa.

#### Plugins da información da etiqueta

O botón **Wikipedia** da ficha busca o nome na Wikipedia. A súa frecha abre unha lista coa Wikipedia e os teus plugins: programas propios, en calquera linguaxe, que buscan o nome noutros sitios.

Un plugin é un ficheiro do cartafol `~/.local/share/iserantes/bagheera/plugins`. Se o cartafol non existe, créao; con `--data-dir`, é o cartafol `plugins` do que escollas. O ficheiro debe ter permiso de execución (`chmod +x`): un script sen el aparece na lista, pero non se pode escoller. A primeira liña dun script debe dicir con que se executa, como `#!/usr/bin/env python3`. Non cómpre reiniciar.

* **Nome**: o do ficheiro sen a súa extensión. `Open Library.sh` aparece como *Open Library*.
* **Entrada**: o nome que se busca, como único argumento. É o mesmo que usa **Buscar na web**.
* **Saída estándar**: o texto para a ficha, en Markdown e UTF-8. As imaxes cun enderezo `https://` amósanse.
* **Saída de erros**: os erros e calquera outra mensaxe.
* **Código de saída**: 0 se todo foi ben. Con calquera outro, o plugin fallou e o seu texto non se usa.

Un plugin execútase no cartafol dos plugins. Os ficheiros que precise poden estar nun subcartafol, onde non se buscan plugins.

Ao escoller un plugin ábrese unha xanela que o executa e amosa o que atopa. Nela pódese deter, ou cambiar o nome e volver buscar. Non hai límite de tempo, así que un plugin pode abrir a súa propia xanela, por exemplo con `kdialog`, para escoller entre varios resultados. **Aceptar** copia o texto na ficha, que non se garda ata que a gardes.

Por exemplo, este é `Open Library.sh`, que busca un escritor e precisa `curl` e `jq`:

```bash
#!/bin/bash
set -o pipefail
curl -fsSG https://openlibrary.org/search/authors.json --data-urlencode "q=$1" -d limit=1 |
jq -r '.docs[0] // empty | "# \(.name)\n\n\(.birth_date // "")\n\n" +
       "Obra principal: *\(.top_work)*\n\n" +
       "[Open Library](https://openlibrary.org/authors/\(.key))"'
```

Este exemplo usa sempre o primeiro resultado. Os [modelos](#modelos-de-plugins) deixan escoller e explican os erros.

Un plugin pode facer todo o que poidas facer ti: instala só os que sexan de confianza.

#### Modelos de plugins

Para facer o teu plugin, parte dun destes modelos. Os dous fan o mesmo e funcionan tal como están: buscan un escritor en Open Library, deixan escoller se hai varios e avisan dos erros.

* [plugin_template.py](plugins/plugin_template.py), en Python. Non precisa nada máis.
* [plugin_template.sh](plugins/plugin_template.sh), en Bash. Precisa `curl` e `jq`.

1. Garda unha copia no cartafol dos plugins, co nome que queiras ver na lista, como `Open Library.py`.
2. Dálle permiso de execución: `chmod +x "Open Library.py"`.
3. Cambia a súa primeira parte, que ten todo o que depende do sitio: o enderezo, a función `search`, que busca o nome e dá os resultados, e a función `card`, que dá o texto do escollido. A segunda parte serve para calquera plugin.

Para probalo, abre un terminal nese cartafol e executa `./"Open Library.py" "Arthur C. Clarke"`. Despois, `echo $?` amosa o código de saída.

Isto é o que debe facer un plugin en cada caso, e o que fan os modelos:

| Que ocorre | Que fai o plugin | Código de saída | Que amosa Bagheera |
| --- | --- | --- | --- |
| Hai un resultado | Escribe o seu texto | 0 | O texto |
| Hai varios | Abre unha xanela de `kdialog` e escribe o texto do escollido | 0 | O texto |
| Hai varios e falta `kdialog` | Escribe o texto do primeiro, e un aviso na saída de erros | 0 | O texto e o aviso |
| Non se escolle ningún | Escribe só unha mensaxe na saída de erros | 0 | «Sen resultados» e a mensaxe |
| Non hai ningún | Non escribe nada | 0 | «Sen resultados» |
| Non hai conexión, o sitio tarda demasiado ou dá un erro, ou a súa resposta non é a esperada | Escribe o motivo na saída de erros | 1 | Que fallou, e o motivo |
| `kdialog` falla ou, en Bash, falta `curl` ou `jq` | Escribe o motivo na saída de erros | 1 | Que fallou, e o motivo |
| Execútase nun terminal sen un nome | Escribe como se usa na saída de erros | 2 | Nada: Bagheera sempre dá un nome |

Ao deter un plugin, el e os programas que abrise reciben o sinal `SIGTERM`, e `SIGKILL` se seguen 2 segundos despois. Se o teu crea ficheiros temporais, bórraos ao recibir o primeiro.

#### Información

Permite consultar e editar os datos xerais das imaxes seleccionadas.

![Bagheera Image Viewer - Lapela Información](BagheeraView%20-%20information%20(gl).png)

* **Puntuación**: Asigna unha valoración de 0 a 5 estrelas, con medias estrelas. Cada clic nunha estrela cambia o seu estado (Completa -> Media -> Sen valoración).
* **Comentario**: Campo de texto para engadir ou editar observacións.
* **Aplicar Cambios**: Garda a valoración ou os comentarios modificados. O botón só se amosa cando hai algo que gardar.
* **Valores distintos**: Se as imaxes seleccionadas teñen valoracións ou comentarios diferentes, o nome do campo amósase en vermello. Ao aplicar, todas reciben o valor amosado.

### 3.2. Lapela Explorar

Agrupa as lapelas **Filtro**, **Marcadores**, **Historial** e **Rexións**.

#### Filtro

Permite acoutar os resultados amosados na grella de miniaturas.

![Bagheera Image Viewer - Lapela Filtro](BagheeraView%20-%20filter%20(gl).png)

Na captura amósanse as imaxes coa etiqueta de solpor e exclúense as de praia coa columna **NON**. Debaixo indícase cantos elementos quedan ocultos e cantos visibles.

* **Filtrar por nome de ficheiro**: Campo para buscar ficheiros por texto (non distingue entre maiúsculas e minúsculas).
* **Amosar ficheiros por extensión**: Amosa as extensións detectadas durante o escaneo. Podes desmarcar formatos para ocultalos da vista.
* **Buscador de etiquetas**: Filtra a listaxe de etiquetas da parte inferior.
* **Modo de combinación de etiquetas (E / OU)**:
  * **E**: Amosa unicamente as imaxes que conteñan **todas** as etiquetas seleccionadas.
  * **OU**: Amosa as imaxes que conteñan **polo menos unha** das etiquetas seleccionadas.
  * Os filtros de nome, extensión e etiqueta actúan de forma acumulativa (unha imaxe debe cumprir todos os criterios activos para amosarse).
* **Inverter**: Inverte as caixas de inclusión das etiquetas. Non cambia as da columna **NON**.
* **Limpar**: Restablece os filtros de etiquetas e volve activar todas as extensións. O texto do filtro por nome non se borra.
* **Estatísticas do filtro**: Amosa cantas imaxes quedan ocultas polos filtros activos.
* **Táboa de etiquetas**: Listaxe coas etiquetas das imaxes amosadas e o seu número de imaxes.
  * **Columna Etiqueta**: Marca a caixa para incluír as imaxes con esta etiqueta.
  * **Columna NON**: Marca a caixa para **excluír** as imaxes que teñan esta etiqueta (activar unha caixa desmarca automaticamente a oposta).
  * **Clic dereito sobre unha etiqueta**: **Engadir etiqueta aos ficheiros** e **Quitar etiqueta dos ficheiros** engaden a etiqueta a todos os ficheiros amosados ou quítana deles. Os ficheiros ocultos polos filtros ou en grupos pregados non cambian. **Engadir etiqueta aos ficheiros seleccionados** e **Quitar etiqueta dos ficheiros seleccionados** fan o mesmo só cos seleccionados. Mentres se amosan as miniaturas de rexións, os ficheiros son as imaxes desas rexións. Estes cambios non se poden desfacer: as dúas primeiras opcións indican o número de ficheiros e piden confirmación antes de cambialos.
  * **Clic dereito sobre unha etiqueta de rexión** (unha etiqueta baixo as etiquetas raíz dun tipo de rexión, como `People/Xan`): a opción **Amosar rexións de '...'** abre as miniaturas das rexións desa etiqueta.

#### Marcadores

Permite gardar e administrar buscas frecuentes.

![Bagheera Image Viewer - Lapela Marcadores](BagheeraView%20-%20bookmarks%20(gl).png)

* **Buscador**: Filtra os marcadores polo seu comentario e polo nome dos seus cartafoles. Dun cartafol atopado amósase todo o contido.
* **Árbore de marcadores**: Amosa o comentario, a consulta, o atallo de teclado, a agrupación e a orde de cada marcador. Un dobre clic cárgao. Os marcadores pódense agrupar en cartafoles, tamén dentro doutros: arrastra un marcador ou un cartafol sobre outro para metelo nel, ou entre dous elementos para cambialo de sitio. Se arrastras un cartafol a carón doutro co mesmo nome, únense. Os cartafoles pregados lémbranse entre sesións.
* **Cargar**: Executa a busca do marcador seleccionado, coa súa agrupación e a súa orde.
* **Engadir**: Garda a busca actual como un marcador novo, xunto coa agrupación e a orde en uso (pide un comentario descritivo). Vai ao cartafol seleccionado ou ao do marcador seleccionado; para engadilo fóra dos cartafoles, fai clic antes nunha zona baleira da lista.
* **Novo cartafol**: Crea un cartafol no mesmo sitio onde iría un marcador novo.
* **Sobrescribir**: Substitúe a consulta, a agrupación e a orde do marcador seleccionado polas actuais.
* **Editar**: Modifica o comentario, a consulta, o grupo e a orde. Con **(Manter actual)**, o marcador non cambia esa opción ao cargalo; os marcadores antigos sen estes datos funcionan igual. Cun cartafol seleccionado, cambia o seu nome.
* **Atallo**: Asigna unha combinación de teclas para cargar o marcador desde calquera xanela da aplicación.
* **Eliminar**: Borra o marcador seleccionado, ou o cartafol seleccionado con todo o que contén; se non está baleiro, pregunta antes.
* **Subir / Baixar**: Reordena os marcadores e os cartafoles dentro do seu cartafol.

#### Historial

Garda un rexistro das buscas e dos cartafoles abertos recentemente.

* **Táboa de historial**: Amosa o historial coas consultas executadas e a data de acceso.
* **Dobre clic**: Volve executar a busca do historial seleccionada.
* **Limpar Todo**: Baleira o historial por completo.
* **Eliminar Seleccionados**: Elimina a entrada seleccionada. Tamén está no menú contextual.
* **Eliminar Antiguos**: Elimina a entrada seleccionada e todas as máis antigas.

#### Rexións

Amosa como miniaturas as rexións (rostros, mascotas, corpos, obxectos e lugares) gardadas nas imaxes do cartafol ou da busca actual, en lugar das miniaturas das imaxes. Só se usan as imaxes que pasan os filtros activos.

![Bagheera Image Viewer - Lapela Rexións](BagheeraView%20-%20regions%20(gl).png)

* **Só nas imaxes amosadas**: Marcada por defecto, as rexións saen das imaxes do cartafol ou da busca actual, como se describe arriba. Se se desmarca, amósanse as rexións de todas as imaxes da biblioteca: as do seu ámbito activo (ver [Biblioteca](#76-biblioteca)), cos ficheiros e cartafoles ocultos só se o indican as opcións do Escáner. Os cartafoles percórrense de novo cada vez que se desmarca a opción, cambia o ámbito activo ou cambian esas opcións; a opción lémbrase entre sesións.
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

Un deseño garda o tamaño e a posición da xanela principal e dos visores abertos, coa busca e as imaxes que amosaban. Pódense gardar, editar e restaurar en X11 ou KDE Wayland. En Wayland, KWin proporciona a xeometría real do marco de cada xanela ao gardar e os scripts de KWin aplícana ao restaurar. As coordenadas gardadas con outra configuración de pantallas ou de servidor gráfico poden requirir axustes manuais.

![Bagheera Image Viewer - Lapela Deseños](BagheeraView%20-%20layouts%20(gl).png)

* **Táboa de deseños**: Lista os deseños gardados co seu nome e data de modificación.
* **Cargar**: Aplica o deseño seleccionado.
* **Crear**: Garda a disposición de xanelas actual cun nome novo.
* **Gardar**: Actualiza o deseño seleccionado coa disposición de xanelas actual, despois de confirmar.
* **Renomear o deseño seleccionado**, **Copiar** e **Eliminar**: Cambian o nome do deseño, duplícano con outro nome ou bórrano.

Sen abrir a lapela, `S` garda a disposición actual (pide un nome, novo ou existente) e `L` abre unha lista para cargar un deseño, que se pode ordenar por último uso, nome ou data de creación. Tamén se pode cargar escribindo `layout:/nome` na barra de busca ou na liña de comandos.

### 3.4. Lapela Mapas

Amosa nun mapa interactivo a localización GPS das imaxes seleccionadas. Require QtWebEngine e conexión a Internet.

![Bagheera Image Viewer - Lapela Mapas](BagheeraView%20-%20maps%20(gl).png)

As marcas vermellas indican onde se tomaron as fotos seleccionadas na grella. Un clic nunha marca selecciona a súa foto. Enriba do mapa indícase cantas das fotos seleccionadas teñen datos GPS e debaixo, cales non os teñen.

* **Campo de busca de mapas**: Acepta coordenadas decimais (`38.199083, 128.466750`), coordenadas sesaxesimais DMS (`38°11'56.7"N 128°28'00.3"E`), códigos Google Plus Code ou nomes de lugares (mediante a API de Nominatim). Preme `Intro` ou o botón do marcador para buscar.
* **Marcador de resultado**: As buscas engaden un marcador temporal no mapa. Fai clic sobre el para eliminalo. Se a edición de localización non está activa, facer clic en calquera punto do mapa crea tamén un marcador temporal.
* **Abrir en Google Maps**: Abre a localización na web de Google Maps. Se as imaxes seleccionadas teñen coordenadas distintas, amósase un diálogo para escoller cal abrir.
* **Establecer / editar localización**: Activa a edición: fai clic no mapa para asignar ese punto a todas as imaxes seleccionadas, ou clic dereito para cancelar. Require a libraría `exiv2`. Se unha foto se move máis de 100 metros, quítanse os datos do lugar anterior, como a altitude; os nomes do lugar, se os ten, non cambian.
* **Copiar localización**: Copia a posición dunha imaxe ou dun marcador temporal a outras imaxes seleccionadas (podendo escoller se aplicar os cambios a todas ou só ás fotos sen coordenadas GPS).
* **Eliminar localización GPS**: Elimina todos os datos GPS da foto. Se ten tamén os nomes do lugar, como a cidade e o país, pregunta se queres quitalos. Actúa sobre unha soa foto seleccionada.

Se existe un marcador temporal, pódese usar como orixe para copiar coordenadas. Ao buscar unha localización, o mapa reencádrase a un radio aproximado de 1 km (unicamente se a vista actual era máis ampla, para non afastar o zoom se xa estabas máis preto).

## 4. Visor de imaxes

O visor ábrese nunha xanela independente ao facer dobre clic sobre calquera miniatura ou ao abrir unha imaxe directamente. Pódense ter varios visores abertos á vez; `Maiús+Q` péchaos todos.

![Bagheera Image Viewer - Visor con rexións e tira de imaxes](BagheeraView%20-%20viewer%20(gl).png)

Case todas as funcións están no seu menú contextual (clic dereito sobre a imaxe) e teñen un atallo de teclado, que se pode cambiar (ver [Atallos de teclado](#8-atallos-de-teclado)).

![Bagheera Image Viewer - Menú contextual do visor](BagheeraView%20-%20viewer%20menu%20(gl).png)

A barra de estado inferior amosa a posición na lista, as dimensións da imaxe, o zoom e as etiquetas. `F3` amósaa ou agóchaa.

### 4.1. Navegación

* **Imaxe seguinte / anterior**: `Espazo` e `Retroceso`, `Av Páx` e `Re Páx`, ou a roda do rato. A selección da grella segue a imaxe amosada.
* **Primeira / Última imaxe**: `Inicio` e `Fin`.
* **Desprazar a imaxe**: Cando non cabe na xanela, arrástraa co rato.
* **Pausar Animación** (`Maiús+P`): Detén ou continúa as imaxes animadas.
* **Amosar/Ocultar xanela principal** (`Ctrl+H`): Útil cando o visor se abriu directamente cunha imaxe.

### 4.2. Zoom

* **Achegar / Afastar**: Usa os atallos `+` / `-`, a roda do rato xunto coa tecla `Ctrl`, ou as opcións do menú **Zoom**.
* **Restablecer zoom** (`Z`): Amosa a imaxe ao 100 % do seu tamaño real.
* **Axustar á Pantalla / Tamaño Real**: No menú **Zoom**, alterna entre encadrar a imaxe completa e o seu tamaño real.
* **Dobre clic sobre unha rexión**: Amplía e centra esa rexión.

### 4.3. Pantalla completa

`F11`, ou un dobre clic sobre a imaxe fóra dunha rexión, activa e desactiva a pantalla completa. O cursor e a barra de estado agóchanse despois duns segundos de inactividade. `Esc` sae da pantalla completa e, se non está activa, pecha o visor.

### 4.4. Presentación de diapositivas

* **Iniciar Presentación** (`F6`): Avanza automaticamente polas imaxes segundo o intervalo configurado. O título da xanela amosa **[Presentación]**.
* **Iniciar Presentación Inversa** (`Maiús+F6`): Percorre as imaxes cara atrás.
* **Establecer Intervalo...**: Axusta o tempo de cada imaxe na pantalla, de 1 a 3600 segundos (3 por defecto).

Durante a presentación só funcionan as teclas que a deteñen, a pantalla completa e `Esc`. Agarda mentres hai un menú ou un diálogo aberto. Non está dispoñible ao comparar varias imaxes.

### 4.5. Tira de miniaturas (Filmstrip)

Franxa de miniaturas nun bordo do visor coas imaxes da lista. Fai clic nunha para amosala, ou arrástraa a outra aplicación. Ao abrir unha imaxe directamente, a tira complétase coas demais do seu cartafol.

* **Amosar Tira de Imaxes** (`F4`): Activa ou desactiva a franxa.
* **Menú contextual**: Copia ao portapapeis a imaxe ou a súa ruta.
* **Posición**: Escóllese nas Opcións (Abaixo, Esquerda, Arriba ou Dereita) e aplícase aos visores que se abran despois.

### 4.6. Detección de rexións

Unha rexión é un cadro con nome sobre unha cara, unha mascota, un corpo, un obxecto ou un lugar. O seu nome é unha etiqueta da imaxe, e as rexións gárdanse nos metadatos do ficheiro (require a libraría `exiv2`).

**Amosar e detectar**

* **Amosar Rostros e outras rexións** (`F8`; `F7` desde a xanela principal): Amosa ou agocha os cadros e os seus nomes. A cor depende do tipo de rexión.
* **Detectar caras** (`F`) e **Detectar mascotas** (`P`): Analizan a imaxe e engaden as rexións atopadas.
* **Nome das rexións detectadas**: Co recoñecemento de persoas activado, unha cara coñecida recibe a súa etiqueta sen preguntar. Para as demais pídese un nome ou asígnase a etiqueta de persoa non recoñecida, segundo as Opcións. Ao nomear unha cara, Bagheera apréndea para as seguintes imaxes.

**Engadir á man**

* **Arrastrar co botón esquerdo**, coas rexións á vista: Debuxa unha rexión. O tipo é **Cara**, salvo que escollas antes **Engadir mascota**, **Engadir corpo**, **Engadir obxecto** ou **Engadir lugar** no menú **Xestión de rexións**; a barra de estado indica o tipo da próxima rexión.
* **Arrastrar co botón central**, en calquera momento: Debuxa unha rexión e pregunta o tipo. Con `Ctrl` premido tamén se pregunta ao usar o botón esquerdo.
* **`Maiús` ao debuxar**: Reutiliza o último nome, sen preguntar.

**Modificar**

* **Mover ou cambiar o tamaño**: Arrastra a rexión ou os seus bordos.
* **Renomear rexión**: Cambia a etiqueta asignada a unha rexión. Tamén se abre cun clic no seu nome.
* **Eliminar rexión**: Borra a rexión.
* **Amosar todas as rexións de '...'**: Abre na xanela principal as miniaturas das rexións desa etiqueta (ver [Rexións](#rexións)).
* **Eliminar datos de recoñecemento de persoas** (só rostros): Elimina o rexistro asociado á rexión. Se non está vinculado directamente, volve identificar o rostro e só o elimina se coincide co nome asignado.
* **Ampliar a rexión resaltada** (`Maiús+Z`): Cando o visor se abriu desde as miniaturas de rexións, amplía e centra a vista na rexión resaltada.

Para detectar rexións en moitas imaxes á vez, usa **Buscar persoas e mascotas** no menú principal (ver sección 6.3).

### 4.7. Edición e manipulación

* **Xirar á esquerda / dereita** (`Ctrl+-` / `Ctrl++`) e **Voltear** en horizontal ou vertical: No menú **Manipular vista**. Só cambian a imaxe na pantalla, non o ficheiro. Para modificar o ficheiro, usa **Modificar imaxe** no menú das miniaturas (sección 5.1).
* **Modo Recorte** (`C`): Permite seleccionar unha zona da imaxe arrastrando co rato. A selección pódese mover e axustar cos seus tiradores; mantén premida a tecla `Maiús` para conservar a relación de aspecto. A barra de estado amosa **[RECORTE]**.

![Bagheera Image Viewer - Modo recorte](BagheeraView%20-%20crop%20(gl).png)

Fai clic dereito sobre a selección para escoller:

* **Gardar Selección...** (`Ctrl+S`): Garda a área seleccionada como unha imaxe nova independente.
* **Buscar imaxes similares**: Busca usando só a área seleccionada (ver sección 5.3). O seu vector de busca calcúlase cada vez e non se garda.
* **Pechar**: Sae do modo recorte.

### 4.8. Operacións con ficheiros

* **Ver**: Abre a imaxe actual noutro visor.
* **Abrir**: Amosa as aplicacións instaladas para este tipo de ficheiro.
* **Abrir localización con Dolphin**: Abre o cartafol no xestor de ficheiros coa imaxe seleccionada.
* **Busca inversa de imaxes**: Como no menú das miniaturas (sección 5.1).
* **Renomear** (`F2`): Cambia o nome do ficheiro da imaxe actual.
* **Portapapeis**: Copia a imaxe, a ruta do ficheiro ou a do seu cartafol.
* **Mover á papeleira** (`Supr`) e **eliminar permanentemente** (`Maiús+Supr`): Non están no menú. Borran a imaxe que amosa o visor (ao comparar varias, a do panel activo), aínda que na xanela principal haxa outras seleccionadas.

### 4.9. Diálogo de propiedades

Ábrese con `Alt+Intro` e ten tres lapelas:

![Bagheera Image Viewer - Propiedades dunha imaxe](BagheeraView%20-%20properties%20(gl).png)

* **Xeral**: Nome, localización, tamaño, datas, dimensións, formato e outros datos do ficheiro. Se a data de modificación non coincide coa data de captura EXIF, podes axustar a data e a hora e premer **Asignar data EXIF** para aplicala ao ficheiro.
* **Metadatos**: Atributos estendidos do ficheiro (*xattr*), como as etiquetas, a valoración e o comentario.
* **EXIF**: Metadatos EXIF, XMP e IPTC incluídos na imaxe (require a libraría `exiv2`).

En **Metadatos** e **EXIF**, un dobre clic edita un valor, e os botóns engaden unha propiedade, eliminan as seleccionadas, bórranas todas, gardan os cambios ou cancélanos. Só se escribe o que cambiaches.

* Unha propiedade con varios valores, como as palabras clave, amósaos separados por comas. Pon entre comiñas un valor que conteña unha coma: `"mar, sol", praia`.
* Os atributos que non son texto, como os que garda Samba, pódense eliminar, pero non editar.

### 4.10. Comparar imaxes

O visor pode amosar dúas, tres ou catro imaxes á vez: a actual e as seguintes da lista. Se non hai seguintes dabondo, os demais paneis amosan as anteriores e, se non hai máis imaxes, repítese a actual. As imaxes axústanse aos seus paneis. Para cambiar a dun panel, fai clic nel e pasa á seguinte ou á anterior.

![Bagheera Image Viewer - Comparación de catro imaxes](BagheeraView%20-%20compare%20(gl).png)

* **Vista única** (`Alt+F1`), **Comparar 2 imaxes** (`Alt+F2`), **Comparar 3 imaxes** (`Alt+F3`) e **Comparar 4 imaxes** (`Alt+F4`): Cambian o número de paneis, comezando pola imaxe do panel activo, o último no que fixeses clic. Os atallos e o menú actúan sobre ese panel. Se o escritorio usa esas teclas (en KDE Plasma, `Alt+F4` pecha a xanela e `Alt+F3` abre o seu menú), `Alt+1` a `Alt+4` fan o mesmo.
* **Vincular Paneis** (`Alt+L`): O zoom e o desprazamento aplícanse a todos os paneis á vez. A barra de estado amosa **[Vencellado]** ou **[Desvencellado]**.

### 4.11. Etiquetas rápidas e valoración

* **Etiquetas rápidas** (`T`): Abre un menú coas etiquetas usadas recentemente e as engadidas aos accesos rápidos. As que xa ten a imaxe aparecen marcadas. Un clic ou `Espazo` ponas ou quítaas e o menú segue aberto para escoller varias. **Engadir etiqueta** (`A`) permite escribir outra.
* **Valoración**: As teclas `1` a `9` e `0` asignan de 1 a 10 (medias estrelas) e `Ctrl+0` elimínaa. Tamén está no menú contextual.

## 5. Menús contextuais

### 5.1. Menú contextual de miniaturas (Clic dereito sobre unha miniatura)

![Bagheera Image Viewer - Menú contextual de miniaturas](BagheeraView%20-%20context%20menu%20(gl).png)

**Renomear**, **Mover a**, **Copiar a**, **Mover á Papeleira**, **Eliminar**, **Etiquetas rápidas** e **Exportar metadatos ás imaxes** actúan sobre todas as imaxes seleccionadas; as demais accións, sobre a primeira delas.

* **Ver**: Abre a imaxe no visor, que permite percorrer todas as da grella.
* **Submenú Seleccionar**: **Seleccionar Todo** (`Ctrl+A`), **Non Seleccionar Nada** (`Ctrl+Maiús+A`) e **Inverter Selección** (`Ctrl+I`).
* **Submenú Abrir**: Amosa as aplicacións instaladas para o tipo de ficheiro.
* **Abrir con Visor a Pantalla Completa**: Abre a imaxe no visor a pantalla completa.
* **Abrir e buscar na localización**: Escanea o cartafol que a contén e establéceo como a busca activa.
* **Abrir localización con Dolphin**: Abre o cartafol no xestor de ficheiros coa imaxe seleccionada.
* **Busca inversa de imaxes**: Envía a imaxe directamente a todos os motores dispoñibles ou a Bing, Google, TinEye ou Yandex, e abre os seus resultados no navegador, sen pasar por ningún aloxamento intermedio. Antes pide confirmación, porque os buscadores poden conservar a imaxe. Google Lens recibe a imaxe desde o propio navegador, mediante unha pequena páxina local. Está dispoñible nos menús contextuais de miniaturas e do visor.
* **Etiquetas rápidas**: Pon ou quita as etiquetas usadas recentemente (ver sección 4.11).
* **Comparar**: Só aparece con exactamente dúas imaxes seleccionadas. Ver sección 5.4.
* **Buscar imaxes similares**: Ver sección 5.3.
* **Renomear...** (`F2`): Cambia o nome do ficheiro. Con varias imaxes seleccionadas, pídeo para cada unha.
* **Mover a...** e **Copiar a...**: Trasladan ou duplican as imaxes noutro cartafol.
* **Submenú Modificar imaxe**: **Xirar** á esquerda ou á dereita e **Voltear** en horizontal ou vertical. Cambian o ficheiro no disco. Funciona con ficheiros JPEG (require `exiftool`), PNG, BMP e TIFF, non con RAW; se non é seguro modificar unha imaxe, avísase e non se toca. A súa data de modificación avanza dous segundos, para que outros programas noten que cambiou. **Exportar metadatos ás imaxes...**: Ver sección 5.5.
* **Mover á Papeleira** (`Supr`): Envía os ficheiros á papeleira.
* **Eliminar** (`Maiús+Supr`): Borra os ficheiros de forma permanente, despois de confirmar.
* **Submenú Portapapeis**: Copia a imaxe, a ruta do ficheiro ou a ruta do seu cartafol.
* **Rexenerar Miniatura**: Forza a recreación da miniatura da imaxe.
* **Propiedades**: Abre o diálogo de propiedades (ver sección 4.9).

Ao renomear, mover ou copiar sobre un ficheiro que xa existe, pregúntase antes de sobrescribilo.

### 5.2. Menú contextual de grupo (Clic dereito sobre a cabeceira dun grupo)

* **Contraer/Expandir Grupo**: Amosa ou oculta as miniaturas que pertencen a ese grupo.
* **Seleccionar Todo**, **Non Seleccionar Nada** e **Inverter Selección**: Actúan só sobre as imaxes do grupo, sen cambiar a selección dos demais.

### 5.3. Buscar imaxes similares

Busca as imaxes que máis se parecen á escollida segundo un modelo de IA. Ábrese desde o menú dunha miniatura ou, para buscar só cunha parte da imaxe, desde o menú do recorte do visor. Necesita as librarías `faiss` e `mediapipe`; a primeira vez descárgase o modelo.

![Bagheera Image Viewer - Imaxes similares](BagheeraView%20-%20similar%20images%20(gl).png)

* **Umbral de similitude**: Parecido mínimo dos resultados, do 40 ao 100 % (65 % por defecto). Preme **Buscar de novo** despois de cambialo.
* **Buscar de novo**: Repite a busca. Se seleccionaches outra imaxe na xanela principal, busca as similares a esa; se non, volve usar a mesma imaxe ou o mesmo recorte. O título da xanela amosa a imaxe buscada.
* **Buscar só nas imaxes mostradas**: Marcada por defecto, busca nas imaxes da grella. Se se desmarca, busca na biblioteca (o seu ámbito activo, ver [Biblioteca](#76-biblioteca)).
* **Resultados**: A táboa amosa a porcentaxe de similitude de cada imaxe. Ao seleccionar unha, vese á dereita; os nomes longos acúrtanse e amósanse enteiros ao pasar o rato.
* **Menú contextual**: Ver ou abrir a imaxe, abrir a súa localización, comparala coa imaxe buscada (ver sección 5.4), etiquetas rápidas, valoración, rexións, portapapeis, papeleira, eliminar e propiedades.
* **Zoom**: `+`, `-` ou `Ctrl` + roda; `Z` restabléceo e `Ctrl+Z` alterna o axuste á pantalla.

Os vectores calculados gárdanse, así que as buscas seguintes sobre as mesmas imaxes son moito máis rápidas.

### 5.4. Comparar dúas imaxes

**Comparar** abre unha xanela con dúas imaxes: as seleccionadas na grella ou, desde a xanela de imaxes similares, a imaxe buscada e o resultado seleccionado. Require a libraría `imagehash`.

Funciona como o xestor de duplicados (ver sección 6.2.1), coas mesmas vistas, accións e atallos, pero sen a lista de parellas, *Manter Ambas*, *Manter Grupo* nin *Omitir*. A imaxe máis recente queda á esquerda.

* **Desfacer** (`Retroceso`): ocupa o lugar do botón *Omitir* e reverte a última acción feita nesta xanela. A parella só volve quedar pendente ou ignorada se xa o estaba antes.

### 5.5. Exportar metadatos ás imaxes

Bagheera garda as etiquetas, a valoración e o comentario nos atributos estendidos do ficheiro, que outros programas poden non ler e que se perden ao enviar a imaxe ou copiala a algúns discos. **Modificar imaxe > Exportar metadatos ás imaxes...** escríbeos dentro das imaxes seleccionadas, só cando o pides (require a libraría `exiv2`). Escolle que escribir:

* **Etiquetas**: As etiquetas completas, para digiKam e Lightroom (`digiKam:TagsList` e `lr:hierarchicalSubject`), e o seu último nivel como palabras clave (`dc:subject`), que le case calquera programa. Inclúe as etiquetas de persoas.
* **Nomes das persoas**: As persoas vinculadas ás etiquetas da imaxe en Bagheera Manager, as das etiquetas baixo as raíces de caras e corpos, e os nomes das caras (`PersonInImage`). Unha persoa vinculada a Wikidata leva tamén o seu identificador, que distingue dúas persoas co mesmo nome.
* **Comentario, como descrición**: En `dc:description`.
* **Valoración**: De 1 a 5 estrelas, en `xmp:Rating`. Media estrela conta como unha.

Se a imaxe xa ten os mesmos datos noutros sitios, como as palabras clave de IPTC ou as demais listas de digiKam, tamén se actualizan.

O que escribiron outros programas consérvase, e ao final lístanse as imaxes que teñen algo distinto de Bagheera. Marca **Substituír o que escribiron outros programas** para deixar só o que ten Bagheera, por exemplo se as imaxes conservan etiquetas ás que lles cambiaches o nome. Onde Bagheera non ten nada, non se substitúe nada.

Exporta de novo despois de cambiar as etiquetas: o que quitases en Bagheera quítase tamén das imaxes, e as que non teñen cambios non se escriben. Os ficheiros conservan a súa data e as súas parellas de duplicados ignoradas. Escríbense as imaxes JPEG, PNG, WebP, TIFF e JPEG 2000; as RAW, GIF, BMP e HEIC, non.

Os nomes das persoas van en cada copia da imaxe que compartas.

## 6. Menú principal

Accédese mediante o botón de menú (tres barras horizontais) situado ao final da barra de busca.

![Bagheera Image Viewer - Menú principal](BagheeraView%20-%20main%20menu%20(gl).png)

As primeiras opcións abren cada lapela do panel lateral (sección 3). As demais descríbense a continuación. **Configurar Atallos de Teclado...** explícase na [sección 8](#8-atallos-de-teclado).

### 6.1. Xestión da caché

* **Limpar caché (N elementos, N MB, N MB en disco)**: Elimina todas as miniaturas gardadas na memoria RAM e no disco duro. Esta acción non se pode desfacer.
* **Mantemento de caché**: Elimina as miniaturas orfas de ficheiros que se borraron ou se moveron fóra da aplicación, xunto cos datos antigos de metadatos e cartafoles. Faise en segundo plano, co progreso na barra de estado. Consérvanse as entradas de ficheiros en cartafoles non dispoñibles, como unha unidade desconectada; as dun cartafol borrado dunha unidade que segue conectada elimínanse. As entradas das imaxes borradas desde Bagheera, ou con outro programa mentres se amosan, elimínanse soas.

### 6.2. Detección de duplicados

*(Require que a libraría `imagehash` estea instalada no sistema)*

* **Detectar na procura actual**: Analiza unicamente as imaxes visibles na grella nese momento.
* **Detectar na procura actual ignorando a caché**: Recalcula todas as pegadas dixitais (*hashes*) das imaxes visibles, sen usar os datos gardados.
* **Detectar en todos os ficheiros**: Busca duplicados nas imaxes da biblioteca (o seu ámbito activo, ver [Biblioteca](#76-biblioteca)).
* **Detectar en todos os ficheiros ignorando a caché**: Recalcula as pegadas de todas as imaxes da biblioteca.
* **Revisar parellas ignoradas**: Abre unha xanela para xestionar as parellas marcadas previamente como ignoradas. Nela, o botón *Omitir* pasa a ser **Eliminar de ignorados**.
* **Borrar todas as parellas ignoradas**: Esquece todas as parellas ignoradas, despois de confirmar. Volveranse detectar na próxima análise.
* **Mantemento de hashes**: Elimina os hashes, as parellas pendentes e ignoradas e os vectores de similitude de imaxes que xa non existen e reconstrúe a árbore de busca interna (*BK-Tree*). Se unha imaxe se moveu con outro programa e aínda non se detectou no seu novo cartafol, as súas parellas volveranse detectar. Tamén volve calcular a similitude das parellas gardadas ao 100 % por versións anteriores, que poden ser dúas fotos dunha ráfaga; as ignoradas que xa non se detectarían (tampouco coa comparación por IA, se está activada) elimínanse só se o confirmas. Faise en segundo plano, co progreso na barra de estado. Consérvanse os rexistros de ficheiros en cartafoles non dispoñibles, como unha unidade desconectada; os dun cartafol borrado dunha unidade que segue conectada elimínanse. Se a maior parte do ficheiro da base de datos é espazo libre, redúcese o seu tamaño.
* **Limpar hashes (N elementos, N MB en disco)**: Elimina todos os hashes e as parellas pendentes de revisar, que se volverán calcular nas próximas deteccións. As parellas ignoradas consérvanse. Esta acción non se pode desfacer.

#### 6.2.1. Xestor de duplicados

![Bagheera Image Viewer - Xestor de duplicados, lado a lado](BagheeraView%20-%20duplicates%20(gl).png)

A lista da esquerda amosa as parellas atopadas, con estas columnas: o tipo (**Duplicado** pola súa pegada, **Similar** por IA ou **Ambos**), as porcentaxes **% Hash** e **% IA**, o **Grupo** e os nomes dos ficheiros. O despregable que hai sobre ela limítaa a **Só duplicados**, **Só similares** ou **Confirmados por ambos**. Cada imaxe ten un menú contextual coas accións habituais.

A interface ofrece dous modos de comparación:

* **Lado a lado** (*Side by Side*): Amosa as dúas imaxes en paneis paralelos con zoom e desprazamento sincronizados se o botón **Vincular paneis** está activo (pódese alternar coa tecla `L`).
* **Superposición** (*Overlay*): Amosa ambas as imaxes integradas na mesma vista mediante 4 submodos:
  * **Alternar** (*Toggle*): Amosa unha imaxe de cada vez; preme `Tab` ou fai dobre clic para alternar entre elas.
  * **Cortinilla** (*Split*): Un separador vertical que se pode arrastrar permite descubrir unha imaxe a cada lado.
  * **Diferencia** (*Difference*): Resalta en tempo real a diferenza de píxeles entre as dúas tomas.
  * **Opacidade** (*Opacity*): Un control desprazable regula a transparencia da capa superior (0-100%).

![Bagheera Image Viewer - Xestor de duplicados, superposición](BagheeraView%20-%20duplicates%20overlay%20(gl).png)

Controis no modo superposición:

* **Roda do rato / Arrastrar**: Despraza as dúas imaxes ao mesmo tempo.
* **Maiús + Roda / Arrastrar**: Despraza só a imaxe superior.
* **Ctrl + Roda / Arrastrar**: Despraza só a imaxe inferior.
* **Dobre clic**: Alterna entre axustar á xanela e ver a tamaño real (escala 1:1).
* **Tecla Z**: Restablece a vista (volve centrar a barra divisoria ou axusta a opacidade ao 50%).
* **Tecla S**: Intercambia a posición das dúas capas (superior/inferior).

Barra de accións inferior:

* **Papeleira Esquerda / Papeleira Dereita** (`U` / `I`): Envían a imaxe do panel correspondente á papeleira. As súas parellas ignoradas consérvanse ata o próximo mantemento de hashes: seguen ignoradas se a imaxe se restaura, con *Desfacer* ou con outro programa. As dunha imaxe borrada desde as miniaturas esquécense, así que volven aparecer.
* **Sobrescribir** (`W`): A imaxe do panel activo (en **Alternar**, a que se ve) toma o nome da outra e substitúea (pide confirmación previa amosando as dúas rutas). O ficheiro substituído envíase sempre á papeleira antes de mover o outro, polo que se pode recuperar.
* **Manter Ambas (Ignorar)** (`O`) e **Omitir** (`P`): Dan por resolta a parella de imaxes actual e avanzan á seguinte. *Manter Ambas* marca a parella como ignorada para que non volva aparecer en análises posteriores.
  * **Ctrl + clic** en *Manter Ambas*: ignora dunha vez todas as parellas da lista.
  * **Ignorados deducidos**: se se conservan dúas parellas que comparten unha imaxe (A-B e B-C), a terceira parella (A-C) tamén se ignora, sempre que non sexa máis parecida que as outras dúas nin un duplicado exacto. Contan tamén as parellas ignoradas en sesións anteriores e as deducións encadéanse. Un aviso baixo a lista indica cantas parellas se deduciron; *Desfacer* revérteas xunto coa parella que as provocou. Pódese desactivar nas Opcións (ver sección 7.7).
* **Manter Grupo** (`G`): ignora dunha vez todas as parellas do grupo da parella actual que estean visibles co filtro de tipo activo. Só está activo se o grupo ten máis dunha parella.
* **Desfacer** (`Retroceso`), no menú despregable do botón *Omitir*: reverte a última acción feita mentres a xanela segue aberta, e pódese repetir para reverter as anteriores. A entrada do menú indica que acción vai reverter. As parellas volven á lista no seu sitio:
  * **Omitir**: a parella volve á lista.
  * **Manter Ambas / Manter Grupo** (incluídas as parellas deducidas e todo un bloque ignorado con Ctrl + clic): as parellas retíranse de ignorados e volven quedar pendentes.
  * **Enviar á papeleira** (botóns ou menú contextual): a imaxe recupérase da papeleira ao seu cartafol orixinal e volven todas as parellas das que formaba parte. Unha imaxe borrada permanentemente non se pode recuperar.
  * **Sobrescribir**: a imaxe renomeada recupera o seu nome anterior (se se usou unha copia, a copia elimínase) e a imaxe substituída recupérase da papeleira.
  * **Eliminar de ignorados** (ao revisar as parellas ignoradas): a parella volve quedar ignorada.

  **Maiús + clic** en *Manter Ambas* tamén desfai a última acción. A xanela segue aberta ao resolver a última parella, para que tamén esa acción se poida desfacer.

A columna **Grupo** reúne as imaxes parecidas entre si (A-B, B-C, A-C...) en grupos numerados, ordenados pola súa parella máis parecida, e mantén xuntas na lista as parellas de cada grupo. As parellas que non forman parte dun grupo maior amosan un guión. Os grupos limítanse a 20 imaxes (`duplicate_group_max_size` no ficheiro de configuración, 0 = sen límite), unindo primeiro as parellas máis parecidas, para que unha cadea de imaxes lixeiramente distintas non acabe nun único grupo enorme.

As etiquetas de resolución e tamaño amosan con distinta cor cal dos dous ficheiros ofrece mellor calidade en cada apartado.

### 6.3. Rexións

![Bagheera Image Viewer - Detección de rexións por lotes](BagheeraView%20-%20batch%20regions%20(gl).png)

* **Buscar persoas e mascotas**: Abre o diálogo de detección por lotes, que detecta rostros ou mascotas en varias imaxes á vez.
  * **Rexión**: **Caras** ou **Mascotas**.
  * **Buscar só nas imaxes mostradas**: Se se desmarca, búscanse na biblioteca (o seu ámbito activo). Debaixo indícase o número de imaxes. Coa opción marcada, o lote usa a lista do momento en que empeza; os cambios posteriores de vista non o alteran.
  * **Etiqueta forzada**: Nome que reciben todas as rexións detectadas. É obrigatoria para as mascotas. Sen ela, as caras coñecidas noméanse soas e para as demais pídese o nome ou asígnase a etiqueta de persoa non recoñecida.
  * Omítense as imaxes que xa teñen unha rexión dese tipo. Require a libraría `exiv2`.
* **Mantemento do recoñecemento de persoas**: Revisa as caras de referencia do recoñecemento de persoas (as caras con nome que se usan para recoñecer a xente) e propón eliminar as que pertencen a imaxes que xa non existen, por exemplo porque se borraron ou se moveron con outro programa. As caras de imaxes en cartafoles non dispoñibles, como unha unidade desconectada, indícanse á parte e consérvanse salvo que escollas eliminalas tamén. A comprobación faise en segundo plano e non se elimina nada sen confirmación. Ao renomear, mover ou borrar imaxes desde Bagheera, as súas caras de referencia actualízanse soas.

### 6.4. Ámbito da biblioteca

Escolle o ámbito activo da biblioteca (ver [Biblioteca](#76-biblioteca)): **Biblioteca completa** ou un dos ámbitos con nome. O cambio aplícase ao momento, sen reiniciar: a detección de duplicados, a detección de rexións, o navegador de rexións e a busca de imaxes similares usan o novo ámbito, e o editor de etiquetas amosa as súas etiquetas visibles. O traballo que xa estea en marcha conserva a biblioteca coa que empezou. **Editar ámbitos da biblioteca...** abre as Opcións na lapela Biblioteca.

### 6.5. Opcións

Abre o diálogo de configuración (ver Sección 7).

### 6.6. Idioma

Cambia o idioma da aplicación: **Sistema**, English, Español ou Galego. Hai que reiniciar Bagheera para aplicar o cambio por completo.

### 6.7. Manual e Acerca de

**Manual** abre este manual no idioma da aplicación. As súas seccións están nunha
árbore á esquerda, e o campo de arriba busca no seu texto, aínda que o escribas
sen acentos: `Intro` ou `F3` vai á seguinte coincidencia e `Maiús+F3`, á anterior.
**Acerca de** amosa a versión da aplicación e a información do autor.

## 7. Opcións

O diálogo **Opcións** permite personalizar o funcionamento da aplicación. As súas lapelas son:

### 7.1. Miniaturas

![Bagheera Image Viewer - Opcións, lapela Miniaturas](BagheeraView%20-%20settings%20thumbnails%20(gl).png)

* **Intervalo refresco miniaturas (ms)**: Pausa antes de redebuxar as miniaturas ao cambiar o seu tamaño.
* **Cor de fondo de miniaturas**: Cor do fondo sobre o que se amosan.
* **Cor do nome de ficheiro**, **das etiquetas** e **da valoración**: Cores dos textos baixo cada miniatura.
* **Tamaño da fonte** do nome de ficheiro e das etiquetas.
* **Liñas** para o nome de ficheiro, para o nome de cartafol e para as etiquetas.
* **Cor de fondo** e **do texto do tooltip**: Aspecto das mensaxes flotantes das miniaturas.
* **Amosar nome de ficheiro**, **valoración** e **etiquetas**: Elementos visibles baixo cada miniatura.
* **Amosar liña de tempo dos grupos**: Amosa a barra lateral das vistas agrupadas (sección 2.2).

### 7.2. Visor de imaxes

* **Velocidade da roda do rato no visor**: Rapidez coa que a roda cambia de imaxe, de 1 a 10.
* **Redimensionar xanela automaticamente**: Adapta a xanela do visor ao contido ao facer zoom ou cambiar de imaxe.
* **Posición da Tira de Imaxes**: Abaixo, Esquerda, Arriba ou Dereita, para os visores que se abran despois.

### 7.3. Etiquetas rápidas

* **Máximo número de etiquetas recentes**: Cantas etiquetas lembra o menú **Etiquetas rápidas**.
* **Etiquetas planas**: Amosa cada etiqueta do menú **Etiquetas rápidas** co seu nome completo. Se se desmarca, o menú amosa primeiro as 5 últimas etiquetas usadas que a imaxe non ten, a máis recente primeiro, que se asignan coas teclas `1` a `5`, e despois todas esas etiquetas agrupadas en submenús polos seus niveis, en orde alfabética: `tag1/a/c` e `tag1/b` amosan un só submenú `tag1` cun submenú `a`, que contén `c`, e a entrada `b`. Seguen **Engadir etiqueta** e as etiquetas da imaxe, por nome. Marcada por defecto.
* **Lista de etiquetas rápidas**: Permite engadir (**Crear**) e quitar (**Eliminar**) etiquetas dese menú.

As etiquetas visibles da árbore de **TÓDALAS ETIQUETAS** configúranse para cada ámbito na lapela [Biblioteca](#76-biblioteca).

### 7.4. Rexións

![Bagheera Image Viewer - Opcións, lapela Rexións](BagheeraView%20-%20settings%20regions%20(gl).png)

Hai unha sublapela por tipo de rexión (**Cara**, **Mascota**, **Corpo**, **Obxecto** e **Lugar**), con estas opcións cando corresponden:

* **Etiquetas de persoa, de mascota...**: Etiquetas raíz do tipo, separadas por comas. As etiquetas que colgan delas (por exemplo, `People/Xan`) son os nomes das súas rexións. Só se admiten etiquetas de primeiro nivel, sen `/`, e cada unha pode pertencer a un único tipo.
* **Motor de detección**: Libraría usada para procesar a imaxe. MediaPipe prefírese para rostros cando está dispoñible; as rexións detectadas automaticamente (rostros e mascotas) con menos de 126 píxeles de largo ou de alto descártanse para reducir os falsos positivos.
* **Descargar Modelo**: Descarga os modelos de IA que necesita MediaPipe.
* **Cor do cadro**: Cor do marco co que se resaltan as rexións.
* **Máximo historial**: Número de nomes recentes que se ofrecen ao nomear unha rexión.
* **Usar o último nome por defecto**: Enche o cadro de nome co último usado.
* **Activar recoñecemento de persoas** (só **Cara**): Identifica as caras detectadas comparándoas coas que xa teñen nome.
* **Acción persoa non recoñecida** e **Etiqueta de persoa non recoñecida** (só **Cara**): Que facer coas caras que non se identifican: **Preguntar** o nome ou **Asignar etiqueta de persoa non recoñecida**.

A sublapela **Interface** contén:

* **Volver a 'Cara' despois da selección**: Despois de engadir unha rexión doutro tipo, a seguinte volve ser unha cara.
* **Marxe das miniaturas de rexión**: Espazo engadido arredor de cada rexión na lapela Rexións, do 0 ao 50 % do seu tamaño (0 % por defecto). Ao cambialo vólvense crear esas miniaturas.

### 7.5. Escáner

![Bagheera Image Viewer - Opcións, lapela Escáner](BagheeraView%20-%20settings%20scanner%20(gl).png)

* **Nivel Máximo de Escaneo**: Profundidade dos subcartafoles que se exploran, de 0 a 10. Con `0` só se amosa o cartafol actual (ver [Navegación por cartafoles](#22-grella-de-miniaturas)).
* **Tamaño do Lote de Escaneo**: Imaxes que se cargan en cada bloque, de 16 a 128.
* **Fíos de xeración**: Número máximo de fíos que crean miniaturas á vez, de 1 a 32.
* **Escanear directorios ocultos** e **Escanear ficheiros ocultos**: Inclúen os cartafoles e os ficheiros cuxo nome empeza por un punto.
* **Motor de busca de ficheiros**: **Bagheera**, con toda a súa sintaxe, ou **Baloo**, que executa o comando `baloosearch`.

### 7.6. Biblioteca

![Bagheera Image Viewer - Opcións, lapela Biblioteca](BagheeraView%20-%20settings%20library%20(gl).png)

A biblioteca é o conxunto de cartafoles que usan a detección de duplicados (**Detectar en todos os ficheiros**), a detección de rexións por lotes, o navegador de rexións (con **Só nas imaxes amosadas** desmarcada) e a busca de imaxes similares. Un **ámbito da biblioteca** limítaa a unha parte das túas imaxes, por exemplo unha viaxe ou o arquivo familiar, e pode amosar outras etiquetas no editor de etiquetas. Todos os ámbitos comparten as cachés, así que cambiar de ámbito non volve calcular nada.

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

### 7.7. Duplicados

![Bagheera Image Viewer - Opcións, lapela Duplicados](BagheeraView%20-%20settings%20duplicates%20(gl).png)

* **Método**: **Histograma + Hashing** ou **ResNet (Baseado en IA)**. *(ResNet require librarías adicionais de IA)*.
* **Umbral de similitude de duplicados**: Tolerancia da comparación de pegadas, do 50 ao 100 %. Canto máis alta sexa a porcentaxe, máis idénticas deberán ser as imaxes. As parellas que atopa a pegada compróbanse coas súas cores e os seus píxeles, que baixan a porcentaxe das imaxes que só se parecen a tamaño pequeno, como dúas fotos dunha ráfaga: o 100 % queda para as copias, aínda que estean redimensionadas ou recomprimidas. Ao cambialo bórranse os resultados gardados, despois de confirmar.
* **Umbral de similitude de imaxes similares**: Valor inicial da busca de imaxes similares (sección 5.3), do 40 ao 100 %.
* **Usar similitude por IA (FAISS/MediaPipe) para a detección de duplicados**: Engade a comparación visual baseada en modelos de IA.
* **Umbral de similitude IA**: Tolerancia desa comparación, do 70 ao 100 %.
* **Confirmar antes de borrar duplicados**: Pide confirmación antes de enviar un ficheiro duplicado á papeleira.
* **Deducir parellas ignoradas**: Se se conservan A-B e B-C, ignora tamén A-C salvo que sexa máis parecida ca elas ou un duplicado exacto (activado por defecto).
* **A tecla Supr envía á papeleira por defecto**: Se se desmarca, `Supr` elimina as imaxes definitivamente.

Os cartafoles que usa **Detectar en todos os ficheiros** son os da biblioteca (ver [Biblioteca](#76-biblioteca)).

## 8. Atallos de teclado

Podes consultar e editar os atallos de teclado da aplicación desde o menú principal (**Configurar Atallos de Teclado...**).

![Bagheera Image Viewer - Atallos de teclado](BagheeraView%20-%20shortcuts%20(gl).png)

Os atallos están organizados en categorías: os da xanela principal, os do visor, os do xestor de duplicados e os das imaxes similares. O buscador da parte superior filtra a lista. Os atallos dunha soa tecla non actúan mentres escribes nun campo nin cando o teclado está nunha árbore ou nunha lista.

### 8.1. Personalizar atallos

1. Fai dobre clic sobre a acción que queiras modificar.
2. Preme a nova combinación de teclas no teu teclado.
3. Se a combinación xa está asignada a outra acción, amósase un aviso e non se cambia nada. Escolle outra, ou cambia antes a da outra acción.

Os atallos do xestor de duplicados e das imaxes similares só entran en conflito cos da súa mesma categoría. Os dos marcadores asígnanse na súa lapela (ver [Marcadores](#marcadores)); ao repetir un xa usado, pregúntase se queres substituílo.

### 8.2. Atallos por defecto

**Xanela principal**

| Acción | Atallo |
| --- | --- |
| Saír da aplicación | `Ctrl+Q` |
| Amosar/agochar a xanela principal | `Ctrl+H` |
| Pechar todos os visores | `Maiús+Q` |
| Cargar máis imaxes / todas as imaxes | `Ctrl+D`, `Ctrl+Maiús+D` |
| Gardar / cargar disposición | `S`, `L` |
| Abrir o cartafol no xestor de ficheiros | `Ctrl+F` |
| Mover á papeleira / eliminar permanentemente | `Supr`, `Maiús+Supr` |
| Renomear | `F2` |
| Actualizar contido / recargar por completo | `F5`, `Ctrl+F5` |
| Primeira / última imaxe | `Inicio`, `Fin` |
| Páxina anterior / seguinte | `Re Páx`, `Av Páx` |
| Subir de cartafol (co cartafol superior na vista) | `Ctrl+Maiús+Arriba` |
| Cartafol anterior / seguinte (co cartafol superior na vista) | `Ctrl+Maiús+Esquerda`, `Ctrl+Maiús+Dereita` |
| Aumentar / reducir as miniaturas | `+`, `-` |
| Valorar de 1 a 10 / eliminar valoración | `1`...`9`, `0` / `Ctrl+0` |
| Amosar caras | `F7` |
| Lapelas Etiquetas, Información, Filtro, Marcadores | `Ctrl+Maiús+T`, `Ctrl+Maiús+I`, `Ctrl+Maiús+F`, `Ctrl+Maiús+B` |
| Lapelas Historial, Rexións, Deseños, Mapas | `Ctrl+Maiús+H`, `Ctrl+Maiús+R`, `Ctrl+Maiús+L`, `Ctrl+Maiús+M` |
| Seleccionar todo / nada / inverter | `Ctrl+A`, `Ctrl+Maiús+A`, `Ctrl+I` |

**Visor**

| Acción | Atallo |
| --- | --- |
| Pechar o visor / saír da pantalla completa | `Esc` |
| Imaxe seguinte / anterior | `Espazo`, `Retroceso` |
| Pantalla completa | `F11` |
| Barra de estado / tira de miniaturas | `F3`, `F4` |
| Presentación / presentación inversa | `F6`, `Maiús+F6` |
| Amosar caras e outras rexións | `F8` |
| Detectar caras / mascotas | `F`, `P` |
| Etiquetas rápidas | `T` |
| Valorar de 1 a 10 / eliminar valoración | `1`...`9`, `0` / `Ctrl+0` |
| Xirar á dereita / esquerda | `Ctrl++`, `Ctrl+-` |
| Achegar / afastar / 100 % | `+`, `-`, `Z` |
| Ampliar a rexión resaltada | `Maiús+Z` |
| Pausar/continuar animación | `Maiús+P` |
| Modo recorte / gardar recorte | `C`, `Ctrl+S` |
| Vista única / comparar 2 / comparar 3 / comparar 4 | `Alt+F1`, `Alt+F2`, `Alt+F3`, `Alt+F4` (ou `Alt+1` a `Alt+4`) |
| Vincular paneis | `Alt+L` |
| Renomear | `F2` |
| Propiedades | `Alt+Intro` |
| Amosar/agochar a xanela principal | `Ctrl+H` |
| Copiar imaxe / copiar ruta | Sen asignar |

**Xestor de duplicados**

| Acción | Atallo |
| --- | --- |
| Papeleira esquerda / dereita | `U`, `I` |
| Manter ambas / manter grupo | `O`, `G` |
| Omitir | `P` |
| Sobrescribir | `W` |
| Desfacer a última acción | `Retroceso` |
| Achegar / afastar / restablecer zoom | `+`, `-`, `Z` |
| Alternar axuste / 1:1 | `Ctrl+Z` |
| Intercambiar capas superpostas | `S` |
| Vincular paneis | `L` |

A xanela que compara dúas imaxes usa os mesmos atallos, salvo os de *Manter ambas*, *Manter grupo* e *Omitir*.

Na xanela de imaxes similares: `+`, `-`, `Z` e `Ctrl+Z`, co mesmo significado.

## 9. Uso desde a liña de comandos

Bagheera Image Viewer pódese iniciar directamente desde a consola pasando parámetros de ruta ou de busca:

```bash
bagheeraview                              # Volve á última busca
bagheeraview /ruta/a/unha/imaxe.jpg       # Abre a imaxe no visor
bagheeraview /ruta/a/un/cartafol          # Amosa o cartafol
bagheeraview "search:/tags=landscape"     # Fai unha busca
bagheeraview layout:/NOME                 # Restaura un deseño gardado
bagheeraview --x11 [...]                  # Usa X11 (XWayland) nunha sesión Wayland
bagheeraview --resolution 1920x1080 [...] # Tamaño inicial da xanela, LARGOxALTO
bagheeraview --library NOME [...]     # Empeza nun ámbito da biblioteca
bagheeraview --config-dir RUTA [...]  # Usa outro cartafol de configuración
bagheeraview --data-dir RUTA [...]    # Usa outro cartafol de datos
```

As rutas tamén se poden escribir co prefixo `file:/`.

* **`--x11`**: Non é necesario para gardar deseños en KDE Wayland, que tamén os admite.
* **`--library NOME`** (ou `--library=NOME`): Empeza nun ámbito da biblioteca (ver [Biblioteca](#76-biblioteca)). O nome ten que coincidir exactamente ou, se non hai ningún así, sen distinguir maiúsculas; un nome baleiro é a biblioteca completa. Só vale para esa execución: o ámbito activo gardado non cambia salvo que se escolla outro durante a sesión. Cun nome descoñecido remata amosando os ámbitos dispoñibles.
* **`--config-dir RUTA`** e **`--data-dir RUTA`**: Escollen o cartafol da configuración e o das cachés e os datos (miniaturas, pegadas, rexións, información de etiquetas...), para ter configuracións separadas, por exemplo unha cunha biblioteca máis pequena. As variables de contorno `BAGHEERA_CONFIG_DIR` e `BAGHEERA_DATA_DIR` fan o mesmo; as opcións establéceas, así que as ferramentas de alias de Bagheera Search usan os mesmos cartafoles. Os modelos de detección descargados quedan no cartafol de datos por defecto e compárteos todas as configuracións.

Por defecto a configuración gárdase en `$XDG_CONFIG_HOME/iserantes/bagheera` (`~/.config/iserantes/bagheera`) e os datos en `$XDG_DATA_HOME/iserantes/bagheera` (`~/.local/share/iserantes/bagheera`). Se `XDG_DATA_HOME` apunta a outro sitio, séguese usando un cartafol `~/.local/share/iserantes/bagheera` existente ata que exista o de `XDG_DATA_HOME`.

Todas as aplicacións de Bagheera comparten estes cartafoles, cada unha co seu propio ficheiro de configuración. Ata a versión 1.5 cada aplicación tiña o seu cartafol (`bagheeraview`, `bagheeragui`...): a primeira aplicación que se inicia traslada o seu contido aos compartidos. O que xa exista neles non se substitúe.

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
usalo, escolle o motor de busca de ficheiros «Baloo» en Opcións > Escáner.
Executa `baloosearch` no seu propio proceso, pero non admite a sintaxe de
consultas de Bagheera (cláusulas `HAVING`, alias de persoas).
