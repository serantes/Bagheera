# Manual de usuario de Bagheera Search

## 1. Introdución

**Bagheera Search** é unha utilidade e unha libraría de busca de alto rendemento que mellora a busca estándar de **KDE Baloo**. Permite localizar ficheiros combinando os metadatos dos ficheiros, etiquetas xerárquicas e expresións lóxicas avanzadas.

Pódese usar dende a [liña de comandos](#2-interface-de-liña-de-comandos-cli), na súa [propia xanela](#3-interface-gráfica), na barra de busca de Bagheera Image Viewer (co seu motor de busca Bagheera), en [Dolphin](#busca-de-dolphin) e en [KRunner](../README.MD#krunner). A sintaxe das consultas é a mesma en todos.

## 2. Interface de liña de comandos (CLI)

A forma principal de usar o motor de busca é a orde `bagheerasearch`.

### Uso básico

```bash
bagheerasearch "termos da consulta" [opcións]
```

### Opcións globais

Que se busca:

- `-d`, `--directory [cartafol]`: Busca só nese cartafol e nos que contén. Admite
  `~` e rutas relativas.
- `-t`, `--type [tipo]`: Filtra os resultados por tipo de ficheiro, como `image`,
  `video` ou `audio` (ver [Tipos admitidos](#7-tipos-admitidos)).
- `--year [AAAA]`: Filtra os resultados polo ano en que se modificaron.
- `--month [MM]`: Filtra os resultados polo mes en que se modificaron (require
  `--year`).
- `--day [DD]`: Filtra os resultados polo día en que se modificaron (require
  `--year` e `--month`).
- `--no-aliases`: Busca as etiquetas e os nomes tal como se escriben, non polos
  seus alias (ver [Alias de etiquetas](#alias-de-etiquetas) e
  [Persoas, grupos e álbums](#persoas-grupos-e-álbums)).

Que resultados se amosan:

- `-s`, `--sort [orde]`: Ordena os resultados: `auto` (primeiro os últimos
  modificados, coma sen a opción), `modified` (primeiro os máis antigos),
  `filename` (por nome), `size` (primeiro os máis grandes) ou `none` (tal como se
  atopan).
- `-l`, `--limit [N]`: Amosa como máximo N resultados (ningún con 0).
- `-o`, `--offset [N]`: Sáltase os N primeiros resultados.

Como se amosan:

- `-i`, `--id`: Engade a cada resultado o ID do documento en Baloo.
- `-k`, `--konsole`: Amosa os ficheiros co protocolo `file:/` e entre comiñas.
- `-0`, `--null`: Remata cada resultado cun carácter nulo no canto dun salto
  de liña e escríbeo en canto o atopa, para os programas que len os resultados,
  como `xargs -0` ou a busca de Dolphin. Os erros e avisos van á saída de erro
  estándar.
- `-v`, `--verbose`: Amosa tamén a consulta, cos alias que se engadiron, as
  opcións, cantos ficheiros se atoparon e canto se tardou.

Axuda:

- `-h`, `--help`: Amosa un resumo de todas as opcións.
- `--help-query`: Amosa a axuda detallada da sintaxe de consulta admitida.
- `--version`: Amosa a versión de **Bagheera Search**.

Para os guións, o código de saída é 0 cando a busca remata, aínda que non haxa
resultados; 2 cando unha opción ou unha data é incorrecta; 130 cando se detén con
`Ctrl+C`, así que a lista non está completa; e 1 con calquera outro erro.

```bash
# As 20 imaxes máis grandes das modificadas en xuño de 2025.
bagheerasearch --type image --year 2025 --month 6 --sort size --limit 20
```

Sen subconsultas, os filtros de tipo e de data aplícanse á busca principal. Con
subconsultas, aplícanse só aos elementos atopados dentro dos cartafoles
seleccionados.

### Busca de Dolphin

Dolphin busca no contido dos ficheiros co script `kio-filenamesearch-grep` de
kio-extras, en `/usr/share/kio_filenamesearch/`, que executa un programa
externo como ripgrep. Co seguinte script no seu lugar, Dolphin busca con
Bagheera Search: o texto da barra de busca é unha consulta de Bagheera Search,
con `HAVING` e `SUBQUERY`, e os resultados son os ficheiros indexados do
cartafol e os seus subcartafoles.

Gárdao como `~/.local/share/kio_filenamesearch/kio-filenamesearch-grep` e faino
executable (`chmod +x`). Esa copia ten prioridade sobre a do sistema, e as
actualizacións de kio-extras non a sobrescriben. Bórraa para recuperar a busca
de Dolphin como estaba.

```sh
#!/bin/sh
# Busca de Dolphin con Bagheera Search: o texto buscado é unha consulta de
# Bagheera Search sobre os ficheiros indexados do cartafol e os seus subcartafoles.
set -ef

case $1 in
    --check)
        # Sen bagheerasearch --null, Dolphin usa a súa propia busca.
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

- Dolphin usa o script cando busca no contido dos ficheiros sen o indexador de
  ficheiros.
- Só os cartafoles que indexa Baloo teñen resultados: nos demais a busca non
  atopa nada.
- O script require a opción `--null` de `bagheerasearch`. Sen ela, Dolphin
  usa a súa propia busca.
- Dolphin comproba o texto como expresión regular antes da busca: unha
  consulta cunha paréntese sen pechar rexéitase como "Invalid search query".
- Dolphin amosa os erros da consulta, como unha expresión `HAVING` incorrecta.

---

## 3. Interface gráfica

**Bagheera Search GUI** fai as mesmas buscas nunha xanela. Abre **Procurador
Bagheera** dende o menú de aplicacións, ou executa `bagheeragui`.

![Bagheera Search GUI - Unha busca](BagheeraGui%20-%20search%20(gl).png)

A captura amosa as fotos apaisadas do cartafol `Viaxes` coa etiqueta `Portugal`, cunha
valoración de 8 ou máis (4 estrelas) e modificadas este ano. O texto vai na barra de
busca, e o demais escóllese cos controis.

### Buscar

1. Escribe a consulta na barra de busca. Admite toda a
   [sintaxe das consultas](#4-sintaxe-das-consultas), con `HAVING` e `SUBQUERY`.
   Mentres escribes, [suxire](#suxestións-ao-escribir) o que pode vir a continuación.
2. Escolle os filtros que precises. Todos son opcionais.
3. Preme **Intro** ou **Buscar**. Mentres busca, o botón pasa a ser **Cancelar**.

A barra que hai baixo os resultados indica cantos se mostran e avisa do que pode
explicalos: un nome da consulta ou de **Having** que non é unha propiedade, un
valor que a propiedade non pode ter ou un cartafol que non está no índice de Baloo. Ao cambiar a consulta ou un filtro vólvese á primeira
páxina, e as frechas das páxinas desactívanse ata que busques de novo.

| Control | Que fai |
| --- | --- |
| **Directorio** | Busca só nese cartafol e nos que contén. Mentres escribes, propón cartafoles. O botón **...** escólleo. |
| **Tipo** | Amosa un só tipo de ficheiro. Para os tipos que non están na lista, escribe `type:` na consulta. |
| **Orde** | Que resultados van primeiro (ver máis abaixo). |
| **Ocultar iconas** | Agocha as miniaturas, que entón non se len. |
| **Having** | Engade un filtro á consulta principal (ver [Having](#9-having)). Escríbeo sen comiñas exteriores: `NOT tags=Traballo`. |
| **Máx. Resultados** | Cantos resultados ten cada páxina: 100, se non o cambias. Con 0 amósanse todos. |
| **Desprazamento** | Cantos resultados se saltan. As frechas do lado van á páxina anterior e á seguinte. |
| **Ano**, **Mes**, **Día** | Amosan só os ficheiros modificados entón. O mes precisa un ano, e o día un mes. |

As opcións da liña de comandos, como `--type image`, non se poden escribir na barra de
busca: usa os controis.

**Orde** ten estas opcións:

* **Automático**: primeiro os últimos modificados.
* **Modificado**: ao revés, primeiro os que levan máis tempo sen modificarse.
* **Nome do ficheiro**: por nome, do A ao Z, sexa cal sexa o cartafol. `IMG_9` vai
  antes ca `IMG_10`.
* **Tamaño**: primeiro os máis grandes. Os tamaños lense do disco, así que unha busca
  con moitos resultados nun disco lento ou nun cartafol de rede tarda máis.
* **Ningún**: tal como se atopan.

Ordena todos os resultados, non só os da páxina. Ao facer clic no título dunha columna
ordénase só a páxina que se ve, e as das buscas seguintes, ata que escollas outra
**Orde**.

Os botóns que hai a carón dos campos:

* **Axuda de sintaxe**: amosa exemplos do que se pode escribir aí.
* **Borrar valor**: baleira o campo, ou devolve unha lista á súa primeira opción.
* **Limpar historial** (a vasoira): esquece os valores anteriores dese campo, despois
  de preguntar. Cada campo garda os últimos 25.
* **Limpar**, a carón de **Buscar**: baleira todos os campos e os resultados. Non borra
  os historiais.

Se se renomea unha etiqueta noutra aplicación da suite, os campos e os seus valores
anteriores pasan a ter o nome novo.

Ao pechar a xanela, os seus campos gárdanse para a próxima vez. Unha busca aberta
desde Bagheera Manager ou KRunner non usa os filtros da última vez, só o seu límite e
a súa orde.

### Subconsultas na xanela

![Bagheera Search GUI - Subconsultas](BagheeraGui%20-%20subqueries%20(gl).png)

Unha [subconsulta](#10-subconsultas) busca dentro dos cartafoles que atopa a consulta
principal. Podes escribila na barra de busca ou usar os controis:

1. Escribe na barra de busca o que deben cumprir os **cartafoles**.
2. Marca **Activar Subconsulta**.
3. Escribe en **Subconsulta** o que deben cumprir os **ficheiros** que conteñen. Se
   está baleira, atópanse todos.
4. Preme **+ Engadir subconsulta** para combinala con outra, e escolle o seu
   **Operador**. O botón **-** quítaa.

A captura busca nos cartafoles chamados `Portugal` as imaxes coa etiqueta `Solpor` e
unha valoración de 8 ou máis, e quita (**AND NOT**) as que teñen a etiqueta `Familia`,
que está na segunda subconsulta. Na barra de busca sería:

```text
filename:Portugal SUBQUERY tags:Solpor HAVING rating>=8 AND NOT SUBQUERY tags:Familia
```

* O **Operador** da primeira subconsulta non ten efecto, salvo se leva **NOT**:
  entón búscanse os ficheiros que non a cumpren.
* Cada subconsulta ten o seu propio **Having**. O de arriba, en **Avanzado**, é o da
  consulta principal.
* Os filtros de tipo e de data aplícanse aos ficheiros, non aos cartafoles.
* As subconsultas dos controis engádense despois das da barra de busca, na orde na que
  se ven.
* Ao desmarcar **Activar Subconsulta** non se borran.

### Resultados

* Fai **dobre clic** nun resultado para abrilo.
* As **miniaturas** son as da caché do escritorio, que tamén usan Dolphin e outros
  programas, incluídas as de vídeos e documentos. Se falta a dunha imaxe, créase e
  engádese a esa caché, agás nos volumes cifrados: poderíase ver co volume pechado.
* As **rutas longas** acúrtanse polo centro. Pasa o rato por enriba dunha para lela
  enteira.
* A liña de abaixo di que resultados se amosan, ou por que fallou a busca.
* O último botón da barra de busca (**…**) abre un menú con **Exportar a CSV…**,
  que garda nun ficheiro a ruta e o tipo dos resultados da páxina; **Manual de
  Bagheera Search** (**F1**), que abre este manual no idioma da aplicación; e
  **Acerca de Bagheera Search**, que amosa a súa versión. As
  seccións do manual están nunha árbore á esquerda, e o campo de arriba busca no
  seu texto, aínda que o escribas sen acentos: **Intro** ou **F3** vai á seguinte
  coincidencia e **Maiús+F3**, á anterior.

O menú contextual dun resultado ten:

* **Abrir**: coa aplicación predeterminada ou con outra, cuxo programa se escolle no
  disco.
* **Abrir localización**: amosa o ficheiro no seu cartafol, en Dolphin.
* **Información de Baloo…**: ver máis abaixo.
* **Portapapeis**: copia a ruta do ficheiro, a do seu cartafol ou o seu URL.

Se o ficheiro xa non existe, ou a súa unidade non está montada, o menú indica **Ficheiro
non atopado** e só ten **Portapapeis**.

### Información de Baloo

![Bagheera Search GUI - Información de Baloo](BagheeraGui%20-%20baloo%20information%20(gl).png)

**Información de Baloo…** amosa o que o índice de **Baloo** sabe do ficheiro, o mesmo ca
`balooshow6 -x`. Serve para descubrir por que non se atopa un ficheiro: o que non está
aquí non se pode buscar.

* **Nome interno** é o nome da propiedade nas consultas, como `width`.
* **Propiedades gardadas** son os seus metadatos, e **Información interna**, máis
  abaixo, os termos polos que se atopa: o seu nome, as súas etiquetas e o seu texto.
* Selecciona unha fila para ler debaixo o seu valor completo.
* **Ctrl+C** copia as filas seleccionadas, e **Copiar todo** a táboa enteira.

**Reindexar** fai que Baloo volva ler o ficheiro e substitúa toda a súa información, como
farían `balooctl6 clear` e `balooctl6 index`, pero sen sacar o ficheiro do índice mentres
tanto. Úsao cando a información sexa antiga ou estea incompleta.

* Tarda arredor dun segundo, ou uns poucos máis se o ficheiro se modificou ou se
  reindexou nos últimos dous minutos.
* Baloo ten que estar en marcha e indexar o cartafol, e o ficheiro ten que ser teu.
* O contido do ficheiro e a súa data de modificación non cambian. A súa data de cambio
  (`changed`) pasa a ser a actual.

Bagheera Manager ten a mesma xanela no menú contextual da súa lapela **Ficheiros**.

### Suxestións ao escribir

A barra de busca e os campos **Having** e **Subconsulta** suxiren o que se pode escribir
onde está o cursor, cunha breve descrición:

* **Propiedades**, e despois delas os operadores de comparación. Despois de `type:`, os
  tipos de ficheiro.
* **AND**, **OR**, `HAVING` e `SUBQUERY` despois dunha palabra ou dunha condición.
* `!=`, `!:`, `changed` e as condicións con `NOT` só nunha expresión `HAVING`, porque a
  consulta non os admite.
* **Expresións de data** como `MODIFICADO HOXE`, no idioma do sistema ou no que esteas
  escribindo. Escribe un número para ver máis: `MODIFICADO HAI 2` ofrece días, semanas,
  meses e anos.
* **Buscas anteriores** que conteñen o escrito. Substitúen todo o texto.

Escolle unha suxestión coas frechas e **Intro**, ou co rato. **Tabulador** completa a
palabra coa primeira suxestión. Se non hai ningunha seleccionada, **Intro** busca.
**Ctrl+Espazo** abre as suxestións en calquera momento, e **Esc** péchaas.

### Atallos de teclado

| Tecla | Acción |
| --- | --- |
| Intro | Busca, dende a barra de busca ou dende calquera filtro que se escriba. |
| Ctrl+F | Vai á barra de busca. |
| Ctrl+Espazo | Amosa as suxestións. |
| Ctrl+Inicio | Volve á primeira páxina de resultados. |

### Configuración

O idioma é o do sistema. A variable de contorna `BAGHEERA_LANG` escolle outro (`en`, `es`
ou `gl`). Os campos e os historiais gárdanse en
`~/.config/iserantes/bagheera/bagheeraguirc`.

## 4. Sintaxe das consultas

**Bagheera** Search admite a completa sintaxe de consultas de Baloo para buscar palabras clave. Ademais, a cláusula `HAVING` admite unha sintaxe aínda máis avanzada para filtrar con precisión.

```text
consulta [HAVING expresión] [[operador] SUBQUERY [consulta] [HAVING expresión]]...
```

Cada `HAVING` filtra a busca que ten xusto diante; un `HAVING` baleiro ignórase
e varias cláusulas `HAVING` nunha busca únense con `AND`, cada unha como un
todo: `HAVING "a OR b" HAVING c` é `(a OR b) AND c`.
Unha `SUBQUERY` baleira busca todos os elementos dos cartafoles seleccionados
pola consulta principal. Os nomes das cláusulas e os operadores escríbense en
maiúsculas. As opcións pódense intercalar coa consulta: despois dunha opción e
o seu valor, o texto continúa na sección actual. Tamén se pode pasar toda a
consulta como un único argumento entre comiñas. Conserva as comiñas interiores
cando fagan falta para valores literais e pon entre comiñas os operadores da
shell como `>` e `(`. Por exemplo, `bagheerasearch 'filename="HAVING" SUBQUERY'`
busca o valor literal `HAVING` na consulta principal. As antigas opcións
`--having`, `--subquery` e `--subquery-having` e os seus alias curtos xa non se
admiten.

Un apóstrofo que non se pecha forma parte da palabra: `rock '90s HAVING
rating>=8`. Unha comiña dobre que non se pecha antes dun `HAVING` ou dun
`SUBQUERY` detén a busca cun erro.

### Operadores lóxicos

Combina varios criterios con operadores lóxicos en maiúsculas:

- `AND`: Débense cumprir as dúas condicións.
- `OR`: Débese cumprir polo menos unha condición.
- `NOT`: Inverte a condición seguinte (só dispoñible en `HAVING`).
  **Baloo** non ten `NOT`: unha consulta ou subconsulta con `NOT` detense cun
  erro en vez de non atopar nada. Usa `HAVING "NOT tags=Traballo"` (ou
  `HAVING tags!=Traballo`) ou `AND NOT SUBQUERY` para deixar fóra ficheiros.
- `(...)`: Usa parénteses para agrupar expresións e definir a orde de avaliación.

**Baloo** avalía `AND` e `OR` de esquerda a dereita, sen precedencia:
`a OR b AND c` é `(a OR b) AND c`. `HAVING`, en cambio, segue a precedencia
habitual (ver [Having](#9-having)); usa parénteses en caso de dúbida.

**Exemplo:** `bagheerasearch 'type:Image AND modified>=2025-01-01 AND (tags:vacacións OR tags:verán) HAVING NOT (tags:traballo OR tags:oficina)'`

### Filtros por propiedade

Filtra por metadatos concretos do ficheiro coa sintaxe `propiedade <operador> valor`. En `HAVING` tamén podes usar `propiedade <operador> propiedade` para comparar dous campos de metadatos distintos.

| Propiedade | Descrición                                                                        |
| ---------- | --------------------------------------------------------------------------------- |
| `tags`     | Palabras clave ou etiquetas asignadas ao ficheiro.                                |
| `rating`   | Valoración do ficheiro, de 1 a 10. Cada estrela son 2: `rating=8` son 4 estrelas. |
| `filename` | O nome do ficheiro.                                                               |
| `height`   | Alto da imaxe ou do vídeo en píxeles.                                             |
| `width`    | Largo da imaxe ou do vídeo en píxeles.                                            |
| `type`     | O tipo **Baloo** do ficheiro (ver [Tipos admitidos](#7-tipos-admitidos)).         |
| `mimetype` | O tipo MIME do ficheiro (por exemplo, `jpeg`).                                    |

A lista completa está en [Propiedades de busca admitidas](#8-propiedades-de-busca-admitidas).

**Baloo** non atopa nada se o nome non é unha propiedade, como en `artits:Queen`
ou `Alien: Romulus`. A busca dá un aviso, e un texto entre comiñas busca as súas
palabras: `"Alien: Romulus"`.

Tampouco atopa nada cun valor que a propiedade non pode ter. A busca dá un aviso co
que ten que ser:

| Propiedades | Valores | Estes non |
| --- | --- | --- |
| `rating`, `width`, `duration`... | Números enteiros | `rating:alta`, `width>1920px`, `tracknumber=08` |
| `photofnumber`, `framerate`... | Números, con punto | `photofnumber>2,8` |
| `type` | Un dos [tipos admitidos](#7-tipos-admitidos) | `type:Imaxe`, `type:jpeg` (iso é `mimetype:jpeg`) |
| `modified` | Datas completas | `modified:2025`, `modified>2025-6-1` |
| `imagedatetime`, `photodatetimeoriginal`, `creationdate` | Un ano con `:`, ou datas completas con `>`, `>=`, `<` e `<=` | `imagedatetime:2025-06-10`: usa `imagedatetime>=2025-06-10 imagedatetime<2025-06-11` |

Un número con decimais atopa os ficheiros que o mostran, teña as cifras que teña no
índice: `photofnumber=3.3` atopa as fotos con esa apertura, que alí é 3.299999952316284.
O índice de **Baloo** non garda o signo: nunha consulta, `photoexposurebiasvalue=-1.5`
atopa tamén 1.5, e `photogpslongitude<0` non atopa o oeste. Usa `HAVING` cos números
negativos.

O que só ten `HAVING` (`NOT`, `!=`, `!:`, `changed`, `path` e a comparación de dúas
propiedades) detén unha consulta ou subconsulta cun erro en vez de non atopar
nada.

### Operadores de comparación

**Bagheera** admite varias formas de comparar valores:

- `=`: Igual.
- `==`: Igualdade estrita (distingue maiúsculas), dispoñible só en `HAVING`. Na consulta de **Baloo** é o mesmo ca `=`.
- `!=`: Distinto, dispoñible só en `HAVING`.
- `>` / `<`/ `>=`/ `<=`: Maior que, menor que, maior ou igual que, menor ou igual que (para valores numéricos e datas). Cunha data, **Baloo** compara co comezo dese día: `modified>2025-06-10` tamén atopa os ficheiros dese día e `modified<=2025-06-10` déixaos fóra. Usa `>=` e `<`: `modified>=2025-06-10 modified<2025-06-11` é ese día.
- `:`: Contén ou empeza por (non distingue maiúsculas). Na consulta de **Baloo** busca palabras, non un texto dentro do valor (ver [Non se atopa unha frase nunha propiedade con varios valores](#non-se-atopa-unha-frase-nunha-propiedade-con-varios-valores)).
- `!:`: Non contén, dispoñible só en `HAVING`.

**Exemplos:**

- **Buscar imaxes grandes**: `bagheerasearch "width > 1920" AND "height > 1080"`
- **Buscar unha valoración concreta**: `bagheerasearch rating = 5`
- **Comparación entre propiedades**: `bagheerasearch --type image HAVING "width > height"` (atopa as imaxes apaisadas).

---

## 5. Análise avanzada de datas

Unha das características máis salientables de **Bagheera** é o seu **analizador de datas en linguaxe natural**, que permite filtrar ficheiros pola súa data de modificación con expresións lexibles.

### Expresións admitidas

A primeira palabra dunha expresión (`MODIFIED`) débese escribir en maiúsculas.

- `MODIFIED TODAY` ou `MODIFIED THIS DAY`: Ficheiros modificados hoxe.
- `MODIFIED YESTERDAY` ou `MODIFIED LAST DAY`: Ficheiros modificados durante o día anterior.
- `MODIFIED THIS WEEK`, `MODIFIED THIS MONTH`, `MODIFIED THIS YEAR`: Ficheiros modificados desde o inicio da semana (luns), do mes ou do ano en curso.
- `MODIFIED LAST WEEK`, `MODIFIED LAST MONTH`, `MODIFIED LAST YEAR`: Ficheiros modificados durante a semana, o mes ou o ano naturais anteriores.
- `MODIFIED LAST [N] DAYS`: Ficheiros modificados nos últimos N días, hoxe incluído (por exemplo, `MODIFIED LAST 7 DAYS`). `WEEKS` conta N × 7 días da mesma forma. `MONTHS` e `YEARS` comezan o mesmo día de hai N meses ou anos (por exemplo, o 2026-12-09, `MODIFIED LAST 2 MONTHS` vai do 2026-10-09 a hoxe).
- `MODIFIED [N] DAYS AGO`: Ficheiros modificados ese día. Con `WEEKS`, `MONTHS` ou `YEARS`, ficheiros modificados durante esa semana, ese mes ou ese ano naturais (por exemplo, `MODIFIED 1 YEAR AGO` é todo o ano anterior).
- **Conversión de números**: Podes usar palabras de ONE a TWENTY en lugar de cifras (por exemplo, `MODIFIED LAST TWO DAYS`).

### Galego e castelán

As mesmas expresións pódense escribir en galego e en castelán, sexa cal sexa o idioma do sistema, así que unha busca gardada funciona en todas partes. A primeira palabra, `MODIFICADO`, escríbese en maiúsculas; os acentos e os artigos son opcionais (`MODIFICADO ULTIMOS 7 DIAS`, `MODIFICADO SEMANA PASADA`).

| Inglés | Castelán | Galego |
| --- | --- | --- |
| `MODIFIED TODAY` | `MODIFICADO HOY` | `MODIFICADO HOXE` |
| `MODIFIED YESTERDAY` | `MODIFICADO AYER` | `MODIFICADO ONTE` |
| `MODIFIED THIS WEEK` | `MODIFICADO ESTA SEMANA` (`ESTE DÍA`, `ESTE MES`, `ESTE AÑO`) | `MODIFICADO ESTA SEMANA` (`ESTE DÍA`, `ESTE MES`, `ESTE ANO`) |
| `MODIFIED LAST WEEK` | `MODIFICADO LA SEMANA PASADA` (`EL DÍA/MES/AÑO PASADO`) | `MODIFICADO A SEMANA PASADA` (`O DÍA/MES/ANO PASADO`) |
| `MODIFIED LAST 7 DAYS` | `MODIFICADO LOS ÚLTIMOS 7 DÍAS` (`LAS ÚLTIMAS 2 SEMANAS`) | `MODIFICADO OS ÚLTIMOS 7 DÍAS` (`AS ÚLTIMAS 2 SEMANAS`) |
| `MODIFIED 3 DAYS AGO` | `MODIFICADO HACE 3 DÍAS` | `MODIFICADO HAI 3 DÍAS` |
| `ONE` … `TWENTY` | `UNO`/`UN`/`UNA` … `VEINTE` | `UN`/`UNHA` … `VINTE` |

As palabras numéricas só son números dentro dunha expresión: `One Direction MODIFIED TODAY` segue buscando `One Direction`.

---

## 6. Xestión de etiquetas

**Bagheera** trata as etiquetas con gran precisión, incluídas as etiquetas xerárquicas que se usan a miúdo en KDE/Dolphin.

### Etiquetas xerárquicas

As etiquetas gárdanse cunha estrutura de ruta (por exemplo, `People/Julia`).

- **Busca**: Usa `tags=Julia` para atopar todo o etiquetado con "Julia", sexa cal sexa a categoría pai.
- **Coincidencia explícita**: `tags="People/Julia"` busca as palabras da ruta nesa orde. **Baloo** compara as palabras das etiquetas, non as etiquetas enteiras, así que tamén atopa `People/Julia Roberts`. Para unha coincidencia exacta, filtra con `HAVING`: `HAVING 'tags="People/Julia"'`.

### Comportamentos coñecidos e consellos

- **Espazos**: Para buscar etiquetas con espazos (por exemplo, "María Callas"), pon o valor entre comiñas, `tags:"María Callas"`, ou usa guións baixos: `tags=María_Callas`. As dúas formas atopan as palabras xuntas e nesa orde (ver [Frases](#frases-comiñas-e-guións-baixos)). Tamén podes buscar as partes por separado: `tags:Maria AND tags:Callas`.
- **Normalización**: Tanto **Baloo** como **Bagheera** tratan automaticamente os acentos e os signos diacríticos. Buscar `tags:vacacion` atopa "Vacación".

### Alias de etiquetas

**Bagheera Image Viewer**, **Bagheera Tags** e **Bagheera Manager** permiten
darlle alias a calquera etiqueta: outros nomes dunha persoa (un alcume, un nome
anterior ou artístico, o nome noutro alfabeto), o nome oficial e o común dun
lugar (Kinkaku-ji e Rokuon-ji), sinónimos... **Bagheera Search** leos e atopa
unha etiqueta por calquera dos seus nomes:

- Un termo `tags:` ou `tags=` cuxo valor é un alias busca tamén as etiquetas
  con ese alias: `tags:Anita` pasa a ser
  `(tags:Anita OR tags="People/Ana García")`. Un alias de varias persoas
  atópaas a todas. A comparación non distingue maiúsculas, acentos nin
  katakana de hiragana.
- En `HAVING`, os alias das etiquetas dun ficheiro contan como etiquetas do
  ficheiro: `HAVING "tags=Anita"` conserva os ficheiros etiquetados
  `People/Ana García`.
- Os alias dunha etiqueta valen tamén para as súas subetiquetas: se
  `Travel/Xapón` ten o alias `Nihon`, `tags=Nihon` atopa os ficheiros
  etiquetados `Travel/Xapón/Kyoto`, tanto na consulta como en `HAVING`.
- Un alias substitúe un nome completo, non un nivel dunha ruta:
  `tags:"Travel/Nihon/Kyoto"` non atopa `Travel/Xapón/Kyoto`.
- `-v` amosa a consulta cos alias, e `--no-aliases` busca as etiquetas tal
  como se escriben.
- Os alias lense do cartafol de datos de Bagheera Image Viewer. Se este usa
  outro (a súa opción `--data-dir`), pon o mesmo cartafol na variable de
  contorno `BAGHEERA_DATA_DIR` para buscar cos seus alias.

---

## 7. Tipos admitidos

Admítense os seguintes tipos, para usalos na opción `--type` ou na propiedade `type`:

- Archive
- Folder
- Audio
- Video
- Image
- Document
  - Spreadsheet
  - Presentation
- Text

Un ficheiro pode ter varios tipos: unha folla de cálculo é `Spreadsheet` e
`Document`, e un ficheiro de texto, `Text` e case sempre `Document`. Atópase por
calquera deles.

---

## 8. Propiedades de busca admitidas

As propiedades agrúpanse por tipo de ficheiro para consultalas máis facilmente.

### Todos os ficheiros

- filename
- mimetype (Un tipo enteiro, como `mimetype:image/jpeg`, ou unha das súas palabras, como `mimetype:jpeg`. **Baloo** tarda minutos en atopar un tipo enteiro que teñen moitos ficheiros, así que **Bagheera** busca entón as súas palabras: con miles de ficheiros, `mimetype:application/zip` pode atopar tamén os de `application/epub+zip`)
- modified (Co formato aaaa-MM-dd. `=` atopa os ficheiros modificados ese día, a calquera hora; un mes ou un ano sós, como `modified=2025-06`, non atopan nada)
- rating
- tags
- type
- userComment (Nota: pon entre comiñas os textos con espazos, como `userComment:"perfect face"`, ou usa guións baixos: `userComment:perfect_face`)

### Audio

- Album
- AlbumArtist
- Artist
- BitRate
- Channels
- Comment
- Composer
- Duration (Valor en segundos; por exemplo, `'duration > 300'` para ficheiros de máis de 5 minutos)
- Genre
- Lyricist
- ReleaseYear
- SampleRate
- TrackNumber

### Documentos

- Author
- Copyright
- CreationDate (Unha data e hora, como `2024-04-02T10:30:00`. Nota: `=`, `==` e `:` cun día non atopan nada; usa `>=` e `<`, como `creationdate>=2024-04-02 creationdate<2024-04-03`, ou `:` cun ano: `creationdate:2024`. Para `HAVING`, consulta a observación **Datas** en [Having](#9-having)).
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

### Imaxes

- ImageDateTime (Unha data e hora, como `2024-04-02T10:30:00+02:00`. Nota: `=`, `==` e `:` cun día non atopan nada; usa `>=` e `<`, como `imagedatetime>=2024-04-02 imagedatetime<2024-04-03`, ou `:` cun ano: `imagedatetime:2024`. Para `HAVING`, consulta a observación **Datas** en [Having](#9-having)).
- ImageOrientation
- Manufacturer (A marca da cámara)
- Model (O modelo da cámara)
- PhotoApertureValue
- PhotoDateTimeOriginal (Unha data e hora, coma ImageDateTime)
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

### Outras propiedades dispoñibles

A documentación de **Baloo** non inclúe estas propiedades, pero tamén se poden buscar. Só atopan algo se **Baloo** le ese dato dos teus ficheiros:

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

### Atallos de Bagheera

Estas dúas propiedades non existen en **Baloo**: **Bagheera** escríbeas con
outras. Funcionan na consulta principal, en `SUBQUERY` e en `HAVING`.

| Atallo | Equivale a | Atopa |
| ------ | ---------- | ----- |
| `folder:Fotos` | `(type:folder AND filename:Fotos)` | Os cartafoles con esa palabra no seu nome, non os ficheiros que conteñen. |
| `resolution>=1920x1080` | `(width>=1920 AND height>=1080)` | As imaxes e os vídeos de polo menos ese ancho e ese alto. |

- `folder` admite `:`, `=` e `==`, e `resolution` tamén `>`, `<`, `>=` e `<=`.
  En `resolution`, `:` é o mesmo que `=`.
- `resolution` compara os dous lados: `resolution>=1920x1080` deixa fóra unha foto
  vertical de 1080x1920.
- `!=` e `!:` só funcionan en `HAVING`: `HAVING resolution!=1920x1080`.
- Unha resolución que non sexa `ANCHOxALTO` detén a busca cun erro.

```bash
# As imaxes de polo menos 1920x1080 dos cartafoles chamados "Vacacións".
bagheerasearch 'folder:Vacacións SUBQUERY type:Image resolution>=1920x1080'
```

### Persoas, grupos e álbums

Unha persoa, un grupo ou un álbum atópase por calquera dos nomes que ten en
[Bagheera Manager](Manual%20de%20uso%20de%20Bagheera%20Manager%20(gl).md): se *Xulio
Verne* é un alias de *Jules Verne*, `author:"Xulio Verne"` atopa os libros dos dous
nomes. Vale para `author`, `artist`, `albumartist`, `composer`, `lyricist`,
`performer`, `ensemble`, `arranger`, `conductor` e `album`.

Ademais, **Bagheera** ten dúas propiedades que buscan en varias á vez:

| Propiedade | Busca en |
| ---------- | -------- |
| `musician:Wagner` | Todas as propiedades de música da lista anterior, é dicir, todas menos `author` e `album`. |
| `person:Verne` | As mesmas, `author` e as etiquetas vinculadas a esa persoa en Bagheera Manager. |

- Funcionan tamén sen Bagheera Manager, pero só co nome que escribas.
- Na consulta admiten `:`, `=` e `==`. En `HAVING`, tamén os demais operadores.
- En `HAVING`, `album` só compara o título que está no ficheiro.
- `--no-aliases` busca o nome tal como se escribe.
- Un nome de varias palabras pode non atoparse nos ficheiros con varios artistas ou
  autores (ver [Non se atopa unha frase nunha propiedade con varios
  valores](#non-se-atopa-unha-frase-nunha-propiedade-con-varios-valores)).

```bash
# A música na que participa Richard Wagner, como compositor ou como outra cousa.
bagheerasearch 'musician:"Richard Wagner"'
```

---

## 9. Having

A cláusula `HAVING` permite filtrar os resultados que devolve **Baloo**. Admite a sintaxe estándar de **Baloo** máis o operador `NOT`. Unha palabra sen propiedade búscase na ruta do ficheiro: `HAVING "NOT pdf"` descarta os ficheiros cuxa ruta contén `pdf`. Pon entre comiñas ou escapa os operadores da shell como `>`, `>=`, `<` ou `<=`.

Ademais, podes usar:

- `==` (igualdade que distingue maiúsculas; non se comporta igual ca '==' en Baloo)
- `!=` (distinto)
- `!:` (non contén)
- Comparación entre propiedades (por exemplo, `width > height`).
- `changed`: Unha propiedade **propia de Bagheera** co día do último cambio do ficheiro ou dos seus atributos: o seu contido, nome, permisos ou etiquetas (o `ctime` que garda **Baloo**, co formato `aaaa-MM-dd`). Non é a data de creación, que **Baloo** non garda.

### Observacións importantes

- **Precedencia**: `NOT` é o que máis liga, despois `AND` e despois `OR`, e as condicións escritas unha detrás doutra únense con `AND`: `a OR b c` é `a OR (b AND c)`. Non é a orde de **Baloo**, que vai de esquerda a dereita. `AND`, `OR` e `NOT` escríbense en maiúsculas, e só son valores entre comiñas: `tags="NOT"`.
- **Maiúsculas e acentos**: As comparacións de texto ignoran as maiúsculas e os acentos, como **Baloo**, salvo con `==`: `author=jose` atopa "José", e `author==José` só iso. `<` e `>` tamén os ignoran. A puntuación conta: `subject="Ciencia Ficción"` non atopa "Ciencia-Ficción", mentres que **Baloo** atopa as dúas.
- **Números**: `=`, `!=`, `>`, `<`, `>=` e `<=` comparan números cando os dous valores son números: `rating=05` atopa os ficheiros con valoración 5 e `width=1920.0` as imaxes de 1920 píxeles de largo. Como en **Baloo**, `:` busca o número, non as súas cifras: `rating:1` non atopa os ficheiros con valoración 10. Nas propiedades con decimais, tres caracteres ou máis atopan tamén os números que empezan por eles: `framerate:29.9` atopa 29.97. Un número con decimais é o que se mostra: `photofnumber=3.3` atopa tamén 3.299999952316284. Os demais valores compáranse como textos: `width>1920px` atopa tamén as imaxes de 300 píxeles de largo, así que un valor que non é un número dá un aviso. Tamén o dan un tipo ou unha data que ningún ficheiro pode ter.
- **Datas**: As datas compáranse como textos, o que respecta a súa orde. `modified` e `changed` son días locais (`aaaa-MM-dd`), así que `=` atopa un día e `:` un mes ou un ano (`modified:2025-06`). As datas dos metadatos (ImageDateTime, PhotoDateTimeOriginal, CreationDate...) levan tamén a hora (`2024-04-02T10:30:00`): `=` e `==` cun día nunca coinciden con elas e `<=` deixa fóra ese día. Usa `:` (`imagedatetime:2024-04-02`, `imagedatetime:2024-04`) ou `>=` e `<`.
- **Valores baleiros**: Podes comprobar se hai ou non un valor con comiñas baleiras. Por exemplo, `tags!=""` atopa calquera ficheiro con polo menos unha etiqueta, e `tags=""` os ficheiros sen etiquetas.
- **Valores que faltan**: Un ficheiro sen unha propiedade (un ficheiro sen valorar non ten `rating`) só cumpre as comparacións `!=` e `!:` cun valor. Por exemplo, `rating<4` non atopa os ficheiros sen valorar: usa `rating=""` para atopalos, `NOT rating>0` para atopar os ficheiros sen valorar ou con valoración 0, ou `rating<4 OR rating=""` para incluílos.
- **Niveis das etiquetas**: As comparacións fanse coa ruta completa da etiqueta, con cada un dos seus niveis e con cada unha das súas palabras. Un ficheiro etiquetado `People/María Callas` coincide con `People`, `María Callas`, `Maria`, `María`, `Callas` e a ruta completa, tamén cos espazos cambiados por guións baixos (`María_Callas`, `People/María_Callas`). Unha ruta non coincide coas súas subetiquetas: `tags=Travel/Japan` non atopa `Travel/Japan/Kyoto`, pero `tags:Travel/Japan` si.
- **Tipos MIME**: `mimetype=image/jpeg` compara o tipo enteiro, e `mimetype=jpeg` unha das súas palabras. Con `:` o tipo ten todas as palabras, a última quizais sen rematar: `mimetype:application/zip` atopa tamén `application/epub+zip`, e `=` non.
- **Listas de valores**: Coas etiquetas dun ficheiro, ou con varios artistas ou autores, `=`, `:` e as demais comparacións positivas cúmprense cando coincide un dos valores; `!=` e `!:` cúmprense cando non coincide ningún. `tags!=Urxente` é o mesmo que `NOT tags=Urxente`: descarta todos os ficheiros etiquetados `Urxente`, teñan as outras etiquetas que teñan. É igual cando os dous lados son propiedades: `albumartist=artist` cúmprese cando o artista do álbum é un dos artistas.
- **Valores e propiedades**: Un valor entre comiñas é sempre un texto: `tags="Location"` busca esa etiqueta. Un nome de propiedade sen comiñas compara as dúas propiedades (`width > height`), e coas etiquetas é tamén unha etiqueta: `tags=Model` atopa os ficheiros etiquetados `Model`. Un ficheiro sen a segunda propiedade non cumpre `>`, `<`, `>=` nin `<=`. Os números e as datas sen comiñas son sempre valores.
- **Límite de caracteres**: A diferenza de **Baloo**, en `HAVING` non se aplica o mínimo de 3 caracteres para os valores de texto.
- **Comiñas**: Os valores con espazos, parénteses, operadores ou algún de `,` `;` `|` `*` `?` deben ir entre comiñas: `HAVING 'tags="Ciencia ficción"'`. As letras de calquera alfabeto e os demais símbolos non precisan comiñas: `HAVING 'tags=マリア tags=María'`, `HAVING 'tags=AT&T'`, `HAVING "artist=O'Brien"`.
- **Outros nomes**: Como en **Baloo**, `kind`, `mtime` e `tag` son `type`, `modified` e `tags`. `content`, `metadata`, `includefolder` e `embeddedrating` só funcionan na consulta: `HAVING` dá un aviso.
- **Erros de sintaxe**: Unha cláusula `HAVING` cun erro de sintaxe detén a busca cunha mensaxe de erro. Unha propiedade mal escrita (`artits:Queen`) non a detén, pero dá un aviso.
- **Velocidade**: As condicións que **Baloo** pode buscar por si mesmo envíanse tamén a **Baloo**, así que a expresión avalíase sobre moitos menos ficheiros, ou sobre ningún cando **Baloo** atopa xusto os ficheiros de toda a expresión, como con `width>=1920 height>=1080`. Os resultados son os mesmos. Están enumeradas no [resumo](#resumo) das limitacións de **Baloo**.

---

## 10. Subconsultas

A consulta principal selecciona cartafoles; cada `SUBQUERY` busca dentro deses
cartafoles. Sen consulta principal, buscan en todo o directorio global, ou en
todos os ficheiros indexados. O directorio global restrinxe a consulta principal, mentres que
`--type`, `--year`, `--month` e `--day` filtran só os resultados das
subconsultas, non os cartafoles seleccionados pola consulta principal. A
primeira subconsulta inicia o conxunto de resultados: un `AND`, `OR` ou
`OR EXCLUSIVE` diante dela ignórase, pero `NOT` toma o complemento dos seus
resultados. Os resultados seguintes combínanse polo ID do ficheiro:

- `SUBQUERY` ou `AND SUBQUERY`: intersección.
- `AND NOT SUBQUERY`: diferenza.
- `OR SUBQUERY`: unión.
- `OR NOT SUBQUERY`: unión co complemento da subconsulta.
- `OR EXCLUSIVE SUBQUERY`: diferenza simétrica (XOR).

Cun `--type` distinto de `Folder`, os directorios exclúense aínda que o índice
de Baloo os clasifique por erro como dese tipo.

O complemento fórmano os elementos indexados dos cartafoles seleccionados que
cumpren os filtros de tipo e de data da subconsulta e non están nos resultados
filtrados desa subconsulta. Se a consulta principal non selecciona ningún
cartafol, o resultado está baleiro. `AND` e `AND NOT` teñen precedencia sobre
`OR EXCLUSIVE`, que ten precedencia sobre `OR` e `OR NOT`. Os operadores coa
mesma precedencia avalíanse de esquerda a dereita. Cada busca pode ter o seu
propio `HAVING`. Os cartafoles que selecciona a consulta principal non son
resultados, só o que conteñen (un cartafol seleccionado dentro doutro si o é).
Os resultados ordénanse por data de modificación, do máis recente ao máis
antigo, como ordena Baloo unha busca, agás que `--sort` pida outra orde; con
`--sort none` conservan a orde na que as buscas os atopan por primeira vez.
`--offset` e `--limit` aplícanse despois das operacións de conxuntos e da
ordenación.

**Exemplo:** Buscar documentos modificados a semana pasada dentro de cartafoles que coinciden con "Proxecto".

```bash
bagheerasearch --type Document Proxecto SUBQUERY "MODIFICADO A SEMANA PASADA"
```

---

## 11. Limitacións de Baloo e como superalas

**Bagheera Search** envía a consulta a **Baloo** e despois traballa co que
**Baloo** devolve. Algunhas buscas non se poden escribir coa sintaxe de
**Baloo**, e outras dan resultados distintos do que cabería esperar. A sintaxe
ampliada de **Bagheera** (`HAVING`, `SUBQUERY` e as expresións de data)
cóbreas. Esta sección enumera cada limitación cun exemplo e a forma de
conseguir a busca que queres.

Como traballan xuntas as dúas partes:

- A **consulta** (todo o que vai antes de `HAVING` ou `SUBQUERY`) vai a
  **Baloo**, coa súa sintaxe e os seus límites. Debe acoutar a busca todo o
  posible: un tipo, un cartafol (`--directory`), unha etiqueta ou unha data.
- `HAVING` le o índice de cada ficheiro que devolveu **Baloo** e conserva os
  que cumpren a expresión. Ten a súa propia sintaxe, máis rica (ver
  [Having](#9-having)).
- `SUBQUERY` lanza buscas independentes de **Baloo** dentro dos cartafoles que
  selecciona a consulta principal e combina os seus resultados como conxuntos
  (ver [Subconsultas](#10-subconsultas)).

### Non hai NOT

**Baloo** non ten o operador `NOT`. Toma `NOT` como unha palabra máis que
buscar, así que unha consulta coma esta non deixa nada fóra: atopa só as imaxes
que ademais conteñen a palabra "not" (a miúdo ningunha), sen dar erro:

```bash
bagheerasearch 'type:Image NOT tags:Traballo'    # Sintaxe de Baloo: busca a palabra "not"
```

**Bagheera** detén unha consulta así cun erro en lugar de devolver un resultado
baleiro. Para deixar fóra ficheiros, usa unha destas formas:

```bash
# HAVING con NOT: as imaxes sen a etiqueta Traballo.
bagheerasearch type:Image HAVING NOT tags=Traballo

# O mesmo con "distinto".
bagheerasearch type:Image HAVING tags!=Traballo

# Restar os resultados dunha segunda busca con AND NOT SUBQUERY.
bagheerasearch --directory ~/Imaxes SUBQUERY type:Image AND NOT SUBQUERY tags:Traballo
```

`HAVING` compara exactamente as etiquetas de cada ficheiro: `tags!=Traballo`
deixa fóra os ficheiros coa etiqueta `Traballo`, un nivel `Traballo`
(`Proxectos/Traballo`) ou unha palabra `Traballo` (`Traballo Final`), pero
conserva `Traballos`. Con varias palabras, a etiqueta ou un dos seus niveis ten
que ser o valor completo: `tags!="Julia Roberts"` deixa fóra
`People/Julia Roberts`. `AND NOT SUBQUERY tags:Traballo` resta o que **Baloo**
atopa para `tags:Traballo`, e **Baloo** atopa tamén as palabras que empezan por
`Traballo`, así que deixa fóra tamén `Traballos`. Usa `HAVING` cando precises a
regra exacta e `SUBQUERY` cando queiras o significado de **Baloo** da busca
restada, ou para restar unha busca enteira coas súas propias condicións.

### Non hai "distinto" nin "non contén"

**Baloo** tampouco ten `!=` nin `!:`: unha consulta que os leve detense cun erro.
`HAVING` ten os dous:

```bash
# Imaxes cuxo título non contén "borrador".
bagheerasearch type:Image HAVING 'title!:borrador'

# Imaxes cuxo modelo de cámara non é "Pixel 7" (entre comiñas: ten un espazo).
bagheerasearch type:Image HAVING 'model!="Pixel 7"'
```

### AND e OR non teñen precedencia en Baloo

**Baloo** avalía `AND` e `OR` de esquerda a dereita, sen darlle a `AND`
precedencia sobre `OR`:

```bash
# Baloo leo como (tags:Familia OR tags:Viaxes) AND rating>=4:
bagheerasearch 'tags:Familia OR tags:Viaxes AND rating>=4'

# Escribe as parénteses para obter Familia, ou Viaxes con valoración 4 ou máis:
bagheerasearch 'tags:Familia OR (tags:Viaxes AND rating>=4)'
```

`HAVING` segue a precedencia habitual (`NOT`, despois `AND`, despois `OR`), así
que o mesmo texto significa outra cousa alí:

```bash
# HAVING leo como tags=Familia OR (tags=Viaxes AND rating>=4):
bagheerasearch type:Image HAVING 'tags=Familia OR tags=Viaxes AND rating>=4'
```

Usa parénteses nos dous sitios sempre que mestures `AND` e `OR`.

### Buscar unha etiqueta atopa tamén as etiquetas máis longas que a conteñen

**Baloo** non garda as etiquetas tal como as escribiches para buscar nelas,
senón as palabras que as forman: para un ficheiro etiquetado
`People/Julia Roberts` garda as palabras `people`, `julia` e `roberts` (en
minúsculas e sen acentos). Unha busca de `tags="People/Julia"` atopa os
ficheiros cunha etiqueta que ten as palabras `people` e `julia`, nesa orde, así
que atopa tamén as etiquetas máis longas que as conteñen:

| Etiqueta do ficheiro | Atópaa `tags="People/Julia"`? |
| --- | --- |
| `People/Julia` | Si |
| `People/Julia Roberts` | Si: ten as palabras `people` e `julia` |
| `People/Julia Child` | Si, polo mesmo motivo |
| `People/Juliana` | Non: `juliana` é outra palabra (entre comiñas, as palabras deben ser enteiras) |

`HAVING` compara as etiquetas tal como as escribiches, así que conserva só a
etiqueta exacta:

```bash
# Atopa People/Julia, pero tamén People/Julia Roberts e People/Julia Child.
bagheerasearch 'tags="People/Julia"'

# Só os ficheiros etiquetados exactamente People/Julia:
bagheerasearch 'tags="People/Julia"' HAVING 'tags="People/Julia"'

# Ciencia, pero non Ciencia ficción:
bagheerasearch tags=Ciencia HAVING 'tags!="Ciencia ficción"'
```

Conserva o termo de **Baloo** antes de `HAVING`: fai que **Baloo** devolva
poucos ficheiros, e `HAVING` só ten que revisar eses.

### As palabras parciais precisan tres caracteres

**Baloo** atopa as palabras que empezan por un texto só cando o texto ten tres
caracteres ou máis. Os textos máis curtos teñen que ser palabras enteiras:

```bash
bagheerasearch tags:Jo     # Sintaxe de Baloo: só unha palabra de etiqueta que sexa exactamente "Jo"
bagheerasearch tags:Joh    # Sintaxe de Baloo: John, Johnson...
```

`HAVING` busca calquera texto dentro do valor, sexa cal sexa a súa lonxitude:

```bash
# Imaxes cunha etiqueta que contén "jo": Jo, John, Major...
bagheerasearch type:Image HAVING tags:jo
```

### Non se buscan os nomes dos cartafoles

As palabras que **Baloo** atopa para un ficheiro saen do seu nome e do seu
contido, non dos cartafoles nos que está. Unha foto `IMG_1234.jpg` do cartafol
`Vacacións 2024` non se atopa coa palabra `vacacións`:

```bash
bagheerasearch vacacións    # Sintaxe de Baloo: o cartafol e os ficheiros chamados "vacacións", non as fotos que contén
```

**Bagheera** ten tres formas de buscar por cartafol:

```bash
# Unha palabra sen propiedade en HAVING búscase en toda a ruta.
bagheerasearch type:Image HAVING vacacións

# Os cartafoles que coinciden con "vacacións" e despois as imaxes que conteñen.
bagheerasearch vacacións SUBQUERY type:Image

# Un cartafol coñecido: restrinxe a busca a el.
bagheerasearch --directory '~/Imaxes/Vacacións 2024' type:Image
```

### Non se poden atopar os ficheiros sen un valor

**Baloo** non ten ningún termo para un valor que un ficheiro non ten: un
ficheiro sen valorar non ten valoración, así que `rating=0` non atopa nada, e
non hai forma de pedir os ficheiros sen etiquetas. `HAVING` comproba se hai un
valor con comiñas baleiras:

```bash
# Imaxes sen valoración.
bagheerasearch type:Image HAVING 'rating=""'

# Imaxes sen etiquetas, e imaxes con polo menos unha etiqueta.
bagheerasearch type:Image HAVING 'tags=""'
bagheerasearch type:Image HAVING 'tags!=""'

# Con valoración inferior a 3, incluídas as que non teñen valoración.
bagheerasearch type:Image HAVING 'rating<3 OR rating=""'
```

### Non se poden comparar dúas propiedades

**Baloo** compara unha propiedade só cun valor: unha consulta con `width>height`
detense cun erro. En `HAVING`, un nome de propiedade sen comiñas á dereita é o valor desa
propiedade:

```bash
# Imaxes apaisadas.
bagheerasearch type:Image HAVING 'width>height'

# Imaxes cuxo nome, permisos ou etiquetas cambiaron despois ca o seu contido.
bagheerasearch type:Image HAVING 'changed>modified'
```

### Non hai data de cambio

**Baloo** garda a data do último cambio de cada ficheiro (`ctime`: contido,
nome, permisos ou etiquetas), pero non busca por ela: unha consulta con `changed`
detense cun erro. `HAVING` si a ten (non hai data de creación: **Baloo** non a garda):

```bash
# Imaxes cuxo nome, permisos, etiquetas ou contido cambiaron en 2024 ou despois.
bagheerasearch type:Image HAVING 'changed>=2024-01-01'
```

### As comparacións de texto non distinguen maiúsculas

**Baloo** non ten ningunha comparación que distinga maiúsculas. En `HAVING`,
`==` compara o texto exacto:

```bash
# A etiqueta escrita "NASA", non "Nasa" nin "nasa".
bagheerasearch tags:nasa HAVING tags==NASA
```

### Datas relativas

**Baloo** só entende datas fixas. **Bagheera** converte as expresións de data
nos intervalos de datas que entende **Baloo**, na consulta, en `HAVING` e nas
subconsultas (ver [Análise avanzada de datas](#5-análise-avanzada-de-datas)):

```bash
bagheerasearch type:Image MODIFIED LAST WEEK
bagheerasearch type:Image HAVING MODIFICADO ESTE ANO
```

### Combinar buscas distintas

Unha soa consulta de **Baloo** non pode combinar dúas buscas como conxuntos:
non ten diferenza nin "unha ou outra pero non as dúas". Con subconsultas, cada
busca lánzase por separado (co seu propio `HAVING`) e combínanse os seus
resultados:

```bash
# Etiquetadas Familia ou Viaxes, pero non as dúas (diferenza simétrica).
bagheerasearch --directory ~/Imaxes SUBQUERY tags:Familia OR EXCLUSIVE SUBQUERY tags:Viaxes

# Cada busca co seu propio HAVING: Familia con valoración 5, ou Viaxes con 4 ou máis.
bagheerasearch --directory ~/Imaxes --type Image SUBQUERY tags:Familia HAVING rating=5 OR SUBQUERY tags:Viaxes HAVING 'rating>=4'

# Modificadas este mes e sen as etiquetas Traballo nin Borrador.
bagheerasearch --directory ~/Imaxes SUBQUERY MODIFIED THIS MONTH AND NOT SUBQUERY tags:Traballo AND NOT SUBQUERY tags:Borrador
```

A consulta principal selecciona os cartafoles nos que buscan as subconsultas.
Aquí está baleira, así que buscan en todo `--directory`, incluídos os seus
subcartafoles.

### Frases: comiñas e guións baixos

**Baloo** busca un texto entre comiñas dobres como unha frase: as súas palabras
xuntas e nesa orde. As palabras unidas por `_` son a mesma frase, en calquera
propiedade (`tags`, `usercomment`, `title`, `generator`...) e no texto dos
ficheiros. Estas dúas atopan os mesmos ficheiros:

```bash
bagheerasearch 'usercomment:"perfect face"'
bagheerasearch usercomment:perfect_face
```

**Baloo** non coñece as comiñas simples: en `usercomment:'perfect face'` busca
as dúas palabras en calquera sitio, así que atopa outros ficheiros, ou ningún
(`generator:'Adobe Photoshop'` non atopa nada), e non atopa nada cun tipo, un
número ou unha data (`type:'Image'`, `width>'1920'`). **Bagheera** envía
calquera texto entre comiñas, simples ou dobres, con comiñas dobres e as súas
palabras unidas con `_`, así que as dúas comiñas funcionan con calquera valor.
Bagheera Image Viewer fai o mesmo cos seus dous motores de busca.

A shell quita as comiñas antes de que **Bagheera** as vexa. En
`bagheerasearch usercomment:"perfect face"` recibe `usercomment:perfect face`:
a palabra `perfect` no comentario, e `face` en calquera sitio. Pon comiñas
simples arredor do termo ou de toda a consulta, para que a shell as quite e
conserve as comiñas dobres, ou une as palabras con `_`:

```bash
bagheerasearch usercomment:"perfect face"        # a shell quita as comiñas: dúas palabras
bagheerasearch usercomment:'"perfect face"'      # unha frase
bagheerasearch 'usercomment:"perfect face"'      # unha frase
bagheerasearch usercomment:perfect_face          # unha frase
bagheerasearch tags='"Utada Hikaru"' type:Image  # unha frase nun termo da consulta
```

A barra de busca de Bagheera Image Viewer non é unha shell: escribe a consulta
sen as comiñas exteriores que precisa a shell, `tags="Utada Hikaru"` ou
`tags=Utada_Hikaru` (as comiñas simples, `tags='Utada Hikaru'`, tamén
funcionan). Conserva as comiñas despois dunha propiedade, pero quítaas dunha
palabra enteira entre comiñas, como fai a shell: para unha frase sen propiedade
escribe `perfect_face`.

En `HAVING`, `_` é un carácter coma os demais, salvo nas etiquetas, que tamén se
comparan cos seus espazos cambiados por `_`. Un comentario de usuario compárase
palabra a palabra: **Baloo** garda as súas palabras, non o texto, así que
`HAVING 'usercomment=perfect usercomment=face'` funciona, pero nin
`usercomment:perfect_face` nin `'usercomment:"perfect face"'` atopan nada alí.
Busca unha frase dun comentario na consulta, antes de `HAVING`.

### Non se atopa unha frase nunha propiedade con varios valores

Un ficheiro pode ter varios valores nunha propiedade: os autores dun libro
escrito por dúas persoas, ou os artistas dun dúo. Desde a versión 6.32,
**Baloo** non atopa unha frase nesa propiedade, nin con `:` nin con `=`, nin
entre comiñas nin con `_`. Non atopa o ficheiro por ningún dos seus valores,
aínda que si cada unha das súas palabras: unha canción de `"Joliet" Jake Blues`
e `Ray Charles` non a atopa nin `artist:"Joliet Jake Blues"` nin
`artist:"Ray Charles"`. Así, buscar un autor ou un artista polo seu nome
completo pode deixar fóra ficheiros só porque o campo ten máis nomes. As
etiquetas e o texto dos ficheiros non teñen este problema.

Con varias palabras, `:` e `=` son a mesma busca en **Baloo**: as palabras
xuntas e nesa orde. **Baloo** garda as palabras dun valor, non o seu texto (ver
[Buscar unha etiqueta atopa tamén as etiquetas máis longas que a
conteñen](#buscar-unha-etiqueta-atopa-tamén-as-etiquetas-máis-longas-que-a-conteñen)),
así que `:` non busca un texto dentro do valor. Só se diferencia de `=` cunha
soa palabra, que tamén atopa ao principio de palabras máis longas (ver [As
palabras parciais precisan tres
caracteres](#as-palabras-parciais-precisan-tres-caracteres)).

**Bagheera** busca tamén como frases os nomes de persoas que coñece, os que
amosa Bagheera Manager, con cada forma na que aparecen nos ficheiros, así que
ten o mesmo límite. Un **Baloo** con isto corrixido atopa con
`artist:"Lionel Richie"` as cancións que Lionel Richie comparte con outros
artistas. Mentres tanto, busca cada palabra na propiedade e engade `HAVING`
para quedar só cos ficheiros nos que un dos valores é ese nome, porque as
palabras poden vir de nomes distintos (`artist:Lionel artist:Richie` atopa
tamén «Richie Lionel»):

```bash
# Cada palabra nos artistas: atopa tamén as cancións con máis artistas.
bagheerasearch artist:Lionel artist:Richie

# Só os ficheiros co artista Lionel Richie, só ou con outros.
bagheerasearch 'artist:Lionel artist:Richie HAVING artist="Lionel Richie"'
```

### Comiñas

Escribe a consulta de forma que a shell pase a expresión de `HAVING` sen as
súas comiñas exteriores. Estas dúas formas son iguais:

```bash
bagheerasearch type:Image HAVING 'tags!="Ciencia ficción"'
bagheerasearch 'type:Image HAVING tags!="Ciencia ficción"'
```

En Bash, escribe as condicións con `!:` entre comiñas simples, como
`'title!:borrador'`. Sen comiñas, ou entre comiñas dobres, Bash toma `!:` por unha
orde do historial e dá un erro. E sen comiñas, `>` e `<` escriben ou len un
ficheiro: `HAVING width>height` crea un chamado `height`.

Pero unhas comiñas arredor de toda a expresión de `HAVING` dentro dunha consulta
que xa vai entre comiñas convértena nun texto que buscar na ruta: en
`bagheerasearch 'type:Image HAVING "NOT tags=Traballo"'`, `HAVING` conserva os
ficheiros cuxa ruta contén `NOT tags=Traballo`. A barra de busca de Bagheera
Image Viewer quita as comiñas exteriores de cada palabra, como fai a shell, así
que alí `type:Image HAVING "NOT tags=Traballo"` funciona. A barra de busca e os
campos **Having** de Bagheera Search GUI consérvanas, así que escribe alí a
expresión sen comiñas exteriores: `NOT tags=Traballo`.

### Resumo

| Queres | Baloo | Bagheera |
| --- | --- | --- |
| Deixar fóra unha etiqueta | Non é posible (`NOT` búscase como palabra) | `HAVING tags!=Traballo`, `HAVING NOT tags=Traballo` ou `AND NOT SUBQUERY tags:Traballo` |
| Unha frase | `"a b"` ou `a_b` (`'a b'` busca as palabras en calquera sitio) | `"a b"`, `'a b'` ou `a_b` |
| Un nome entre varios valores dunha propiedade | Cada palabra: `artist:Lionel artist:Richie` (a frase non atopa o ficheiro) | O mesmo ca **Baloo**: `artist:Lionel artist:Richie HAVING artist="Lionel Richie"` |
| Distinto, non contén | Non é posible | `HAVING title!=x`, `HAVING 'title!:x'` |
| `AND` antes ca `OR` | De esquerda a dereita: escribe parénteses | `HAVING` dálle precedencia a `AND` |
| Unha etiqueta exacta | Atopa tamén etiquetas máis longas | `HAVING 'tags="People/Julia"'` |
| Parte dunha palabra de 1 ou 2 caracteres | Non é posible | `HAVING tags:jo` |
| Ficheiros dentro de cartafoles polo nome do cartafol | Non é posible | `HAVING vacacións`, `vacacións SUBQUERY type:Image` |
| Ficheiros sen un valor | Non é posible | `HAVING 'rating=""'`, `HAVING 'tags=""'` |
| Comparar dúas propiedades | Non é posible | `HAVING 'width>height'` |
| Data de cambio (`ctime`) | Non é posible | `HAVING 'changed>=2024-01-01'` |
| Texto que distingue maiúsculas | Non é posible | `HAVING tags==NASA` |
| Datas relativas | Non é posible | `MODIFICADO A SEMANA PASADA` |
| Diferenza, XOR de buscas | Non é posible | `AND NOT SUBQUERY`, `OR EXCLUSIVE SUBQUERY` |

`HAVING` le o índice de cada ficheiro que devolve **Baloo**, así que é máis
lento ca un termo de **Baloo**: dálle a **Baloo** unha consulta que acoute a
busca. **Bagheera** xa lle envía a **Baloo** as condicións de `HAVING` que pode
buscar por si mesmo, así que `HAVING 'rating>=4'` é tan rápido coma o termo de
**Baloo**. Son estas:

- Números: `rating`, `width`, `height`, `duration`, `releaseYear`,
  `trackNumber` e similares fronte a un número, agás con `!=`.
- Datas: `modified` fronte a unha data, agás con `!=`.
- Etiquetas: unha palabra, un nivel ou a etiqueta completa (`tags=paris`,
  `tags="Julia Roberts"`) ou unha parte dunha etiqueta (`tags:paris`).
- Tipos: `type=Image`, e o tipo MIME ou unha palabra súa (`mimetype=png`).
- Textos: `title`, `album`, `genre`, `model`, `subject` e similares, e o nome
  completo do ficheiro, con `=` ou `==` (`model="NIKON D90"`,
  `filename=praia.jpg`). Non con `:`, que atopa calquera parte do texto, nin
  os nomes de persoas (`artist`, `author`...), que `HAVING` atopa tamén polos
  seus outros nomes.

Poden ir unidas con `AND`, e con `OR` se **Baloo** pode buscar todas as
condicións do `OR`; as que levan `NOT` non se envían.

---

## 12. Exemplos

Estes son algúns exemplos prácticos de como usar **Bagheera Search**:

```bash
# Imaxes modificadas hoxe.
bagheerasearch --type image MODIFICADO HOXE

# Apaisadas e sen a etiqueta "Traballo".
bagheerasearch --type image HAVING "width > height AND NOT tags:Traballo"

# Ficheiros con valoración alta modificados o ano pasado.
bagheerasearch "rating >= 9 AND MODIFICADO HAI 1 ANO"

# Busca complexa con varios criterios.
bagheerasearch "(tags:cosplay OR tags:retrato) AND width < 1000 AND rating > 0"

# Ficheiros que coinciden con Baloo dentro de cartafoles que coinciden con KDE en "~/Documentos".
bagheerasearch --directory '~/Documentos' KDE SUBQUERY Baloo

# Presentacións que coinciden con Baloo ou Bagheera dentro de cartafoles que coinciden con KDE.
bagheerasearch --directory '~/Documentos' KDE SUBQUERY Baloo OR SUBQUERY Bagheera --type Presentation

# Ficheiros etiquetados "Ciencia" sen a etiqueta "Ficción".
bagheerasearch tags=Ciencia HAVING "NOT tags=Ficción"
```

---

## 13. Solución de problemas

### Resultados incorrectos ou que faltan

1. Comproba con `balooctl6 status` que **Baloo** está en marcha e rematou de indexar:
   o estado do indexador ten que ser *Inactivo*. Se está desactivado, actívao con
   `balooctl6 enable`.
2. Comproba que **Baloo** indexa o cartafol do ficheiro, na Configuración do sistema
   de Plasma. Bagheera só atopa o que está no índice de **Baloo**
   (`~/.local/share/baloo/index`).
3. Mira o que **Baloo** sabe do ficheiro, con
   [Información de Baloo](#información-de-baloo) ou con `balooshow6 -x ficheiro`. Se a
   información é antiga, usa **Reindexar**.
4. Comproba con `-v` a consulta que se busca, e le
   [Limitacións de Baloo e como superalas](#11-limitacións-de-baloo-e-como-superalas):
   moitas buscas que parecen correctas significan outra cousa para **Baloo**.

### Problemas de dependencias

Bagheera precisa a biblioteca `libbaloo_wrapper.so`, que se compila ao
instalalo. Se a busca falla porque non a atopa ("Baloo wrapper … not found"),
instala os paquetes de desenvolvemento que enumera o
[README](../README.MD#-requirements) e volve instalar Bagheera.