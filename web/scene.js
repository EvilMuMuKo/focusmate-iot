/* FocusMate presence scene — the world as the sensor perceives it.
   Design contract: the ultrasonic beam is the only light in the void.
   Static environment is mapped wireframe; the human is probabilistic
   particle shimmer that precipitates out of echo evidence and dissolves
   when evidence disappears. Nothing in this scene is decoration-only:
   every visual channel binds to a real measurement or engine output. */

import * as THREE from "three";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";

const M = {
  maxRange: 3.6,          // beam length in meters
  coneHalfAngle: 0.125,   // tightened visual cone — directional read
  sensorPos: new THREE.Vector3(0, 1.06, 0),
  beamDir: new THREE.Vector3(0, -0.06, 1).normalize(),
  personZ: 1.16,
};

/* critically damped spring — the motion quality backbone.
   x(t) integrates toward target with no overshoot; every sensor-driven
   visual parameter passes through one of these. */
class Spring {
  constructor(value, stiffness = 6.0) {
    this.x = value; this.v = 0; this.target = value; this.k = stiffness;
  }
  step(dt) {
    // semi-implicit Euler, critically damped (zeta = 1): no overshoot
    const omega = Math.PI * this.k;
    const a = -omega * omega * (this.x - this.target) - 2 * omega * this.v;
    this.v += a * dt;
    this.x += this.v * dt;
    if (Math.abs(this.x - this.target) < 1e-5 && Math.abs(this.v) < 1e-5) { this.x = this.target; this.v = 0; }
    return this.x;
  }
}

function hexColor(hex) { return new THREE.Color(hex); }

export class PresenceScene {
  constructor(canvas) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x04060a);
    this.scene.fog = new THREE.FogExp2(0x04060a, 0.055);

    this.camera = new THREE.PerspectiveCamera(42, 1, 0.05, 60);
    this.camBase = new THREE.Vector3(-0.72, 1.82, 3.45);
    this.camTarget = new THREE.Vector3(-0.78, 0.52, 0.02);
    this.camera.position.copy(this.camBase);
    this.camera.lookAt(this.camTarget);

    this.composer = new EffectComposer(this.renderer);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(1280, 720), 0.7, 0.55, 0.18);
    this.composer.addPass(this.bloom);

    /* state-driven palette: every state carries an accent the whole world breathes toward */
    this.palettes = {
      present:      { accent: hexColor("#77dfc0"), fog: hexColor("#04090c"), bloom: 0.8 },
      active_focus: { accent: hexColor("#6fd3e8"), fog: hexColor("#04090c"), bloom: 0.85 },
      away:         { accent: hexColor("#5d7ea8"), fog: hexColor("#04060c"), bloom: 0.65 },
      too_close:    { accent: hexColor("#ffb35c"), fog: hexColor("#0c0805"), bloom: 0.9 },
      sedentary:    { accent: hexColor("#b08cff"), fog: hexColor("#080510"), bloom: 0.9 },
      uncertain:    { accent: hexColor("#8d99ae"), fog: hexColor("#05060a"), bloom: 0.6 },
      mount_check:  { accent: hexColor("#ff6b6b"), fog: hexColor("#0d0505"), bloom: 0.9 },
      unknown:      { accent: hexColor("#8d99ae"), fog: hexColor("#04060a"), bloom: 0.6 },
    };
    this.accent = hexColor("#77dfc0").clone();
    this.accentTarget = hexColor("#77dfc0").clone();
    this.fogTarget = hexColor("#04060a").clone();
    this.bloomTarget = 0.8;

    /* measurement-driven springs */
    this.distanceSpring = new Spring(2.2, 5.0);     // meters along beam
    this.microSpring = new Spring(0.0, 4.0);        // micro-motion amplitude
    this.coherenceSpring = new Spring(0.0, 1.6);    // particle person formation
    this.confidenceSpring = new Spring(0.5, 3.0);
    this.tiltSpring = new Spring(0.0, 4.0);         // mount deviation visual
    this.validFlash = 0;

    // lateral stage: rotate the perceptual world so the beam reads left-to-right
    this.world = new THREE.Group();
    this.world.rotation.y = -Math.PI / 2;  // mirrored stage: sensor right, person left
    this.scene.add(this.world);

    this.time = 0;
    this.pulses = [];      // travelling wavefront rings
    this.pulseTimer = 0;
    this.pulseInterval = 0.85;
    this.ripples = [];     // reflection ripple rings
    this.mouse = new THREE.Vector2(0, 0);

    this._buildEnvironment();
    this._buildBeam();
    this._buildReflectionDisc();
    this._buildPerson();

    window.addEventListener("pointermove", (e) => {
      this.mouse.set((e.clientX / window.innerWidth) * 2 - 1, (e.clientY / window.innerHeight) * 2 - 1);
    });
    window.addEventListener("resize", () => this.resize());
    this.resize();
  }

  /* ---------- static environment: wireframe furniture, floor rings ---------- */
  _buildEnvironment() {
    this.envGroup = new THREE.Group();
    const lineMat = new THREE.LineBasicMaterial({ color: 0x3a5174, transparent: true, opacity: 0.62 });

    // desk slab: 1.4 x 0.72 top at sensor end of beam path
    const deskGeo = new THREE.BoxGeometry(1.35, 0.035, 0.72);
    const desk = new THREE.LineSegments(new THREE.EdgesGeometry(deskGeo), lineMat);
    desk.position.set(0, 0.74, 0.36);
    this.envGroup.add(desk);
    // desk legs
    for (const sx of [-0.6, 0.6]) {
      for (const sz of [0.08, 0.64]) {
        const leg = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(0.035, 0.74, 0.035)), lineMat);
        leg.position.set(sx, 0.37, sz);
        this.envGroup.add(leg);
      }
    }
    // chair: seat + backrest silhouette at person z
    const chairMat = new THREE.LineBasicMaterial({ color: 0x35486a, transparent: true, opacity: 0.55 });
    const seat = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(0.46, 0.03, 0.44)), chairMat);
    seat.position.set(0, 0.46, M.personZ);
    this.envGroup.add(seat);
    const back = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(0.44, 0.52, 0.03)), chairMat);
    back.position.set(0, 0.78, M.personZ + 0.22);
    this.envGroup.add(back);

    // floor: polar sonar rings, fading outward
    const ringMat = new THREE.LineBasicMaterial({ color: 0x1a2436, transparent: true, opacity: 0.35 });
    for (let r = 0.8; r <= 4.0; r += 0.8) {
      const pts = [];
      for (let i = 0; i <= 72; i++) {
        const a = (i / 72) * Math.PI * 2;
        pts.push(new THREE.Vector3(Math.cos(a) * r, 0, Math.sin(a) * r + 1.2));
      }
      const ring = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(pts), ringMat);
      this.envGroup.add(ring);
    }
    // radial ticks
    for (let i = 0; i < 12; i++) {
      const a = (i / 12) * Math.PI * 2;
      const pts = [
        new THREE.Vector3(Math.cos(a) * 0.8, 0, Math.sin(a) * 0.8 + 1.2),
        new THREE.Vector3(Math.cos(a) * 4.0, 0, Math.sin(a) * 4.0 + 1.2),
      ];
      this.envGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineBasicMaterial({ color: 0x141c2c, transparent: true, opacity: 0.22 })));
    }

    // sensor node: small emissive box + aperture ring
    const nodeMat = new THREE.MeshBasicMaterial({ color: 0x111827 });
    this.sensorNode = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.05, 0.03), nodeMat);
    this.sensorNode.position.copy(M.sensorPos);
    this.envGroup.add(this.sensorNode);
    this.apertureMat = new THREE.MeshBasicMaterial({ color: 0x77dfc0, transparent: true, opacity: 0.9, side: THREE.DoubleSide });
    this.aperture = new THREE.Mesh(new THREE.RingGeometry(0.014, 0.026, 32), this.apertureMat);
    this.aperture.position.copy(M.sensorPos).addScaledVector(M.beamDir, 0.018);
    this.aperture.lookAt(this.aperture.position.clone().add(M.beamDir));
    this.envGroup.add(this.aperture);

    this.world.add(this.envGroup);
  }

  /* ---------- volumetric beam: limb-brightened cone shell ---------- */
  _buildBeam() {
    const len = M.maxRange;
    const rEnd = Math.tan(M.coneHalfAngle) * len;
    const geo = new THREE.CylinderGeometry(0.02, rEnd, len, 48, 24, true);
    geo.translate(0, -len / 2, 0);      // origin at cone apex, extends -Y
    geo.rotateX(-Math.PI / 2);          // now extends +Z

    this.beamUniforms = {
      uTime: { value: 0 },
      uColor: { value: this.accent.clone() },
      uIntensity: { value: 1.0 },
      uReflectZ: { value: 2.2 },        // reflection depth lights the cone locally
      uLen: { value: len },
    };
    const mat = new THREE.ShaderMaterial({
      uniforms: this.beamUniforms,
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
        uniform float uLen;
        varying vec3 vNormal;
        varying vec3 vViewDir;
        varying float vZ;
        void main() {
          vec3 N = normalize(vNormal);
          vec3 V = normalize(vViewDir);
          // limb brightening: longest optical path at the silhouette
          float limb = pow(1.0 - abs(dot(N, V)), 1.6);
          // axial falloff: bright at the aperture, dissolving with range
          float axial = exp(-vZ * 1.15);
          // subtle acoustic shimmer travelling outward
          float wave = 0.5 + 0.5 * sin(vZ * 14.0 - uTime * 6.5);
          wave = pow(wave, 4.0) * 0.1;
          // reflection zone glow: the cone knows where the echo comes from
          float refl = exp(-pow((vZ - uReflectZ) * 3.2, 2.0)) * 0.35;
          float a = (limb * (axial * 0.7 + refl) + wave * axial) * uIntensity;
          gl_FragColor = vec4(uColor, a * 0.62);
        }`,
    });
    this.beamMesh = new THREE.Mesh(geo, mat);
    this.beamMesh.position.copy(M.sensorPos);
    this.beamPivot = new THREE.Group();
    this.beamPivot.add(this.beamMesh);
    this.beamPivot.position.copy(M.sensorPos);
    this.beamMesh.position.set(0, 0, 0);
    // orient pivot along beam dir
    this.beamPivot.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), M.beamDir);
    this.world.add(this.beamPivot);

    // wavefront ring pool
    this.ringGeo = new THREE.RingGeometry(0.965, 1.0, 48);
  }

  /* ---------- reflection disc: the measured surface made visible ---------- */
  _buildReflectionDisc() {
    this.discUniforms = {
      uColor: { value: this.accent.clone() },
      uIntensity: { value: 1.0 },
      uRipple: { value: 0 },       // 0..1 ripple expansion phase
      uTime: { value: 0 },
    };
    const mat = new THREE.ShaderMaterial({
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
          // gaussian core — the echo-hotspot splat
          float core = exp(-r * r * 7.0) * 0.5;
          // expanding ripple ring driven by pulse arrivals
          float rp = uRipple;
          float ring = exp(-pow((r - rp) * 9.0, 2.0)) * (1.0 - rp) * step(0.001, rp);
          // breathing edge shimmer
          float edge = exp(-pow((r - 0.85) * 6.0, 2.0)) * (0.25 + 0.1 * sin(uTime * 2.6));
          float a = (core + ring * 0.9 + edge) * uIntensity;
          gl_FragColor = vec4(uColor, a);
        }`,
    });
    this.disc = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), mat);
    this.disc.position.copy(M.sensorPos).addScaledVector(M.beamDir, 2.2);
    this.disc.lookAt(M.sensorPos);
    this.world.add(this.disc);
  }

  /* ---------- the particle person: presence as probabilistic shimmer ---------- */
  _buildPerson() {
    const COUNT = 4600;
    const pos = new Float32Array(COUNT * 3);      // anatomical home positions
    const scatter = new Float32Array(COUNT * 3);  // dissolved drift offsets
    const seed = new Float32Array(COUNT * 4);     // per-particle randomness
    const zone = new Float32Array(COUNT);         // body zone: 0 head 1 torso 2 limbs

    const parts = this._seatedAnatomy();
    let idx = 0;
    for (const part of parts) {
      for (let i = 0; i < part.count && idx < COUNT; i++, idx++) {
        const p = part.sample();
        pos[idx * 3] = p.x; pos[idx * 3 + 1] = p.y; pos[idx * 3 + 2] = p.z;
        // scatter field: a loose shell 0.6-1.8m around home position
        const th = Math.random() * Math.PI * 2, ph = Math.acos(2 * Math.random() - 1);
        const rr = 0.6 + Math.random() * 1.2;
        scatter[idx * 3] = Math.sin(ph) * Math.cos(th) * rr;
        scatter[idx * 3 + 1] = Math.cos(ph) * rr * 0.7;
        scatter[idx * 3 + 2] = Math.sin(ph) * Math.sin(th) * rr;
        seed[idx * 4] = Math.random() * 6.28;
        seed[idx * 4 + 1] = 0.5 + Math.random();
        seed[idx * 4 + 2] = Math.random();
        seed[idx * 4 + 3] = Math.random();
        zone[idx] = part.zone;
      }
    }
    // fill any remainder into torso
    while (idx < COUNT) {
      const p = parts[1].sample();
      pos[idx * 3] = p.x; pos[idx * 3 + 1] = p.y; pos[idx * 3 + 2] = p.z;
      seed[idx * 4 + 2] = Math.random();
      idx++;
    }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("aScatter", new THREE.BufferAttribute(scatter, 3));
    geo.setAttribute("aSeed", new THREE.BufferAttribute(seed, 4));
    geo.setAttribute("aZone", new THREE.BufferAttribute(zone, 1));

    this.personUniforms = {
      uTime: { value: 0 },
      uCoherence: { value: 0 },     // 0 dissolved .. 1 formed
      uMicro: { value: 0 },         // micro-motion amplitude (real data)
      uColor: { value: this.accent.clone() },
      uConfidence: { value: 0.5 },
      uPixelRatio: { value: Math.min(window.devicePixelRatio || 1, 2) },
    };
    const mat = new THREE.ShaderMaterial({
      uniforms: this.personUniforms,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      vertexShader: /* glsl */`
        attribute vec3 aScatter;
        attribute vec4 aSeed;
        attribute float aZone;
        uniform float uTime;
        uniform float uCoherence;
        uniform float uMicro;
        uniform float uConfidence;
        uniform float uPixelRatio;
        varying float vAlpha;
        varying float vMix;
        void main() {
          // divergence-free-ish pseudo curl jitter; amplitude rides real micro-motion
          float t = uTime * (0.6 + aSeed.y * 0.8);
          vec3 jitter = vec3(
            sin(t * 2.1 + aSeed.x * 7.0 + position.y * 9.0),
            sin(t * 1.7 + aSeed.x * 5.0 + position.z * 8.0),
            sin(t * 2.6 + aSeed.x * 9.0 + position.x * 7.0)
          ) * (0.0015 + uMicro * 0.012);
          // breathing: chest zone slow swell, always alive when formed
          float breath = sin(uTime * 1.9 + aSeed.x) * 0.5 + 0.5;
          vec3 breathOff = vec3(0.0, 0.0, 1.0) * breath * 0.006 * step(0.5, aZone) * (1.0 - step(1.5, aZone));
          // dissolved drift: particles wander their scatter shell
          vec3 drift = vec3(
            sin(t * 0.9 + aSeed.x * 3.0),
            sin(t * 0.7 + aSeed.x * 4.0 + 1.7),
            sin(t * 0.8 + aSeed.x * 5.0 + 3.1)
          ) * 0.14;
          float coh = uCoherence;
          vec3 scattered = position + aScatter + drift;
          vec3 formed = position + jitter + breathOff * (0.4 + uMicro * 2.0);
          vec3 p = mix(scattered, formed, coh);
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_Position = projectionMatrix * mv;
          float dist = -mv.z;
          gl_PointSize = (2.6 + aSeed.z * 2.4) * uPixelRatio * (1.6 / max(dist, 0.4));
          // uncertainty flicker: low confidence particles strobe out of existence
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
          // gaussian splat falloff
          float g = exp(-r2 * 3.4);
          vec3 col = mix(uColor, uColor * 1.35 + vec3(0.08), vMix * 0.5);
          gl_FragColor = vec4(col, g * vAlpha * 0.85);
        }`,
    });
    this.person = new THREE.Points(geo, mat);
    this.person.position.set(0, 0, M.personZ);
    this.world.add(this.person);
  }

  /* seated humanoid anatomy — surface scatter over primitive volumes.
     local space: origin at pelvis, facing -Z (toward the sensor). */
  _seatedAnatomy() {
    const rnd = Math.random;
    function sphere(cx, cy, cz, r) {
      return () => {
        const th = rnd() * Math.PI * 2, ph = Math.acos(2 * rnd() - 1);
        return { x: cx + r * Math.sin(ph) * Math.cos(th), y: cy + r * Math.cos(ph), z: cz + r * Math.sin(ph) * Math.sin(th) };
      };
    }
    function capsuleY(cx, cy0, cy1, cz, r0, r1) {
      return () => {
        const t = rnd();
        const y = cy0 + (cy1 - cy0) * t;
        const r = r0 + (r1 - r0) * t;
        const th = rnd() * Math.PI * 2;
        const rr = r * Math.sqrt(rnd());
        return { x: cx + rr * Math.cos(th), y, z: cz + rr * Math.sin(th) * 0.72 };
      };
    }
    function limb(x0, y0, z0, x1, y1, z1, r) {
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
    // seated pose in chair local frame; person group is placed at chair z.
    // y absolute: seat 0.46. pelvis ~0.5, shoulders ~1.02, head center ~1.16
    return [
      { count: 620, zone: 0, sample: sphere(0, 1.16, -0.02, 0.105) },                     // head
      { count: 160, zone: 0, sample: capsuleY(0, 1.0, 1.08, 0, 0.045, 0.04) },            // neck
      { count: 1500, zone: 1, sample: capsuleY(0, 0.52, 1.0, 0, 0.15, 0.12) },            // torso taper
      { count: 260, zone: 2, sample: limb(-0.14, 0.98, 0, -0.2, 0.74, -0.06, 0.045) },    // upper arm L
      { count: 260, zone: 2, sample: limb(0.14, 0.98, 0, 0.2, 0.74, -0.06, 0.045) },      // upper arm R
      { count: 260, zone: 2, sample: limb(-0.2, 0.74, -0.06, -0.16, 0.72, -0.34, 0.038) },// forearm L to desk
      { count: 260, zone: 2, sample: limb(0.2, 0.74, -0.06, 0.16, 0.72, -0.34, 0.038) },  // forearm R to desk
      { count: 420, zone: 2, sample: limb(-0.09, 0.48, 0.02, -0.1, 0.46, -0.34, 0.062) }, // thigh L forward
      { count: 420, zone: 2, sample: limb(0.09, 0.48, 0.02, 0.1, 0.46, -0.34, 0.062) },   // thigh R forward
      { count: 340, zone: 2, sample: limb(-0.1, 0.46, -0.34, -0.1, 0.08, -0.3, 0.045) },  // shin L down
      { count: 340, zone: 2, sample: limb(0.1, 0.46, -0.34, 0.1, 0.08, -0.3, 0.045) },    // shin R down
    ];
  }

  /* ---------- external data interface ---------- */
  setState(stateKey) {
    const pal = this.palettes[stateKey] || this.palettes.unknown;
    this.accentTarget.copy(pal.accent);
    this.fogTarget.copy(pal.fog);
    this.bloomTarget = pal.bloom;
  }

  update_data(d) {
    // all inputs are real measurements or engine outputs
    if (d.distanceM !== null && d.distanceM !== undefined) this.distanceSpring.target = THREE.MathUtils.clamp(d.distanceM, 0.15, M.maxRange);
    if (d.microStd !== null && d.microStd !== undefined) this.microSpring.target = THREE.MathUtils.clamp(d.microStd / 3.0, 0, 1);
    if (d.coherence !== undefined) this.coherenceSpring.target = d.coherence;
    if (d.confidence !== undefined) this.confidenceSpring.target = d.confidence;
    if (d.state) this.setState(d.state);
    if (d.mountDeltaDeg !== null && d.mountDeltaDeg !== undefined) this.tiltSpring.target = THREE.MathUtils.clamp(d.mountDeltaDeg / 45, -1, 1);
    if (d.innovationSpike) this.triggerShock();
  }

  triggerShock() {
    this.validFlash = 1.0;
    this.ripples.push({ t: 0 });
  }

  resize() {
    const w = this.canvas.clientWidth || window.innerWidth;
    const h = this.canvas.clientHeight || window.innerHeight;
    this.renderer.setSize(w, h, false);
    this.composer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  _spawnPulse() {
    const mesh = new THREE.Mesh(this.ringGeo, new THREE.MeshBasicMaterial({
      color: this.accent.clone(), transparent: true, opacity: 0.75,
      blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide,
    }));
    mesh.position.copy(M.sensorPos);
    mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), M.beamDir);
    this.world.add(mesh);
    this.pulses.push({ mesh, z: 0.03 });
  }

  step(dt) {
    this.time += dt;
    const t = this.time;

    // springs
    const distM = this.distanceSpring.step(dt);
    const micro = this.microSpring.step(dt);
    const coh = this.coherenceSpring.step(dt);
    const conf = this.confidenceSpring.step(dt);
    const tilt = this.tiltSpring.step(dt);
    this.validFlash = Math.max(0, this.validFlash - dt * 1.8);

    // palette lerp — exponential color grading
    const lerpK = 1 - Math.exp(-dt * 2.4);
    this.accent.lerp(this.accentTarget, lerpK);
    this.scene.fog.color.lerp(this.fogTarget, lerpK);
    this.scene.background.lerp(this.fogTarget, lerpK);
    this.bloom.strength += (this.bloomTarget + this.validFlash * 0.8 - this.bloom.strength) * lerpK;

    // beam
    this.beamUniforms.uTime.value = t;
    this.beamUniforms.uColor.value.copy(this.accent);
    this.beamUniforms.uReflectZ.value = distM;
    this.beamUniforms.uIntensity.value = 0.85 + conf * 0.4 + this.validFlash * 0.9;
    // mount deviation visibly skews the beam off its canonical axis
    this.beamPivot.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), M.beamDir);
    if (Math.abs(tilt) > 0.01) {
      const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(tilt * 0.13, tilt * 0.08, 0));
      this.beamPivot.quaternion.multiply(q);
    }

    // pulses
    this.pulseTimer += dt;
    const interval = this.pulseInterval * (1.15 - conf * 0.3);
    if (this.pulseTimer > interval) { this.pulseTimer = 0; this._spawnPulse(); }
    const speed = 3.1;
    for (let i = this.pulses.length - 1; i >= 0; i--) {
      const p = this.pulses[i];
      p.z += speed * dt;
      const frac = p.z / M.maxRange;
      const r = Math.max(0.024, Math.tan(M.coneHalfAngle) * p.z);
      p.mesh.scale.setScalar(r);
      p.mesh.position.copy(M.sensorPos).addScaledVector(M.beamDir, p.z);
      // tilt the pulse plane with the beam pivot orientation
      p.mesh.quaternion.copy(this.beamPivot.quaternion);
      const arrive = Math.abs(p.z - distM);
      p.mesh.material.opacity = 0.5 * (1 - frac) * (1 - frac) + this.validFlash * 0.15;
      p.mesh.material.color.copy(this.accent);
      if (arrive < speed * dt * 1.5 && !p.hit) {
        p.hit = true;
        this.ripples.push({ t: 0 });
      }
      if (p.z > Math.max(distM + 0.25, M.maxRange * 0.99)) {
        this.world.remove(p.mesh);
        p.mesh.material.dispose();
        this.pulses.splice(i, 1);
      }
    }

    // reflection disc
    const rp = this.ripples.length ? Math.min(...this.ripples.map(r => r.t)) : 0;
    for (let i = this.ripples.length - 1; i >= 0; i--) {
      this.ripples[i].t += dt * 1.4;
      if (this.ripples[i].t > 1) this.ripples.splice(i, 1);
    }
    this.discUniforms.uTime.value = t;
    this.discUniforms.uColor.value.copy(this.accent);
    this.discUniforms.uRipple.value = rp;
    this.discUniforms.uIntensity.value = 0.34 + conf * 0.34;
    const discPos = M.sensorPos.clone().addScaledVector(M.beamDir, distM);
    this.disc.position.copy(discPos);
    const discR = Math.max(0.24, Math.tan(M.coneHalfAngle) * distM * 0.92);
    this.disc.scale.setScalar(discR * 2);
    this.disc.lookAt(M.sensorPos);

    // aperture pulse glow
    this.apertureMat.color.copy(this.accent);
    this.apertureMat.opacity = 0.55 + 0.35 * Math.sin(t * 4.2) + this.validFlash * 0.3;

    // person
    this.personUniforms.uTime.value = t;
    this.personUniforms.uCoherence.value = coh;
    this.personUniforms.uMicro.value = micro;
    this.personUniforms.uColor.value.copy(this.accent);
    this.personUniforms.uConfidence.value = conf;

    // cinematic camera: slow orbital drift + mouse parallax, springless but smooth
    const driftA = t * 0.05;
    const ox = Math.sin(driftA) * 0.55;
    const oy = Math.sin(t * 0.037) * 0.12;
    const px = this.mouse.x * 0.35;
    const py = -this.mouse.y * 0.2;
    this.camera.position.set(
      this.camBase.x + ox * 0.5 + px,
      this.camBase.y + oy + py,
      this.camBase.z + Math.cos(driftA) * 0.14
    );
    this.camera.lookAt(this.camTarget);

    this.composer.render();
  }
}
