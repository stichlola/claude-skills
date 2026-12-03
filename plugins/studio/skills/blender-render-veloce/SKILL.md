---
name: blender-render-veloce
description: Metodo standard per render professionali e veloci in Blender Cycles (prodotti, dadi, miniature, gioielli per i clienti). GPU OptiX/CUDA, campionamento adattivo, denoise OpenImageDenoise con albedo+normali, rimbalzi ridotti, HDRI studio incluso in Blender, AgX, materiale resina. Usare per ogni render da mostrare a un cliente, invece di Eevee o di Cycles con le impostazioni di default.
---

# Render professionali veloci (Cycles)

Metodo da usare **di default** per i render dei clienti. Sui dadi Margherita (7 dadi in resina viola semi-trasparente,
riempimento bianco, 2000x2000): 4 render in Cycles in **57 s totali** su GPU OptiX, puliti e senza rumore. Prima,
in Eevee veloce: resina finta (alpha), dadi che si vedevano attraverso, una faccia bruciata dal riflesso; in Cycles
con le impostazioni di default ci voleva il tempo di un caffè per immagine.

## Ricetta (script `scripts/render_pro.py`)

```python
exec(open(r'...\blender-render-veloce\scripts\render_pro.py', encoding='utf-8-sig').read())
resina(materiale, (0.30, 0.07, 0.55), trasmissione=0.55, rugosita=0.08)   # se c'e' resina/vetro
setup_pro(sc, hdri='studio', forza=0.25, campioni=256, soglia=0.02, vetro=True, fondo=(0.02, 0.018, 0.015))
```

Cosa fa `setup_pro`:
- **GPU**: prova OPTIX, CUDA, HIP, ONEAPI, METAL; se non c'è nessuna GPU usa la CPU (la stampa `RENDER_PRO <device>` dice quale).
- **Campionamento adattivo**: max 256 campioni, soglia di rumore 0.02. Cycles si ferma prima dove l'immagine è già pulita.
- **Denoise OpenImageDenoise** con passi albedo + normali, prefiltro accurato, qualità alta, su GPU.
- **Rimbalzi ridotti**: diffuso 2, lucido 3, trasmissione 2 (10 con `vetro=True`), volume 0. Caustiche spente, blur glossy 1, clamp indiretta 5 (niente lucciole).
- **Persistent data e light tree**: più render dello stesso file riusano BVH e shader.
- **HDRI `studio` incluso in Blender** (`datafiles/studiolights/world`, nessun download). Opzioni: city, courtyard, forest, interior, night, studio, sunrise, sunset. `ruota_z` gira i riflessi.
- `fondo=(r,g,b)`: in camera si vede un colore piatto, mentre l'HDRI dà comunque luce e riflessi (nodo Light Path, Is Camera Ray). Utile per lo sfondo neutro di un catalogo o per una scena scura con un tavolo.
- **AgX** Medium High Contrast.
- `resina()`: trasmissione parziale, IOR 1.54, coat lucido. Dà la resina vera semi-trasparente, non l'alpha.

## Regole

- Aggiungere una o due luci area morbide per la luce di carattere (per esempio calda di lato). L'HDRI fa i riflessi e il riempimento.
- Tenere le scene leggere: mesh semplificate prima dei booleani (vedi `mesh-hygiene`), oggetti estranei
  **rimossi** dallo script di render (`bpy.data.objects.remove`, senza salvare il blend), non solo nascosti.
- Eevee solo per anteprime di lavoro, non per il cliente: trasparenze e riflessi sono finti.
- Una faccia bianca e granulosa su una superficie lucida è il riflesso della luce area bruciato: alzare la rugosità
  o girare la luce, non abbassare l'esposizione.
- Se serve ancora più velocità: `soglia=0.05`, `campioni=128` (il denoise copre). Se c'è rumore nelle ombre dentro
  la resina: `soglia=0.01`.
