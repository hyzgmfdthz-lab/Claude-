import * as THREE from './lib/three.module.min.js';
import { Ansicht } from './ansicht.js';

const $ = (id) => document.getElementById(id);
const FARBE = { rohr: 0x4d8fb3, formteil: 0x8b9499, wahl: 0xf0a030, auflage: 0x6fa287, formteil_block: 0x4f8f9a, anschlag: 0xb58a4a, segment: 0x6fa287, fehler: 0xc23b31, stumpf: 0xd0342c, einsteck: 0xd0342c, pruefen: 0x7a3fb0 };
const ART = { auflage: 'Auflage', anschlag: 'Anschlag', formteil: 'Formnest' };
const MASSE = ['spiel', 'spiel_anschlag', 'freiraum', 'form_abstand', 'stuetzweite', 'blocklaenge', 'fuss', 'bolzenloch', 'bolzenkopf',
  'sp_laengs', 'sp_quer', 'sp_loch', 'sp_weite', 'sp_hoehe', 'sp_griff', 'sp_luft', 'sp_spalt', 'sp_lochhoehe', 'sp_wand'];
// Aus dem AMF-Katalog; bei verstellbaren Maßen die Mitte des Bereichs
const SPANNER = {
  '6802-2': { sp_seitlich: 1, sp_laengs: 20, sp_loch: 5.5, sp_weite: 34, sp_hoehe: 15.5, sp_griff: 80, sp_luft: 130, sp_spalt: 5, sp_lochhoehe: 7.75, sp_wand: 18,
    text: 'Spindel und Druckstück sind dabei.' },
  '6800-2': { sp_seitlich: 0, sp_laengs: 20, sp_quer: 27, sp_loch: 4.2, sp_weite: 34, sp_hoehe: 0.75, sp_griff: 89, sp_luft: 140,
    text: 'Wird mit 4 Schrauben M5 von oben in den Druck geschraubt.' },
};
const STOSS = { stumpf: 'Rohrende stumpf', einsteck: 'Rohr eingesteckt', pruefen: 'Formteile, bitte prüfen: Naht oder nur Kontakt?' };
const zahl = (x, n = 1) => x.toLocaleString('de-DE', { maximumFractionDigits: n });

/* ---------- Szene: Z zeigt nach oben, Tischfläche liegt bei Z = 0 ---------- */
const flaeche = $('ansicht');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(devicePixelRatio);
flaeche.prepend(renderer.domElement);
const szene = new THREE.Scene();
szene.background = new THREE.Color(0xdfe4e6);
const kamera = new THREE.PerspectiveCamera(35, 1, 5, 60000);
kamera.up.set(0, 0, 1);
const licht = new THREE.DirectionalLight(0xffffff, 2.2);
licht.position.set(-0.5, -0.8, 1.6);
szene.add(new THREE.HemisphereLight(0xffffff, 0x8a9599, 1.8), licht);

// Höchstens ein Bild je Bildschirmtakt, auch wenn die Maus öfter meldet
let wartet = false;
function zeichne() {
  if (wartet) return;
  wartet = true;
  requestAnimationFrame(() => { wartet = false; tisch.visible = kamera.position.z > 0; renderer.render(szene, kamera); });
}
new ResizeObserver(() => {
  const { clientWidth: b, clientHeight: h } = flaeche;
  renderer.setSize(b, h);
  kamera.aspect = b / h;
  kamera.updateProjectionMatrix();
  zeichne();
}).observe(flaeche);

/* ---------- Tisch ---------- */
const tisch = new THREE.Group();
szene.add(tisch);
const lochMarke = new THREE.Mesh(new THREE.RingGeometry(1, 1.5, 32), new THREE.MeshBasicMaterial({ color: FARBE.wahl }));
lochMarke.visible = false;
szene.add(lochMarke);
let mass = {};

function feld(id) {
  const e = $(id), wert = e.valueAsNumber;
  return Number.isFinite(wert) && wert >= (e.min === '' ? -Infinity : +e.min) && wert <= (e.max === '' ? Infinity : +e.max) ? wert : +e.defaultValue;
}
function reihenName(i) {
  let s = '';
  for (let n = i + 1; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + (n - 1) % 26) + s;
  return s;
}
const lochName = (spalte, reihe) => reihenName(reihe) + (spalte + 1);

/** Streifen und Schild an der Kante, an der der Schweißer steht */
const arbeitsseite = new THREE.Group();
szene.add(arbeitsseite);
function zeichneKante() {
  leere(arbeitsseite);
  const { L, B } = mass, k = $('kante').value, lang = k === 'vorn' || k === 'hinten';
  const n = new THREE.Mesh(new THREE.BoxGeometry(lang ? L : 40, lang ? 40 : B, 8), new THREE.MeshBasicMaterial({ color: FARBE.wahl }));
  n.position.set(...{ vorn: [L / 2, -24, -6], hinten: [L / 2, B + 24, -6], links: [-24, B / 2, -6], rechts: [L + 24, B / 2, -6] }[k]);
  arbeitsseite.add(n);
  const box = modell && gruppe.userData.lage ? new THREE.Box3().setFromObject(gruppe).getCenter(new THREE.Vector3()) : n.position;
  const s = schild('Schweißer', 230);
  s.position.set(lang ? box.x : n.position.x, lang ? n.position.y : box.y, 0).addScaledVector(new THREE.Vector3(...{ vorn: [0, -1, 0], hinten: [0, 1, 0], links: [-1, 0, 0], rechts: [1, 0, 0] }[k]), 60);
  arbeitsseite.add(s);
}

function baueTisch() {
  tisch.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
  tisch.clear();
  const L = feld('tischL'), B = feld('tischB'), r = feld('raster'), d = feld('bohrung'), rand = feld('rand');
  mass = { L, B, r, d, rand, nx: Math.floor((L - 2 * rand) / r + 1e-6) + 1, ny: Math.floor((B - 2 * rand) / r + 1e-6) + 1 };
  const platte = new THREE.Mesh(new THREE.BoxGeometry(L, B, 100), new THREE.MeshStandardMaterial({ color: 0xb4bcbf, roughness: 0.7 }));
  platte.position.set(L / 2, B / 2, -50);
  const loecher = new THREE.InstancedMesh(new THREE.CircleGeometry(d / 2, 20),
    new THREE.MeshBasicMaterial({ color: 0x3a464a, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 }), mass.nx * mass.ny);
  const m = new THREE.Matrix4();
  for (let j = 0, k = 0; j < mass.ny; j++) for (let i = 0; i < mass.nx; i++) loecher.setMatrixAt(k++, m.makeTranslation(rand + i * r, rand + j * r, 0.3));
  tisch.add(platte, loecher);
  zeichneKante();
  lochMarke.scale.setScalar(d / 2);
}

/* ---------- Baugruppe ---------- */
const gruppe = new THREE.Group();
gruppe.matrixAutoUpdate = false;
szene.add(gruppe);
let modell = null, drehung = new THREE.Matrix4(), netze = [], marken = [], linien = [], wahl = null;

const puffer = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer;

/* ---------- Vorrichtung ---------- */
const vorrichtung = new THREE.Group();
szene.add(vorrichtung);
const spanner = new THREE.Group();
szene.add(spanner);
let bloecke = [], blockNetze = [], anfrageNr = 0;

function leere(g) {
  g.traverse((o) => { o.geometry?.dispose(); o.material?.map?.dispose(); o.material?.dispose(); });
  g.clear();
}

function verwerfeBloecke(text = '') {
  anfrageNr++;
  leere(vorrichtung);
  leere(spanner);
  bloecke = []; blockNetze = [];
  $('vorrichtung').hidden = true;
  $('planHinweise').replaceChildren();
  $('planStatus').className = '';
  $('planStatus').textContent = text;
  beende();
}

function schild(text, breite = 128) {
  const c = document.createElement('canvas');
  c.width = breite; c.height = 64;
  const x = c.getContext('2d');
  x.fillStyle = '#17262b'; x.beginPath(); x.roundRect(2, 2, breite - 4, 60, 14); x.fill();
  x.fillStyle = '#fff'; x.font = 'bold 40px sans-serif'; x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText(text, breite / 2, 34);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthTest: false, sizeAttenuation: false }));
  sp.scale.set(0.036 * breite / 128, 0.018, 1);
  sp.renderOrder = 5;
  return sp;
}
const blockName = (b) => `B${String(b.nr).padStart(2, '0')}`;
const farbeVon = (b) => (b.fehler ? FARBE.fehler : FARBE[b.art === 'formteil' ? 'formteil_block' : b.art]);

async function rufe(pfad, daten) {
  const antwort = await fetch(pfad, { method: 'POST', headers: { 'X-Heftlehre': '1' }, body: JSON.stringify(daten) });
  const ergebnis = await antwort.json();
  if (!antwort.ok) throw new Error(ergebnis.fehler);
  return ergebnis;
}
const meldung = (f) => (f instanceof TypeError ? 'Das Programm antwortet nicht. Ist das Programmfenster noch offen?' : f.message);

let laeuft = 0;          // Startzeit der laufenden Berechnung, 0 = keine
setInterval(async () => {
  if (!laeuft) return;
  const beginn = laeuft, sekunden = Math.round((Date.now() - laeuft) / 1000);
  let text = '';
  try { text = (await (await fetch('/api/stand')).json()).text; } catch { text = 'Das Programm antwortet nicht. Ist das Programmfenster noch offen?'; }
  if (laeuft === beginn) $('schritt').textContent = `${text}${text ? ' · ' : ''}${sekunden} s`;
}, 500);

function beende() {
  laeuft = 0;
  $('rechnet').hidden = true;
  $('planen').disabled = false;
}

async function brichAb() {
  anfrageNr++;
  beende();
  $('planStatus').className = '';
  $('planStatus').textContent = bloecke.length ? 'Abgebrochen. Zu sehen ist noch das vorige Ergebnis.' : 'Abgebrochen.';
  $('export').disabled = !bloecke.length || bloecke.some((b) => b.fehler);
  try { await rufe('/api/abbrechen', {}); } catch { /* Programm schon beendet */ }
}

/** liste = null: Vorschlag des Programms, sonst genau diese Blöcke rechnen */
async function plane(liste = null) {
  const nr = ++anfrageNr, status = $('planStatus');
  status.className = '';
  status.textContent = 'Wird berechnet …';
  laeuft = Date.now();
  $('schritt').textContent = '';
  $('rechnet').hidden = false;
  $('planen').disabled = $('export').disabled = true;
  const einstellung = { raster: mass.r, rand: mass.rand, tisch_l: mass.L, tisch_b: mass.B };
  einstellung.sp_seitlich = +$('sp_seitlich').value;
  einstellung.sp_wechsel = +$('sp_wechsel').value;
  for (const id of MASSE) einstellung[id] = feld(id);
  const e = gruppe.userData.lage.elements;
  try {
    const d = await rufe('/api/planen', {
      id: modell.id, einstellung, artikel: $('artikel').value, revision: $('revision').value,
      matrix: [0, 1, 2].map((z) => [e[z], e[z + 4], e[z + 8], e[z + 12]]),
      lose: modell.teile.filter((t) => t.lose).map((t) => t.nr),
      bauart: document.querySelector('[name=bauart]:checked').value, kante: $('kante').value, spanner: $('spanner').checked,
      bloecke: liste && liste.map(({ teil, s, mulde, schmal, spanner, seite, nurSeite, schluessel, raster }) => ({ teil, s, mulde, schmal, spanner, seite, nurSeite, schluessel, raster })),
    });
    if (nr !== anfrageNr) return;
    zeigeBloecke(d);
    const fehler = d.bloecke.filter((b) => b.fehler).length, anzahl = d.bloecke.reduce((n, b) => n + b.spannerlage.length, 0);
    const was = d.negativ ? `Geschlossene Form aus ${d.bloecke.length} ${d.bloecke.length === 1 ? 'Stück' : 'Stücken'}` : `${d.bloecke.length} einzelne Blöcke`;
    const rat = 'Bitte verschieben oder löschen.';
    status.className = fehler ? 'fehler' : '';
    status.textContent = was + (fehler ? `, davon ${fehler} mit Fehler. ${rat}` : `, ${anzahl} Schnellspanner. Sitz und Herausheben geprüft.`);
    $('export').disabled = fehler > 0 || !d.bloecke.length;
  } catch (f) {
    if (nr !== anfrageNr) return;
    status.className = 'fehler';
    status.textContent = meldung(f);
    if (bloecke.length) zeichneBlockliste();
  }
  beende();
}

/** Vereinfachter Senkrechtspanner in Spannstellung: Fuß, Arm, Druckstück, Hebel */
function zeichneSpanner({ kontakt, fuss, richtung }) {
  const stahl = new THREE.MeshStandardMaterial({ color: 0xc9ced1, roughness: 0.35, metalness: 0.5 });
  const rot = new THREE.MeshStandardMaterial({ color: 0xc4322b, roughness: 0.6 }), gummi = new THREE.MeshStandardMaterial({ color: 0x24292b });
  const g = new THREE.Group(), weit = Math.hypot(fuss[0] - kontakt[0], fuss[1] - kontakt[1]), arm = kontakt[2] + 28 - fuss[2];
  const teil = (l, b, h, x, y, z, material) => {
    const n = new THREE.Mesh(new THREE.BoxGeometry(l, b, h), material);
    n.position.set(x, y, z);
    g.add(n);
  };
  const c = feld('sp_laengs'), spalt = feld('sp_spalt'), seitlich = $('sp_seitlich').value === '1', hebel = feld('sp_luft') + kontakt[2] - fuss[2];
  for (const v of [-1, 1]) teil(c + 12, 2, arm + 6, 0, v * (spalt / 2 + 1), (arm + 6) / 2, stahl);
  if (!seitlich) teil(c + 12, feld('sp_quer') + 14, 2, 0, 0, 1, stahl);
  if (seitlich && $('sp_wechsel').value === '1') {      // Wechselhalter: Platte und Wand
    const gelb = new THREE.MeshStandardMaterial({ color: 0xe0b25a, roughness: 0.7 }), m = feld('sp_weite') + 14 - weit, innen = spalt / 2 + 2;
    teil(42, 2 * innen + 20, 6, m, 0, -3, gelb);
    const profil = new THREE.Shape([[-13, -6], [-13, -7.5], [-21, -15.5], [-21, -18], [21, -18], [21, -15.5], [13, -7.5], [13, -6]].map(p => new THREE.Vector2(...p)));
    const schwanz = new THREE.Mesh(new THREE.ExtrudeGeometry(profil, { depth: 2 * innen + 20, bevelEnabled: false }), gelb);
    schwanz.rotation.x = Math.PI / 2;
    schwanz.position.set(m, innen + 10, 0);
    g.add(schwanz);
    teil(42, 10, feld('sp_wand'), m, innen + 5, feld('sp_wand') / 2, gelb);
  }
  teil(weit + 18, 9, 12, -(weit + 18) / 2, 0, arm, stahl);
  teil(8, 13, hebel - 60, -c / 2, 0, 24 + (hebel - 60) / 2 - 12, stahl);
  teil(16, 18, 62, -c / 2, 0, hebel - 31, rot);
  const hoehe = arm + fuss[2] - kontakt[2];
  const stift = new THREE.Mesh(new THREE.CylinderGeometry(3, 3, hoehe + 8, 16), stahl), kappe = new THREE.Mesh(new THREE.CylinderGeometry(7, 6, 10, 20), gummi);
  for (const [n, z] of [[stift, hoehe / 2 + 4], [kappe, 5]]) {
    n.rotation.x = Math.PI / 2;
    n.position.set(-weit, 0, kontakt[2] - fuss[2] + z);
    g.add(n);
  }
  g.position.set(...fuss);
  g.rotation.z = Math.atan2(richtung[1], richtung[0]);
  spanner.add(g);
}

function zeigeBloecke(d) {
  leere(vorrichtung);
  const alt = bloecke.find((b) => `b${b.nr}` === wahl);
  bloecke = d.bloecke;
  if (wahl?.startsWith('b')) wahl = null;
  // Der gerade bearbeitete Block bleibt gewählt, auch wenn er eine neue Nummer bekommt
  const gleich = alt && bloecke.filter((b) => b.art === alt.art && b.teil === alt.teil && b.schluessel === alt.schluessel)
    .sort((a, b) => Math.abs(a.s - alt.s) - Math.abs(b.s - alt.s))[0];
  bloecke.moeglich = d.negativ ? [] : d.moeglich;
  bloecke.negativ = d.negativ;
  $('ergaenzen').hidden = d.negativ;
  $('blockHilfe').textContent = d.negativ ? 'Die Stücke der geschlossenen Form lassen sich nicht einzeln ändern. Dafür oben „Einzelne Blöcke“ wählen.' : 'Zum Ändern einen Block in der Liste oder in der 3D-Ansicht anklicken.';
  leere(spanner);
  blockNetze = [];
  const bolzen = new THREE.MeshStandardMaterial({ color: 0xd9860a, roughness: 0.4, metalness: 0.4 });
  for (const b of bloecke) {
    if (!b.punkte) continue;
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(puffer(b.punkte)), 3));
    g.setIndex(new THREE.BufferAttribute(new Uint32Array(puffer(b.dreiecke)), 1));
    g.computeVertexNormals();
    const n = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: farbeVon(b), roughness: 0.8 }));
    n.userData = { wahl: `b${b.nr}`, block: b };
    vorrichtung.add(n);
    blockNetze.push(n);
    for (const [x, y] of b.bolzen) {
      const k = new THREE.Mesh(new THREE.CylinderGeometry(mass.d / 2 - 0.5, mass.d / 2 - 0.5, feld('fuss') + 20, 24), bolzen);
      k.rotation.x = Math.PI / 2;
      k.position.set(x, y, (feld('fuss') + 20) / 2 - 12);
      vorrichtung.add(k);
    }
    for (const k of b.spannerlage) zeichneSpanner(k);
    const s = schild(blockName(b));
    s.position.set(b.marke[0], b.marke[1], b.marke[2] + 30);
    vorrichtung.add(s);
  }
  $('planHinweise').replaceChildren(...d.hinweise.map((h) => Object.assign(document.createElement('li'), { textContent: h })));
  $('vorrichtung').hidden = $('anzeige').hidden = false;
  zeichneBlockliste();
  if (gleich) waehle(`b${gleich.nr}`);
  zeichne();
}

function zeichneBlockliste() {
  $('bloecke').replaceChildren();
  for (const b of bloecke) {
    const t = modell.teile[b.teil - 1];
    const zeilen = [b.art === 'segment' ? 'Stück der geschlossenen Form' : `${ART[b.art]} an ${t.nr} ${t.name}`];
    if (b.spannerlage.length) zeilen.push(b.spannerlage.length === 1 ? 'mit Halter für Schnellspanner' : `mit Haltern für ${b.spannerlage.length} Schnellspanner`);
    if (b.masse) zeilen.push(`${b.masse.join(' × ')} mm, Vorschlag ${b.material}`);
    const li = eintrag('bloecke', `b${b.nr}`, `${blockName(b)}${b.loecher ? `  in Loch ${b.loecher.join(' + ')}` : ''}`, zeilen);
    if (b.fehler) li.firstChild.append(Object.assign(document.createElement('small'), { className: 'fehler', textContent: b.fehler }));
    if (bloecke.negativ) continue;
    const zeile = document.createElement('div');
    zeile.className = 'einstellen';
    if (b.art === 'auflage') {
      const ort = document.createElement('input'), mulde = document.createElement('input');
      Object.assign(ort, { type: 'number', step: 10, min: 0, max: t.laenge, value: b.s });
      ort.onchange = () => { if (Number.isFinite(ort.valueAsNumber)) { b.s = Math.min(Math.max(ort.valueAsNumber, 0), t.laenge); b.raster = null; plane(bloecke); } };
      Object.assign(mulde, { type: 'checkbox', checked: b.mulde });
      mulde.onchange = () => { b.mulde = mulde.checked; plane(bloecke); };
      const l1 = document.createElement('label'), l2 = document.createElement('label');
      l1.append('Abstand vom Rohranfang ', ort, ' mm');
      l2.append(mulde, ' Griffmulde');
      l2.title = 'Aussparung zum Greifen, damit du das Rohr herausheben kannst';
      const l3 = document.createElement('label'), schmal = document.createElement('input');
      Object.assign(schmal, { type: 'checkbox', checked: b.schmal });
      schmal.onchange = () => { b.schmal = schmal.checked; b.mulde = !b.schmal; b.raster = null; plane(bloecke); };
      l3.append(schmal, ' schmaler Block');
      l3.title = 'Nur 25 mm lang, wenn neben einer Naht wenig Platz ist';
      zeile.append(l1, l2, l3);
    }
    if (b.art !== 'anschlag') {
      const l = document.createElement('label'), k = document.createElement('input');
      Object.assign(k, { type: 'checkbox', checked: b.spanner });
      k.onchange = () => { b.spanner = k.checked; b.raster = null; plane(bloecke); };
      l.append(k, ' Schnellspanner');
      zeile.append(l);
      if (b.spanner) {
        const seite = Object.assign(document.createElement('button'), { textContent: 'Spanner auf andere Seite' });
        seite.onclick = () => { b.seite = -b.seite; b.nurSeite = true; b.raster = null; plane(bloecke); };
        zeile.append(seite);
      }
    }
    const weg = Object.assign(document.createElement('button'), { textContent: 'Löschen' });
    weg.setAttribute('aria-label', `${blockName(b)} löschen`);
    weg.onclick = () => plane(bloecke.filter((x) => x !== b));
    zeile.append(weg);
    li.append(zeile);
  }
  const da = new Set(bloecke.map((b) => b.schluessel));
  $('fehlende').replaceChildren(...(bloecke.moeglich ?? []).filter((k) => !da.has(k)).map((k) => {
    const t = modell.teile[parseInt(k.slice(1), 10) - 1];
    const knopf = Object.assign(document.createElement('button'), { textContent: `${k[0] === 'a' ? 'Formnest' : 'Anschlag'} an ${t.nr} ${t.name}${k[0] === 'r' ? `, Ende ${k.split('-')[1]}` : ''} ergänzen` });
    knopf.onclick = () => plane([...bloecke, { art: k[0] === 'a' ? 'formteil' : 'anschlag', schluessel: k }]);
    return knopf;
  }));
}

function ergaenze() {
  const t = modell.teile.find((x) => `t${x.nr}` === wahl && x.art === 'rohr');
  if (!t) { $('planStatus').textContent = 'Bitte zuerst in der 3D-Ansicht ein Rohr anklicken.'; return; }
  // Mitte der größten Lücke auf einem geraden Stück
  const besetzt = bloecke.filter((b) => b.art === 'auflage' && b.teil === t.nr).map((b) => b.s);
  let start = 0, best = [-1, 0];
  for (const a of t.verlauf) {
    if (a.art === 'gerade') for (let s = start + 5; s < start + a.laenge; s += 5) {
      const frei = Math.min(s - start, start + a.laenge - s, ...besetzt.map((x) => Math.abs(x - s)));
      if (frei > best[0]) best = [frei, s];
    }
    start += a.laenge;
  }
  plane([...bloecke, { art: 'auflage', teil: t.nr, s: Math.round(best[1]), mulde: true }]);
}

async function speichere() {
  const status = $('planStatus');
  $('export').disabled = true;
  status.textContent = 'Druckdateien werden erstellt …';
  try {
    const d = await rufe('/api/export', { id: modell.id });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([puffer(d.daten)], { type: 'application/zip' }));
    a.download = d.name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    status.className = '';
    status.textContent = `${d.name} gespeichert.`;
  } catch (f) { status.className = 'fehler'; status.textContent = meldung(f); }
  $('export').disabled = false;
}

function baueModell(daten) {
  gruppe.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
  gruppe.clear();
  modell = daten;
  wahl = null;
  $('heben').value = 0;
  bloecke = [];
  linien = [];
  netze = daten.teile.map((t) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(puffer(t.punkte)), 3));
    g.setIndex(new THREE.BufferAttribute(new Uint32Array(puffer(t.dreiecke)), 1));
    g.computeVertexNormals();
    const n = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: FARBE[t.art], roughness: 0.45, metalness: 0.15, side: THREE.DoubleSide }));
    n.userData.wahl = `t${t.nr}`;
    gruppe.add(n);
    if (t.linie.length) {
      // Erkannte Rohrachse: sichtbar durch das Rohr hindurch
      const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(t.linie.map((p) => new THREE.Vector3(...p))),
        new THREE.LineBasicMaterial({ color: 0x0b2f3d, depthTest: false }));
      l.renderOrder = 2;
      gruppe.add(l);
      linien.push(l);
    }
    return n;
  });
  marken = daten.stoesse.map((s) => {
    const r = (s.durchmesser || 16) / 2;
    const n = new THREE.Mesh(new THREE.TorusGeometry(r + 1.5, 1.8, 10, 36), new THREE.MeshBasicMaterial({ color: FARBE[s.art] }));
    n.position.set(...s.ort);
    n.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), new THREE.Vector3(...s.richtung));
    n.userData.wahl = `s${s.nr}`;
    gruppe.add(n);
    return n;
  });
  setzeVorschlag();
  baueListen();
}

function gedrehteBox() {
  const box = new THREE.Box3(), v = new THREE.Vector3();
  for (const n of netze) {
    const p = n.geometry.attributes.position;
    for (let i = 0; i < p.count; i++) box.expandByPoint(v.fromBufferAttribute(p, i).applyMatrix4(drehung));
  }
  return box;
}

function lege() {
  if (!modell) return zeichne();
  const box = gedrehteBox(), g = box.getSize(new THREE.Vector3());
  const x = feld('lageX'), y = feld('lageY');
  gruppe.userData.lage = new THREE.Matrix4().makeTranslation(x - box.min.x, y - box.min.y, feld('hoehe') - box.min.z).multiply(drehung);
  verwerfeBloecke(bloecke.length ? 'Lage geändert. Bitte die Vorrichtung neu berechnen.' : '');
  hebe();
  zeichneKante();
  const tief = ['vorn', 'hinten'].includes($('kante').value) ? g.y : g.x;
  const passt = x >= 0 && y >= 0 && x + g.x <= mass.L && y + g.y <= mass.B;
  $('masse').textContent = `Größe in dieser Lage: ${zahl(g.x, 0)} × ${zahl(g.y, 0)} × ${zahl(g.z, 0)} mm. `
    + (passt ? 'Passt auf den Tisch.' : 'Ragt über den Tisch hinaus!')
    + (passt && tief > 700 ? ` Von der Arbeitskante aus ${zahl(tief / 10, 0)} cm tief, das ist weit zum Greifen.` : '');
  zeichne();
}

function hebe() {
  gruppe.matrix.makeTranslation(0, 0, $('heben').valueAsNumber).multiply(gruppe.userData.lage);
  gruppe.updateMatrixWorld(true);
  zeichne();
}

/** Baugruppe an die gewählte Arbeitskante rücken */
function rueckeAnKante() {
  if (!modell) return;
  const g = gedrehteBox().getSize(new THREE.Vector3()), k = $('kante').value, ab = feld('randabstand');
  const lang = k === 'vorn' || k === 'hinten', frei = Math.max(0, (lang ? mass.L - g.x : mass.B - g.y) - 2 * ab);
  // Links und rechts gelten aus Sicht des Schweißers, der auf den Tisch schaut
  const p = +$('platz').value, anteil = k === 'vorn' || k === 'rechts' ? p : 1 - p;
  const entlang = Math.round((ab + frei * anteil) / 5) * 5;
  $('lageX').value = Math.round(lang ? entlang : k === 'links' ? ab : mass.L - g.x - ab);
  $('lageY').value = Math.round(lang ? (k === 'vorn' ? ab : mass.B - g.y - ab) : entlang);
  lege();
}

function wechsleKante() {
  if (modell) {
    // Die lange Seite der Baugruppe liegt an der Arbeitskante
    const g = gedrehteBox().getSize(new THREE.Vector3()), lang = ['vorn', 'hinten'].includes($('kante').value);
    if (lang ? g.y > g.x + 1 : g.x > g.y + 1) drehung.premultiply(new THREE.Matrix4().makeRotationZ(Math.PI / 2));
    rueckeAnKante();
    blick('schraeg');
  }
  zeichneKante();
  zeichne();
}

function setzeVorschlag() {
  const [a, b, c] = modell.lage;
  drehung = new THREE.Matrix4().set(...a, 0, ...b, 0, ...c, 0, 0, 0, 0, 1);
  wechsleKante();
}

function blick(art) {
  const box = new THREE.Box3().setFromObject(modell && art !== 'tisch' ? gruppe : tisch);
  const m = box.getCenter(new THREE.Vector3()), radius = box.getSize(new THREE.Vector3()).length() / 2;
  const winkel = Math.min(kamera.fov, 2 * Math.atan(Math.tan(kamera.fov * Math.PI / 360) * kamera.aspect) * 180 / Math.PI);
  const weit = Math.max(200, radius / Math.sin(winkel * Math.PI / 360) * 0.9);
  // "Oben" und "Unten" minimal gekippt, damit X am Bildschirm immer waagerecht liegt
  const seiten = { oben: [0, -0.0005, 1], unten: [0, -0.0005, -1], vorn: [0, -1, 0.02], hinten: [0, 1, 0.02], links: [-1, 0, 0.02], rechts: [1, 0, 0.02] };
  // Schräg heißt: aus Sicht des Schweißers an seiner Kante
  const schraeg = { vorn: [-0.45, -1, 0.75], hinten: [0.45, 1, 0.75], links: [-1, 0.45, 0.75], rechts: [1, -0.45, 0.75] }[$('kante').value];
  steuerung.schaue(m, new THREE.Vector3(...(seiten[art] ?? schraeg)), weit);
}

/* ---------- Listen und Auswahl ---------- */
function eintrag(liste, schluessel, titel, zeilen, warnungen = []) {
  const li = document.createElement('li'), k = document.createElement('button');
  k.dataset.wahl = schluessel;
  k.setAttribute('aria-pressed', 'false');
  k.append(titel);
  for (const [texte, klasse] of [[zeilen, ''], [warnungen, 'warnung']]) for (const t of texte) {
    const s = document.createElement('small');
    s.className = klasse;
    s.textContent = t;
    k.append(s);
  }
  k.onclick = () => waehle(schluessel);
  li.append(k);
  $(liste).append(li);
  return li;
}

function baueListen() {
  for (const id of ['rohre', 'formteile', 'stoesse', 'hinweise']) $(id).replaceChildren();
  for (const h of modell.hinweise) {
    const li = document.createElement('li');
    li.textContent = h;
    $('hinweise').append(li);
  }
  for (const t of modell.teile) {
    if (t.art === 'rohr') {
      const wand = t.innen ? ` × ${zahl((t.aussen - t.innen) / 2, 2)}` : '';
      const boegen = t.verlauf.filter((s) => s.art === 'bogen');
      const biegung = boegen.length ? boegen.map((s) => `${zahl(s.winkel)}° (R ${zahl(s.radius)})`).join(', ') : 'gerade';
      eintrag('rohre', `t${t.nr}`, `${t.nr}  ${t.name}`, [`Ø ${zahl(t.aussen, 2)}${wand} mm, Länge ${zahl(t.laenge)} mm`, `Bögen: ${biegung}`],
        [...t.hinweise, ...(t.aussen < 8 || t.aussen > 25 ? ['Durchmesser außerhalb 8–25 mm.'] : [])]);
    } else {
      const li = eintrag('formteile', `t${t.nr}`, `${t.nr}  ${t.name}`, [], t.hinweise);
      const l = document.createElement('label'), k = document.createElement('input');
      Object.assign(k, { type: 'checkbox', checked: t.lose });
      k.onchange = () => { t.lose = k.checked; if (bloecke.length) verwerfeBloecke('Bitte die Vorrichtung neu berechnen.'); zeichne(); };
      l.className = 'lose';
      l.append(k, ' loses Teil (z. B. Überwurfmutter)');
      li.append(l);
    }
  }
  const name = (nr) => modell.teile[nr - 1].name;
  for (const s of modell.stoesse) {
    eintrag('stoesse', `s${s.nr}`, `${s.nr}  ${name(s.a)} – ${name(s.b)}`, [STOSS[s.art]], s.spalt > 0.05 ? [`Spalt im Modell: ${zahl(s.spalt, 2)} mm`] : []);
  }
  const anzahl = (id) => $(id).childElementCount;
  $('titelRohre').textContent = `Rohre (${anzahl('rohre')})`;
  $('titelStoesse').textContent = `Stoßstellen (${anzahl('stoesse')})`;
  $('titelFormteile').textContent = `Formteile (${anzahl('formteile')})`;
}

function waehle(schluessel) {
  wahl = wahl === schluessel ? null : schluessel;
  netze.forEach((n, i) => n.material.color.set(n.userData.wahl === wahl ? FARBE.wahl : FARBE[modell.teile[i].art]));
  for (const n of blockNetze) n.material.color.set(n.userData.wahl === wahl ? FARBE.wahl : farbeVon(n.userData.block));
  marken.forEach((n, i) => {
    const an = n.userData.wahl === wahl;
    n.material.color.set(an ? FARBE.wahl : FARBE[modell.stoesse[i].art]);
    n.scale.setScalar(an ? 1.6 : 1);
  });
  for (const k of document.querySelectorAll('[data-wahl]')) {
    const an = k.dataset.wahl === wahl;
    k.setAttribute('aria-pressed', an);
    if (an) k.scrollIntoView({ block: 'nearest' });
  }
  zeichne();
}

/* ---------- Maus: Teil anklicken, Lochname anzeigen ---------- */
const strahl = new THREE.Raycaster();
function ziele(e) {
  const r = renderer.domElement.getBoundingClientRect();
  strahl.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2), kamera);
}
const steuerung = new Ansicht(kamera, renderer.domElement, (e) => {
  ziele(e);
  return strahl.intersectObjects([...(gruppe.visible ? netze : []), ...(vorrichtung.visible ? blockNetze : []), ...(tisch.visible ? [tisch.children[0]] : [])])[0]?.point ?? null;
}, zeichne);
let druck = null;
renderer.domElement.addEventListener('pointerdown', (e) => { druck = e.button === 0 ? [e.clientX, e.clientY] : null; });
renderer.domElement.addEventListener('pointerup', (e) => {
  if (!druck || Math.hypot(e.clientX - druck[0], e.clientY - druck[1]) > 4) return;
  ziele(e);
  const treffer = strahl.intersectObjects([...(gruppe.visible ? [...marken, ...netze] : []), ...(vorrichtung.visible ? blockNetze : [])])[0];
  if (treffer) waehle(treffer.object.userData.wahl);
});
renderer.domElement.addEventListener('pointermove', (e) => {
  if (e.buttons) return;
  ziele(e);
  const p = strahl.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 0, 1), 0), new THREE.Vector3());
  const i = p ? Math.round((p.x - mass.rand) / mass.r) : -1, j = p ? Math.round((p.y - mass.rand) / mass.r) : -1;
  const x = mass.rand + i * mass.r, y = mass.rand + j * mass.r;
  const an = !!p && i >= 0 && j >= 0 && i < mass.nx && j < mass.ny && Math.hypot(p.x - x, p.y - y) < mass.d;
  if (an) {
    const b = bloecke.find((k) => k.loecher?.includes(lochName(i, j)));
    lochMarke.position.set(x, y, 0.8);
    $('loch').textContent = `Loch ${lochName(i, j)}` + (b ? `  für ${blockName(b)}` : '');
  }
  $('loch').hidden = !an;
  if (an || lochMarke.visible) { lochMarke.visible = an; zeichne(); }
});

/* ---------- Bedienung ---------- */
async function lade(datei) {
  if (!datei) return;
  const status = $('status');
  status.className = '';
  status.textContent = `${datei.name} wird ausgewertet …`;
  try {
    const antwort = await fetch('/api/laden', { method: 'POST', headers: { 'X-Heftlehre': '1' }, body: datei });
    const daten = await antwort.json();
    if (!antwort.ok) throw new Error(daten.fehler);
    $('ergebnis').hidden = false;
    baueModell(daten);
    blick('schraeg');
    status.textContent = datei.name;
  } catch (f) {
    status.className = 'fehler';
    status.textContent = meldung(f);
  }
}
$('datei').onchange = (e) => { lade(e.target.files[0]); e.target.value = ''; };
addEventListener('dragover', (e) => { e.preventDefault(); $('ablage').classList.add('ziel'); });
addEventListener('dragleave', () => $('ablage').classList.remove('ziel'));
addEventListener('drop', (e) => { e.preventDefault(); $('ablage').classList.remove('ziel'); lade(e.dataTransfer.files[0]); });
for (const k of document.querySelectorAll('[data-dreh]')) k.onclick = () => {
  const achse = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] }[k.dataset.dreh];
  drehung.premultiply(new THREE.Matrix4().makeRotationAxis(new THREE.Vector3(...achse), Math.PI / 2));
  rueckeAnKante();
};
for (const k of document.querySelectorAll('[data-blick]')) k.onclick = () => blick(k.dataset.blick);
for (const id of ['lageX', 'lageY', 'hoehe']) $(id).oninput = lege;
for (const id of ['platz', 'randabstand']) $(id).onchange = () => { rueckeAnKante(); blick('schraeg'); };
$('kante').onchange = wechsleKante;
$('abbrechen').onclick = brichAb;
for (const id of ['tischL', 'tischB', 'raster', 'bohrung', 'rand']) $(id).onchange = () => { baueTisch(); if (modell) rueckeAnKante(); else zeichne(); };
$('vorschlag').onclick = setzeVorschlag;
$('planen').onclick = () => plane();
$('neu').onclick = ergaenze;
$('export').onclick = speichere;
$('heben').oninput = hebe;
$('zeigeRohre').onchange = (e) => { gruppe.visible = e.target.checked; zeichne(); };
$('zeigeBloecke').onchange = (e) => { vorrichtung.visible = e.target.checked; zeichne(); };
for (const id of [...MASSE, 'artikel', 'revision']) $(id).onchange = () => { if (bloecke.length || laeuft) plane(bloecke.length && !bloecke.negativ ? bloecke : null); };
for (const e of [...document.querySelectorAll('[name=bauart]'), $('spanner')]) e.onchange = () => { if (bloecke.length || laeuft) plane(); };
$('zeigeSpanner').onchange = (e) => { spanner.visible = e.target.checked; zeichne(); };

function wechsleSpanner() {
  const typ = SPANNER[$('spTyp').value];
  if (typ) for (const [k, w] of Object.entries(typ)) if (k !== 'text') $(k).value = w;
  const wechsel = $('sp_wechsel').value === '1';
  if ($('sp_seitlich').value === '1' && typ) typ.text = wechsel
    ? 'Der Spanner sitzt auf einem gedruckten Halter. Baugruppe einlegen, Halter längs zum Rohr bis zum Anschlag einschieben, spannen. Die Halter passen in alle Vorrichtungen.'
    : 'Wird mit 2 Schrauben M5 × 40 seitlich an eine gedruckte Wand geschraubt. Dazwischen kommt je Spanner eine gedruckte Distanzplatte.';
  $('spText').textContent = typ?.text ?? 'Bitte alle Maße am vorhandenen Spanner nachmessen.';
  $('spMasse').hidden = !!typ;
  for (const l of document.querySelectorAll('[data-fuss]')) l.hidden = l.dataset.fuss !== $('sp_seitlich').value;
}
$('spTyp').onchange = () => { wechsleSpanner(); if (bloecke.length || laeuft) plane(); };
$('sp_seitlich').onchange = $('sp_wechsel').onchange = $('spTyp').onchange;
wechsleSpanner();
baueTisch();
requestAnimationFrame(() => blick('tisch'));
