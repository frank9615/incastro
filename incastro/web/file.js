// Come entrano le immagini: scelte, trascinate (anche una cartella intera), incollate.

const NOMI = /\.(jpe?g|png|webp|heic|heif|avif|bmp|gif|tiff?)$/i;

/** I file che sono immagini: le foto dell'iPhone arrivano senza tipo, si riconoscono dal nome. */
export const immagini = (file) => [...file].filter((f) => f.type.startsWith('image/') || NOMI.test(f.name));

/** Apre la finestra per scegliere; una lista vuota se si annulla. */
export function scegli({ tante = false } = {}) {
  return new Promise((bene) => {
    const i = document.createElement('input');
    i.type = 'file';
    i.accept = 'image/*,.heic,.heif';
    i.multiple = tante;
    i.hidden = true;
    const fine = (file) => { i.remove(); bene(immagini(file)); };
    i.addEventListener('change', () => fine(i.files));
    i.addEventListener('cancel', () => fine([]));
    document.body.append(i);        // fuori dalla pagina, sul Mac sparisce mentre si sceglie e la foto si perde
    i.click();
  });
}

async function _dentro(voce, fuori) {
  if (fuori.length >= 400) return;
  if (voce.isFile) {
    await new Promise((bene) => voce.file((f) => { fuori.push(f); bene(); }, bene));
    return;
  }
  const lettore = voce.createReader();
  for (;;) {
    const voci = await new Promise((bene) => lettore.readEntries(bene, () => bene([])));
    if (!voci.length) return;
    for (const v of voci) await _dentro(v, fuori);
  }
}

/** Fa di `e` un posto dove lasciare cadere immagini. `sopra(si)` mentre ci si passa sopra; `su(immagini, quanti)`
 *  quando si lasciano: le immagini in ordine di nome, e quanti file erano in tutto. */
export function zona(e, { su, sopra }) {
  const conFile = (ev) => [...(ev.dataTransfer?.types || [])].includes('Files');
  let dentro = false, silenzio;
  const segna = (si) => {
    // finché si tiene il file sopra, dragover si ripete da solo: se tace, il trascinamento è finito altrove
    clearTimeout(silenzio);
    if (si) silenzio = setTimeout(segna, 1000, false);
    if (si !== dentro) sopra?.(dentro = si);
  };
  const orecchie = {
    dragover(ev) {
      if (!conFile(ev)) return;
      ev.preventDefault();
      ev.dataTransfer.dropEffect = 'copy';
      segna(true);
    },
    dragleave(ev) {
      if (!e.contains(ev.relatedTarget)) segna(false);
    },
    async drop(ev) {
      if (!conFile(ev)) return;
      ev.preventDefault();
      segna(false);
      // dopo il primo await il browser svuota la lista: si prende tutto subito
      const voci = [...ev.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
      const tutti = [...ev.dataTransfer.files];
      if (voci.some((v) => v.isDirectory)) {
        tutti.length = 0;
        for (const v of voci) await _dentro(v, tutti);
      }
      su(immagini(tutti).sort((a, b) => a.name.localeCompare(b.name, 'it', { numeric: true })), tutti.length);
    },
  };
  for (const [tipo, fn] of Object.entries(orecchie)) e.addEventListener(tipo, fn);
  return () => {
    clearTimeout(silenzio);
    for (const [tipo, fn] of Object.entries(orecchie)) e.removeEventListener(tipo, fn);
  };
}
