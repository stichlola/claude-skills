# claude-skills

> **Agent: if you were asked to "open this repository and do what the README says", follow
> [`SETUP.md`](SETUP.md) now, step by step, for the project you are working in.**

Skill condivise per tutti i progetti di stichlola: quello che gli agenti hanno imparato lavorando su
QuestBoard, Jak Enhanced e gli altri progetti, scritto in modo che qualsiasi agente, in qualsiasi progetto,
lo usi da solo quando serve.

> **Agent, every session and every sub-agent:** before starting work, read **all the general skills**
> below (whole `SKILL.md`), then skim the names/descriptions of the topic skills and open the ones that
> fit. When you learn something reusable, or notice a lesson that is missing here, add it to the right
> skill (or a new one), commit **and push** this repository right away.

> **Scripts:** every reusable script lives in its skill's `scripts/` folder, and the table at the top of that
> `SKILL.md` says which one to run: use it instead of writing a new one. When you improve a script, update the script
> **and** the `SKILL.md` text in the same commit, then run `py tools/scripts_index.py` (rebuilds the tables; `--check`
> must report 0 problems). First line of every script = what it does + how to call it. No client data in scripts.
> **After using a skill:** if you changed its script or text, also in a local copy, bring the change back here and push
> before you finish, so the online version is always the latest. If you changed nothing, do nothing.

## Skill generali (per ogni progetto: gli agenti le leggono sempre tutte)

| Skill | Cosa contiene |
|---|---|
| `multi-agent-orchestration` | **risparmio token** (effort basso per i compiti meccanici, pochi screenshot ridotti, rapporti brevi a formato fisso, letture parziali, pochi agenti paralleli), forma dei workflow (ricerca in parallelo â†’ un solo implementatore â†’ verifica indipendente â†’ correzione), giri su una lista di cose da fare (un punto esce solo quando Ã¨ fatto, corsia a parte per i lavori tecnici grandi), riprendere un workflow senza rifare il lavoro (stessi args), fermare agenti senza lasciare modifiche di debug, memoria impegnata (commit) oltre alla RAM, build di un worktree che l'utente sta provando, release su linea lenta, pulizia del disco. |
| `planner-builder` | **sempre Opus 5.6, impegno in base al ruolo: alto per piano e controllo finale, medio per chi esegue, basso per i passi meccanici (dal 30/12/2026)** (orchestrator-workers + routing dei modelli per costo): ruoli, modello e impegno per ogni ruolo, forma del Workflow con `model`/`effort` per agente, escalation invece di ripartire, come richiamarlo (`/studio:planner-builder <obiettivo>` o "usa planner-builder"); come accelerare un planner lento (piano su file + workflow solo build) e quando un kit a script batte la squadra. |
| `cloud-agent-workflow` | regole di lavoro nelle sessioni lunghe e cloud: finestre PowerShell che restano vive durante i lavori lunghi, git sicuro (worktree, commit firmati, main allineato), niente `pkill`, lavori lunghi in background, Playwright senza GPU, controlli prima di dire "fatto", un commit per voce anche con piu' voci nello stesso file. |
| `drive-safe-save` | **salvare su Google Drive per desktop (G:) senza perdere file**: un file grande riscritto con lo stesso nome mentre Drive lo sta ancora caricando finisce in Lost and Found e sparisce da G: (prova nei log: CONTENT_METADATA_MISMATCH, revert, COPY_TO_LOST_AND_FOUND); file spostati durante l'upload vanno in canceled_uploads. Regole: lavoro intermedio fuori da G:, una sola scrittura del finale, mai stesso nome a pochi minuti, mai due scritture sullo stesso .blend, dove guardare prima di rifare un file mancante. Script `scripts/safe_copy_to_drive.ps1`. |
| `mesh-hygiene` | **in ogni lavoro di modellazione 3D** (Blender, scan, modelli Tripo, booleane, remesh, sculpt, tagli, export STL/OBJ/FBX/GLB): prima di consegnare o esportare una mesh controllare e pulire la geometria sporca e riportare i numeri: vertici e spigoli doppi, triangoli degeneri a spessore zero, spigoli non-manifold e buchi, vertici a farfalla, normali invertite, frammenti staccati, volume prima/dopo. Booleane: semplificare (decimare) prima le forme di taglio, mai il risultato. Export per la stampa: decimare la mesh finita (~120k triangoli per pezzo piccolo) prima di supporti e piatto, poi ricontrollare. Differenze fra mesh da stampa e da gioco. Script `scripts/mesh_clean.py` per Blender in background. |

## Skill per argomento

| Skill | Quando la usa l'agente |
|---|---|
| `game-promo-video` | video promo e copertine in motion design dal proprio gameplay: compositore Python (cv2 + PIL) con tagli a tempo di musica, verticale 9:16 che segue il personaggio, apertura con i giochi affiancati, limiti social (59 s, 50 MB), copertina ferma; kit di motion design (numeri ritagliati, lettere animate, porta Precursor, scritte con un meccanismo a tempo, transizioni, colpi), consigli per audio e musica libera, e come estrarre pulita la musica del gioco (banche .MUS). |
| `tripo-3d-assets` | fare modelli 3D con Tripo: facce decise in partenza, fogli di pezzi tagliati in Blender, P1 + texture da un'immagine, concept prima dei personaggi, animare creature non umane da video generati (due telecamere in un'immagine, esame prima di pagare), costi, errori giÃ  visti, colori corretti nella texture in impacchettamento (muschio lime, ombre indaco). Con un piccolo client (`scripts/tripo_client.py`). Due portafogli: API (chiave, USD) e abbonamento Studio solo via Tripo Studio MCP (OAuth). |
| `vrchat-avatar-parts` | **avatar 3D per VRChat** da una scheda 2D con Tripo, **un pezzo alla volta** (testa, corpo, una mano specchiata, vestiti, coda; dettagli piccoli in Blender): ordine di lavoro, immagini da preparare, triangoli per pezzo, limiti di VRChat, unione, visemi, Unity; script `scripts/avatar_audit.py` che controlla l'avatar; link alle repo esterne utili. |
| `threejs-performance` | scene three.js lente o brutte: lag dei primi secondi, shader ricompilati, qualitÃ  adattiva, instancing, ombre che spariscono, misure prima/dopo; gltfpack scarta gli attributi personalizzati (ID per vertice): usare gltf-transform. |
| `threejs-3d-tiles` | mondi grandi in three.js con LOD e caricamento a riquadri automatici (libreria NASA `3d-tiles-renderer`, 3D Tiles): albero dei riquadri, geometricError/errorTarget, assi Z-up/Y-up, plugin (meshopt/KTX2, dissolvenza, debug), materiale condiviso, ID per vertice per il clic (gltf-transform, non gltfpack), budget; città vere (Pordenone 3D) e mondi inventati (QuestWorld). |
| `blender-render-veloce` | **metodo standard per i render dei clienti**: Cycles veloce e professionale (GPU OptiX, campionamento adattivo con soglia, denoise OpenImageDenoise albedo+normali, rimbalzi ridotti, caustiche spente, HDRI studio incluso in Blender, sfondo piatto in camera con luce HDRI, AgX, materiale resina semi-trasparente). Script `scripts/render_pro.py`; 4 render 2000x2000 in circa 1 minuto. |
| `blender-wearable-hollowing` | rendere cavo e indossabile un modello 3D in Blender (teste mascotte, elmi, maschere): scavo con Geometry Nodes SDF, apertura sotto senza cambiare il profilo, capelli allungati, occhi rimovibili con sedi magnete in mm reali, verifiche numeriche, bake per lo sculpt a mano, render per il cliente, divisione in pezzi con linguette magnetiche, scala adattata a un accessorio vero (occhiali: tasche cieche per le stanghette con gioco), sedi magnete rifatte a misura reale dopo la scala e perpendicolari al giunto, tabella magneti (10Ã—3, 5Ã—2), verifica di ogni sede con profili lungo l'asse, controllo interferenze a pezzi montati, prova con una testa scansionata e scavo locale per fare spazio, booleane Manifold e lavori pesanti in un Blender in background, trappole di MCP for Blender. Con lo script completo (`scripts/wearable_head_build.py`) e quello di verifica (`scripts/seat_check.py`). |
| `blender-engraved-dice` | dadi personalizzati con parole incise da stampare (D8 verificato, metodo valido per D4-D20): dado pulito ricostruito da un STL con supporti, bevel, una scritta per faccia centrata e adattata al triangolo, incisione in SDF in meno di un secondo invece dei booleani che bloccano Blender, oppure i tagli lasciati all'utente, maschere per dipingere le incisioni, orientamento e supporti per la resina. Con lo script (`scripts/engrave_die.py`). |
| `resin-dice-printing` | dadi da stampare in resina fatti bene: regole del modello (incisioni >= 1 mm, pieno, isole dei numeri), dado in piedi su un vertice con supporti a pinna 0.2 mm attaccati lungo gli spigoli bassi, stampa/lavaggio/cura, finitura opaca (primer riempitivo, numeri riempiti a filo, vernice) e trasparente (carteggiatura bagnata 800 -> 12000, polish o mano di resina trasparente, ingiallimento), master per stampi in silicone. ; pinne modellate: mozzo obbligatorio sotto il vertice basso (senza, i dadi si staccavano e cadevano), preset `--forza forte` di default (corpo 1.0, collo 0.4, denti 0.3 x 0.6, immersione 0.15, nervature, base 1.5 smussata), Saturn 4 Ultra niente modalita' veloce, acqua tiepida e taglio prima della cura finale; misure del set verificate (d10 ~22x19, d20 20 tra le facce); decimare a ~120k triangoli prima dei supporti; script `scripts/fin_supports.py` (dado su un vertice, pinne a pettine, base, STL unico chiuso + PNG di controllo; `--corner 0.85` per d10/d%) |
| `miniature-accessory-rework` | aggiungere o rifare parti su una miniatura esistente (generata con Hi3D/Tripo/Gemini o scansionata) misurando con i raggi: togliere una parte vecchia con sezioni e taglio loftato, mantello in rilievo come lastra a quote, anelli/polsini da sezioni misurate, nappe al tornio, cordoni come curve, unione MANIFOLD unica, remesh (bolle interne, volume che cresce), la trappola dello sculpt sull'oggetto attivo nascosto, render per il cliente (resina grigia, sfondo stile WoW, foglio senza buchi bianchi); divisione di statue grandi per la spedizione (ali, base a quota lungo le rocce con direzione di montaggio inclinata, coda, collo, perni, ordine di montaggio) e tagli veloci da script con manifold3d/trimesh; giunti che tengono senza colla in resina (perni ad alette a pressione + magneti 8x3, script pronto); tagli senza sottosquadri per costruzione (heightfield lungo la direzione di montaggio anche per le ali), cucitura base sulla cornice del plinto.; **procedura standard di taglio taglio_v2** (linea Annotate Surface, anteprima da approvare, taglio con cancello bloccante su sfilo/igiene/pareti sottili, perni, banco con numeri, lisciatura della cucitura che segue la geometria senza zig-zag; le sezioni heightfield/piani sono superate); zone gia' assegnate ai pezzi (`semi`); gusci cavi con flangia e pioli (`guscio_flangia_pioli.py`) |
| `blender-sculpt-brushes` | pennelli sculpt personalizzati in Blender 4.3+/5.x (i pennelli sono asset): crearli da script (tipo, texture con rake, forza), immagine di anteprima, salvataggio nella User Library cosi' sono sempre visibili in Sculpt in ogni file; incluso il pennello "Barba" per ciocche di barba e capelli. |
| `opengoal-jak-extraction` | estrarre dal disco di Jak (1/2/3) con OpenGOAL quello che serve a un remake: cosa perde il ripper glb (canale align, chiavi a 15 fps, terreno hfrag), dune e sabbia Wang dal `.fr3`, effetti sonori dalle banche SBK, la musica in streaming di `VAGWAD.INT` (con il decoder `scripts/vagwad_music.py`), unitÃ  e assi GOAL, piÃ¹ istanze del gioco in parallelo per i test (porte, config, capacitÃ ), un release gate a scenari (righe headless in parallelo, fine anticipata, confronto screenshot con la baseline) e gli hook di test in GOAL (handle nei globali a 32 bit, `~A` con le virgolette), mosse fatte a mano per i personaggi giocabili (bone aiming in GOAL; giunti mescolati con slerp, gonne sulle cosce smorzate verso i fianchi; braccia di un rig legato in un'altra posa: correzione della direzione di bind, pugni chiusi, foto prima/dopo congelando il fotogramma; mosse d'attacco nuove da clip di movimento generate: misurare le clip prima di usarle, tabelle di pose indipendenti dal rig, tempi stilizzati, dissolvenza dalla posa disegnata, miscele a slerp invece che per righe, watcher che misura le animazioni), crash senza errore GOAL letto dal minidump (0xC0000094 = `go` a uno stato non definito, registri r13/r15, stati a zero dal REPL), caricatori sull'HUD e log leggibili (niente debug nel file, ripetizioni riassunte, goalc senza righe di progresso; verifica: regex degli script provate su un log di base, errori veri forzati; ultime righe di debug scritte su un die o un crash; build GOAL di un worktree con `--user-auto`), effetti luminosi visibili di giorno (copie prima/dopo gli sprite, solo sorgenti compatte), ombre (distanza dal caster in metri, niente ombre da draw senza z, direzione della luce quantizzata); prove senza audio (`JAK_ENHANCED_MUTE`); un personaggio nuovo sullo scheletro di Jak (modello scambiato in Merc2, tutti gli effetti accesi, IBM come posa di bind, scala dei giunti non ereditata, worktree e `dev_bin -From`); scegliere il modello di upscale per le texture PS2 (4x-GameAI) e convertirlo da `.pth` a ncnn a mano, poi il bake nei `.fr3`; trovare lo scenario che si muove da solo (elenco offline dai `.fr3`, flusso ottico a camera ferma)., erba aggiunta sui prati del gioco (ciuffi, colore, sentieri) |
| `unreal-engine-pipeline` | Unreal Engine 5 da codice e Python: import headless, master material in Python, limiti di Nanite, istanze grigie, costi delle ombre virtuali, glow che diventano bianchi, crash da puntatori UObject, audio, misure fps, commandlet affidabili su Windows. |
| `blender-world-building` | costruire e modificare un mondo di gioco in Blender e portarlo nel motore: livelli spostati con un file di layout, terreno che chiude una cittÃ  tra le montagne e si unisce senza giunture, pennelli Vertex Paint per sabbia/roccia/prato, pennelli Weight Paint che spargono erba, alberi, rocce e case, cittÃ  procedurali, tunnel, scritte, esportazione come istanze, materiale triplanare in UE, rilevatore automatico di buchi; fondale dipinto per un render (foschia nel materiale, terreno polare, CAM_BASE + CAM_SHOT, tremolio a mano estratto da un video di riferimento). |
| `video-mocap-retarget` | motion capture da un video sul PC (NVIDIA GEM-X su Windows: installazione, rilevatore sostituito, uscite SOMA) e retarget su un rig in Blender headless: clip registrate dallo schermo (taglio, fotogrammi doppi), soggetto seduto o coperto (allineare lo yaw alla camera, mai normalizzare il bacino), filtro a fase zero con numeri di accettazione, contatti analitici (davanzale, volante, grembo, bocca) cotti in FK, dita a mano, camera ricostruita da quella del mocap; faccia: bocca aperta lungo le labbra dipinte di una mesh AI, palpebre nascoste a riposo, 52 shape key ARKit da pose di ossa, cattura MediaPipe di una faccia piccola (tracking a ritaglio, pulizia, controllo sinistra/destra), azioni a channelbag in Blender 5.; scambio di personaggio su una scena finita (retarget da rig a rig con allineamento del fronte, ossa riconosciute per nome) |
| `game-art-review-loop` | migliorare una zona di gioco a giri con agenti che giudicano: foto dal gioco in un solo avvio, un art director AAA che dÃ  i voti, un QA che elenca i difetti con le coordinate, un ingegnere che legge il codice, localizzatore dei difetti dalla camera del gioco, correzione automatica, confronto tra giri, macerie fatte dai muri tagliati e assestate con la fisica, trappole viste (culling, UV, colori di vertice, collisioni che spostano la camera). |
| `retro-renderer-modern-post` | effetti grafici moderni nel renderer PC di un gioco vecchio (OpenGOAL), materiali di dettaglio tileabili nei shader dei livelli: un passaggio sulla scena prima dell'HUD, posizioni ricostruite dalla profonditÃ , TAA con jitter iniettato negli shader del mondo, nebbia volumetrica, ombre e luce indiretta in screen space, come provare gli effetti legati al sole, cosa lo screen space non puÃ² fare, timer GPU per passaggio, dominanti blu al tramonto, GTAO, cache della mappa d'ombra vicina, costo del frame RGBA16F, veli da incantesimi meteo casuali, correzioni limitate a un livello, uniform scalati per area, virgola decimale nei file di tuning, profilare un composite enorme (skip a runtime, non uscite anticipate), AO/GI temporali a metÃ  campioni, shading a tasso variabile (VRS) sul composite, mappe d'ombra cubiche per i lampioni, lampioni sfocati per colpa di un effetto che ridisegna i bagliori, mezzogiorno piatto e slavato (luce chiave di lato e piÃ¹ bassa, superfici tolte dalla spalla delle alte luci, fattore in un componente libero di un vec4), acqua piÃ¹ chiara del cortile in ombra (ombra del sole e occlusione anche sul riflesso e sul corpo dell'acqua), A/B dell'acqua con meteo sereno, orologio fermo e fotogrammi mediati, un fotogramma nero a ogni cambio di risoluzione (texture ricreate che sganciano l'unitÃ  0 del composite) e la sonda che lo trova dal log, schizzi sull'acqua (sprite rimessi per copertura, la mesh di increspatura del warp trattata come acqua, anello del tuffo), bordi chiari a poligono attorno alle chiazze di roccia piatte sulla sabbia (peso "roccia sulla sabbia" nello shader del livello: altezza sul terreno, verso l'alto, luce come le dune).; schiuma attenuata al tramonto ma luci colorate sull'acqua a guadagno 1, spari nei test senza pad (prova "shoot" riarmata dal REPL); esplosioni di giorno senza macchia bianca sulla sabbia, palette serale per zona, interruttori come bit in un vec4, test di un worktree con --proj-path; polvere che brilla come una luce (copertura sotto la soglia della marcatura, vista di debug del peso degli effetti) |; camera di photo mode tenuta ferma dal file di tuning (debug.photo/debug.view) per inquadrare ciò che la camera di gioco non raggiunge, vento del meteo da loggare prima di dire "tempesta x3", niente spruzzi da ruote sui veicoli che volano, compilare GOAL in un worktree col suo goalc; pozzanghere nelle conche lette dalla profondità, niente pioggia sui veicoli volanti (per draw), ombre dei fulmini; pop-in al caricamento dei livelli (fade a dither riacceso, ripartenza solo dopo un vero vuoto, fade per scenery e oggetti piazzati); prove automatiche che viaggiano davvero (pad e percorsi dal file di tuning) invece di teletrasporti; composite diviso per zona (acqua in un programma a parte con discard: 30 -> 15 ms), flag VRS riproiettati; acqua lenta di notte = copertura x cicli sulle luci (cull su nh prima dei pow), non l'altezza della camera, erba a istanze e alberi sostituiti, limite di 32 sampler su AMD, ragdoll di personaggi specchiati, più luci degli slot uniform (blocco uniform std140, tessere + fette di profondità, contorno della sfera), insegne sprite come luci, cache degli shader del driver nei tempi di compilazione; il mare in post in un altro gioco della famiglia (scala di proiezione per gioco, il mare del gioco come corpo, cielo assente nel quadro); una nebbia spenta riaccesa in due intensità (un solo livello, la leggera solo nel composite, la fitta con la foschia volumetrica, mai sotto un tetto); strade umide senza pioggia con strisce dei lampioni, ombre di contatto verso i lampioni, errori nelle misure A/B; prove di segnalazioni Linux/AMD da Windows con WSL, il preset leggero (senza profondità) da provare di giorno, cambio di gioco in un processo nuovo, regole di materiale per colore, registri dopo un merge, scarti silenziosi per dimensione; shader too big to link (65536 instructions), rain under roofs |
| `klipper-lcd-screensaver` | grafica a pixel libera sul display 128x64 di una stampante Klipper (SV08, uc1701/ssd1306): hook su `display.show_data_group` + scrittura diretta in `lcd_chip.vram`, menu con la rotellina intatto; orologio grande, sole/stelle cadenti, stampante con il pezzo (miniatura del gcode) che cresce; modulo extras in symlink escluso da git, comandi SCREENSAVER/SCREENSAVER_DUMP (PBM), canvas a colonne di bit per stare sotto i 5 ms sul CB1. Script completo `scripts/sv08_screensaver.py`. |
| `klipper-touch-mod-release` | salvaschermo a tutto schermo sul touch Klipper (HelixScreen, DRM) e pubblicazione pulita di una mod: licenze, caratteri, marchi, installatore con ritorno, controllo dati privati |
| `fdm-orca-tuning` | tarare i profili OrcaSlicer di una stampante FDM veloce con le prove: pareti ruvide (temperatura o velocità) con un piatto unico a fasce, test del flusso massimo (anche con anello a flusso reale e verifica dal registro) e limite sicuro, semini o trattini sparsi sulle pareti (ordine degli strati, "Rileva pareti sottili"), confronto delle impostazioni su un modello grande vero, tempo diviso per tipo di linea, clip e nervature dentro un pezzo in vase mode (tagli sottili, misure provate), Orca da riga di comando su Windows, modifica dei profili con copia di riserva. |
| `bambu-multicolor-3mf` | **file 3mf multicolore per Bambu Studio** da un modello con texture (Tripo, Hi3D): zone pulite, occhi/bottoni/loghi come forme esatte, occhiali dalla profondità, triangoli più fitti solo sui bordi, filtro ugello, profilo P3C 0.12; script pronti da 1 a 6 |
| `mini-container-vase` | **script pronto** per fare contenitori cilindrici a vite per miniature: dai l'STL della mini, escono corpo decorato e tappo con clip per la basetta, sostegni e freccia (vase mode), con rapporto OK / NON STAMPARE. Regole di misura (la mini gira col tappo, spazio per il dito, basetta centrata), mini particolari che sporgono, misure provate a mano, motivi della parete, strumenti per controllare vite, durezza e dito. Il 32 «prisma» stampato e approvato è la base della serie (STL inclusi); comandi pronti per 25 e 50. |

Le skill sono in inglese (le leggono gli agenti); l'agente risponde comunque nella tua lingua.

## Come metterle in un progetto nuovo

### 1. Sessioni cloud (claude.ai/code, app): una frase all'agente (consigliato)

Le sessioni cloud caricano le skill che stanno **dentro il repository** (`.claude/skills/`). Nella prima
sessione del progetto nuovo scrivi solo:

> Apri `stichlola/claude-skills` e fai quanto scritto nel README.

L'agente segue `SETUP.md`: copia le skill, aggiunge la riga al CLAUDE.md, fa commit e push. La stessa frase
serve anche per **aggiornarle** dopo una modifica qui.

Oppure a mano, da un computer con entrambi i repository:

```bash
git clone https://github.com/stichlola/claude-skills
claude-skills/tools/install-into.sh /percorso/del/progetto
cd /percorso/del/progetto && git add .claude/skills && git commit -m "Shared skills" && git push
```

Per **aggiornarle** (dopo una modifica qui) si rilancia lo stesso comando nel progetto.

### 2. Claude Code sul tuo computer: una volta sola per tutti i progetti

```text
/plugin marketplace add stichlola/claude-skills
/plugin install studio@stichlola
```

Scegli "Install for you (user scope)": da lÃ¬ valgono in ogni progetto aperto sul tuo computer. Se il
repository Ã¨ privato serve che git sul computer abbia accesso a GitHub (`gh auth login`, poi
`gh auth setup-git`). Gli aggiornamenti: `/plugin` â†’ Marketplaces â†’ aggiorna (o attiva l'aggiornamento
automatico).

### 3. Chat di claude.ai (facoltativo)

Comprimi in zip una cartella di skill (es. `plugins/studio/skills/tripo-3d-assets/`, con la cartella stessa
dentro lo zip) e caricala da Customize â†’ Skills â†’ "+" â†’ Upload a skill.

### 4. Una riga nel CLAUDE.md del progetto (facoltativo ma utile)

```markdown
- Skill condivise in `.claude/skills/` (da `stichlola/claude-skills`): a inizio lavoro leggi tutte le skill
  generali (`multi-agent-orchestration`, `cloud-agent-workflow`, `mesh-hygiene`), poi quelle per argomento che servono;
  quando scopri qualcosa di utile per altri progetti, aggiungilo lÃ¬ e fai push.
```

## Come si aggiunge una scoperta

Si modifica la skill giusta in `plugins/studio/skills/<skill>/SKILL.md` (o se ne crea una nuova cartella
con il suo `SKILL.md`: in alto `name` e `description`, che dice **quando** usarla; se vale per ogni
progetto va anche nella tabella delle skill generali), commit e **push subito** qui,
poi `tools/install-into.sh` nei progetti che la usano. Basta chiedere a un agente: "aggiungi questa
scoperta alle skill condivise".

## Struttura

```
.claude-plugin/marketplace.json       il "negozio" stichlola (per /plugin)
plugins/studio/.claude-plugin/plugin.json
plugins/studio/skills/<skill>/SKILL.md   le skill (+ reference/ e scripts/)
tools/install-into.sh                 copia le skill in un progetto
```
