'use strict';

/**
 * Goldvein Zero-Dependency WebGL WoW Classic 3D Character & Equipment Viewer.
 * Renders real CASC .m2 character meshes, Stand-pose attachment transforms,
 * composited 512x512 armor skin textures, and attached 3D helms/shoulders/weapons/shields.
 */
(function () {
  const CHAR_TEX_RECTS = {
    0: [0, 0, 256, 128],     // ArmUpper
    1: [0, 128, 256, 128],   // ArmLower
    2: [0, 256, 256, 64],    // Hand
    3: [256, 0, 256, 128],   // TorsoUpper
    4: [256, 128, 256, 64],  // TorsoLower
    5: [256, 192, 256, 128], // LegUpper
    6: [256, 320, 256, 128], // LegLower
    7: [256, 448, 256, 64],  // Foot
  };

  // Basis change from WoW (+X forward, +Y left, +Z up) -> WebGL (+X viewer-right, +Y up, +Z toward viewer)
  // det = +1 (preserves winding order & handedness)
  const M_WOW2GL = new Float32Array([
    0, 0, 1, 0,
    1, 0, 0, 0,
    0, 1, 0, 0,
    0, 0, 0, 1,
  ]);

  const VS_SRC = `
    attribute vec3 aPos;
    attribute vec3 aNrm;
    attribute vec2 aUv;
    uniform mat4 uMVP;
    uniform mat4 uModel;
    varying vec3 vNrm;
    varying vec3 vWorldPos;
    varying vec2 vUv;
    void main() {
      vec4 wp = uModel * vec4(aPos, 1.0);
      vWorldPos = wp.xyz;
      vNrm = normalize(mat3(uModel) * aNrm);
      vUv = aUv;
      gl_Position = uMVP * vec4(aPos, 1.0);
    }
  `;

  const FS_SRC = `
    precision mediump float;
    uniform sampler2D uTex;
    uniform vec3 uCamPos;
    varying vec3 vNrm;
    varying vec3 vWorldPos;
    varying vec2 vUv;
    void main() {
      vec4 tex = texture2D(uTex, vUv);
      if (tex.a < 0.25) discard;
      vec3 N = normalize(vNrm);
      if (!gl_FrontFacing) N = -N;
      vec3 V = normalize(uCamPos - vWorldPos);
      // Warm Armory key light + cool back-right rim fill + subtle gold Fresnel
      vec3 L1 = normalize(vec3(-0.45, 0.72, 0.85));
      vec3 L2 = normalize(vec3(0.75, 0.25, -0.55));
      float d1 = max(dot(N, L1), 0.0);
      float d2 = max(dot(N, L2), 0.0);
      vec3 H = normalize(L1 + V);
      float spec = pow(max(dot(N, H), 0.0), 28.0) * 0.22;
      float hemi = N.y * 0.5 + 0.5;
      vec3 amb = mix(vec3(0.24, 0.20, 0.17), vec3(0.42, 0.38, 0.35), hemi);
      float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0) * 0.30;
      vec3 lit = tex.rgb * (amb + vec3(0.95, 0.87, 0.76) * d1 * 0.82 + vec3(0.48, 0.62, 0.84) * d2 * 0.38)
                 + vec3(1.0, 0.90, 0.74) * spec
                 + vec3(0.92, 0.72, 0.42) * rim;
      gl_FragColor = vec4(lit, 1.0);
    }
  `;

  function m4Mul(a, b) {
    const o = new Float32Array(16);
    for (let c = 0; c < 4; c++) {
      const b0 = b[c * 4], b1 = b[c * 4 + 1], b2 = b[c * 4 + 2], b3 = b[c * 4 + 3];
      for (let r = 0; r < 4; r++) {
        o[c * 4 + r] = a[r] * b0 + a[4 + r] * b1 + a[8 + r] * b2 + a[12 + r] * b3;
      }
    }
    return o;
  }

  function m4Persp(fovRad, aspect, near, far) {
    const f = 1 / Math.tan(fovRad / 2);
    const nf = 1 / (near - far);
    return new Float32Array([
      f / aspect, 0, 0, 0,
      0, f, 0, 0,
      0, 0, (far + near) * nf, -1,
      0, 0, 2 * far * near * nf, 0,
    ]);
  }

  function m4LookAt(eye, ctr, up) {
    let zx = eye[0] - ctr[0], zy = eye[1] - ctr[1], zz = eye[2] - ctr[2];
    let zl = Math.hypot(zx, zy, zz) || 1;
    zx /= zl; zy /= zl; zz /= zl;
    let xx = up[1] * zz - up[2] * zy;
    let xy = up[2] * zx - up[0] * zz;
    let xz = up[0] * zy - up[1] * zx;
    let xl = Math.hypot(xx, xy, xz) || 1;
    xx /= xl; xy /= xl; xz /= xl;
    const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
    return new Float32Array([
      xx, yx, zx, 0,
      xy, yy, zy, 0,
      xz, yz, zz, 0,
      -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
      -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
      -(zx * eye[0] + zy * eye[1] + zz * eye[2]),
      1,
    ]);
  }

  function m4RotY(a) {
    const c = Math.cos(a), s = Math.sin(a);
    return new Float32Array([
      c, 0, -s, 0,
      0, 1, 0, 0,
      s, 0, c, 0,
      0, 0, 0, 1,
    ]);
  }

  function m4Trans(x, y, z) {
    return new Float32Array([
      1, 0, 0, 0,
      0, 1, 0, 0,
      0, 0, 1, 0,
      x, y, z, 1,
    ]);
  }

  function m4Scale(s) {
    return new Float32Array([
      s, 0, 0, 0,
      0, s, 0, 0,
      0, 0, s, 0,
      0, 0, 0, 1,
    ]);
  }

  const imgCache = new Map();
  function loadImg(url) {
    if (imgCache.has(url)) return imgCache.get(url);
    const p = new Promise(resolve => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => resolve(null);
      img.src = url;
    });
    imgCache.set(url, p);
    if (imgCache.size > 100) imgCache.delete(imgCache.keys().next().value);
    return p;
  }

  const charMeshCache = new Map();
  const itemMeshCache = new Map();

  async function fetchCharMesh(race) {
    if (charMeshCache.has(race)) return charMeshCache.get(race);
    const p = api('gear/3d/char', { race }).catch(() => ({ available: false }));
    charMeshCache.set(race, p);
    return p;
  }

  async function fetchItemMesh(fid) {
    if (itemMeshCache.has(fid)) return itemMeshCache.get(fid);
    const p = api('gear/3d/item', { fid }).catch(() => ({ available: false }));
    itemMeshCache.set(fid, p);
    if (itemMeshCache.size > 40) itemMeshCache.delete(itemMeshCache.keys().next().value);
    return p;
  }

  class Wow3DViewer {
    constructor(canvas) {
      this.canvas = canvas;
      this.gl = canvas.getContext('webgl', { alpha: true, antialias: true, preserveDrawingBuffer: true });
      this.ok = Boolean(this.gl);
      this.yaw = 0.14;
      this.pitch = 0.04;
      this.dist = 3.55;
      this.autoSpin = false;
      this.dragging = false;
      this.lastX = 0;
      this.lastY = 0;
      this.rafId = 0;
      this.lastT = 0;
      this.loadTok = 0;
      this.charData = null;
      this.charGpu = null;
      this.visuals = null;
      this.attDraws = [];
      this.texMap = new Map();
      this.skinGlTex = null;
      this.fallbackTex = null;
      this.skinCanvas = document.createElement('canvas');
      this.skinCanvas.width = 512;
      this.skinCanvas.height = 512;

      if (this.ok) {
        this._initGl();
        this._bindPointer();
        this._startLoop();
      }
    }

    _compile(type, src) {
      const gl = this.gl;
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
        console.error('Wow3D shader error:', gl.getShaderInfoLog(sh));
        return null;
      }
      return sh;
    }

    _initGl() {
      const gl = this.gl;
      const vs = this._compile(gl.VERTEX_SHADER, VS_SRC);
      const fs = this._compile(gl.FRAGMENT_SHADER, FS_SRC);
      const prog = gl.createProgram();
      gl.attachShader(prog, vs);
      gl.attachShader(prog, fs);
      gl.linkProgram(prog);
      this.prog = prog;
      this.loc = {
        aPos: gl.getAttribLocation(prog, 'aPos'),
        aNrm: gl.getAttribLocation(prog, 'aNrm'),
        aUv: gl.getAttribLocation(prog, 'aUv'),
        uMVP: gl.getUniformLocation(prog, 'uMVP'),
        uModel: gl.getUniformLocation(prog, 'uModel'),
        uTex: gl.getUniformLocation(prog, 'uTex'),
        uCamPos: gl.getUniformLocation(prog, 'uCamPos'),
      };

      // 1x1 warm steel fallback texture
      this.fallbackTex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, this.fallbackTex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([175, 160, 140, 255]));
      this.skinGlTex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, this.skinGlTex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([200, 175, 150, 255]));

      gl.enable(gl.DEPTH_TEST);
      gl.disable(gl.CULL_FACE);
      gl.clearColor(0, 0, 0, 0);
    }

    _uploadMesh(mesh) {
      const gl = this.gl;
      const posBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(mesh.pos), gl.STATIC_DRAW);

      const nrmBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, nrmBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(mesh.nrm), gl.STATIC_DRAW);

      const uvBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, uvBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(mesh.uv), gl.STATIC_DRAW);

      const subs = (mesh.subs || []).map(s => {
        const ib = gl.createBuffer();
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(s.idx), gl.STATIC_DRAW);
        return { id: s.id, tt: s.tt, tfid: s.tfid, ib, count: s.idx.length };
      });
      return { posBuf, nrmBuf, uvBuf, subs };
    }

    _freeMesh(gpu) {
      if (!gpu || !this.gl) return;
      const gl = this.gl;
      gl.deleteBuffer(gpu.posBuf);
      gl.deleteBuffer(gpu.nrmBuf);
      gl.deleteBuffer(gpu.uvBuf);
      for (const s of gpu.subs) gl.deleteBuffer(s.ib);
    }

    async _ensureGlTex(fid) {
      if (!fid) return this.fallbackTex;
      if (this.texMap.has(fid)) return this.texMap.get(fid);
      const img = await loadImg(`/tex3d/${fid}.png`);
      if (!img || !this.gl || this.disposed) return this.fallbackTex;
      const gl = this.gl;
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
      this.texMap.set(fid, tex);
      return tex;
    }

    async _bakeSkinTexture(baseSkinFid, layers) {
      const ctx = this.skinCanvas.getContext('2d');
      ctx.clearRect(0, 0, 512, 512);
      const urls = [`/tex3d/${baseSkinFid}.png`, ...(layers || []).map(([, fid]) => `/tex3d/${fid}.png`)];
      const imgs = await Promise.all(urls.map(loadImg));
      if (this.disposed) return;
      if (imgs[0]) ctx.drawImage(imgs[0], 0, 0, 512, 512);
      else {
        ctx.fillStyle = '#c8a68a';
        ctx.fillRect(0, 0, 512, 512);
      }
      for (let i = 0; i < (layers || []).length; i++) {
        const img = imgs[i + 1];
        const rect = CHAR_TEX_RECTS[layers[i][0]];
        if (img && rect) {
          ctx.drawImage(img, rect[0], rect[1], rect[2], rect[3]);
        }
      }
      const gl = this.gl;
      gl.bindTexture(gl.TEXTURE_2D, this.skinGlTex);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, this.skinCanvas);
    }

    async setScene(raceId, slotItemsMap) {
      if (!this.ok || this.disposed) return;
      const tok = ++this.loadTok;
      const slotsParam = Object.entries(slotItemsMap || {})
        .filter(([, v]) => v && v.itemId > 0)
        .map(([sk, v]) => `${sk}:${v.itemId}:${v.invType || 0}`)
        .join(',');

      const [cm, vis] = await Promise.all([
        fetchCharMesh(raceId),
        api('gear/3d/visuals', { race: raceId, slots: slotsParam }).catch(() => ({ available: false })),
      ]);
      if (tok !== this.loadTok || this.disposed) return;
      if (!cm?.available) return;

      if (!this.charData || this.charData.race !== cm.race) {
        this._freeMesh(this.charGpu);
        this.charData = cm;
        this.charGpu = this._uploadMesh(cm);
      }
      this.visuals = vis?.available ? vis : null;

      // Bake character skin + armor layers, hair, cloak in parallel
      const tasks = [
        this._bakeSkinTexture(cm.skinFid, this.visuals?.skinLayers || []),
        this._ensureGlTex(cm.hairFid),
      ];
      if (this.visuals?.cloakTex) tasks.push(this._ensureGlTex(this.visuals.cloakTex));

      await this._attachments(cm, this.visuals?.attachments || [], tasks, tok);
    }

    async setCreature(cm) {
      if (!this.ok || this.disposed) return false;
      const tok = ++this.loadTok;
      const ids = [...new Set(cm.subs.map(s => s.tfid).filter(Boolean))];
      const tasks = ids.map(fid => this._ensureGlTex(fid));
      await this._attachments(cm, cm.attachments, tasks, tok);
      if (this.disposed || tok !== this.loadTok || !ids.some(fid => this.texMap.has(fid))) return false;
      const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
      cm.pos.forEach((v, i) => {
        const axis = i % 3;
        min[axis] = Math.min(v, min[axis]);
        max[axis] = Math.max(v, max[axis]);
      });
      this.creature = {
        center: min.map((v, i) => (v + max[i]) / 2),
        size: max.map((v, i) => v - min[i]),
        yaw: cm.humanoid ? 0.32 : 0.67,
      };
      this.charData = cm;
      this.charGpu = this._uploadMesh(cm);
      this.resetView();
      return true;
    }

    async _attachments(cm, attSpecs, tasks, tok) {
      const attMeshes = await Promise.all(attSpecs.map(a => fetchItemMesh(a.modelFid)));
      const attTexes = await Promise.all(attSpecs.map(a => this._ensureGlTex(a.texFid)));
      await Promise.all(tasks);
      if (tok !== this.loadTok || this.disposed) return;

      // Release old attachment buffers
      for (const d of this.attDraws) this._freeMesh(d.gpu);
      this.attDraws = [];

      for (let i = 0; i < attSpecs.length; i++) {
        const spec = attSpecs[i];
        const im = attMeshes[i];
        if (!im?.available) continue;
        const attMatArr = cm.att?.[String(spec.att)] || cm.att?.[spec.att];
        if (!attMatArr) continue;
        const gpu = this._uploadMesh(im);
        // Load any hardcoded TXID textures on submeshes too
        const subTexes = await Promise.all(im.subs.map(s => (s.tt === 0 && s.tfid > 0) ? this._ensureGlTex(s.tfid) : Promise.resolve(attTexes[i])));
        if (tok !== this.loadTok || this.disposed) {
          this._freeMesh(gpu);
          return;
        }
        this.attDraws.push({
          slot: spec.slot,
          attMat: new Float32Array(attMatArr),
          gpu,
          tex: attTexes[i],
          subTexes,
        });
      }
      this.dirty = true;
    }

    _visibleSubIds(cm, vis) {
      const avail = new Set((cm.subs || []).map(s => s.id));
      const keep = new Set([0]);
      if (!vis?.hideHair && cm.hairSub) {
        if (avail.has(cm.hairSub)) keep.add(cm.hairSub);
      }
      const geos = vis?.geosets || { '4': 1, '5': 1, '7': 2, '8': 1, '9': 1, '10': 1, '11': 1, '13': 1, '15': 0, '18': 1 };
      for (const [gStr, wantVar] of Object.entries(geos)) {
        const g = Number(gStr);
        const v = Number(wantVar);
        if (v <= 0) continue;
        const exact = g * 100 + v;
        if (avail.has(exact)) {
          keep.add(exact);
        } else {
          // Graceful fallback to closest available variant in that group
          let best = -1;
          for (const sid of avail) {
            if (Math.floor(sid / 100) === g && sid % 100 <= v && sid > best) best = sid;
          }
          if (best < 0 && avail.has(g * 100 + 1)) best = g * 100 + 1;
          if (best >= 0) keep.add(best);
        }
      }
      return keep;
    }

    _drawGpu(gpu, mvp, modelMat, texResolver) {
      const gl = this.gl;
      const loc = this.loc;
      gl.uniformMatrix4fv(loc.uMVP, false, mvp);
      gl.uniformMatrix4fv(loc.uModel, false, modelMat);

      gl.bindBuffer(gl.ARRAY_BUFFER, gpu.posBuf);
      gl.enableVertexAttribArray(loc.aPos);
      gl.vertexAttribPointer(loc.aPos, 3, gl.FLOAT, false, 0, 0);

      gl.bindBuffer(gl.ARRAY_BUFFER, gpu.nrmBuf);
      gl.enableVertexAttribArray(loc.aNrm);
      gl.vertexAttribPointer(loc.aNrm, 3, gl.FLOAT, false, 0, 0);

      gl.bindBuffer(gl.ARRAY_BUFFER, gpu.uvBuf);
      gl.enableVertexAttribArray(loc.aUv);
      gl.vertexAttribPointer(loc.aUv, 2, gl.FLOAT, false, 0, 0);

      gl.activeTexture(gl.TEXTURE0);
      gl.uniform1i(loc.uTex, 0);

      for (let i = 0; i < gpu.subs.length; i++) {
        const sub = gpu.subs[i];
        const tex = texResolver(sub, i);
        if (!tex) continue;
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, sub.ib);
        gl.drawElements(gl.TRIANGLES, sub.count, gl.UNSIGNED_SHORT, 0);
      }
    }

    _render(now) {
      if (this.disposed) return;
      const dt = this.lastT ? Math.min(0.05, (now - this.lastT) / 1000) : 0;
      this.lastT = now;
      if (this.autoSpin && !this.dragging) {
        this.yaw += dt * 0.72;
      }

      const canvas = this.canvas;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const cw = Math.max(1, Math.round(canvas.clientWidth * dpr));
      const ch = Math.max(1, Math.round(canvas.clientHeight * dpr));
      if (this.creature && !this.autoSpin && !this.dirty && canvas.width === cw && canvas.height === ch) {
        this.rafId = requestAnimationFrame(t => this._render(t));
        return;
      }
      this.dirty = false;
      if (canvas.width !== cw || canvas.height !== ch) {
        canvas.width = cw;
        canvas.height = ch;
      }

      const gl = this.gl;
      gl.viewport(0, 0, cw, ch);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

      if (this.charGpu && this.charData) {
        gl.useProgram(this.prog);
        const cm = this.charData;
        const minZ = cm.bounds?.[0] ?? 0;
        const maxZ = cm.bounds?.[1] ?? 2.0;
        const height = Math.max(0.8, maxZ - minZ);
        let sc = (2.05 / height) * (cm.scale || 1.0);
        let midY = (minZ + maxZ) * 0.5 * sc;
        if (this.creature) {
          const [depth, width, h] = this.creature.size;
          const yaw = this.creature.yaw;
          const span = Math.abs(depth * Math.sin(yaw)) + Math.abs(width * Math.cos(yaw));
          sc = 1.85 / Math.max(0.01, h + depth * 0.12, span * ch / cw);
          midY = 0;
        }

        const eyeX = Math.sin(this.yaw) * Math.cos(this.pitch) * this.dist;
        const eyeY = midY + Math.sin(this.pitch) * this.dist;
        const eyeZ = Math.cos(this.yaw) * Math.cos(this.pitch) * this.dist;
        const camPos = [eyeX, eyeY, eyeZ];
        const proj = m4Persp(0.58, cw / ch, 0.1, 30.0);
        const view = m4LookAt(camPos, [0, midY + 0.04, 0], [0, 1, 0]);
        const vp = m4Mul(proj, view);
        gl.uniform3fv(this.loc.uCamPos, camPos);

        // Character root model matrix: scale * basis(WoW -> GL)
        let charRoot = m4Mul(m4Scale(sc), M_WOW2GL);
        if (this.creature) {
          const [x, y, z] = this.creature.center;
          charRoot = m4Mul(charRoot, m4Trans(-x, -y, -z));
        }
        const charMvp = m4Mul(vp, charRoot);
        const visSet = this.creature ? null : this._visibleSubIds(cm, this.visuals);
        const hairTex = this.texMap.get(cm.hairFid) || this.fallbackTex;
        const cloakTex = (this.visuals?.cloakTex && this.texMap.get(this.visuals.cloakTex)) || this.fallbackTex;

        this._drawGpu(this.charGpu, charMvp, charRoot, sub => {
          if (this.creature) return this.texMap.get(sub.tfid) || this.fallbackTex;
          if (!visSet.has(sub.id)) return null;
          if (sub.tt === 1) return this.skinGlTex;
          if (sub.tt === 6) return hairTex;
          if (sub.tt === 2) return cloakTex;
          if (sub.tt === 0 && sub.tfid && this.texMap.has(sub.tfid)) return this.texMap.get(sub.tfid);
          return this.skinGlTex;
        });

        // Attached 3D equipment (Helm, Shoulders, Weapons, Shield)
        for (const att of this.attDraws) {
          const itemModel = m4Mul(charRoot, att.attMat);
          const itemMvp = m4Mul(vp, itemModel);
          this._drawGpu(att.gpu, itemMvp, itemModel, (_sub, idx) => att.subTexes[idx] || att.tex || this.fallbackTex);
        }
      }

      this.rafId = requestAnimationFrame(t => this._render(t));
    }

    _bindPointer() {
      const el = this.canvas;
      const onDown = e => {
        this.dragging = true;
        this.lastX = e.clientX;
        this.lastY = e.clientY;
        el.setPointerCapture?.(e.pointerId);
      };
      const onMove = e => {
        if (!this.dragging) return;
        const dx = e.clientX - this.lastX;
        const dy = e.clientY - this.lastY;
        this.lastX = e.clientX;
        this.lastY = e.clientY;
        this.yaw -= dx * 0.011;
        this.dirty = true;
        this.pitch = Math.max(-0.35, Math.min(0.48, this.pitch + dy * 0.007));
      };
      const onUp = () => { this.dragging = false; };
      const onWheel = e => {
        e.preventDefault();
        this.zoom(e.deltaY > 0 ? 0.18 : -0.18);
      };
      el.addEventListener('pointerdown', onDown);
      el.addEventListener('pointermove', onMove);
      el.addEventListener('pointerup', onUp);
      el.addEventListener('pointercancel', onUp);
      el.addEventListener('wheel', onWheel, { passive: false });
      this._unbind = () => {
        el.removeEventListener('pointerdown', onDown);
        el.removeEventListener('pointermove', onMove);
        el.removeEventListener('pointerup', onUp);
        el.removeEventListener('pointercancel', onUp);
        el.removeEventListener('wheel', onWheel);
      };
    }

    _startLoop() {
      this.rafId = requestAnimationFrame(t => this._render(t));
    }

    toggleSpin() {
      this.autoSpin = !this.autoSpin;
      return this.autoSpin;
    }

    zoom(delta) {
      this.dist = Math.max(1.6, Math.min(6.5, this.dist + delta));
      this.dirty = true;
    }

    resetView() {
      this.yaw = this.creature?.yaw ?? 0.14;
      this.dirty = true;
      this.pitch = 0.04;
      this.dist = 3.55;
    }

    dispose() {
      this.disposed = true;
      if (this.rafId) cancelAnimationFrame(this.rafId);
      this._unbind?.();
      if (this.gl) {
        this._freeMesh(this.charGpu);
        for (const d of this.attDraws) this._freeMesh(d.gpu);
        for (const tex of this.texMap.values()) this.gl.deleteTexture(tex);
        if (this.skinGlTex) this.gl.deleteTexture(this.skinGlTex);
        if (this.fallbackTex) this.gl.deleteTexture(this.fallbackTex);
        this.gl.deleteProgram(this.prog);
        if (this.creature) this.gl.getExtension('WEBGL_lose_context')?.loseContext();
      }
      this.texMap.clear();
      this.attDraws = [];
    }
  }

  window.Wow3DViewer = Wow3DViewer;
})();
