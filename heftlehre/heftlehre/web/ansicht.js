import * as THREE from './lib/three.module.min.js';

/** Freie Mausansicht wie im CAD: gedreht und gezoomt wird um den Punkt unter dem Mauszeiger, ohne Anschlag oben oder unten. */
export class Ansicht {
  constructor(kamera, element, suche, zeichne) {
    Object.assign(this, { kamera, element, suche, zeichne, mitte: new THREE.Vector3(), griff: null });
    element.addEventListener('contextmenu', (e) => e.preventDefault());
    element.addEventListener('pointerdown', (e) => {
      if (e.button > 2) return;
      e.preventDefault();
      element.setPointerCapture(e.pointerId);
      const punkt = suche(e) ?? this.aufTiefe(e);
      this.griff = { x: e.clientX, y: e.clientY, punkt, schieben: e.button === 2 || e.shiftKey || (e.button === 1 && e.ctrlKey) };
    });
    element.addEventListener('pointermove', (e) => {
      if (!this.griff) return;
      const dx = e.clientX - this.griff.x, dy = e.clientY - this.griff.y;
      Object.assign(this.griff, { x: e.clientX, y: e.clientY });
      if (this.griff.schieben) this.schiebe(dx, dy);
      else this.drehe(dx, dy);
    });
    for (const art of ['pointerup', 'pointercancel', 'lostpointercapture']) element.addEventListener(art, () => { this.griff = null; });
    element.addEventListener('wheel', (e) => {
      e.preventDefault();
      const pixel = e.deltaY * [1, 33, 400][e.deltaMode];
      this.zoome(Math.exp(Math.max(-0.6, Math.min(0.6, pixel * (e.ctrlKey ? 0.01 : 0.0015)))), suche(e) ?? this.aufTiefe(e));
    }, { passive: false });
    element.addEventListener('dblclick', (e) => {
      const punkt = suche(e);
      if (!punkt) return;
      const vor = kamera.getWorldDirection(new THREE.Vector3());
      kamera.position.copy(punkt).addScaledVector(vor, -Math.min(600, kamera.position.distanceTo(punkt)));
      this.mitte.copy(punkt);
      zeichne();
    });
  }

  /** Punkt unter dem Zeiger in der Tiefe der Ansichtsmitte, wenn dort kein Teil liegt */
  aufTiefe(e) {
    const r = this.element.getBoundingClientRect(), k = this.kamera;
    const strahl = new THREE.Vector3((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2, 0.5).unproject(k).sub(k.position).normalize();
    const vor = k.getWorldDirection(new THREE.Vector3());
    return k.position.clone().addScaledVector(strahl, this.tiefe(this.mitte) / strahl.dot(vor));
  }

  tiefe(p) {
    return Math.max(50, p.clone().sub(this.kamera.position).dot(this.kamera.getWorldDirection(new THREE.Vector3())));
  }

  drehe(dx, dy) {
    const k = this.kamera, p = this.griff?.punkt ?? this.mitte, w = Math.PI / Math.max(300, this.element.clientHeight);
    const rechts = new THREE.Vector3(1, 0, 0).applyQuaternion(k.quaternion);
    // Steht die Ansicht auf dem Kopf, bleibt "nach rechts ziehen" trotzdem "nach rechts drehen"
    const kopf = new THREE.Vector3(0, 1, 0).applyQuaternion(k.quaternion).z < 0 ? -1 : 1;
    const q = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), -dx * w * kopf)
      .multiply(new THREE.Quaternion().setFromAxisAngle(rechts, -dy * w));
    k.position.sub(p).applyQuaternion(q).add(p);
    this.mitte.sub(p).applyQuaternion(q).add(p);
    k.quaternion.premultiply(q).normalize();
    this.zeichne();
  }

  schiebe(dx, dy) {
    const k = this.kamera, weit = 2 * this.tiefe(this.griff.punkt) * Math.tan(k.fov * Math.PI / 360) / this.element.clientHeight;
    const v = new THREE.Vector3(-dx * weit, dy * weit, 0).applyQuaternion(k.quaternion);
    k.position.add(v);
    this.mitte.add(v);
    this.zeichne();
  }

  zoome(faktor, punkt) {
    const weit = this.kamera.position.distanceTo(punkt), neu = Math.min(20000, Math.max(40, weit * faktor)) / weit;
    this.kamera.position.sub(punkt).multiplyScalar(neu).add(punkt);
    this.mitte.sub(punkt).multiplyScalar(neu).add(punkt);
    this.zeichne();
  }

  /** Aus einer Richtung auf einen Punkt schauen */
  schaue(mitte, richtung, weit) {
    this.mitte.copy(mitte);
    this.kamera.position.copy(mitte).addScaledVector(richtung.clone().normalize(), weit);
    this.kamera.lookAt(mitte);
    this.zeichne();
  }
}
