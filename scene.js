/* FocusMate presence scenes — the world as the sensor perceives it.
   Three scenarios, three physically distinct perceptual stages:
   - desk:  forward horizontal beam, seated figure at a workstation
   - night: bed-mounted node, lying figure whose torso morphs upright
            with the measured backrest angle; restlessness is turbulence
   - room:  doorway lintel beam, standing figure that physically walks
            through the door on crossing events, direction by count
   Shared machinery: volumetric beam, pulse wavefronts, reflection splat,
   gaussian-splat particle figures, critically damped springs, bloom. */

import * as THREE from "three";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";

/* critically damped spring — the motion quality backbone */
class Spring {
  constructor(value, stiffness = 6.0) {
    this.x = value; this.v = 0; this.target = value; this.k = stiffness;
  }
  step(dt) {
    const omega = Math.PI * this.k;
    const a = -omega * omega * (this.x - this.target) - 2 * omega * this.v;
    this.v += a * dt;
    this.x += this.v * dt;
    if (Math.abs(this.x - this.target) < 1e-5 && Math.abs(this.v) < 1e-5) { this.x = this.target; this.v = 0; }
    return this.x;
  }
}

function hexColor(hex) { return new THREE.Color(hex); }
const V3 = (x, y, z) => new THREE.Vector3(x, y, z);

/* ---------------- anatomy samplers ---------------- */
const rnd = Math.random;
function sphereP(cx, cy, cz, r) {
  return () => {
    const th = rnd() * Math.PI * 2, ph = Math.acos(2 * rnd() - 1);
    return { x: cx + r * Math.sin(ph) * Math.cos(th), y: cy + r * Math.cos(ph), z: cz + r * Math.sin(ph) * Math.sin(th) };
  };
}
function capsuleY(cx, cy0, cy1, cz, r0, r1, zSquash = 0.72) {
  return () => {
    const t = rnd();
    const y = cy0 + (cy1 - cy0) * t;
    const r = r0 + (r1 - r0) * t;
    const th = rnd() * Math.PI * 2;
    const rr = r * Math.sqrt(rnd());
    return { x: cx + rr * Math.cos(th), y, z: cz + rr * Math.sin(th) * zSquash };
  };
}
function limbP(x0, y0, z0, x1, y1, z1, r) {
  return () => {
    const t = rnd();
    const th = rnd() * Math.PI * 2;
    const rr = r * Math.sqrt(rnd());
    return {
      x: x0 + (x1 - x0) * t + rr * Math.cos(th),
      y: y0 + (y1 - y0) * t + rr * Math.sin(th) * 0.5,
      z: z0 + (z1 - z0) * t + rr * Math.sin(th) * 0.5,
    };
  };
}
/* capsule along x axis — for lying figures */
function capsuleX(x0, x1, cy, cz, r0, r1, ySquash = 0.72) {
  return () => {
    const t = rnd();
    const x = x0 + (x1 - x0) * t;
    const r = r0 + (r1 - r0) * t;
    const th = rnd() * Math.PI * 2;
    const rr = r * Math.sqrt(rnd());
    return { x, y: cy + rr * Math.sin(th) * ySquash, z: cz + rr * Math.cos(th) };
  };
}

/* seated at a desk, facing -z (toward the sensor) */
function seatedPose() {
  return [
    { count: 620, zone: 0, sample: sphereP(0, 1.16, -0.02, 0.105) },
    { count: 160, zone: 0, sample: capsuleY(0, 1.0, 1.08, 0, 0.045, 0.04) },
    { count: 1500, zone: 1, sample: capsuleY(0, 0.52, 1.0, 0, 0.15, 0.12) },
    { count: 260, zone: 2, sample: limbP(-0.14, 0.98, 0, -0.2, 0.74, -0.06, 0.045) },
    { count: 260, zone: 2, sample: limbP(0.14, 0.98, 0, 0.2, 0.74, -0.06, 0.045) },
    { count: 260, zone: 3, sample: limbP(-0.2, 0.74, -0.06, -0.16, 0.72, -0.34, 0.038) },
    { count: 260, zone: 3, sample: limbP(0.2, 0.74, -0.06, 0.16, 0.72, -0.34, 0.038) },
    { count: 420, zone: 2, sample: limbP(-0.09, 0.48, 0.02, -0.1, 0.46, -0.34, 0.062) },
    { count: 420, zone: 2, sample: limbP(0.09, 0.48, 0.02, 0.1, 0.46, -0.34, 0.062) },
    { count: 340, zone: 2, sample: limbP(-0.1, 0.46, -0.34, -0.1, 0.08, -0.3, 0.045) },
    { count: 340, zone: 2, sample: limbP(0.1, 0.46, -0.34, 0.1, 0.08, -0.3, 0.045) },
  ];
}

/* lying in bed along +x, head toward -x pillow; mattress top ~y0.55 */
function lyingPose() {
  return [
    { count: 560, zone: 0, sample: sphereP(-0.62, 0.68, 0, 0.105) },
    { count: 120, zone: 0, sample: capsuleX(-0.52, -0.44, 0.64, 0, 0.045, 0.045) },
    { count: 1500, zone: 1, sample: capsuleX(-0.44, 0.28, 0.64, 0, 0.14, 0.12) },
    { count: 260, zone: 2, sample: limbP(-0.38, 0.66, -0.13, 0.1, 0.6, -0.2, 0.042) },
    { count: 260, zone: 2, sample: limbP(-0.38, 0.66, 0.13, 0.1, 0.6, 0.2, 0.042) },
    { count: 420, zone: 2, sample: limbP(0.26, 0.62, -0.07, 0.62, 0.58, -0.08, 0.06) },
    { count: 420, zone: 2, sample: limbP(0.26, 0.62, 0.07, 0.62, 0.58, 0.08, 0.06) },
    { count: 340, zone: 2, sample: limbP(0.62, 0.58, -0.08, 0.98, 0.55, -0.09, 0.045) },
    { count: 340, zone: 2, sample: limbP(0.62, 0.58, 0.08, 0.98, 0.55, 0.09, 0.045) },
  ];
}

/* sit-up in bed: legs stay extended, torso upright about the hips */
function situpPose() {
  return [
    { count: 560, zone: 0, sample: sphereP(0.16, 1.02, 0, 0.105) },
    { count: 120, zone: 0, sample: capsuleY(0.16, 0.78, 0.92, 0, 0.045, 0.04) },
    { count: 1500, zone: 1, sample: capsuleY(0.16, 0.6, 0.78, 0, 0.13, 0.115) },
    { count: 260, zone: 2, sample: limbP(0.1, 0.74, -0.12, 0.3, 0.6, -0.14, 0.042) },
    { count: 260, zone: 2, sample: limbP(0.1, 0.74, 0.12, 0.3, 0.6, 0.14, 0.042) },
    { count: 420, zone: 2, sample: limbP(0.26, 0.62, -0.07, 0.62, 0.58, -0.08, 0.06) },
    { count: 420, zone: 2, sample: limbP(0.26, 0.62, 0.07, 0.62, 0.58, 0.08, 0.06) },
    { count: 340, zone: 2, sample: limbP(0.62, 0.58, -0.08, 0.98, 0.55, -0.09, 0.045) },
    { count: 340, zone: 2, sample: limbP(0.62, 0.58, 0.08, 0.98, 0.55, 0.09, 0.045) },
  ];
}

/* standing, facing +x (walk direction reads along z) */
function standingPose() {
  return [
    { count: 600, zone: 0, sample: sphereP(0, 1.62, 0, 0.105) },
    { count: 140, zone: 0, sample: capsuleY(0, 1.42, 1.52, 0, 0.045, 0.04) },
    { count: 1560, zone: 1, sample: capsuleY(0, 0.95, 1.42, 0, 0.14, 0.115) },
    { count: 260, zone: 2, sample: limbP(-0.15, 1.38, 0, -0.19, 1.0, 0.01, 0.042) },
    { count: 260, zone: 2, sample: limbP(0.15, 1.38, 0, 0.19, 1.0, 0.01, 0.042) },
    { count: 400, zone: 2, sample: limbP(-0.08, 0.95, 0, -0.09, 0.5, 0.01, 0.055) },
    { count: 400, zone: 2, sample: limbP(0.08, 0.95, 0, 0.09, 0.5, 0.01, 0.055) },
    { count: 330, zone: 2, sample: limbP(-0.09, 0.5, 0.01, -0.1, 0.02, 0.03, 0.042) },
    { count: 330, zone: 2, sample: limbP(0.09, 0.5, 0.01, 0.1, 0.02, 0.03, 0.042) },
  ];
}

/* ---------------- particle figure ---------------- */
class ParticleFigure {
  constructor(scene, poseA, poseB, count = 4600) {
    this.count = count;
    const pos = new Float32Array(count * 3);
    const posB = new Float32Array(count * 3);
    const scatter = new Float32Array(count * 3);
    const seed = new Float32Array(count * 4);
    const zone = new Float32Array(count);

    const fill = (target, parts) => {
      let idx = 0;
      for (const part of parts) {
        for (let i = 0; i < part.count && idx < count; i++, idx++) {
          const p = part.sample();
          target[idx * 3] = p.x; target[idx * 3 + 1] = p.y; target[idx * 3 + 2] = p.z;
        }
      }
      while (idx < count) {
        const p = parts[2].sample();
        target[idx * 3] = p.x; target[idx * 3 + 1] = p.y; target[idx * 3 + 2] = p.z;
        idx++;
      }
    };
    fill(pos, poseA);
    fill(posB, poseB || poseA);

    let jdx = 0;
    for (const part of poseA) {
      for (let i = 0; i < part.count && jdx < count; i++, jdx++) {
        const th = rnd() * Math.PI * 2, ph = Math.acos(2 * rnd() - 1);
        const rr = 0.6 + rnd() * 1.2;
        scatter[jdx * 3] = Math.sin(ph) * Math.cos(th) * rr;
        scatter[jdx * 3 + 1] = Math.cos(ph) * rr * 0.7;
        scatter[jdx * 3 + 2] = Math.sin(ph) * Math.sin(th) * rr;
        seed[jdx * 4] = rnd() * 6.28;
        seed[jdx * 4 + 1] = 0.5 + rnd();
        seed[jdx * 4 + 2] = rnd();
        seed[jdx * 4 + 3] = rnd();
        zone[jdx] = part.zone;
      }
    }
    while (jdx < count) { seed[jdx * 4 + 2] = rnd(); jdx++; }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("aPositionB", new THREE.BufferAttribute(posB, 3));
    geo.setAttribute("aScatter", new THREE.BufferAttribute(scatter, 3));
    geo.setAttribute("aSeed", new THREE.BufferAttribute(seed, 4));
    geo.setAttribute("aZone", new THREE.BufferAttribute(zone, 1));

    this.uniforms = {
      uTime: { value: 0 },
      uCoherence: { value: 0 },
      uMicro: { value: 0 },
      uColor: { value: new THREE.Color("#77dfc0") },
      uConfidence: { value: 0.5 },
      uMorph: { value: 0 },
      uLean: { value: 0 },
      uHands: { value: 1 },
      uPixelRatio: { value: Math.min(window.devicePixelRatio || 1, 2) },
    };
    const mat = new THREE.ShaderMaterial({
      uniforms: this.uniforms,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      vertexShader: /* glsl */`
        attribute vec3 aPositionB;
        attribute vec3 aScatter;
        attribute vec4 aSeed;
        attribute float aZone;
        uniform float uTime;
        uniform float uCoherence;
        uniform float uMicro;
        uniform float uConfidence;
        uniform float uMorph;
        uniform float uLean;
        uniform float uHands;
        uniform float uPixelRatio;
        varying float vAlpha;
        varying float vMix;
        void main() {
          float t = uTime * (0.6 + aSeed.y * 0.8);
          vec3 jitter = vec3(
            sin(t * 2.1 + aSeed.x * 7.0 + position.y * 9.0),
            sin(t * 1.7 + aSeed.x * 5.0 + position.z * 8.0),
            sin(t * 2.6 + aSeed.x * 9.0 + position.x * 7.0)
          ) * (0.0015 + uMicro * 0.012);
          float breath = sin(uTime * 1.9 + aSeed.x) * 0.5 + 0.5;
          vec3 breathOff = vec3(0.0, 0.0, 1.0) * breath * 0.006 * step(0.5, aZone) * (1.0 - step(1.5, aZone));
          vec3 drift = vec3(
            sin(t * 0.9 + aSeed.x * 3.0),
            sin(t * 0.7 + aSeed.x * 4.0 + 1.7),
            sin(t * 0.8 + aSeed.x * 5.0 + 3.1)
          ) * 0.14;
          float coh = uCoherence;
          // pose morph: home position interpolates lying<->situp etc.
          vec3 home = mix(position, aPositionB, uMorph);
          // postural lean articulation: upper body rotates about the hip pivot.
          // positive uLean flexes the spine forward (toward -z in pose space).
          // masked to particles above the hip line so legs stay anchored.
          float leanMask = smoothstep(0.5, 0.58, home.y);
          vec3 hp = home - vec3(0.0, 0.52, 0.02);
          float lc = cos(uLean), ls = sin(uLean);
          vec3 leaned = vec3(hp.x, lc * hp.y + ls * hp.z, -ls * hp.y + lc * hp.z) + vec3(0.0, 0.52, 0.02);
          home = mix(home, leaned, leanMask);
          // forearm articulation: uHands=1 hands forward on the keyboard,
          // uHands=0 hands dropped back toward the lap. zone-3 particles
          // rotate about their elbow pivot (mirrored left/right).
          float armMask = step(2.5, aZone) * step(aZone, 3.5);
          float drop = -(1.0 - uHands) * 1.35;
          vec3 ep = vec3(sign(home.x) * 0.2, 0.74, -0.06);
          vec3 ap = home - ep;
          float ac = cos(drop), as_ = sin(drop);
          vec3 armed = vec3(ap.x, ac * ap.y - as_ * ap.z, as_ * ap.y + ac * ap.z) + ep;
          home = mix(home, armed, armMask);
          // morph transit swirl: mid-morph particles swing outward a little
          float transit = sin(uMorph * 3.14159) * 0.05;
          vec3 scattered = home + aScatter + drift;
          vec3 formed = home + jitter + breathOff * (0.4 + uMicro * 2.0) + aScatter * transit;
          vec3 p = mix(scattered, formed, coh);
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_Position = projectionMatrix * mv;
          float dist = -mv.z;
          gl_PointSize = (2.6 + aSeed.z * 2.4) * uPixelRatio * (1.6 / max(dist, 0.4));
          float flick = step(aSeed.w, uConfidence * 0.95 + 0.05);
          vAlpha = flick * mix(0.25, 1.0, coh);
          vMix = aSeed.z;
        }`,
      fragmentShader: /* glsl */`
        uniform vec3 uColor;
        varying float vAlpha;
        varying float vMix;
        void main() {
          vec2 uv = gl_PointCoord * 2.0 - 1.0;
          float r2 = dot(uv, uv);
          if (r2 > 1.0) discard;
          float g = exp(-r2 * 3.4);
          vec3 col = mix(uColor, uColor * 1.35 + vec3(0.08), vMix * 0.5);
          gl_FragColor = vec4(col, g * vAlpha * 0.85);
        }`,
    });
    this.points = new THREE.Points(geo, mat);
    this.points.frustumCulled = false;
    scene.add(this.points);
  }
  dispose(scene) {
    scene.remove(this.points);
    this.points.geometry.dispose();
    this.points.material.dispose();
  }
}

/* ---------------- beam rig: cone + pulses + reflection splat ---------------- */
class BeamRig {
  constructor(world, opts) {
    this.world = world;
    this.origin = opts.origin.clone();
    this.dir = opts.dir.clone().normalize();
    this.len = opts.len || 3.6;
    this.halfAngle = opts.halfAngle || 0.125;
    this.pulses = [];
    this.pulseTimer = 0;
    this.ripples = [];
    this.group = new THREE.Group();

    const len = this.len;
    const rEnd = Math.tan(this.halfAngle) * len;
    const geo = new THREE.CylinderGeometry(0.02, rEnd, len, 48, 24, true);
    geo.translate(0, -len / 2, 0);
    geo.rotateX(-Math.PI / 2);

    this.uniforms = {
      uTime: { value: 0 },
      uColor: { value: new THREE.Color("#77dfc0") },
      uIntensity: { value: 1.0 },
      uReflectZ: { value: 2.2 },
      uLen: { value: len },
    };
    const mat = new THREE.ShaderMaterial({
      uniforms: this.uniforms,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      vertexShader: /* glsl */`
        varying vec3 vNormal;
        varying vec3 vViewDir;
        varying float vZ;
        void main() {
          vZ = position.z;
          vec4 mv = modelViewMatrix * vec4(position, 1.0);
          vNormal = normalMatrix * normal;
          vViewDir = -mv.xyz;
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: /* glsl */`
        uniform float uTime;
        uniform vec3 uColor;
        uniform float uIntensity;
        uniform float uReflectZ;
        varying vec3 vNormal;
        varying vec3 vViewDir;
        varying float vZ;
        void main() {
          vec3 N = normalize(vNormal);
          vec3 V = normalize(vViewDir);
          float limb = pow(1.0 - abs(dot(N, V)), 1.6);
          float axial = exp(-vZ * 1.15);
          float wave = 0.5 + 0.5 * sin(vZ * 14.0 - uTime * 6.5);
          wave = pow(wave, 4.0) * 0.1;
          float refl = exp(-pow((vZ - uReflectZ) * 3.2, 2.0)) * 0.35;
          // the wave does not continue past the surface that produced the
          // echo: energy beyond the reflection depth is absorbed/scattered.
          float beyond = 1.0 - smoothstep(uReflectZ + 0.02, uReflectZ + 0.42, vZ);
          float a = (limb * (axial * 0.7 + refl) + wave * axial) * uIntensity * beyond;
          gl_FragColor = vec4(uColor, a * 0.62);
        }`,
    });
    this.cone = new THREE.Mesh(geo, mat);
    this.pivot = new THREE.Group();
    this.pivot.add(this.cone);
    this.pivot.position.copy(this.origin);
    this.baseQuat = new THREE.Quaternion().setFromUnitVectors(V3(0, 0, 1), this.dir);
    this.pivot.quaternion.copy(this.baseQuat);
    this.group.add(this.pivot);

    // aperture ring
    this.apertureMat = new THREE.MeshBasicMaterial({ color: 0x77dfc0, transparent: true, opacity: 0.9, side: THREE.DoubleSide });
    this.aperture = new THREE.Mesh(new THREE.RingGeometry(0.014, 0.026, 32), this.apertureMat);
    this.aperture.position.copy(this.origin).addScaledVector(this.dir, 0.018);
    this.aperture.lookAt(this.aperture.position.clone().add(this.dir));
    this.group.add(this.aperture);

    // sensor node
    this.nodeMesh = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.05, 0.03), new THREE.MeshBasicMaterial({ color: 0x111827 }));
    this.nodeMesh.position.copy(this.origin);
    this.nodeMesh.quaternion.copy(this.baseQuat);
    this.group.add(this.nodeMesh);

    // reflection disc
    this.discUniforms = {
      uColor: { value: new THREE.Color("#77dfc0") },
      uIntensity: { value: 1.0 },
      uRipple: { value: 0 },
      uTime: { value: 0 },
    };
    const discMat = new THREE.ShaderMaterial({
      uniforms: this.discUniforms,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      vertexShader: /* glsl */`
        varying vec2 vUv;
        void main() {
          vUv = uv * 2.0 - 1.0;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }`,
      fragmentShader: /* glsl */`
        uniform vec3 uColor;
        uniform float uIntensity;
        uniform float uRipple;
        uniform float uTime;
        varying vec2 vUv;
        void main() {
          float r = length(vUv);
          if (r > 1.0) discard;
          float core = exp(-r * r * 7.0) * 0.5;
          float rp = uRipple;
          float ring = exp(-pow((r - rp) * 9.0, 2.0)) * (1.0 - rp) * step(0.001, rp);
          float edge = exp(-pow((r - 0.85) * 6.0, 2.0)) * (0.25 + 0.1 * sin(uTime * 2.6));
          float a = (core + ring * 0.9 + edge) * uIntensity;
          gl_FragColor = vec4(uColor, a);
        }`,
    });
    this.disc = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), discMat);
    this.disc.position.copy(this.origin).addScaledVector(this.dir, 2.2);
    this.disc.lookAt(this.origin);
    this.group.add(this.disc);

    this.ringGeo = new THREE.RingGeometry(0.965, 1.0, 48);
    world.add(this.group);
  }

  spawnPulse(accent) {
    const mesh = new THREE.Mesh(this.ringGeo, new THREE.MeshBasicMaterial({
      color: accent.clone(), transparent: true, opacity: 0.6,
      blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide,
    }));
    mesh.position.copy(this.origin);
    mesh.quaternion.copy(this.pivot.quaternion);
    this.world.add(mesh);
    this.pulses.push({ mesh, z: 0.03, hit: false });
  }

  dispose() {
    this.world.remove(this.group);
    for (const p of this.pulses) { this.world.remove(p.mesh); p.mesh.material.dispose(); }
  }
}

/* ---------------- stage builders ---------------- */
function wireBox(w, h, d, mat) {
  return new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(w, h, d)), mat);
}

function buildDeskStage(scene3) {
  const world = new THREE.Group();
  world.rotation.y = -Math.PI / 2;
  scene3.scene.add(world);

  const lineMat = new THREE.LineBasicMaterial({ color: 0x3a5174, transparent: true, opacity: 0.62 });
  const chairMat = new THREE.LineBasicMaterial({ color: 0x35486a, transparent: true, opacity: 0.55 });
  const g = new THREE.Group();

  const desk = wireBox(1.35, 0.035, 0.72, lineMat);
  desk.position.set(0, 0.74, 0.36);
  g.add(desk);
  for (const sx of [-0.6, 0.6]) {
    for (const sz of [0.08, 0.64]) {
      const leg = wireBox(0.035, 0.74, 0.035, lineMat);
      leg.position.set(sx, 0.37, sz);
      g.add(leg);
    }
  }
  const seat = wireBox(0.46, 0.03, 0.44, chairMat);
  seat.position.set(0, 0.46, 1.16);
  g.add(seat);
  const back = wireBox(0.44, 0.52, 0.03, chairMat);
  back.position.set(0, 0.78, 1.38);
  g.add(back);
  world.add(g);

  // rear-mount deployment as physically installed: the node sits on the
  // desk's rear-left corner (desk top y=0.74, rear edge z~0.7) and fires
  // back-and-up toward the occupant's left back — ~40cm free path, matching
  // the real measured geometry. lean articulation reads naturally along z.
  // desktop placement as physically installed: the board lies flat on the
  // desk at the left of the keyboard, transducers facing up. The beam rises
  // vertically with a slight tilt toward the occupant; typing hands cross it
  // at ~20cm, the resting torso echoes at ~40cm.
  const beam = new BeamRig(world, { origin: V3(-0.35, 0.77, 0.78), dir: V3(0.06, 1, 0.34), len: 2.6, halfAngle: 0.1 });
  const figure = new ParticleFigure(world, seatedPose());
  figure.points.position.set(0, 0, 1.16);

  return {
    world, beam, figure,
    camBase: V3(0.62, 1.62, 3.1),
    camTarget: V3(-0.72, 0.78, 0),
    update() {},
  };
}

function buildNightStage(scene3) {
  const world = new THREE.Group();
  world.rotation.y = -Math.PI / 2;
  scene3.scene.add(world);

  const bedMat = new THREE.LineBasicMaterial({ color: 0x3a4a74, transparent: true, opacity: 0.6 });
  const g = new THREE.Group();
  // bed frame along x: headboard at x=-0.95, mattress x -0.85..+1.15, z ±0.55
  const mattress = wireBox(2.0, 0.14, 1.1, bedMat);
  mattress.position.set(0.15, 0.48, 0);
  g.add(mattress);
  const headboard = wireBox(0.06, 0.85, 1.1, bedMat);
  headboard.position.set(-0.95, 0.72, 0);
  g.add(headboard);
  for (const sx of [-0.8, 1.05]) {
    for (const sz of [-0.48, 0.48]) {
      const leg = wireBox(0.05, 0.41, 0.05, bedMat);
      leg.position.set(sx, 0.2, sz);
      g.add(leg);
    }
  }
  // pillow
  const pillow = wireBox(0.34, 0.07, 0.5, bedMat);
  pillow.position.set(-0.62, 0.585, 0);
  g.add(pillow);
  world.add(g);

  // sensor node on the headboard, beam angled down across the torso zone
  const beam = new BeamRig(world, { origin: V3(-0.9, 1.14, 0), dir: V3(0.55, -0.62, 0.12), len: 2.6, halfAngle: 0.15 });
  // figure lies with the same x orientation; morph pair lying<->situp
  const figure = new ParticleFigure(world, lyingPose(), situpPose());

  return {
    world, beam, figure,
    camBase: V3(0.62, 1.55, 2.6),
    camTarget: V3(-0.35, 0.55, 0),
    update() {},
  };
}

function buildRoomStage(scene3) {
  const world = new THREE.Group();
  world.rotation.y = -Math.PI / 2;
  scene3.scene.add(world);

  const frameMat = new THREE.LineBasicMaterial({ color: 0x4a5174, transparent: true, opacity: 0.62 });
  const g = new THREE.Group();
  // doorway in the z=0 plane, opening along z axis walk path
  const postL = wireBox(0.07, 2.1, 0.07, frameMat);
  postL.position.set(-0.55, 1.05, 0);
  g.add(postL);
  const postR = wireBox(0.07, 2.1, 0.07, frameMat);
  postR.position.set(0.55, 1.05, 0);
  g.add(postR);
  const lintel = wireBox(1.17, 0.09, 0.09, frameMat);
  lintel.position.set(0, 2.12, 0);
  g.add(lintel);
  // threshold strip
  const sill = wireBox(1.1, 0.015, 0.3, frameMat);
  sill.position.set(0, 0.008, 0);
  g.add(sill);
  world.add(g);

  // sensor on the lintel, beam pointing down into the doorway curtain
  const beam = new BeamRig(world, { origin: V3(0, 2.07, 0), dir: V3(0.1, -1, 0.06), len: 2.2, halfAngle: 0.16 });
  const figure = new ParticleFigure(world, standingPose());
  figure.points.position.set(0, 0, -2.2);

  return {
    world, beam, figure,
    camBase: V3(0.85, 1.35, 2.85),
    camTarget: V3(-0.3, 0.95, 0),
    walk: { active: false, dir: 1, t: 0 },
    update() {},
  };
}

/* ---------------- the orchestrator ---------------- */
export class PresenceScene {
  constructor(canvas) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x04060a);
    this.scene.fog = new THREE.FogExp2(0x04060a, 0.055);

    this.camera = new THREE.PerspectiveCamera(42, 1, 0.05, 60);
    this.camBase = V3(-0.72, 1.82, 3.45);
    this.camTarget = V3(-0.78, 0.52, 0.02);
    this.camBaseCur = this.camBase.clone();
    this.camTargetCur = this.camTarget.clone();
    this.camera.position.copy(this.camBase);
    this.camera.lookAt(this.camTarget);

    this.composer = new EffectComposer(this.renderer);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(1280, 720), 0.7, 0.55, 0.18);
    this.composer.addPass(this.bloom);

    this.palettes = {
      present:      { accent: hexColor("#77dfc0"), fog: hexColor("#04090c"), bloom: 0.8 },
      active_focus: { accent: hexColor("#6fd3e8"), fog: hexColor("#04090c"), bloom: 0.85 },
      away:         { accent: hexColor("#5d7ea8"), fog: hexColor("#04060c"), bloom: 0.65 },
      too_close:    { accent: hexColor("#ffb35c"), fog: hexColor("#0c0805"), bloom: 0.9 },
      sedentary:    { accent: hexColor("#b08cff"), fog: hexColor("#080510"), bloom: 0.9 },
      uncertain:    { accent: hexColor("#8d99ae"), fog: hexColor("#05060a"), bloom: 0.6 },
      mount_check:  { accent: hexColor("#ff6b6b"), fog: hexColor("#0d0505"), bloom: 0.9 },
      unknown:      { accent: hexColor("#8d99ae"), fog: hexColor("#04060a"), bloom: 0.6 },
      /* nightguard */
      empty_bed:          { accent: hexColor("#4a5d8a"), fog: hexColor("#04050c"), bloom: 0.6 },
      occupied_quiet:     { accent: hexColor("#8f7cff"), fog: hexColor("#060512"), bloom: 0.8 },
      occupied_moving:    { accent: hexColor("#a88fff"), fog: hexColor("#070613"), bloom: 0.85 },
      occupied_transition:{ accent: hexColor("#c09aff"), fog: hexColor("#080614"), bloom: 0.9 },
      sit_up:             { accent: hexColor("#ff9d6b"), fog: hexColor("#0d0705"), bloom: 0.95 },
      out_of_bed:         { accent: hexColor("#5d7ea8"), fog: hexColor("#04060c"), bloom: 0.65 },
      /* roompulse */
      vacant_grace:    { accent: hexColor("#8a7a5d"), fog: hexColor("#070605"), bloom: 0.6 },
      vacant_setback:  { accent: hexColor("#5d6e8a"), fog: hexColor("#040508"), bloom: 0.55 },
      crossing:        { accent: hexColor("#ffd35c"), fog: hexColor("#0c0905"), bloom: 1.0 },
      occupied:        { accent: hexColor("#ffb35c"), fog: hexColor("#0a0705"), bloom: 0.85 },
    };
    this.accent = hexColor("#77dfc0").clone();
    this.accentTarget = hexColor("#77dfc0").clone();
    this.fogTarget = hexColor("#04060a").clone();
    this.bloomTarget = 0.8;

    this.distanceSpring = new Spring(2.2, 5.0);
    this.microSpring = new Spring(0.0, 4.0);
    this.coherenceSpring = new Spring(0.0, 1.6);
    this.confidenceSpring = new Spring(0.5, 3.0);
    this.tiltSpring = new Spring(0.0, 4.0);
    this.leanSpring = new Spring(0, 2.2);
    this.handsSpring = new Spring(1, 2.8);
    this.morphSpring = new Spring(0.0, 2.2);
    this.figXSpring = new Spring(0, 1.8);
    this.figZSpring = new Spring(-2.2, 1.4);
    this.validFlash = 0;

    this.time = 0;
    this.mouse = new THREE.Vector2(0, 0);
    this.data = {};
    this.walk = null;
    this.lastEnter = 0;
    this.lastExit = 0;

    this.scenarioId = null;
    this.stage = null;
    this.setScenario("desk");

    window.addEventListener("pointermove", (e) => {
      this.mouse.set((e.clientX / window.innerWidth) * 2 - 1, (e.clientY / window.innerHeight) * 2 - 1);
    });
    window.addEventListener("resize", () => this.resize());
    this.resize();
  }

  setScenario(id) {
    const key = id === "nightguard_backrest" || id === "night" ? "night" : id === "roompulse_doorway" || id === "room" ? "room" : "desk";
    if (this.scenarioId === key) return;
    if (this.stage) {
      this.stage.beam.dispose();
      this.stage.figure.dispose(this.stage.world);
      this.scene.remove(this.stage.world);
      this.stage = null;
    }
    this.scenarioId = key;
    if (key === "night") this.stage = buildNightStage(this);
    else if (key === "room") this.stage = buildRoomStage(this);
    else this.stage = buildDeskStage(this);
    // reset figure motion springs per stage
    if (key === "room") { this.figZSpring.x = -2.2; this.figZSpring.target = -2.2; this.figZSpring.v = 0; }
    this.camBase = this.stage.camBase;
    this.camTarget = this.stage.camTarget;
    this.lastEnter = 0; this.lastExit = 0; this.walk = null;
  }

  setState(stateKey) {
    const pal = this.palettes[stateKey] || this.palettes.unknown;
    this.accentTarget.copy(pal.accent);
    this.fogTarget.copy(pal.fog);
    this.bloomTarget = pal.bloom;
  }

  update_data(d) {
    this.data = d;
    if (d.distanceM !== null && d.distanceM !== undefined) this.distanceSpring.target = THREE.MathUtils.clamp(d.distanceM, 0.15, 3.6);
    else if (this.stage) this.distanceSpring.target = this.stage.beam.len * 0.98;
    if (d.microStd !== null && d.microStd !== undefined) this.microSpring.target = THREE.MathUtils.clamp(d.microStd / 1.6, 0, 1);
    if (d.coherence !== undefined) this.coherenceSpring.target = d.coherence;
    if (d.confidence !== undefined) this.confidenceSpring.target = d.confidence;
    if (d.state) this.setState(d.state);
    if (d.mountDeltaDeg !== null && d.mountDeltaDeg !== undefined) this.tiltSpring.target = THREE.MathUtils.clamp(d.mountDeltaDeg / 45, -1, 1);
    if (d.innovationSpike) this.triggerShock();

    if (this.scenarioId === "desk") {
      // postural mirror: sustained positive deviation from the personal
      // seated baseline flexes the spine forward. null/uncalibrated -> upright.
      const dev = d.postureDeviationCm;
      this.leanSpring.target = dev === null || dev === undefined ? 0 : THREE.MathUtils.clamp(-dev / 26, -0.18, 1) * 0.62;
      // typing-hands mirror: at/under the baseline the hands are on the
      // keyboard; a positive deviation means hands lifted away. uncalibrated
      // stays mid-pose.
      const dh = new URLSearchParams(location.search).get("hands");
      this.handsSpring.target = dh !== null ? Number(dh) : (dev === null || dev === undefined ? 0.65 : 1 - THREE.MathUtils.smoothstep(dev, 1.5, 10));
    }
    if (this.scenarioId === "night") {
      // torso morph: sit_up state raises the figure; backrest angle adds detail
      const situp = d.state === "sit_up" ? 1 : 0;
      const angle = Math.min(1, (d.backrestAngle || 0) / 55);
      this.morphSpring.target = Math.max(situp, angle * 0.6);
    }
    if (this.scenarioId === "room") {
      // count increments trigger walk-throughs
      const enter = d.enterCount || 0, exit = d.exitCount || 0;
      if (enter > this.lastEnter) { this.walk = { dir: 1, t: 0 }; }
      if (exit > this.lastExit) { this.walk = { dir: -1, t: 0 }; }
      this.lastEnter = Math.max(this.lastEnter, enter);
      this.lastExit = Math.max(this.lastExit, exit);
    }
  }

  triggerShock() {
    this.validFlash = 1.0;
    if (this.stage) this.stage.beam.ripples.push({ t: 0 });
  }

  resize() {
    const w = this.canvas.clientWidth || window.innerWidth;
    const h = this.canvas.clientHeight || window.innerHeight;
    this.renderer.setSize(w, h, false);
    this.composer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  step(dt) {
    this.time += dt;
    const t = this.time;
    if (!this.stage) return;
    const beam = this.stage.beam;
    const figure = this.stage.figure;

    const distM = this.distanceSpring.step(dt);
    const micro = this.microSpring.step(dt);
    const coh = this.coherenceSpring.step(dt);
    const conf = this.confidenceSpring.step(dt);
    const tilt = this.tiltSpring.step(dt);
    this.leanSpring.step(dt);
    this.handsSpring.step(dt);
    const morph = this.morphSpring.step(dt);
    this.validFlash = Math.max(0, this.validFlash - dt * 1.8);

    const lerpK = 1 - Math.exp(-dt * 2.4);
    this.accent.lerp(this.accentTarget, lerpK);
    this.scene.fog.color.lerp(this.fogTarget, lerpK);
    this.scene.background.lerp(this.fogTarget, lerpK);
    this.bloom.strength += (this.bloomTarget + this.validFlash * 0.8 - this.bloom.strength) * lerpK;

    // camera transitions ease toward stage framing
    this.camBaseCur.lerp(this.camBase, 1 - Math.exp(-dt * 1.8));
    this.camTargetCur.lerp(this.camTarget, 1 - Math.exp(-dt * 1.8));

    // beam
    beam.uniforms.uTime.value = t;
    beam.uniforms.uColor.value.copy(this.accent);
    beam.uniforms.uReflectZ.value = distM;
    const echoValid = this.data.distanceM !== null && this.data.distanceM !== undefined;
    beam.uniforms.uIntensity.value = (echoValid ? 0.85 : 0.34) + conf * 0.4 * (echoValid ? 1 : 0.4) + this.validFlash * 0.9;
    beam.pivot.quaternion.copy(beam.baseQuat);
    if (Math.abs(tilt) > 0.01 && this.scenarioId === "desk") {
      const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(tilt * 0.13, tilt * 0.08, 0));
      beam.pivot.quaternion.multiply(q);
    }

    // pulses
    beam.pulseTimer += dt;
    const interval = 0.85 * (1.15 - conf * 0.3);
    if (beam.pulseTimer > interval) { beam.pulseTimer = 0; beam.spawnPulse(this.accent); }
    const speed = 3.1;
    for (let i = beam.pulses.length - 1; i >= 0; i--) {
      const p = beam.pulses[i];
      p.z += speed * dt;
      const frac = p.z / beam.len;
      const r = Math.max(0.024, Math.tan(beam.halfAngle) * p.z);
      p.mesh.scale.setScalar(r);
      p.mesh.position.copy(beam.origin).addScaledVector(beam.dir, p.z);
      p.mesh.quaternion.copy(beam.pivot.quaternion);
      const arrive = Math.abs(p.z - distM);
      p.mesh.material.opacity = 0.5 * (1 - frac) * (1 - frac) + this.validFlash * 0.15;
      p.mesh.material.color.copy(this.accent);
      if (arrive < speed * dt * 1.5 && !p.hit) {
        p.hit = true;
        beam.ripples.push({ t: 0 });
      }
      if (p.z > Math.max(distM + 0.25, beam.len * 0.99)) {
        beam.world.remove(p.mesh);
        p.mesh.material.dispose();
        beam.pulses.splice(i, 1);
      }
    }

    // reflection disc
    const rp = beam.ripples.length ? Math.min(...beam.ripples.map(r => r.t)) : 0;
    for (let i = beam.ripples.length - 1; i >= 0; i--) {
      beam.ripples[i].t += dt * 1.4;
      if (beam.ripples[i].t > 1) beam.ripples.splice(i, 1);
    }
    beam.discUniforms.uTime.value = t;
    beam.discUniforms.uColor.value.copy(this.accent);
    beam.discUniforms.uRipple.value = rp;
    beam.discUniforms.uIntensity.value = 0.02 + conf * 0.03 + rp * 0.55;
    beam.disc.position.copy(beam.origin).addScaledVector(beam.dir, distM);
    const discR = Math.max(0.1, Math.tan(beam.halfAngle) * distM * 0.92);
    beam.disc.scale.setScalar(discR * 2);
    beam.disc.lookAt(beam.origin);

    beam.apertureMat.color.copy(this.accent);
    beam.apertureMat.opacity = 0.55 + 0.35 * Math.sin(t * 4.2) + this.validFlash * 0.3;

    // figure
    figure.uniforms.uTime.value = t;
    figure.uniforms.uCoherence.value = coh;
    figure.uniforms.uMicro.value = micro;
    figure.uniforms.uColor.value.copy(this.accent);
    figure.uniforms.uConfidence.value = conf;
    figure.uniforms.uMorph.value = morph;
      figure.uniforms.uLean.value = this.scenarioId === "desk" ? this.leanSpring.x : 0;
      figure.uniforms.uHands.value = this.scenarioId === "desk" ? this.handsSpring.x : 1;

    // scenario-specific motion
    if (this.scenarioId === "room") {
      const occupied = this.data.state === "occupied" || this.data.state === "crossing";
      let targetZ = occupied ? 1.5 : -2.2;
      if (this.walk) {
        this.walk.t += dt / 2.6;      // 2.6s walk-through
        const wt = Math.min(1, this.walk.t);
        const ease = wt * wt * (3 - 2 * wt);
        if (this.walk.dir > 0) targetZ = -2.2 + ease * 3.7;   // enter: -2.2 -> +1.5
        else targetZ = 1.5 - ease * 3.7;                      // exit: +1.5 -> -2.2
        if (wt >= 1) this.walk = null;
        figure.points.position.z = targetZ;
        this.figZSpring.x = targetZ; this.figZSpring.target = targetZ;
      } else {
        this.figZSpring.target = targetZ;
        figure.points.position.z = this.figZSpring.step(dt);
      }
      // subtle walking bob while moving
      const moving = this.walk ? 1 : 0;
      figure.points.position.y = moving * Math.abs(Math.sin(t * 7)) * 0.03;
    }

    // cinematic camera drift + parallax
    const driftA = t * 0.05;
    const ox = Math.sin(driftA) * 0.55;
    const oy = Math.sin(t * 0.037) * 0.12;
    const px = this.mouse.x * 0.35;
    const py = -this.mouse.y * 0.2;
    this.camera.position.set(
      this.camBaseCur.x + ox * 0.5 + px,
      this.camBaseCur.y + oy + py,
      this.camBaseCur.z + Math.cos(driftA) * 0.14
    );
    this.camera.lookAt(this.camTargetCur);

    this.composer.render();
  }
}
