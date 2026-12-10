---
name: drive-safe-save
description: Saving .blend, STL and other big files into a Google Drive for desktop folder (e.g. G:\Il mio Drive\...) without Drive moving them to Lost and Found or canceled_uploads. Use whenever an agent saves, exports or overwrites files on a Drive-synced drive, or when the user says files ended up in "lost and found".
---

# Salvare su Google Drive per desktop senza perdere file

## Cosa succede (verificato sui log, 8 dic 2026)

- Drive per desktop in modalita' **streaming** (unita' G:) carica ogni file scritto. Se un file grande
  viene **riscritto con lo stesso nome mentre l'upload precedente e' ancora in corso**, il server
  rifiuta la chiusura dell'upload e Drive annulla l'operazione e sposta il file in Lost and Found:
  - log `drive_fs_*.txt`: `CONTENT_METADATA_MISMATCH "Can not finalize upload. Current size is 14999384.
    Expected final size is 265654884"`, poi `revert_flow.cc RunRevertFlow ... local_only: true`,
    `COPY_TO_LOST_AND_FOUND`.
  - caso reale: export STL non decimato (265-590 MB) e subito dopo export decimato (14 MB) sullo stesso
    nome in `lavoro\`. Il file **sparisce da G:** e resta solo in Lost and Found.
  - l'avviso di Drive ("non hai l'autorizzazione per aggiungere file a ...") e' fuorviante.
- Spostare/cancellare file o cartelle mentre il loro upload grande e' in corso (riordino in Archivio)
  manda i file in `canceled_uploads`.
- Il salvataggio di Blender (`.blend@` + rinomina, `.blend1`) **non** e' risultato la causa nei log.

Cartelle (solo lettura per l'agente, mai spostare/cancellare/ripristinare senza OK dell'utente):
`%LOCALAPPDATA%\Google\DriveFS\lost_and_found\<id>\` (con `lost_and_found_data.txt` = percorso
d'origine) e `%LOCALAPPDATA%\Google\DriveFS\canceled_uploads\<id>\`. Log: `%LOCALAPPDATA%\Google\DriveFS\Logs`.
Mai "Disconnetti account" o cancellare la cartella DriveFS: Lost and Found verrebbe perso.

## Regole per l'agente

1. **Lavoro intermedio fuori da G:** (scratchpad o una cartella locale): export di prova, STL non
   decimati, remesh, `.blend` salvati da script. Su G: va solo il file finale, scritto **una volta**.
2. **Mai riscrivere su G: un file grande con lo stesso nome** a pochi minuti dal precedente: o si
   aspetta la fine dell'upload, o si usa un nome nuovo (`_v2`). Mai esportare prima il non decimato e
   poi il decimato sullo stesso percorso in G:.
3. **Mai due scritture sullo stesso .blend**: niente `save_mainfile` da Blender in background su un
   file aperto nel Blender live dell'utente; il background salva una copia con un altro nome.
4. Niente `sed -i`, redirect `>` o `Copy-Item` ripetuti su file in G:; scrivere in locale e copiare.
5. Non spostare/rinominare cartelle di G: mentre ci sono upload grandi in corso.
6. Per copiare su G: usare `scripts/safe_copy_to_drive.ps1` (stage locale, copia unica, hash).
   L'hash conferma la copia su G:, non la fine dell'upload: per file > 100 MB aspettare prima di
   riscriverli.
7. Se un file manca da G:, prima di rifarlo cercare in `lost_and_found` e `canceled_uploads` e dirlo
   all'utente; ripristinare solo col suo OK (copia in locale, poi copia unica nella cartella originale).

Pro/contro: lavorare in locale e copiare alla fine evita i conflitti ma il file non e' su Drive finche'
non si copia (copiare a fine passo, non a fine giornata). La modalita' mirror di Drive tiene i file
anche in caso di crash ma occupa disco: e' una scelta dell'utente, l'agente non cambia le impostazioni.
