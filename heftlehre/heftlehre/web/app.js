import * as THREE from './lib/three.module.min.js';
import { OrbitControls } from './lib/OrbitControls.js';

const $ = (id) => document.getElementById(id);
const FARBE = { rohr: 0x4d8fb3, formteil: 0x8b9499, wahl: 0xf0a030, stumpf: 0xd0342c, einsteck: 0xd0342c, pruefen: 0x7a3fb0 };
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
const steuerung = new OrbitControls(kamera, renderer.domElement);
const licht = new THREE.DirectionalLight(0xffffff, 2.2);
licht.position.set(-0.5, -0.8, 1.6);
szene.add(new THREE.HemisphereLight(0xffffff, 0x8a9599, 1.8), licht);

const zeichne = () => renderer.render(szene, kamera);
steuerung.addEventListener('change', zeichne);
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
  return Number.isFinite(wert) && wert >= (e.min === '' ? -Infinity : +e.min) ? wert : +e.defaultValue;
}
function reihenName(i) {
  let s = '';
  for (let n = i + 1; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + (n - 1) % 26) + s;
  return s;
}
const lochName = (spalte, reihe) => reihenName(reihe) + (spalte + 1);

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
  lochMarke.scale.setScalar(d / 2);
}

/* ---------- Baugruppe ---------- */
const gruppe = new THREE.Group();
gruppe.matrixAutoUpdate = false;
szene.add(gruppe);
let modell = null, drehung = new THREE.Matrix4(), netze = [], marken = [], linien = [], wahl = null;

const puffer = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer;

function baueModell(daten) {
  gruppe.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
  gruppe.clear();
  modell = daten;
  wahl = null;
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
  gruppe.matrix.makeTranslation(x - box.min.x, y - box.min.y, feld('hoehe') - box.min.z).multiply(drehung);
  gruppe.updateMatrixWorld(true);
  const passt = x >= 0 && y >= 0 && x + g.x <= mass.L && y + g.y <= mass.B;
  $('masse').textContent = `Größe in dieser Lage: ${zahl(g.x, 0)} × ${zahl(g.y, 0)} × ${zahl(g.z, 0)} mm. `
    + (passt ? 'Passt auf den Tisch.' : 'Ragt über den Tisch hinaus.');
  zeichne();
}

function setzeVorschlag() {
  const [a, b, c] = modell.lage;
  drehung = new THREE.Matrix4().set(...a, 0, ...b, 0, ...c, 0, 0, 0, 0, 1);
  const g = gedrehteBox().getSize(new THREE.Vector3());
  const mitte = (l, w) => Math.max(0, Math.round((l - w) / 2 / mass.r) * mass.r);
  $('lageX').value = mitte(mass.L, g.x);
  $('lageY').value = mitte(mass.B, g.y);
  lege();
}

function blick(art) {
  const box = new THREE.Box3().setFromObject(modell && art !== 'tisch' ? gruppe : tisch);
  const m = box.getCenter(new THREE.Vector3()), radius = box.getSize(new THREE.Vector3()).length() / 2;
  const winkel = Math.min(kamera.fov, 2 * Math.atan(Math.tan(kamera.fov * Math.PI / 360) * kamera.aspect) * 180 / Math.PI);
  const weit = Math.max(200, radius / Math.sin(winkel * Math.PI / 360) * 0.9);
  // "Oben" minimal gekippt, damit X am Bildschirm immer nach rechts zeigt
  const richtung = { oben: [0, -0.0005, 1], vorn: [0, -1, 0.02] }[art] ?? [-0.45, -1, 0.75];
  steuerung.target.copy(m);
  kamera.position.copy(m).addScaledVector(new THREE.Vector3(...richtung).normalize(), weit);
  steuerung.update();
  zeichne();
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
    } else eintrag('formteile', `t${t.nr}`, `${t.nr}  ${t.name}`, [], t.hinweise);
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
let druck = null;
renderer.domElement.addEventListener('pointerdown', (e) => { druck = [e.clientX, e.clientY]; });
renderer.domElement.addEventListener('pointerup', (e) => {
  if (!druck || Math.hypot(e.clientX - druck[0], e.clientY - druck[1]) > 4) return;
  ziele(e);
  const treffer = strahl.intersectObjects([...marken, ...netze])[0];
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
    lochMarke.position.set(x, y, 0.8);
    $('loch').textContent = `Loch ${lochName(i, j)}  (X ${x}, Y ${y} mm)`;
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
    status.textContent = f instanceof TypeError ? 'Das Programm antwortet nicht. Ist das Programmfenster noch offen?' : f.message;
  }
}
$('datei').onchange = (e) => { lade(e.target.files[0]); e.target.value = ''; };
addEventListener('dragover', (e) => { e.preventDefault(); $('ablage').classList.add('ziel'); });
addEventListener('dragleave', () => $('ablage').classList.remove('ziel'));
addEventListener('drop', (e) => { e.preventDefault(); $('ablage').classList.remove('ziel'); lade(e.dataTransfer.files[0]); });
for (const k of document.querySelectorAll('[data-dreh]')) k.onclick = () => {
  const achse = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] }[k.dataset.dreh];
  drehung.premultiply(new THREE.Matrix4().makeRotationAxis(new THREE.Vector3(...achse), Math.PI / 2));
  lege();
};
for (const k of document.querySelectorAll('[data-blick]')) k.onclick = () => blick(k.dataset.blick);
for (const id of ['lageX', 'lageY', 'hoehe']) $(id).oninput = lege;
for (const id of ['tischL', 'tischB', 'raster', 'bohrung', 'rand']) $(id).onchange = () => { baueTisch(); lege(); };
$('vorschlag').onclick = setzeVorschlag;

baueTisch();
requestAnimationFrame(() => blick('tisch'));
