# Manual de uso de Bagheera Tags

## 1. Introdución

**Bagheera Tags** edita as etiquetas dun ou de varios ficheiros. É o editor
de etiquetas de Bagheera Image Viewer (a lapela **Etiquetas** do seu panel
**Metadatos**) convertido nunha aplicación propia: ábrelo sobre uns cantos
ficheiros, dende Dolphin ou dende a liña de ordes, cambias as súas etiquetas
e péchalo, sen abrir o visor.

As etiquetas escríbense nos propios ficheiros, no atributo estendido
`user.xdg.tags`. É o mesmo atributo que usan Dolphin, Baloo e Bagheera Image
Viewer, así que unha etiqueta engadida aquí vena todos eles, e **Bagheera
Search** atópaa en canto **Baloo** indexa o cambio.

A xanela ten dúas lapelas:

* **Etiquetas**: a árbore de etiquetas, coas etiquetas dos ficheiros
  marcados.
* **Ficheiros**: a lista de ficheiros, cada un coa súa caixa. A lapela
  **Etiquetas** traballa só cos ficheiros marcados.

Non se escribe nada ata que premes **Aplicar** ou **Aceptar**.

---

## 2. Como abrir Bagheera Tags

### 2.1. Dende Dolphin

Selecciona un ou varios ficheiros en Dolphin, abre o menú contextual e
escolle **Editar etiquetas con Bagheera**. A entrada está arriba de todo do
menú, non dentro do submenú **Accións**.

A entrada vén coa suite cando se instala como paquete. Nunha instalación
nunha contorna virtual, copia o menú de servizo e faino executable (KIO só
executa os menús de servizo executables fóra dos cartafoles do sistema), e
comproba que `bagheeratags` está no `PATH`:

```bash
install -Dm755 data/servicemenus/bagheeratags.desktop \
    ~/.local/share/kio/servicemenus/bagheeratags.desktop
```

### 2.2. Dende a liña de ordes

```bash
bagheeratags [--config-dir DIR] [--data-dir DIR] [FICHEIRO ...]
```

* `FICHEIRO`: os ficheiros cuxas etiquetas se editan, como rutas (relativas,
  absolutas ou con `~`) ou URL `file://`. Un ficheiro indicado dúas veces
  aparece unha soa vez.
* `--config-dir DIR`: o cartafol de configuración de Bagheera, cando
  Bagheera Image Viewer usa outro (a súa propia opción `--config-dir`).
* `--data-dir DIR`: o cartafol de datos de Bagheera, onde se gardan a
  información das etiquetas e os alias, cando Bagheera Image Viewer usa
  outro.
* `--version`: amosa a versión e remata.

**Exemplos:**

```bash
# As fotos dun cartafol.
bagheeratags ~/Imaxes/2026/*.jpg

# Dous ficheiros, un deles como URL.
bagheeratags foto1.jpg "file:///home/usuario/Imaxes/foto%202.jpg"
```

Os ficheiros que non existen non se engaden: amósanse no terminal e no
diálogo **Ficheiros non atopados**. Se se abre sen ficheiros, a xanela
aparece baleira e podes engadilos con **Engadir ficheiros…** (ver
[Lapela Ficheiros](#4-lapela-ficheiros)).

Con moitos ficheiros nun disco lento, a xanela non os agarda a todos: amosa
primeiro as etiquetas que ten de cada ficheiro o índice de **Baloo**, e
corríxeas mentres se len os ficheiros. O cursor indícao mentres tanto. Xa
podes traballar: os cambios fanse sempre sobre as etiquetas que ten cada
ficheiro ao aplicalos.

O botón **…**, á dereita das lapelas, abre **Manual de Bagheera Tags** (**F1**),
este manual no idioma da aplicación, e **Acerca de Bagheera Tags**, que amosa
a súa versión. As
seccións do manual están nunha árbore á esquerda, e o campo de arriba busca no
seu texto, aínda que o escribas sen acentos: **Intro** ou **F3** vai á seguinte
coincidencia e **Maiús+F3**, á anterior.

---

## 3. Lapela Etiquetas

![Bagheera Tags - Lapela Etiquetas](BagheeraTags%20-%20tags%20(gl).png)

Na captura están marcados cinco dos sete ficheiros da lista. Todos teñen
etiquetas `Travel/Portugal/…`, pero só algúns teñen `Lisbon`, `Sintra`,
`Architecture`, `Family`, `Food` ou `Sunset`, e por iso aparecen en
*cursiva*. `Friends` acábase de marcar: aparece en azul porque aínda non se
escribiu, e **Aplicar** ou **Aceptar** engadirana aos cinco ficheiros.

### 3.1. A árbore de etiquetas

A árbore amosa cada etiqueta como unha ruta de niveis:
`Travel/Portugal/Lisbon` aparece como **Travel** > **Portugal** > **Lisbon**.
Ten dúas pólas:

* **⭐ ETIQUETAS USADAS**: as etiquetas dos ficheiros marcados.
* **📂 TÓDALAS ETIQUETAS**: tódalas etiquetas do índice de **Baloo**, máis as
  dos ficheiros marcados. Pódese limitar coas expresións regulares de
  etiquetas visibles do ámbito activo da biblioteca de Bagheera Image Viewer.

A caixa dunha etiqueta indica se os ficheiros marcados a teñen, e a súa letra
dá máis información:

* **Letra normal, marcada**: todos os ficheiros marcados teñen a etiqueta.
* **Letra en *cursiva*, marcada**: só algúns dos ficheiros marcados a teñen.
* **Texto azul**: a etiqueta cambiouse e o cambio aínda non se escribiu.
* **Texto subliñado**: a etiqueta ten información (ver
  [Información da etiqueta](#35-información-da-etiqueta)).

### 3.2. Cambiar as etiquetas

* **Fai clic nunha etiqueta sen marcar** para engadila a todos os ficheiros
  marcados.
* **Fai clic nunha etiqueta marcada** para quitala de todos os ficheiros
  marcados, tamén cando só algúns a teñen.
* **Volve facer clic** para desfacer o cambio: a etiqueta volve estar como
  estaba e deixa de estar en azul.
* **Ctrl+clic** forza un cambio. Úsao para engadir unha etiqueta en
  *cursiva* a todos os ficheiros marcados: un clic normal só a quitaría.

Un cambio nunha póla vese tamén na outra.

### 3.3. Barra de busca e botóns

* **Buscar etiquetas...**: amosa só as etiquetas que conteñen o texto. Non
  distingue maiúsculas, acentos (*Kono* atopa *Kōno*) nin katakana de
  hiragana, e tamén atopa as etiquetas polos seus alias.
* **`+` (Crear unha nova etiqueta)**: pide o nome dunha etiqueta nova e
  márcaa para todos os ficheiros marcados. Usa `/` para crear unha etiqueta
  dentro doutra, por exemplo `Nature/Beach`; se hai unha etiqueta resaltada
  na árbore, a súa ruta xa aparece escrita e só tes que engadir o novo nivel.
  Unha etiqueta non pode conter unha coma.
* **Refrescar (Refrescar etiquetas dispoñibles dende a base de datos de
  Baloo)**: volve ler as etiquetas do índice de **Baloo**. Os cambios sen
  aplicar consérvanse.

### 3.4. Menú contextual dunha etiqueta

Fai clic dereito nunha etiqueta para abrir o seu menú contextual:

* **Renomear etiqueta en todos os ficheiros**: renomea a etiqueta en todos os
  ficheiros do índice de **Baloo** que a teñen, non só nos da lista.
* **Renomear etiqueta só nos ficheiros seleccionados**: renoméaa só nos
  ficheiros marcados.
* **Engadir alias...**: dálle outro nome á etiqueta (ver [Alias](#36-alias)).
* **Marcar como nome real**: aparece cando a etiqueta ten alias; marca o seu
  propio nome como o real.
* **Converter en alias de...**: une a etiqueta con outra e conserva o seu
  nome como alias desa etiqueta.
* **Editar a información da etiqueta**: abre o editor de información da
  etiqueta.
* **Amosar en Bagheera Manager**: abre Bagheera Manager na persoa vinculada á
  etiqueta ou, se non hai ningunha, na etiqueta.

O diálogo **Renomear Etiqueta** amosa cantos ficheiros teñen a etiqueta e
ofrece **Conservar o nome anterior como alias**. Renomear a unha etiqueta
que xa existe une as dúas; cando as dúas teñen información distinta,
escolles cal conservar ou xúntalas. O cambio de nome escríbese ao aceptar o
diálogo, sen **Aplicar**, e vólvense ler as etiquetas da lista; os demais
cambios sen aplicar consérvanse. Se a etiqueta non se pode renomear nalgún
ficheiro, un aviso indícao. Cando non se poden buscar os ficheiros coa
etiqueta, por exemplo porque non se pode ler o índice de **Baloo**, o diálogo
dío e a etiqueta non se pode renomear. As buscas gardadas nos marcadores, no
historial e nos deseños de Bagheera Image Viewer, e as que lembra Bagheera
Search, tamén pasan a ter o nome novo.

As accións do visor que precisan a súa xanela (buscar por unha etiqueta,
agrupar por unha etiqueta e as etiquetas rápidas) non se ofrecen en Bagheera
Tags.

### 3.5. Información da etiqueta

Unha etiqueta pode ter un texto: unha descrición, unha biografía, ligazóns…
Gárdao Bagheera, non se escribe nos ficheiros, e é a mesma información que
amosa e edita Bagheera Image Viewer.

Ábrea con **Editar a información da etiqueta** no menú contextual, ou con
dobre clic nunha etiqueta que xa ten información (o seu nome aparece
subliñado).

O seu botón **Wikipedia** copia o resumo dun artigo, e a frecha do botón abre
unha lista cos teus plugins, programas propios que buscan o nome noutros sitios.
O
[manual de Bagheera Image Viewer](Manual%20de%20uso%20de%20Bagheera%20Image%20Viewer%20(gl).md#plugins-da-información-da-etiqueta)
explica como facelos.

### 3.6. Alias

Calquera etiqueta pode ter outros nomes: un alcume, un nome anterior, un nome
noutra escritura, sinónimos… Son alias da etiqueta. Bagheera gárdaos; non se
escriben nos ficheiros.

* Aparecen debaixo da súa etiqueta, tras **↪** e en cursiva atenuada. **★**
  marca o nome escollido como nome real. Marcar un alias marca a súa
  etiqueta.
* O menú contextual dun alias ofrece **Renomear alias...**, **Eliminar
  alias**, **Marcar como nome real**, **Usar como nome da etiqueta...**
  (renomea a etiqueta ao alias e conserva o nome anterior como alias) e
  **Editar a información da etiqueta**.
* Bagheera Search e Bagheera Image Viewer atopan unha etiqueta por calquera
  dos seus alias.
* Se a etiqueta está vinculada a unha persoa en Bagheera Manager, as dúas teñen
  os mesmos alias: os que engades ou eliminas aquí cambian tamén na persoa.

Os alias e a información das etiquetas compártense con Bagheera Image
Viewer: as dúas aplicacións léntos do mesmo cartafol de datos.

---

## 4. Lapela Ficheiros

![Bagheera Tags - Lapela Ficheiros](BagheeraTags%20-%20files%20(gl).png)

O título da lapela amosa o número de ficheiros marcados e o de ficheiros da
lista: **Ficheiros (5/7)** na captura.

A lista sempre está ordenada por ruta. As súas columnas son a caixa, a ruta
do ficheiro e as súas etiquetas, tal como están no ficheiro. As rutas e as
listas de etiquetas longas acúrtanse polo medio; deixa o rato enriba para
lelas enteiras, ou alarga a columna **Etiquetas**.

### 4.1. Marcar ficheiros

Todos os ficheiros se marcan ao engadilos. A lapela **Etiquetas** amosa e
cambia só as etiquetas dos ficheiros marcados, e segue as marcas en canto
cambian.

* **Caixa**: marca ou desmarca un ficheiro.
* **Dobre clic nunha fila**: fai o mesmo.
* **Espazo**: marca ou desmarca as filas resaltadas. Clic, Maiús+clic e
  Ctrl+clic resaltan varias filas.
* **Seleccionar todo**, **Non seleccionar nada** e **Inverter selección** (os
  botóns da esquerda) marcan todos os ficheiros, ningún, ou só os que non
  estaban marcados.

**Os cambios sen aplicar consérvanse** cando cambian os ficheiros marcados,
e aplícanse aos ficheiros marcados nese momento. Por exemplo, marca
`Friends` coas fotos do primeiro día marcadas e marca despois tamén as do
segundo día: **Aplicar** engade `Friends` a todas.

### 4.2. Engadir e quitar ficheiros

* **Engadir ficheiros…** (o botón `+` da dereita): abre un diálogo para
  escoller un ou varios ficheiros. Ábrese no cartafol dos últimos ficheiros
  engadidos. Os ficheiros que xa están na lista non se volven engadir.
* **Arrastrar e soltar**: os ficheiros arrastrados desde Dolphin ou outra
  aplicación e soltados na lista engádense a ela, marcados. Os que xa están
  na lista non se volven engadir e conservan a súa marca como estaba. Os
  cartafoles ignóranse.
* **Quitar** (o botón da dereita, ou a tecla **Supr**): saca da lista os
  ficheiros resaltados. Non os borra nin cambia as súas etiquetas.

---

## 5. Aplicar os cambios

Os botóns da parte inferior actúan sobre os ficheiros marcados:

* **Aplicar**: escribe os cambios nos ficheiros marcados e deixa a xanela
  aberta. A columna **Etiquetas** da lapela **Ficheiros** amosa as etiquetas
  novas.
* **Aceptar**: escribe os cambios e pecha a xanela.
* **Cancelar**, **Escape** ou pechar a xanela: péchaa sen escribir os
  cambios que non se aplicaron. Non pide confirmación.

**Aplicar** está desactivado cando non hai ningún ficheiro marcado, e
**Aceptar** avísate se hai cambios sen aplicar. O texto da esquerda indica
cantos ficheiros están marcados: *5 de 7 ficheiros seleccionados*.

Só se escriben as etiquetas que se cambiaron: un ficheiro conserva as
etiquetas que non tocaches, tamén as que non teñen os demais ficheiros.

Cando non se pode escribir un ficheiro (é de só lectura, ou o seu sistema de
ficheiros non admite atributos estendidos), un aviso indícao e a xanela
segue aberta para que poidas volver intentalo.

---

## 6. Configuración

Bagheera Tags non ten opcións propias:

* **Idioma**: o idioma escollido en Bagheera Image Viewer, ou o do sistema.
  A variable de contorna `BAGHEERA_LANG` escolle outro (`en`, `es` ou `gl`).
* **Etiquetas de TÓDALAS ETIQUETAS**: as expresións regulares de etiquetas
  visibles do ámbito activo da biblioteca de Bagheera Image Viewer.
* **Xanela**: o seu tamaño e posición, e o cartafol de **Engadir
  ficheiros…**, gárdanse en `~/.config/iserantes/bagheera/bagheeratagsrc`,
  ou en `bagheeratagsrc` dentro do cartafol de `--config-dir` se se indica.

---

## 7. Atallos de teclado

| Tecla | Onde | Acción |
| --- | --- | --- |
| F1 | En calquera sitio | Abre este manual. |
| Escape | En calquera sitio | Pecha a xanela sen escribir os cambios sen aplicar. |
| Ctrl+clic | Árbore de etiquetas | Forza o cambio dunha etiqueta. |
| Dobre clic | Árbore de etiquetas | Abre a información dunha etiqueta que ten información. |
| Espazo | Lapela Ficheiros | Marca ou desmarca os ficheiros resaltados. |
| Supr | Lapela Ficheiros | Saca da lista os ficheiros resaltados. |
| Dobre clic | Lapela Ficheiros | Marca ou desmarca un ficheiro. |

---

## 8. Solución de problemas

### Dolphin non amosa *Editar etiquetas con Bagheera*

Comproba que o menú de servizo está instalado (ver
[Dende Dolphin](#21-dende-dolphin)), que é executable cando está fóra dos
cartafoles do sistema e que a orde `bagheeratags` funciona nun terminal.
Reinicia Dolphin despois de instalalo.

### TÓDALAS ETIQUETAS está baleira ou fáltalle unha etiqueta

**TÓDALAS ETIQUETAS** amosa as etiquetas do índice de **Baloo**. Comproba
que **Baloo** está activado e rematou de indexar (`balooctl6 status`) e
preme o botón de refrescar. As etiquetas dos ficheiros marcados sempre
aparecen en **ETIQUETAS USADAS**, estean indexadas ou non.

### As etiquetas non se gardan

O ficheiro debe poder escribirse e o seu sistema de ficheiros debe admitir
atributos estendidos. A maioría dos sistemas de ficheiros de Linux admíteos;
as unidades FAT e exFAT, e algúns cartafoles de rede, non.
