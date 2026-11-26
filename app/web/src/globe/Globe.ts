import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js'
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js'
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js'
import { LineMaterial } from 'three/addons/lines/LineMaterial.js'
import { LineSegments2 } from 'three/addons/lines/LineSegments2.js'
import { LineSegmentsGeometry } from 'three/addons/lines/LineSegmentsGeometry.js'
import type { Emphasis } from '../emphasis'
import { Covered } from './covered'
import {
  dotsFragment,
  dotsVertex,
  nodeFragment,
  nodeVertex,
  particleFragment,
  particleVertex,
  shellFragment,
  shellVertex,
  starFragment,
  starVertex,
} from './shaders'

type NodeKind =
  | 'cluster'
  | 'org'
  | 'component'
  | 'threat'
  | 'actor'
  | 'technique'
  | 'ioc'
  | 'module'
  | 'member'
  | 'request'

export interface GNode {
  id: string
  kind: NodeKind
  label: string
  sublabel?: string
  color: string
  position: [number, number, number]
  size: number
  alpha?: number
  pulse?: number
  labelPriority?: number // 0 = never, higher shows first
  ring?: 'chokepoint' | 'priority' | 'focus' | null
}

type EdgeStyle = 'solid' | 'dashed' | 'dotted'
export interface GEdge {
  id: string
  from: string
  to: string
  color: string
  style: EdgeStyle
  opacity: number
  lift?: number
}

interface FlowParticle {
  src: string
  dst: string
  usd: number
  asset: string
  sanctioned?: boolean
}

interface ScreenPos {
  x: number
  y: number
  visible: boolean
}

/** The part of the screen the panels leave uncovered, in pixels. */
export interface FreeRect {
  left: number
  top: number
  right: number
  bottom: number
}

const ASSET_COLORS: Record<string, string> = {
  ETH: '#a9dcff',
  WETH: '#a9dcff',
  USDC: '#6dffcf',
  USDT: '#5dffb0',
  DAI: '#ffe08a',
  USDe: '#d6c2ff',
  stETH: '#7fb2ff',
  wstETH: '#7fb2ff',
  WBTC: '#ffb86b',
}

const MAX_NODES = 1400
const MAX_FLOWS = 900
const TRAIL = 7
// the emphasis: how harm would travel (red) and where a countermeasure acts (green)
export const RISK = '#ff2d55'
export const GUARD = '#8dff6a'
const RISK_LIFT = 0.14
const GUARD_LIFT = 0.04
const HOP_SECONDS = 0.85
const tmpV = new THREE.Vector3()
const tmpA = new THREE.Vector3()
const tmpB = new THREE.Vector3()

/** Point on an arc from a to b that rises above the sphere in the middle. */
function arcPoint(a: THREE.Vector3, b: THREE.Vector3, t: number, lift: number, out: THREE.Vector3) {
  const ra = a.length()
  const rb = b.length()
  tmpA.copy(a).divideScalar(ra || 1)
  tmpB.copy(b).divideScalar(rb || 1)
  let d = THREE.MathUtils.clamp(tmpA.dot(tmpB), -1, 1)
  if (d < -0.995) {
    tmpB.x += 0.05
    tmpB.normalize()
    d = tmpA.dot(tmpB)
  }
  const om = Math.acos(d)
  if (om < 1e-4) {
    out.copy(tmpA)
  } else {
    const s = Math.sin(om)
    const w1 = Math.sin((1 - t) * om) / s
    const w2 = Math.sin(t * om) / s
    out.set(tmpA.x * w1 + tmpB.x * w2, tmpA.y * w1 + tmpB.y * w2, tmpA.z * w1 + tmpB.z * w2).normalize()
  }
  const r = ra * (1 - t) + rb * t + lift * Math.sin(Math.PI * t) * (0.35 + om / Math.PI)
  return out.multiplyScalar(r)
}

// The halo sprite spans HALO_SIZE world units; the sphere's edge sits at
// 1 / (HALO_SIZE / 2) of the sprite's radius.
const HALO_SIZE = 3.4

/** Soft atmosphere: transparent inside the sphere, brightest at the limb, fading outward. */
function haloTexture(): THREE.Texture {
  const c = document.createElement('canvas')
  c.width = c.height = 512
  const g = c.getContext('2d')!
  const edge = 2 / HALO_SIZE // sphere radius as a fraction of the sprite radius
  const grd = g.createRadialGradient(256, 256, 0, 256, 256, 256)
  grd.addColorStop(0, 'rgba(60,120,255,0)')
  grd.addColorStop(edge * 0.8, 'rgba(60,120,255,0)')
  grd.addColorStop(edge * 0.95, 'rgba(70,135,255,0.035)')
  grd.addColorStop(edge, 'rgba(90,155,255,0.14)')
  grd.addColorStop(edge + 0.04, 'rgba(70,135,255,0.085)')
  grd.addColorStop(edge + 0.11, 'rgba(55,115,245,0.04)')
  grd.addColorStop(edge + 0.22, 'rgba(45,95,230,0.013)')
  grd.addColorStop(1, 'rgba(40,90,220,0)')
  g.fillStyle = grd
  g.fillRect(0, 0, 512, 512)
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  return t
}

/** Deep-space backdrop: a dim blue glow behind the globe fading to black. */
function backgroundTexture(): THREE.Texture {
  const c = document.createElement('canvas')
  c.width = c.height = 1024
  const g = c.getContext('2d')!
  const grd = g.createRadialGradient(560, 470, 20, 520, 512, 720)
  grd.addColorStop(0, '#0d1d44')
  grd.addColorStop(0.35, '#061230')
  grd.addColorStop(0.7, '#020716')
  grd.addColorStop(1, '#010309')
  g.fillStyle = grd
  g.fillRect(0, 0, 1024, 1024)
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  return t
}

function ringTexture(): THREE.Texture {
  const c = document.createElement('canvas')
  c.width = c.height = 256
  const g = c.getContext('2d')!
  g.translate(128, 128)
  g.strokeStyle = 'rgba(255,255,255,0.95)'
  g.lineWidth = 5
  g.beginPath()
  g.arc(0, 0, 100, 0, Math.PI * 2)
  g.stroke()
  g.lineWidth = 3
  g.setLineDash([14, 12])
  g.beginPath()
  g.arc(0, 0, 118, 0, Math.PI * 2)
  g.stroke()
  g.setLineDash([])
  for (let i = 0; i < 4; i++) {
    g.rotate(Math.PI / 2)
    g.beginPath()
    g.moveTo(0, -84)
    g.lineTo(0, -66)
    g.stroke()
  }
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  return t
}

interface Flow {
  a: THREE.Vector3
  b: THREE.Vector3
  lift: number
  t: number
  speed: number
  size: number
  color: THREE.Color
  delay: number
  self: boolean
  alive: boolean
  pulse?: boolean
}

export class Globe {
  readonly container: HTMLElement
  private renderer: THREE.WebGLRenderer
  private scene = new THREE.Scene()
  private camera: THREE.PerspectiveCamera
  private controls: OrbitControls
  private composer: EffectComposer
  private bloom: UnrealBloomPass
  private root = new THREE.Group() // rotates
  private clock = new THREE.Clock()
  private raf = 0
  private pixelRatio = Math.min(window.devicePixelRatio, 2)

  private nodeMat: THREE.ShaderMaterial
  private nodeGeom = new THREE.BufferGeometry()
  private nodes: GNode[] = []
  private nodeIndex = new Map<string, number>()
  private highlightSet: Set<string> | null = null

  private emphasis: Emphasis | null = null
  private free: FreeRect | null = null
  private emphasisGroup = new THREE.Group()
  private emphasisRings = new Map<string, THREE.Sprite>()
  private emphasisTags = new Map<string, HTMLDivElement>()
  private pulseClock = 0
  private home = 5.3 // the camera distance to return to when nothing is emphasized

  private dotsMat: THREE.ShaderMaterial
  private heat: THREE.Vector4[] = Array.from({ length: 48 }, () => new THREE.Vector4())

  private edgeGroup = new THREE.Group()
  private edges: GEdge[] = []
  private linkGroup = new THREE.Group()

  private flows: Flow[] = []
  private particleGeom = new THREE.BufferGeometry()
  private particleMat: THREE.ShaderMaterial

  private rings = new Map<string, THREE.Sprite>()
  private ringTex = ringTexture()
  private starMat: THREE.ShaderMaterial
  private halo: THREE.Sprite

  private labelLayer: HTMLDivElement
  private labelEls = new Map<string, HTMLDivElement>()
  private covered = new Covered() // a label under a window is hidden

  // where the globe's centre sits on screen, as fractions of the width and height from the middle
  private shift = new THREE.Vector2()
  private shiftTarget = new THREE.Vector2()
  private homeShift = 0 // the horizontal shift to return to when nothing is emphasized
  private spin = 0.035
  private spinTarget = 0.035
  private camDirTarget: THREE.Vector3 | null = null
  private hold = false
  private camTarget: number | null = null
  private dragging = false
  private hoverId: string | null = null
  private ro: ResizeObserver

  onSelect: (id: string | null) => void = () => {}
  onFrame: () => void = () => {}

  constructor(container: HTMLElement) {
    this.container = container
    const w = container.clientWidth
    const h = container.clientHeight
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' })
    this.renderer.setPixelRatio(this.pixelRatio)
    this.renderer.setSize(w, h)
    this.renderer.setClearColor(0x01030a, 1)
    this.scene.background = backgroundTexture()
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping
    this.renderer.toneMappingExposure = 1.05
    container.appendChild(this.renderer.domElement)

    this.camera = new THREE.PerspectiveCamera(38, w / h, 0.05, 200)
    this.camera.position.set(0, 0.9, 5.3)

    this.controls = new OrbitControls(this.camera, this.renderer.domElement)
    this.controls.enableDamping = true
    this.controls.dampingFactor = 0.06
    // drag turns the globe; right- or middle-drag (or Shift-drag, or two fingers) and the arrow keys move the view
    this.controls.enablePan = true
    this.controls.screenSpacePanning = true
    this.controls.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN }
    this.controls.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN }
    window.addEventListener('keydown', this.onKey)
    this.controls.minDistance = 2.0
    this.controls.maxDistance = 9
    this.controls.rotateSpeed = 0.55
    this.controls.zoomSpeed = 0.7
    this.controls.addEventListener('start', () => {
      this.dragging = true
      this.camTarget = null
      this.camDirTarget = null
    })
    this.controls.addEventListener('end', () => (this.dragging = false))

    this.root.rotation.x = 0.18
    this.scene.add(this.root)

    // ---- stars
    const starCount = 2600
    const sp = new Float32Array(starCount * 3)
    const ss = new Float32Array(starCount)
    const sph = new Float32Array(starCount)
    for (let i = 0; i < starCount; i++) {
      const v = new THREE.Vector3().randomDirection().multiplyScalar(30 + Math.random() * 50)
      sp.set([v.x, v.y, v.z], i * 3)
      ss[i] = Math.random() < 0.06 ? 2.6 : 0.6 + Math.random() * 1.3
      sph[i] = Math.random() * 6.28
    }
    const sg = new THREE.BufferGeometry()
    sg.setAttribute('position', new THREE.BufferAttribute(sp, 3))
    sg.setAttribute('size', new THREE.BufferAttribute(ss, 1))
    sg.setAttribute('phase', new THREE.BufferAttribute(sph, 1))
    this.starMat = new THREE.ShaderMaterial({
      vertexShader: starVertex,
      fragmentShader: starFragment,
      uniforms: { uTime: { value: 0 }, uPixelRatio: { value: this.pixelRatio } },
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    })
    this.scene.add(new THREE.Points(sg, this.starMat))

    // ---- core shell (dark glass with a fresnel rim)
    const shell = new THREE.Mesh(
      new THREE.SphereGeometry(0.985, 96, 96),
      new THREE.ShaderMaterial({
        vertexShader: shellVertex,
        fragmentShader: shellFragment,
        uniforms: {
          uColor: { value: new THREE.Color('#01040d') },
          uRim: { value: new THREE.Color('#2a63d8') },
          uOpacity: { value: 0.6 },
        },
        transparent: true,
        depthWrite: false,
      }),
    )
    shell.renderOrder = -2
    this.root.add(shell)

    // ---- atmosphere: a camera-facing halo that starts at the limb and fades out
    this.halo = new THREE.Sprite(
      new THREE.SpriteMaterial({ map: haloTexture(), transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending }),
    )
    this.halo.renderOrder = -1
    this.scene.add(this.halo)

    // ---- dot matrix
    const dotCount = 9000
    const dp = new Float32Array(dotCount * 3)
    const golden = Math.PI * (3 - Math.sqrt(5))
    for (let i = 0; i < dotCount; i++) {
      const y = 1 - (i / (dotCount - 1)) * 2
      const r = Math.sqrt(1 - y * y)
      const th = golden * i
      dp.set([Math.cos(th) * r, y, Math.sin(th) * r], i * 3)
    }
    const dg = new THREE.BufferGeometry()
    dg.setAttribute('position', new THREE.BufferAttribute(dp, 3))
    this.dotsMat = new THREE.ShaderMaterial({
      vertexShader: dotsVertex,
      fragmentShader: dotsFragment,
      uniforms: {
        uPixelRatio: { value: this.pixelRatio },
        uHeat: { value: this.heat },
        uHeatCount: { value: 0 },
        uBase: { value: new THREE.Color('#3d6ec4') },
        uHot: { value: new THREE.Color('#9fe6ff') },
      },
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    })
    this.root.add(new THREE.Points(dg, this.dotsMat))

    // ---- latitude hairlines
    for (const lat of [-0.6, -0.3, 0, 0.3, 0.6]) {
      const r = Math.cos(lat) * 1.003
      const pts = []
      for (let i = 0; i <= 160; i++) {
        const a = (i / 160) * Math.PI * 2
        pts.push(new THREE.Vector3(Math.cos(a) * r, Math.sin(lat) * 1.003, Math.sin(a) * r))
      }
      const l = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineBasicMaterial({ color: '#2b5fb0', transparent: true, opacity: lat === 0 ? 0.22 : 0.08, depthWrite: false, blending: THREE.AdditiveBlending }),
      )
      this.root.add(l)
    }

    // ---- orbit ring for off-chain services
    const orbitPts = []
    for (let i = 0; i <= 256; i++) {
      const a = (i / 256) * Math.PI * 2
      const x = Math.cos(a) * 1.62
      const z0 = Math.sin(a) * 1.62
      const tilt = THREE.MathUtils.degToRad(18)
      orbitPts.push(new THREE.Vector3(x, z0 * Math.sin(tilt), z0 * Math.cos(tilt)))
    }
    const orbit = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints(orbitPts),
      new THREE.LineDashedMaterial({ color: '#7d8cff', transparent: true, opacity: 0.22, dashSize: 0.03, gapSize: 0.025, depthWrite: false, blending: THREE.AdditiveBlending }),
    )
    orbit.computeLineDistances()
    this.root.add(orbit)

    // ---- nodes
    this.nodeMat = new THREE.ShaderMaterial({
      vertexShader: nodeVertex,
      fragmentShader: nodeFragment,
      uniforms: { uTime: { value: 0 }, uPixelRatio: { value: this.pixelRatio }, uBackDim: { value: 0.16 } },
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    })
    for (const [name, size] of [['position', 3], ['color', 3], ['size', 1], ['alpha', 1], ['pulse', 1]] as const) {
      this.nodeGeom.setAttribute(name, new THREE.BufferAttribute(new Float32Array(MAX_NODES * size), size))
    }
    this.nodeGeom.setDrawRange(0, 0)
    const pts = new THREE.Points(this.nodeGeom, this.nodeMat)
    pts.frustumCulled = false
    pts.renderOrder = 5
    this.root.add(pts)

    this.root.add(this.linkGroup)
    this.root.add(this.edgeGroup)
    this.root.add(this.emphasisGroup)

    // ---- particles
    const pc = MAX_FLOWS * TRAIL
    this.particleGeom.setAttribute('position', new THREE.BufferAttribute(new Float32Array(pc * 3), 3))
    this.particleGeom.setAttribute('size', new THREE.BufferAttribute(new Float32Array(pc), 1))
    this.particleGeom.setAttribute('rgba', new THREE.BufferAttribute(new Float32Array(pc * 4), 4))
    this.particleMat = new THREE.ShaderMaterial({
      vertexShader: particleVertex,
      fragmentShader: particleFragment,
      uniforms: { uPixelRatio: { value: this.pixelRatio } },
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    })
    const pp = new THREE.Points(this.particleGeom, this.particleMat)
    pp.frustumCulled = false
    pp.renderOrder = 6
    this.root.add(pp)

    // ---- post
    this.composer = new EffectComposer(this.renderer)
    this.composer.addPass(new RenderPass(this.scene, this.camera))
    this.bloom = new UnrealBloomPass(new THREE.Vector2(w, h), 0.85, 0.55, 0.12)
    this.composer.addPass(this.bloom)
    this.composer.addPass(new OutputPass())

    // ---- labels
    this.labelLayer = document.createElement('div')
    this.labelLayer.className = 'globe-labels'
    container.appendChild(this.labelLayer)

    // ---- input
    const el = this.renderer.domElement
    el.addEventListener('pointermove', this.handleMove)
    el.addEventListener('click', this.handleClick)
    el.addEventListener('pointerleave', () => this.setHover(null))

    this.ro = new ResizeObserver(() => this.resize())
    this.ro.observe(container)
    this.loop()
  }

  // ================================================================ public
  setNodes(nodes: GNode[]) {
    this.nodes = nodes.slice(0, MAX_NODES)
    this.nodeIndex.clear()
    this.nodes.forEach((n, i) => this.nodeIndex.set(n.id, i))
    this.writeNodes()
    this.syncRings()
    this.syncLabels()
    this.rebuildEdges()
    this.buildEmphasis()
  }

  setEdges(edges: GEdge[]) {
    this.edges = edges
    this.rebuildEdges()
  }

  /** Aggregated cluster-to-cluster value links from the chain monitor. */
  setLinks(links: { src: string; dst: string; usd: number }[], colorOf: (id: string) => string) {
    for (const c of this.linkGroup.children) {
      ;(c as THREE.LineSegments).geometry.dispose()
    }
    this.linkGroup.clear()
    const pos: number[] = []
    const col: number[] = []
    const max = Math.max(1, ...links.map((l) => l.usd))
    const ca = new THREE.Color()
    const cb = new THREE.Color()
    for (const l of links) {
      if (l.src === l.dst) continue
      const ia = this.nodeIndex.get(l.src)
      const ib = this.nodeIndex.get(l.dst)
      if (ia === undefined || ib === undefined) continue
      const a = new THREE.Vector3(...this.nodes[ia].position)
      const b = new THREE.Vector3(...this.nodes[ib].position)
      const strength = 0.08 + 0.42 * Math.sqrt(Math.log10(1 + l.usd) / Math.log10(1 + max))
      ca.set(colorOf(l.src))
      cb.set(colorOf(l.dst))
      const seg = 28
      let prev = arcPoint(a, b, 0, 0.16, new THREE.Vector3()).clone()
      for (let i = 1; i <= seg; i++) {
        const t = i / seg
        const p = arcPoint(a, b, t, 0.16, new THREE.Vector3()).clone()
        pos.push(prev.x, prev.y, prev.z, p.x, p.y, p.z)
        const t0 = (i - 1) / seg
        const fade0 = Math.sin(Math.PI * t0) * 0.6 + 0.4
        const fade1 = Math.sin(Math.PI * t) * 0.6 + 0.4
        const c0 = ca.clone().lerp(cb, t0)
        const c1 = ca.clone().lerp(cb, t)
        col.push(c0.r, c0.g, c0.b, strength * fade0, c1.r, c1.g, c1.b, strength * fade1)
        prev = p
      }
    }
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
    g.setAttribute('color', new THREE.Float32BufferAttribute(col, 4))
    const m = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending })
    const ls = new THREE.LineSegments(g, m)
    ls.renderOrder = 2
    this.linkGroup.add(ls)
  }

  /** Brightness of each cluster's region on the dot matrix (0..~1.5). */
  setHeat(entries: { id: string; value: number }[]) {
    let k = 0
    for (const e of entries) {
      if (k >= 48) break
      const i = this.nodeIndex.get(e.id)
      if (i === undefined) continue
      const p = new THREE.Vector3(...this.nodes[i].position).normalize()
      this.heat[k].set(p.x, p.y, p.z, e.value)
      k++
    }
    this.dotsMat.uniforms.uHeatCount.value = k
  }

  pushFlows(flows: FlowParticle[], spreadSeconds = 10) {
    for (const f of flows) {
      const ia = this.nodeIndex.get(f.src)
      const ib = this.nodeIndex.get(f.dst)
      if (ia === undefined || ib === undefined) continue
      let slot = this.flows.findIndex((x) => !x.alive)
      if (slot < 0) {
        if (this.flows.length >= MAX_FLOWS) continue
        slot = this.flows.length
        this.flows.push({} as Flow)
      }
      const a = new THREE.Vector3(...this.nodes[ia].position)
      const b = new THREE.Vector3(...this.nodes[ib].position)
      const mag = Math.log10(Math.max(f.usd, 1))
      const self = f.src === f.dst
      const color = new THREE.Color(f.sanctioned ? '#ff3355' : ASSET_COLORS[f.asset] ?? '#cfe6ff')
      this.flows[slot] = {
        a,
        b,
        lift: 0.16,
        t: 0,
        speed: self ? 0.7 : 0.16 + Math.random() * 0.08 - (mag - 4) * 0.012,
        size: THREE.MathUtils.clamp((mag - 4.1) * 7.5 + 4, 3.5, 26),
        color,
        delay: Math.random() * spreadSeconds,
        self,
        alive: true,
      }
    }
  }

  /** Bring forward what is being looked at: the path along which harm would reach the organization in
   *  red (dashed where the link is not established), where the recommended countermeasures act in green,
   *  and the camera swung and zoomed to frame them inside the part of the screen the panels leave free.
   *  null returns to the whole map. */
  setEmphasis(e: Emphasis | null, free?: FreeRect) {
    const moved = e?.focus.join() !== this.emphasis?.focus.join() || JSON.stringify(free ?? null) !== JSON.stringify(this.free)
    this.emphasis = e
    this.free = free ?? null
    this.highlightSet = e ? new Set(e.nodes) : null
    // the chain's value links step back while a path is shown
    this.linkGroup.visible = !this.emphasized()
    this.writeNodes()
    this.rebuildEdges()
    this.buildEmphasis()
    if (!moved) return
    this.pulseClock = Infinity // the first pulses start right away
    if (e) this.frame(e.focus, free)
    else {
      this.hold = false
      this.camTarget = this.home
      this.shiftTarget.set(this.homeShift, 0)
    }
  }

  /** Swing the camera round to face a node (and optionally zoom); the slow rotation carries on. */
  focus(id: string, distance?: number, sideAngle = 0) {
    const i = this.nodeIndex.get(id)
    if (i === undefined) return
    this.root.updateMatrixWorld()
    const dir = new THREE.Vector3(...this.nodes[i].position).applyMatrix4(this.root.matrixWorld).normalize()
    // look slightly past the node so it floats off-centre, above the globe's edge
    if (sideAngle) dir.applyAxisAngle(new THREE.Vector3(0, 1, 0), sideAngle)
    // stay clear of the poles, where orbiting would flip
    dir.y = THREE.MathUtils.clamp(dir.y, -0.8, 0.8)
    this.camDirTarget = dir.normalize()
    if (distance) this.camTarget = distance
  }

  /** Shift the globe horizontally on screen (fraction of width; + moves it right). */
  setShift(fraction: number) {
    this.homeShift = fraction
    if (!this.emphasis) this.shiftTarget.set(fraction, 0)
  }

  zoomTo(distance: number) {
    this.home = distance
    if (!this.emphasis) this.camTarget = distance
  }

  screenPosition(id: string): ScreenPos | null {
    const i = this.nodeIndex.get(id)
    if (i === undefined) return null
    return this.project(new THREE.Vector3(...this.nodes[i].position))
  }

  /** Move the view sideways by a share of what is on screen. */
  pan(dx: number, dy: number) {
    const h = 2 * Math.tan((this.camera.fov * Math.PI) / 360) * this.camera.position.distanceTo(this.controls.target)
    const off = new THREE.Vector3().setFromMatrixColumn(this.camera.matrix, 0).multiplyScalar(dx * h)
      .add(new THREE.Vector3().setFromMatrixColumn(this.camera.matrix, 1).multiplyScalar(dy * h))
    this.camera.position.add(off)
    this.controls.target.add(off)
  }

  private onKey = (ev: KeyboardEvent) => {
    const step: Record<string, [number, number]> = { ArrowLeft: [-0.08, 0], ArrowRight: [0.08, 0], ArrowUp: [0, 0.08], ArrowDown: [0, -0.08] }
    if (!step[ev.key] || (ev.target instanceof Element && ev.target.closest('input, textarea, select, [contenteditable]'))) return
    ev.preventDefault()
    this.pan(...step[ev.key])
  }

  dispose() {
    window.removeEventListener('keydown', this.onKey)
    cancelAnimationFrame(this.raf)
    this.ro.disconnect()
    this.renderer.dispose()
    this.container.innerHTML = ''
  }

  // ============================================================== internal
  /** Whether a path or a countermeasure is drawn (a plain selection only brings nodes forward). */
  private emphasized() {
    return !!(this.emphasis?.risk.length || this.emphasis?.guard.length)
  }

  /** Swing and zoom the camera so these nodes fill the free part of the view; the rotation pauses
   *  until cleared. */
  private frame(ids: string[], free?: FreeRect) {
    this.root.updateMatrixWorld()
    const pts = ids
      .map((id) => this.nodeIndex.get(id))
      .filter((i): i is number => i !== undefined)
      .map((i) => new THREE.Vector3(...this.nodes[i].position).applyMatrix4(this.root.matrixWorld))
    if (!pts.length) return
    // centred in the free part, far enough that every node is inside it with a margin, close enough
    // to see one up close
    const w = this.container.clientWidth
    const h = this.container.clientHeight
    const { left, top, right, bottom } = free ?? { left: 0, top: 0, right: w, bottom: h }
    this.shiftTarget.set((left + right) / 2 / w - 0.5, (top + bottom) / 2 / h - 0.5)
    const tan = Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)) * 0.85
    const tanH = tan * ((right - left) / h)
    const tanV = tan * ((bottom - top) / h)
    const fit = (dir: THREE.Vector3) => {
      const across = new THREE.Vector3().crossVectors(this.camera.up, dir).normalize()
      const up = new THREE.Vector3().crossVectors(dir, across)
      let dist = 0
      for (const p of pts) {
        const depth = p.dot(dir)
        dist = Math.max(dist, depth + Math.abs(p.dot(across)) / tanH, depth + Math.abs(p.dot(up)) / tanV, depth + 1.6)
      }
      // where the middle of the nodes' spread falls on screen, as seen from that distance
      const mid = (v: THREE.Vector3) => {
        const s = pts.map((p) => p.dot(v) / (dist - p.dot(dir)))
        return (Math.min(...s) + Math.max(...s)) / 2
      }
      return { dist, across, up, x: mid(across), y: mid(up) }
    }
    const dir = pts.reduce((acc, p) => acc.add(p.clone().normalize()), new THREE.Vector3())
    if (dir.lengthSq() < 1e-6) dir.copy(pts[0])
    dir.normalize()
    // aim at the middle of the spread rather than the average, so a lone far node and a close cluster
    // share the view evenly; a few orbiting steps settle it
    for (let step = 0; step < 4; step++) {
      // stay clear of the poles, where orbiting would flip
      dir.y = THREE.MathUtils.clamp(dir.y, -0.8, 0.8)
      dir.normalize()
      if (step === 3) break
      const f = fit(dir)
      dir.addScaledVector(f.across, f.x).addScaledVector(f.up, f.y)
    }
    this.camDirTarget = dir
    this.hold = true
    // zoom in as far as the nodes allow; zoom out past the usual distance only when they lie far apart
    this.camTarget = THREE.MathUtils.clamp(fit(dir).dist, 2.8, 7.5)
  }

  private arcPoints(from: string, to: string, lift: number, out: number[]) {
    const ia = this.nodeIndex.get(from)
    const ib = this.nodeIndex.get(to)
    if (ia === undefined || ib === undefined) return
    const a = new THREE.Vector3(...this.nodes[ia].position)
    const b = new THREE.Vector3(...this.nodes[ib].position)
    const seg = 36
    let prev = arcPoint(a, b, 0, lift, new THREE.Vector3()).clone()
    for (let i = 1; i <= seg; i++) {
      const p = arcPoint(a, b, i / seg, lift, new THREE.Vector3()).clone()
      out.push(prev.x, prev.y, prev.z, p.x, p.y, p.z)
      prev = p
    }
  }

  private buildEmphasis() {
    for (const c of this.emphasisGroup.children) {
      const l = c as LineSegments2
      l.geometry.dispose()
      l.material.dispose()
    }
    this.emphasisGroup.clear()
    const e = this.emphasis
    const lines = { known: [] as number[], open: [] as number[], guard: [] as number[] }
    for (const h of e?.risk ?? []) this.arcPoints(h.from, h.to, RISK_LIFT, h.known ? lines.known : lines.open)
    for (const g of e?.guard ?? []) if (g.to) this.arcPoints(g.at, g.to, GUARD_LIFT, lines.guard)
    const w = this.container.clientWidth
    const h = this.container.clientHeight
    for (const [key, color, width, dashed] of [
      ['known', RISK, 4, false],
      ['open', RISK, 4, true],
      ['guard', GUARD, 3.2, false],
    ] as const) {
      if (!lines[key].length) continue
      const geom = new LineSegmentsGeometry().setPositions(lines[key])
      const mat = new LineMaterial({ color, linewidth: width, dashed, dashSize: 0.06, gapSize: 0.045, transparent: true,
        depthWrite: false, blending: THREE.AdditiveBlending })
      mat.resolution.set(w, h)
      const line = new LineSegments2(geom, mat)
      if (dashed) line.computeLineDistances()
      line.renderOrder = 4
      this.emphasisGroup.add(line)
    }
    this.syncEmphasisMarks()
  }

  /** A red ring on the subject, a green ring and a tag naming the countermeasure where one acts. */
  private syncEmphasisMarks() {
    const e = this.emphasis
    const rings = new Map<string, 'risk' | 'guard'>()
    if (e?.subject) rings.set(`risk:${e.subject}`, 'risk')
    const tags = new Map<string, string[]>()
    for (const g of e?.guard ?? []) {
      rings.set(`guard:${g.at}`, 'guard')
      tags.set(g.at, [...(tags.get(g.at) ?? []), g.label])
    }
    for (const [key, s] of this.emphasisRings) {
      if (rings.has(key)) continue
      this.root.remove(s)
      s.material.dispose()
      this.emphasisRings.delete(key)
    }
    for (const [key, kind] of rings) {
      const i = this.nodeIndex.get(key.slice(key.indexOf(':') + 1))
      if (i === undefined) continue
      let s = this.emphasisRings.get(key)
      if (!s) {
        s = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.ringTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }))
        s.renderOrder = 8
        s.material.color.set(kind === 'risk' ? RISK : GUARD)
        this.emphasisRings.set(key, s)
        this.root.add(s)
      }
      const n = this.nodes[i]
      s.position.set(...n.position)
      s.userData = { base: (0.06 + n.size * 0.0035) * (kind === 'risk' ? 1.3 : 1.6), kind }
    }
    for (const [id, el] of this.emphasisTags) {
      if (tags.has(id)) continue
      el.remove()
      this.emphasisTags.delete(id)
    }
    for (const [id, labels] of tags) {
      let el = this.emphasisTags.get(id)
      if (!el) {
        el = document.createElement('div')
        el.className = 'gtag'
        this.labelLayer.appendChild(el)
        this.emphasisTags.set(id, el)
      }
      el.textContent = (labels.length > 3 ? [...labels.slice(0, 2), `+${labels.length - 2} more`] : labels).join('\n')
    }
  }

  /** Pulses run along the red path from where harm starts towards the organization, hop after hop. */
  private emitPulses() {
    const risk = this.emphasis?.risk ?? []
    const depth = new Map<string, number>()
    for (let pass = 0; pass < risk.length; pass++) {
      let changed = false
      for (const h of risk) {
        const d = (depth.get(h.from) ?? 0) + 1
        if (d > (depth.get(h.to) ?? 0) && d <= risk.length) {
          depth.set(h.to, d)
          changed = true
        }
      }
      if (!changed) break
    }
    const red = new THREE.Color(RISK)
    let last = 0
    for (const h of risk) {
      const ia = this.nodeIndex.get(h.from)
      const ib = this.nodeIndex.get(h.to)
      if (ia === undefined || ib === undefined) continue
      let slot = this.flows.findIndex((x) => !x.alive)
      if (slot < 0) {
        if (this.flows.length >= MAX_FLOWS) break
        slot = this.flows.length
        this.flows.push({} as Flow)
      }
      const delay = (depth.get(h.from) ?? 0) * HOP_SECONDS
      last = Math.max(last, delay + HOP_SECONDS)
      this.flows[slot] = {
        a: new THREE.Vector3(...this.nodes[ia].position),
        b: new THREE.Vector3(...this.nodes[ib].position),
        lift: RISK_LIFT,
        t: 0,
        speed: 1 / HOP_SECONDS,
        size: h.known ? 11 : 8,
        color: h.known ? red : red.clone().multiplyScalar(0.5),
        delay,
        self: false,
        alive: true,
        pulse: true,
      }
    }
    // the next wave starts once this one has reached the organization
    this.pulseClock = -last
  }

  private colorFor(n: GNode, out: THREE.Color) {
    out.set(n.color)
    return out
  }

  private writeNodes() {
    const pos = this.nodeGeom.getAttribute('position') as THREE.BufferAttribute
    const col = this.nodeGeom.getAttribute('color') as THREE.BufferAttribute
    const size = this.nodeGeom.getAttribute('size') as THREE.BufferAttribute
    const alpha = this.nodeGeom.getAttribute('alpha') as THREE.BufferAttribute
    const pulse = this.nodeGeom.getAttribute('pulse') as THREE.BufferAttribute
    const c = new THREE.Color()
    this.nodes.forEach((n, i) => {
      pos.setXYZ(i, ...n.position)
      this.colorFor(n, c)
      col.setXYZ(i, c.r, c.g, c.b)
      size.setX(i, n.size)
      let a = n.alpha ?? 1
      if (this.highlightSet && !this.highlightSet.has(n.id)) a *= 0.16
      if (n.id === this.hoverId) a = Math.min(1.6, a * 1.6)
      alpha.setX(i, a)
      pulse.setX(i, n.pulse ?? 0)
    })
    for (const att of [pos, col, size, alpha, pulse]) att.needsUpdate = true
    this.nodeGeom.setDrawRange(0, this.nodes.length)
  }

  private rebuildEdges() {
    for (const c of this.edgeGroup.children) {
      const l = c as THREE.LineSegments
      l.geometry.dispose()
      ;(l.material as THREE.Material).dispose()
    }
    this.edgeGroup.clear()
    const byStyle: Record<EdgeStyle, { pos: number[]; col: number[] }> = {
      solid: { pos: [], col: [] },
      dashed: { pos: [], col: [] },
      dotted: { pos: [], col: [] },
    }
    const c = new THREE.Color()
    for (const e of this.edges) {
      const ia = this.nodeIndex.get(e.from)
      const ib = this.nodeIndex.get(e.to)
      if (ia === undefined || ib === undefined) continue
      const a = new THREE.Vector3(...this.nodes[ia].position)
      const b = new THREE.Vector3(...this.nodes[ib].position)
      let op = e.opacity
      if (this.highlightSet) {
        // under an emphasis the scene's own links step back behind the red and green ones
        const inside = this.highlightSet.has(e.from) && this.highlightSet.has(e.to)
        op *= !inside ? 0.12 : this.emphasized() ? 0.35 : 1
      }
      c.set(e.color)
      const seg = 30
      const bucket = byStyle[e.style]
      let prev = arcPoint(a, b, 0, e.lift ?? 0.08, new THREE.Vector3()).clone()
      for (let i = 1; i <= seg; i++) {
        const p = arcPoint(a, b, i / seg, e.lift ?? 0.08, new THREE.Vector3()).clone()
        bucket.pos.push(prev.x, prev.y, prev.z, p.x, p.y, p.z)
        bucket.col.push(c.r, c.g, c.b, op, c.r, c.g, c.b, op)
        prev = p
      }
    }
    for (const style of ['solid', 'dashed', 'dotted'] as EdgeStyle[]) {
      const { pos, col } = byStyle[style]
      if (!pos.length) continue
      const g = new THREE.BufferGeometry()
      g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
      g.setAttribute('color', new THREE.Float32BufferAttribute(col, 4))
      const m =
        style === 'solid'
          ? new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending })
          : new THREE.LineDashedMaterial({
              vertexColors: true,
              transparent: true,
              depthWrite: false,
              blending: THREE.AdditiveBlending,
              dashSize: style === 'dashed' ? 0.035 : 0.008,
              gapSize: style === 'dashed' ? 0.025 : 0.02,
            })
      const ls = new THREE.LineSegments(g, m)
      if (style !== 'solid') ls.computeLineDistances()
      ls.renderOrder = 3
      this.edgeGroup.add(ls)
    }
  }

  private syncRings() {
    const want = new Set(this.nodes.filter((n) => n.ring).map((n) => n.id))
    for (const [id, s] of this.rings) {
      if (!want.has(id)) {
        this.root.remove(s)
        s.material.dispose()
        this.rings.delete(id)
      }
    }
    for (const n of this.nodes) {
      if (!n.ring) continue
      let s = this.rings.get(n.id)
      if (!s) {
        s = new THREE.Sprite(
          new THREE.SpriteMaterial({ map: this.ringTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }),
        )
        s.renderOrder = 7
        this.rings.set(n.id, s)
        this.root.add(s)
      }
      s.position.set(...n.position)
      const color = n.ring === 'chokepoint' ? '#ffd27a' : n.ring === 'priority' ? '#ff4f7a' : '#ffffff'
      s.material.color.set(color)
      s.userData = { base: 0.05 + n.size * 0.0035, kind: n.ring }
    }
  }

  private syncLabels() {
    const want = new Set(this.nodes.filter((n) => (n.labelPriority ?? 0) > 0).map((n) => n.id))
    for (const [id, el] of this.labelEls) {
      if (!want.has(id)) {
        el.remove()
        this.labelEls.delete(id)
      }
    }
    for (const n of this.nodes) {
      if (!want.has(n.id)) continue
      let el = this.labelEls.get(n.id)
      if (!el) {
        el = document.createElement('div')
        el.className = 'glabel'
        this.labelLayer.appendChild(el)
        this.labelEls.set(n.id, el)
      }
      el.dataset.kind = n.kind
      el.style.setProperty('--c', n.color)
      el.innerHTML = `<span class="t">${escapeHtml(n.label)}</span>${n.sublabel ? `<span class="s">${escapeHtml(n.sublabel)}</span>` : ''}`
    }
  }

  private project(local: THREE.Vector3): ScreenPos {
    const world = tmpV.copy(local).applyMatrix4(this.root.matrixWorld)
    const visible = !this.occluded(world)
    const ndc = world.clone().project(this.camera)
    const w = this.container.clientWidth
    const h = this.container.clientHeight
    return { x: (ndc.x * 0.5 + 0.5) * w, y: (-ndc.y * 0.5 + 0.5) * h, visible: visible && ndc.z < 1 }
  }

  /** True when the unit sphere hides `world` from the camera. */
  private occluded(world: THREE.Vector3) {
    const o = this.camera.position
    const d = world.clone().sub(o)
    const len = d.length()
    d.divideScalar(len)
    const b = o.dot(d)
    const c = o.lengthSq() - 0.97 * 0.97
    const disc = b * b - c
    if (disc < 0) return false
    const t = -b - Math.sqrt(disc)
    return t > 0 && t < len - 0.02
  }

  private pick(x: number, y: number): string | null {
    let best: string | null = null
    let bestD = matchMedia('(pointer: coarse)').matches ? 30 : 18 // a fingertip is broader than a cursor
    this.root.updateMatrixWorld()
    for (const n of this.nodes) {
      if ((n.alpha ?? 1) < 0.05) continue
      const s = this.project(new THREE.Vector3(...n.position))
      if (!s.visible) continue
      const d = Math.hypot(s.x - x, s.y - y) - Math.min(8, n.size * 0.3)
      if (d < bestD) {
        bestD = d
        best = n.id
      }
    }
    return best
  }

  private setHover(id: string | null) {
    if (id === this.hoverId) return
    this.hoverId = id
    this.renderer.domElement.style.cursor = id ? 'pointer' : 'grab'
    this.writeNodes()
  }

  private handleMove = (e: PointerEvent) => {
    if (this.dragging) return
    const r = this.renderer.domElement.getBoundingClientRect()
    this.setHover(this.pick(e.clientX - r.left, e.clientY - r.top))
  }

  private handleClick = (e: MouseEvent) => {
    const r = this.renderer.domElement.getBoundingClientRect()
    this.onSelect(this.pick(e.clientX - r.left, e.clientY - r.top))
  }

  private resize() {
    const w = this.container.clientWidth
    const h = this.container.clientHeight
    if (!w || !h) return
    this.camera.aspect = w / h
    this.camera.setViewOffset(w, h, -this.shift.x * w, -this.shift.y * h, w, h)
    this.camera.updateProjectionMatrix()
    this.renderer.setSize(w, h)
    this.composer.setSize(w, h)
    this.bloom.setSize(w, h)
    for (const c of this.emphasisGroup.children) (c as LineSegments2).material.resolution.set(w, h)
  }

  private loop = () => {
    this.raf = requestAnimationFrame(this.loop)
    const dt = Math.min(this.clock.getDelta(), 0.05)
    const t = this.clock.elapsedTime
    this.nodeMat.uniforms.uTime.value = t
    this.starMat.uniforms.uTime.value = t

    // rotation
    this.spin += (this.spinTarget * (this.hoverId ? 0.15 : 1) - this.spin) * Math.min(1, dt * 2)
    if (!this.dragging && !this.hold) {
      this.root.rotation.y += this.spin * dt
    }
    const t0 = this.controls.target
    if ((this.camDirTarget || this.camTarget !== null) && t0.lengthSq() > 1e-6) {
      const back = t0.clone().multiplyScalar(Math.min(1, dt * 3))
      t0.sub(back)
      this.camera.position.sub(back)
    } else if (t0.length() > 2.5) {
      const over = t0.clone().setLength(t0.length() - 2.5)
      t0.sub(over)
      this.camera.position.sub(over)
    }
    if (this.camDirTarget) {
      const len = this.camera.position.length()
      const cur = this.camera.position.clone().normalize()
      const next = cur.lerp(this.camDirTarget, Math.min(1, dt * 2.4)).normalize()
      this.camera.position.copy(next.multiplyScalar(len))
      if (cur.angleTo(this.camDirTarget) < 0.002) this.camDirTarget = null
    }
    if (this.camTarget !== null) {
      const len = this.camera.position.length()
      const nl = len + (this.camTarget - len) * Math.min(1, dt * 2.2)
      this.camera.position.multiplyScalar(nl / len)
      if (Math.abs(nl - this.camTarget) < 0.005) this.camTarget = null
    }
    if (this.shift.distanceTo(this.shiftTarget) > 1e-4) {
      this.shift.lerp(this.shiftTarget, Math.min(1, dt * 3))
      const w = this.container.clientWidth
      const h = this.container.clientHeight
      this.camera.setViewOffset(w, h, -this.shift.x * w, -this.shift.y * h, w, h)
    }
    this.controls.update()
    // keep the halo's inner edge on the sphere's silhouette at any zoom
    const d = this.camera.position.length()
    const limb = 1 / Math.sqrt(Math.max(1e-3, 1 - 1 / (d * d)))
    this.halo.scale.setScalar(HALO_SIZE * limb)
    this.root.updateMatrixWorld()

    // rings
    for (const s of [...this.rings.values(), ...this.emphasisRings.values()]) {
      const base = s.userData.base as number
      const slow = s.userData.kind === 'chokepoint' || s.userData.kind === 'guard'
      const k = slow ? 0.5 + 0.5 * Math.sin(t * 2.4) : 0.5 + 0.5 * Math.sin(t * 4)
      const sc = base * (1 + 0.18 * k)
      s.scale.set(sc, sc, sc)
      s.material.opacity = 0.55 + 0.45 * k
      s.material.rotation = t * (slow ? -0.6 : 0.9)
    }

    if (this.emphasis?.risk.length) {
      this.pulseClock += dt
      if (this.pulseClock > 0.8) this.emitPulses()
    }
    this.updateParticles(dt)
    this.updateLabels()
    this.updateTags()
    this.composer.render()
    this.onFrame()
  }

  private updateParticles(dt: number) {
    const pos = this.particleGeom.getAttribute('position') as THREE.BufferAttribute
    const size = this.particleGeom.getAttribute('size') as THREE.BufferAttribute
    const rgba = this.particleGeom.getAttribute('rgba') as THREE.BufferAttribute
    let k = 0
    const p = new THREE.Vector3()
    const recede = this.emphasized() ? 0.2 : 1
    for (const f of this.flows) {
      if (!f.alive) continue
      const fade = f.pulse ? 1 : recede
      if (f.delay > 0) {
        f.delay -= dt
        continue
      }
      f.t += f.speed * dt
      if (f.t >= 1) {
        f.alive = false
        continue
      }
      if (f.self) {
        // a ripple at the node: grows and fades
        p.copy(f.a).multiplyScalar(1.01)
        pos.setXYZ(k, p.x, p.y, p.z)
        size.setX(k, f.size * (0.6 + f.t * 2.2))
        rgba.setXYZW(k, f.color.r, f.color.g, f.color.b, (1 - f.t) * 0.55 * fade)
        k++
        continue
      }
      for (let j = 0; j < TRAIL; j++) {
        const tt = f.t - j * 0.018
        if (tt < 0) break
        arcPoint(f.a, f.b, tt, f.lift, p)
        pos.setXYZ(k, p.x, p.y, p.z)
        const fall = 1 - j / TRAIL
        size.setX(k, f.size * (j === 0 ? 1 : 0.55 * fall))
        const edge = Math.min(1, tt * 8, (1 - tt) * 6)
        rgba.setXYZW(k, f.color.r, f.color.g, f.color.b, (j === 0 ? 1 : 0.5 * fall) * edge * fade)
        k++
      }
    }
    for (const att of [pos, size, rgba]) att.needsUpdate = true
    this.particleGeom.setDrawRange(0, k)
  }

  private updateTags() {
    for (const [id, el] of this.emphasisTags) {
      const i = this.nodeIndex.get(id)
      const p = i === undefined ? null : this.project(new THREE.Vector3(...this.nodes[i].position))
      const leftwards = !!p && !!this.free && p.x > (this.free.left + this.free.right) / 2
      const shown = !!p?.visible && !this.covered.hits(el, p.x + (leftwards ? 10 : -10), p.y + 18, leftwards)
      el.classList.toggle('on', shown)
      if (shown) el.style.transform = `translate(${(p!.x + (leftwards ? 10 : -10)).toFixed(1)}px, ${(p!.y + 18).toFixed(1)}px)${leftwards ? ' translateX(-100%)' : ''}`
    }
  }

  private updateLabels() {
    if (!this.labelEls.size) return
    const placed: { x: number; y: number }[] = []
    const items: { id: string; pr: number; s: ScreenPos }[] = []
    for (const [id] of this.labelEls) {
      const i = this.nodeIndex.get(id)
      if (i === undefined) continue
      const n = this.nodes[i]
      const s = this.project(new THREE.Vector3(...n.position))
      let pr = n.labelPriority ?? 0
      if (id === this.hoverId) pr += 100
      if (this.highlightSet?.has(id)) pr += 20
      items.push({ id, pr, s })
    }
    items.sort((a, b) => b.pr - a.pr)
    for (const it of items) {
      const el = this.labelEls.get(it.id)!
      let show = it.s.visible
      if (show && this.highlightSet && !this.highlightSet.has(it.id) && it.id !== this.hoverId) show = false
      if (show && placed.some((q) => Math.abs(q.x - it.s.x) < 92 && Math.abs(q.y - it.s.y) < 22)) show = false
      // its box starts at its node, 9 px above it (.glabel's margin)
      if (show && this.covered.hits(el, it.s.x, it.s.y - 9)) show = false
      if (show) {
        placed.push(it.s)
        el.style.transform = `translate(${it.s.x.toFixed(1)}px, ${it.s.y.toFixed(1)}px)`
        el.classList.add('on')
        el.classList.toggle('hover', it.id === this.hoverId)
      } else {
        el.classList.remove('on')
      }
    }
  }
}

function escapeHtml(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!)
}
