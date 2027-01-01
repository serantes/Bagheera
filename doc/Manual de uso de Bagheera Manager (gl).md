# Manual de uso de Bagheera Manager

## 1. Introdución

**Bagheera Manager** amosa as persoas, grupos e álbums que aparecen nos metadatos
dos teus ficheiros (os autores dos libros, os compositores da música…), e as túas
etiquetas. Con el podes:

* Ver quen aparece nos teus ficheiros, en cantos e cales son.
* Unir as formas de escribir a unha mesma persoa, como *H. G. Wells* e
  *Wells, H. G.*
* Dar a un nome outros nomes (alias), un tipo, unha ficha e ligazóns.
* Vincular unha persoa coa súa etiqueta, para atopar xuntos os seus libros e as
  súas fotos.

**Bagheera Search** aproveita o que fas aquí: `author:"Julio Verne"` atopa os
libros de *Jules Verne* en canto o primeiro nome é un alias do segundo.

**Os teus ficheiros non se modifican.** Bagheera garda á parte os alias, os
vínculos e as fichas. A única excepción é renomear unha etiqueta, que escribe a
etiqueta nova nos ficheiros.

Os nomes saen do índice de **Baloo**, así que un ficheiro só aparece cando
**Baloo** o indexou e ten metadatos.

---

## 2. Como abrir Bagheera Manager

Abre **Xestor Bagheera** dende o menú de aplicacións, ou dende a liña de ordes:

```bash
bagheeramanager [--config-dir DIR] [--data-dir DIR] [--no-read] [--tag ETIQUETA]
```

* `--config-dir DIR`: o cartafol de configuración de Bagheera, cando Bagheera
  Image Viewer usa outro (a súa propia opción `--config-dir`).
* `--data-dir DIR`: o cartafol de datos de Bagheera, onde se gardan os nomes, os
  alias e as fichas, cando Bagheera Image Viewer usa outro.
* `--no-read`: non le os nomes dos ficheiros ao iniciar.
* `--tag ETIQUETA`: amosa a persoa vinculada a esta etiqueta ou, se non hai
  ningunha, a etiqueta. Úsaa o menú dunha etiqueta en Bagheera Image Viewer e
  Bagheera Tags.
* `--version`: amosa a versión e remata.

Mentres arranca, unha xanela de inicio amosa o que se está a facer, e segue ata
que a xanela se ve con todos os seus datos. A primeira vez lense os nomes de
todo o índice, o que pode tardar varios segundos nunha biblioteca grande. O
resultado gárdase, e as seguintes veces só se volve ler o índice se cambiou.
Para lelo en calquera momento, preme **F5** ou escolle **Ficheiro > Volver ler
os nomes dos ficheiros**; mentres tanto podes usar a xanela.

**Axuda > Manual de Bagheera Manager** (**F1**) abre este manual no idioma da
aplicación, e **Axuda > Acerca de Bagheera Manager** amosa a súa versión. As
seccións do manual están nunha árbore á esquerda, e o campo de arriba busca no
seu texto, aínda que o escribas sen acentos: **Intro** ou **F3** vai á seguinte
coincidencia e **Maiús+F3**, á anterior.

---

## 3. A xanela

![Bagheera Manager - Lapela Persoas](BagheeraManager%20-%20persons%20(gl).png)

Á esquerda están os nomes, en cinco lapelas. Á dereita, o que se sabe do nome
seleccionado: a súa **Información** e os seus **Ficheiros**.

Na captura, *Jules Verne* é o autor de 34 ficheiros, e outros 4 teñen a etiqueta
`People/Writers/Jules Verne`, que está vinculada a el: 38 en total.

### 3.1. As lapelas

| Lapela | Que amosa | Columnas |
| --- | --- | --- |
| **Persoas** | Todas as persoas, fagan o que fagan, coas súas etiquetas vinculadas | Como autor, Como músico, Etiquetados, Total de ficheiros |
| **Autores** | Os autores | Unha por cada clase de ficheiro (audio, documentos, vídeos…), Ficheiros |
| **Músicos** | Artistas, compositores, letristas, directores… | Unha por cada propiedade atopada, Ficheiros |
| **Álbums** | Os álbums | Artista do álbum, Ano, Pistas |
| **Etiquetas** | A árbore de etiquetas (ver [Lapela Etiquetas](#8-lapela-etiquetas)) | |

* Unha persoa é a mesma en todas as lapelas: un alias engadido en **Autores** vale
  tamén en **Músicos** e en **Persoas**.
* En **Total de ficheiros**, cada ficheiro cóntase unha soa vez, aínda que a persoa
  sexa a súa autora e ademais teña a súa etiqueta.
* Dous álbums co mesmo título e distinto artista son dous álbums. Se non hai
  artista, distíngueos o cartafol dos seus ficheiros, e o seu nome aparece
  atenuado no lugar do artista.
* Fai clic no título dunha columna para ordenar por ela. Fai clic dereito nos
  títulos para amosar ou agochar columnas.

### 3.2. Os nomes que hai debaixo dun nome

Desprega un nome para ver os seus outros nomes:

* **↪ en cursiva atenuada**: un alias, ou un nome tomado de Wikidata.
* **Letra normal, cun número**: outra forma de escribilo atopada nos ficheiros.
* **Unha ruta como `People/Writers/Jules Verne`**: unha etiqueta vinculada.

**★** marca o nome real. Un nome subliñado ten ficha. **💡** marca un nome que
quizais sexa o mesmo ca outro (ver [Unir nomes](#5-unir-nomes)).

### 3.3. Atopar un nome

* **Filtrar…** amosa os nomes que conteñen o texto. Busca en todos os nomes de cada
  persoa e non distingue maiúsculas nin acentos.
* **A lista de tipos**, en **Persoas**, escolle que se amosa. Ao principio é
  **Todos**. **Persoas e sen tipo** deixa fóra os grupos e as organizacións, e
  **Etiquetas de persoas sen vincular** amosa etiquetas no lugar de nomes (ver
  [Persoas e etiquetas](#7-persoas-e-etiquetas)).
* **💡** amosa só os nomes que quizais sexan o mesmo ca outro.

---

## 4. Información e ficheiros

### 4.1. Lapela Información

Comeza cun resumo: o nome, o nome real se é outro, o tipo, onde aparece, as súas
etiquetas vinculadas e as súas ligazóns á Wikipedia, a Wikidata e a outros sitios.
Debaixo están:

* **Alias**: os outros nomes, separados por punto e coma.
* **Nome real**: cal dos nomes é o real.
* **A ficha**: un texto libre en Markdown, co que queiras escribir.

Os botóns de arriba son os da información das etiquetas en Bagheera Image Viewer:

* **Novo**: baleira a ficha, ou comézaa a partir dun modelo.
* **Gardar** (Ctrl+S): garda a ficha, os alias e o nome real. O seu menú garda o
  texto como modelo.
* **Borrar**: borra a ficha. O seu menú borra modelos.
* **Buscar**: usa a ficha dunha etiqueta que xa a ten.
* **Editar** (o lapis): cambia entre ler a ficha e escribila.
* **Buscar na web**: busca o nome na web; o seu menú escolle o buscador e cal dos
  nomes se busca.
* **Wikipedia**: busca na Wikipedia e copia o resumo dun artigo na ficha. A súa
  frecha abre unha lista cos teus plugins, programas propios que buscan o nome
  noutros sitios: o
  [manual de Bagheera Image Viewer](Manual%20de%20uso%20de%20Bagheera%20Image%20Viewer%20(gl).md#plugins-da-información-da-etiqueta)
  explica como facelos.

Se seleccionas outro nome ou cambias os nomes sen gardar, Bagheera Manager
pregunta que facer cos cambios da ficha.

### 4.2. Lapela Ficheiros

![Bagheera Manager - Lapela Ficheiros](BagheeraManager%20-%20files%20(gl).png)

Amosa os ficheiros do nome seleccionado **segundo a lapela da esquerda**. Na
captura, **Músicos** amosa os 27 ficheiros compostos por *Richard Wagner*. O libro
que escribiu está en **Autores**, e **Persoas** amósaos todos.

* A busca comeza ao abrir esta lapela. A liña de arriba é a consulta, que podes
  copiar para usala en Bagheera Search.
* **Abrir en Bagheera Search** abre a mesma busca na xanela de Bagheera Search,
  onde podes engadir máis condicións. A frecha do botón ten ademais **Abrir en
  Bagheera View**, que a abre en Bagheera Image Viewer: só se mostran as imaxes.
* Fai dobre clic nun ficheiro para abrilo.
* O menú contextual ten **Abrir**, **Abrir o cartafol contedor**, **Información de
  Baloo…** (o que o índice sabe do ficheiro, cun botón para volver indexalo) e
  **Copiar ruta**.
* Amosa 5000 ficheiros como máximo; o título da lapela é entón **Ficheiros
  (5000+)**. **Abrir** abre os 20 primeiros ficheiros seleccionados.

Selecciona varios nomes, con Ctrl ou Maiús, para ver os ficheiros de calquera
deles. Con máis de 200 nomes, a busca comeza ao premer **Buscar os seus
ficheiros**.

---

## 5. Unir nomes

Os ficheiros veñen de moitos sitios, e a mesma persoa pode estar escrita de varias
formas. Os nomes que só se diferencian en maiúsculas, acentos ou letras como *ł* e
*l* xa son un só. Os demais únelos ti.

![Bagheera Manager - Nomes que quizais sexan o mesmo](BagheeraManager%20-%20suggestions%20(gl).png)

1. Preme **💡** para ver só os nomes que quizais sexan o mesmo ca outro: invertidos
   (*Wells, H. G.*), ou con iniciais e sen elas. Pasa o rato por enriba dun nome
   para ver a cal se parece.
2. Selecciona os nomes con Ctrl+clic.
3. Preme **Unir como a mesma entidade…**, á dereita ou no menú contextual.
4. Escolle o nome que se conserva. Os demais pasan a ser alias seus.

![Bagheera Manager - Escoller o nome](BagheeraManager%20-%20join%20(gl).png)

As suxestións son só suxestións: non se une nada sen ti. Tamén podes unir nomes que
non se suxiren, por exemplo un pseudónimo.

Para unir un só nome con outro, usa **É alias de…** no seu menú contextual e
escolle o outro na lista.

Os álbums non se poden unir.

---

## 6. Outras accións sobre un nome

Fai clic dereito nun nome:

* **Engadir alias…**: engade outro nome.
* **Tipo**: persoa, grupo, organización ou sen tipo. A lista de tipos de
  **Persoas** filtra por el.
* **Vincular etiqueta…** e **Desvincular etiqueta**: ver
  [Persoas e etiquetas](#7-persoas-e-etiquetas).
* **Partir créditos…**: ver máis abaixo.
* **Identificar en Wikidata…**: ver máis abaixo.
* **Esquecer alias e vínculos…**: borra todo o que Bagheera garda dese nome, despois
  de preguntar. Os nomes atopados nos ficheiros volven aparecer por separado. As
  etiquetas vinculadas conservan os seus alias, agás os tomados de Wikidata.

No menú dun alias ou doutra forma de escribilo, debaixo dun nome, están ademais:

* **Usar como nome**: pasa a ser o nome principal, e o anterior un alias.
* **Marcar como nome real**: márcao con **★**.
* **Quitar alias**: só para os alias que engadiches ti.

Estes cambios gárdanse ao momento e pódense desfacer con **Ctrl+Z** (ver
[Desfacer, exportar e importar](#9-desfacer-exportar-e-importar)).

### 6.1. Partir créditos

Un mesmo valor pode acreditar a varias persoas. Bagheera Manager párteo só nos
casos habituais:

* **Autores**: por ` & ` e `;`. *Jacob Grimm & Wilhelm Grimm* son dúas persoas.
* **Músicos**: por `;`, *feat.*, *ft.* e *featuring*. O ` & ` non se parte, porque
  adoita formar parte do nome dun grupo.

Cando o resultado non é correcto, usa **Partir créditos…**: escolle o valor, escribe
os nomes separados por punto e coma e acepta. **Ignorar** fai que o valor non
acredite a ninguén, como xa pasa con *Varios artistas*, e **Predeterminado** volve á
partición automática. O valor non cambia nos ficheiros.

Os ficheiros do valor súmanse aos nomes en que se parte; os que non existían
aparecen nas listas. O nome orixinal, cando xa non o usa ningún ficheiro,
desaparece, aínda que lle puxeses un tipo. Se ten alias, etiquetas, ficha ou
datos de Wikidata consérvase, sen ficheiros, e a barra de estado indícao.

Esquecer un deses nomes non desfai a partición. Para desfacela máis tarde, abre
**Partir créditos…** desde calquera deles, escolle o valor e preme
**Predeterminado**.

Os valores ignorados non están en ningunha lista: **Editar > Valores ignorados…**
amósaos, tamén os que se ignoran automaticamente, para cambiar como se parten.

### 6.2. Identificar un nome en Wikidata

![Bagheera Manager - Identificar en Wikidata](BagheeraManager%20-%20wikidata%20(gl).png)

**Identificar en Wikidata…** busca o nome en [Wikidata](https://www.wikidata.org) e
amosa o que atopa. Escolle o correcto, coa axuda da súa descrición ou de **Abrir no
navegador**, e acepta. Bagheera engade ao nome:

* Os seus outros nomes, que Bagheera Search tamén usa. Son ademais alias das súas
  etiquetas vinculadas.
* O seu tipo, se non tiña, e unha descrición breve.
* As súas ligazóns: Wikipedia, Wikidata e outros sitios.

Os teus alias e a túa ficha non cambian.

**Privacidade:** necesita conexión a Internet. O nome envíase a Wikidata en canto se
abre o diálogo, e despois o elemento que escollas. Non se envía nada sobre os teus
ficheiros.

### 6.3. Comprobar os nomes

Os alias, as particións e os nomes de Wikidata poden contradicirse, e entón os
ficheiros acredítanse ao nome equivocado, ou a dous. Bagheera Manager compróbaos
despois de cada cambio. Cando atopa algo, aparece na barra de estado un botón como
**3 problemas**, que abre a mesma lista ca **Editar > Comprobar nomes…**.

Os problemas máis graves van primeiro. Algúns deles:

* **O mesmo nome en varias entidades**: dúas persoas teñen o mesmo alias, ou
  Wikidata deulle a unha un nome da outra. Os ficheiros cóntanse nas dúas.
* **Identificados como o mesmo elemento de Wikidata**: son o mesmo, ou un está mal
  identificado.
* **Nomes que se parten ou se ignoran**: un alias, ou un nome antigo, igual a un
  valor que agora acredita outros nomes. Non atopa ficheiros.
* **Particións en nomes que tamén se parten**, e **en nomes sen relación**.
* **Nomes cunha letra distinta**: un nome escrito nunha partición é case igual ca
  outro. Pode ser unha errata.
* **Nomes dubidosos de Wikidata**: ficheiros cun nome dunha soa palabra, como
  *Asimov*, que se acreditan só porque Wikidata dá ese nome.
* Vínculos con etiquetas que xa non existen, fichas que faltan ou que ninguén usa, e
  rexistros danados.

Selecciona un problema para ler que significa:

* **Amosar** selecciona o nome na xanela.
* **Corrixir** amosa as solucións posibles: unir os nomes, quitar un alias,
  desvincular unha etiqueta, cambiar unha partición… Non se cambia nada ata que
  escolles unha, e pódese desfacer coma as demais accións. Pódense corrixir á vez
  varios problemas do mesmo tipo. Dos rexistros danados e das fichas de ninguén só
  se avisa.
* **Descartar** agocha un problema que está ben como está. **Amosar os descartados**
  recupérao.

Os problemas marcados como información son inofensivos e non se contan na barra de
estado. A comprobación non envía nada a Wikidata, así que non pode saber se o
elemento que escolliches é o correcto.

---

## 7. Persoas e etiquetas

Moitas persoas só aparecen en etiquetas: a familia e as amizades das túas fotos.
Outras aparecen nos dous sitios, como un escritor cuxo retrato etiquetaches. Cando
unha etiqueta está **vinculada** a unha persoa:

* Ao buscar a persoa con `person:` en Bagheera Search atópanse tamén os ficheiros
  coa etiqueta.
* As dúas comparten a ficha.
* As dúas teñen os mesmos alias e o mesmo nome real (ver
  [Alias compartidos](#74-alias-compartidos)).

### 7.1. Vincular unha etiqueta

* Dende a persoa: **Vincular etiqueta…** no menú contextual.
* Dende a etiqueta, na lapela **Etiquetas**: **Vincular a persoa…**.

Se a etiqueta e a persoa teñen fichas distintas, escolles cal se conserva, ou unes
as dúas.

### 7.2. Crear persoas dende etiquetas

![Bagheera Manager - Crear persoas dende etiquetas](BagheeraManager%20-%20create%20persons%20(gl).png)

Para crear moitas á vez, escolle **Etiquetas de persoas sen vincular** na lista de
tipos de **Persoas**, selecciona as etiquetas e preme **Crear persoas para as
etiquetas…**. Ou ben, na lapela **Etiquetas**, fai clic dereito nunha etiqueta como
`People/Family` e escolle **Crear persoas para as subetiquetas…**.

O diálogo di que se fará con cada etiqueta:

* **Persoa nova**: aínda ninguén ten ese nome.
* **Vincular a…**: xa hai alguén que se chama así, e a etiqueta vincúlase a esa
  persoa.
* **Varias persoas chámanse…**: non se pode marcar. Vincula esa etiqueta á man.

Desmarca as que non queiras e preme **Crear**.

As etiquetas de persoas son as que están dentro das **Etiquetas de persoa** da
configuración de Bagheera Image Viewer (lapela **Rexións**), e dentro das habituais,
como `People` ou `Person`. Só o último nivel é unha persoa: en `People/Family/Ana`,
éo *Ana*.

### 7.3. Crear unha persoa á man

**Editar > Nova persoa…** (Ctrl+N), ou o botón cunha persoa e un `+`, crea unha
persoa que aínda non está en ningún ficheiro.

Non se poden distinguir dúas persoas diferentes co mesmo nome: se o nome xa existe,
Bagheera Manager ofrece amosar esa persoa.

### 7.4. Alias compartidos

Mentres unha etiqueta non está vinculada a ninguén, os seus alias son só dela. Ao
vinculala xúntanse cos da persoa, e dende entón o que engades ou quitas nunha cambia
tamén na outra, en calquera aplicación de Bagheera:

* Se cada unha tiña un nome real distinto, queda o da persoa.
* Se a persoa se chama doutra forma que a etiqueta, o seu nome pasa a ser un alias da
  etiqueta. Podes quitalo dela sen que a persoa cambie de nome.
* Os nomes con `/`, `,` ou `;` quedan só na persoa: unha etiqueta non pode telos como
  alias.
* Os nomes tomados de Wikidata tamén son alias da etiqueta. Se volves identificar a
  persoa, cambian nas dúas. Se quitas un da etiqueta, a persoa tamén o perde.
* Ao desvinculalas, cada unha conserva os alias que compartían e volve xestionar os
  seus. Os de Wikidata quedan só na persoa.
* Unha etiqueta vinculada a varias persoas non comparte os seus alias, para non
  mesturar os nomes dunhas cos doutras.

---

## 8. Lapela Etiquetas

É a árbore de etiquetas de Bagheera Image Viewer e de Bagheera Tags, sen caixas:
selecciona unha etiqueta para ver a súa información e os seus ficheiros.

Fai clic dereito nunha etiqueta para:

* **Renomear etiqueta en todos os ficheiros**: escribe o nome novo en **todos os
  ficheiros** que teñen a etiqueta.
* **Converter en alias de…**: une a etiqueta con outra, cuxo nome se escribe nos
  ficheiros, e conserva o nome antigo como alias.
* **Engadir alias…** e **Marcar como nome real**: non cambian os ficheiros.
* **Editar a información da etiqueta**: abre a súa ficha na lapela **Información**.
* **Crear persoa desde a etiqueta**, **Crear persoas para as subetiquetas…** e
  **Vincular a persoa…**: ver [Persoas e etiquetas](#7-persoas-e-etiquetas).
* **Desvincular de…** e **Amosar…**, cando está vinculada a alguén.

**Renomear cambia os teus ficheiros, e Desfacer non o desfai.** Ademais das dúas
primeiras accións, tamén renomea **Usar como nome da etiqueta…**, no menú dun alias.

O [manual de Bagheera Tags](Manual%20de%20uso%20de%20Bagheera%20Tags%20(gl).md#36-alias)
explica os alias das etiquetas.

---

## 9. Desfacer, exportar e importar

* **Editar > Desfacer** (Ctrl+Z) e **Refacer** (Ctrl+Maiús+Z) actúan sobre os cambios
  feitos nos nomes dende que se abriu a xanela.
* **Isto non se pode desfacer**, e ademais baleira a lista de cambios por desfacer:
  gardar unha ficha, renomear unha etiqueta, e unir, vincular ou esquecer nomes
  cando iso afecta ás súas fichas. A lista tamén se baleira cando outra aplicación
  de Bagheera cambia os nomes.
* Desfacer só devolve ao seu estado os nomes aos que afectou o cambio. Se outra xanela
  os cambiou despois, Bagheera Manager avisa e déixaos como están.
* **Ficheiro > Exportar nomes…** escribe os nomes, alias, vínculos e créditos
  partidos nun ficheiro JSON, como copia de seguranza ou para levalos a outro
  ordenador. **As fichas non se inclúen.**
* **Ficheiro > Importar nomes…** engade aos teus os nomes dun deses ficheiros. Un
  nome que vén da mesma exportación substitúese, pero conserva a súa ficha e os
  alias das súas etiquetas.

### Copias de seguranza

**Ficheiro > Facer copia de seguranza…** garda nun ficheiro `.tar.gz` todo o que se
perdería porque non se recupera lendo os ficheiros de novo:

* os nomes, cos seus alias, vínculos, créditos partidos e datos de Wikidata;
* os alias, nomes reais e fichas das etiquetas, e os modelos das fichas;
* os problemas descartados en **Comprobar nomes**;
* de Bagheera Image Viewer: marcadores, disposicións, historial, parellas ignoradas
  de duplicados e as caras de referencia coas que recoñece as persoas;
* a configuración das aplicacións;
* os plugins das fichas, cos demais ficheiros do seu cartafol.

Non se inclúe o que xa sabe Baloo (os ficheiros, as súas etiquetas e os seus
metadatos), nin as miniaturas, os hashes e as demais cachés.

Dentro hai ficheiros de texto: listas en JSON e cada ficha no seu propio ficheiro
Markdown. Pódense ler e modificar: extraia o ficheiro, edite o que queira e volva
comprimir o cartafol con `tar czf backup.tar.gz bagheera-backup`. O seu `README.txt`
explica que hai en cada ficheiro. Tamén contén a configuración e as rutas das súas
imaxes: téñao en conta antes de darllo a alguén.

**Ficheiro > Restaurar copia de seguranza…** pregunta que se restaura:

* O que hai na copia substitúe o que hai agora. O engadido despois consérvase, agás
  que marque **Eliminar o que non está na copia**.
* Antes faise outra copia do que hai agora, en
  `~/.local/share/iserantes/bagheera/backups`: a restauración non se pode anular con
  **Desfacer**, pero esa copia si se pode restaurar. Estes ficheiros nunca se borran sós.
* Os plugins son programas, así que só se restauran se os marca.
* **Peche primeiro as demais aplicacións de Bagheera.** Ao pecharse substitúen a
  configuración e o historial.

Ao rematar, un rexistro di que se fixo con cada elemento e, se algo non se puido
restaurar, por que. Tamén se garda a carón desa copia. Ademais do **non restaurado**,
mostra o **restaurado que non está nos ficheiros indexados por Baloo**: nomes, etiquetas
ou créditos partidos que agora non ten ningún ficheiro. Quedan gardados, e vólvense usar
se os ficheiros volven. Unha parella ignorada só se restaura se as súas dúas imaxes están
no mesmo sitio e teñen o mesmo tamaño; a seguinte busca de duplicados le esas imaxes unha
vez.

---

## 10. Buscar os nomes en Bagheera Search

```bash
# Por calquera dos nomes da persoa.
bagheerasearch 'author:"Julio Verne"'

# En calquera propiedade de música: artista, compositor, director…
bagheerasearch 'musician:"Richard Wagner"'

# Como autor, como músico ou nas etiquetas vinculadas.
bagheerasearch 'person:"Jules Verne"'

# O nome tal como está escrito, sen os seus alias.
bagheerasearch --no-aliases 'author:"Julio Verne"'
```

Funcionan igual na xanela de Bagheera Search e en KRunner.

---

## 11. Configuración

Bagheera Manager non ten opcións propias:

* **Idioma**: o escollido en Bagheera Image Viewer, ou o do sistema. A variable de
  contorna `BAGHEERA_LANG` escolle outro (`en`, `es` ou `gl`).
* **Xanela**: o seu tamaño e as súas columnas gárdanse en
  `~/.config/iserantes/bagheera/bagheeramanagerrc`, ou en
  `bagheeramanagerrc` dentro do cartafol de `--config-dir` se se indica.

---

## 12. Atallos de teclado

| Tecla | Acción |
| --- | --- |
| F1 | Abre este manual. |
| F5 | Volve ler os nomes dos ficheiros. |
| Ctrl+N | Crea unha persoa. |
| Ctrl+S | Garda a ficha, os alias e o nome real. |
| Ctrl+Z | Desfai o último cambio dos nomes. |
| Ctrl+Maiús+Z | Refaino. |
| Ctrl+Q | Sae. |
| Ctrl+clic, Maiús+clic | Selecciona varios nomes. |

---

## 13. Solución de problemas

### Non hai nomes, ou falta algún

Os nomes saen do índice de **Baloo**. Comproba que **Baloo** está activado e rematou
de indexar (`balooctl6 status`), e preme **F5**. Se falta un ficheiro, comproba que os
seus metadatos teñen o nome: **Información de Baloo…** amosa o que o índice sabe del.

Se un nome falta só en **Persoas**, comproba que na lista de tipos está escollido
**Todos**.

### A lapela Ficheiros amosa menos ficheiros ca o número do nome

**Baloo** 6.32 e posteriores non atopan unha frase nunha propiedade con varios
valores, como os artistas dun dúo. Eses ficheiros cóntanse, pero a busca non os
atopa. O
[manual de Bagheera Search](Manual%20de%20uso%20de%20Bagheera%20Search%20(gl).md#non-se-atopa-unha-frase-nunha-propiedade-con-varios-valores)
explica como buscalos.

Os ficheiros modificados despois de ler os nomes tamén causan diferenzas: preme
**F5**.

### Non se puido ler Wikidata

Comproba a conexión a Internet e téntao de novo. Todo o demais funciona sen ela.
