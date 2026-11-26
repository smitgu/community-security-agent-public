// GLSL for the globe. Everything is drawn additively on a dark page so that
// overlapping light reads as intensity, and the bloom pass turns it into glow.

export const nodeVertex = /* glsl */ `
  attribute float size;
  attribute vec3 color;
  attribute float alpha;
  attribute float pulse;
  uniform float uTime;
  uniform float uPixelRatio;
  varying vec3 vColor;
  varying float vAlpha;
  varying float vFacing;
  varying float vPulse;
  void main() {
    vec4 world = modelMatrix * vec4(position, 1.0);
    vec3 n = normalize(world.xyz);
    vFacing = dot(n, normalize(cameraPosition - world.xyz));
    vec4 mv = viewMatrix * world;
    float wobble = 1.0 + 0.32 * pulse * (0.5 + 0.5 * sin(uTime * 3.2 + position.x * 7.0));
    gl_PointSize = size * wobble * uPixelRatio * (5.4 / -mv.z);
    gl_Position = projectionMatrix * mv;
    vColor = color;
    vAlpha = alpha;
    vPulse = pulse;
  }
`

export const nodeFragment = /* glsl */ `
  varying vec3 vColor;
  varying float vAlpha;
  varying float vFacing;
  varying float vPulse;
  uniform float uBackDim;
  void main() {
    vec2 c = gl_PointCoord - 0.5;
    float d = length(c);
    if (d > 0.5) discard;
    float core = smoothstep(0.11, 0.0, d);
    float ring = smoothstep(0.03, 0.0, abs(d - 0.2)) * 0.35;
    float halo = pow(smoothstep(0.5, 0.0, d), 2.4);
    float front = smoothstep(-0.45, 0.2, vFacing);
    float a = (core * 1.0 + ring + halo * 0.6) * vAlpha * mix(uBackDim, 1.0, front);
    gl_FragColor = vec4(vColor * (0.55 + core * 1.5 + ring), a);
  }
`

// Dot-matrix skin of the sphere. Dots light up around active clusters.
export const dotsVertex = /* glsl */ `
  uniform float uPixelRatio;
  uniform vec4 uHeat[48];
  uniform int uHeatCount;
  varying float vFacing;
  varying float vHeat;
  void main() {
    vec4 world = modelMatrix * vec4(position, 1.0);
    vFacing = dot(normalize(world.xyz), normalize(cameraPosition - world.xyz));
    float h = 0.0;
    for (int i = 0; i < 48; i++) {
      if (i >= uHeatCount) break;
      float d = distance(normalize(position), uHeat[i].xyz);
      h += uHeat[i].w * exp(-d * d * 38.0);
    }
    vHeat = clamp(h, 0.0, 1.6);
    vec4 mv = viewMatrix * world;
    gl_PointSize = (1.35 + vHeat * 1.4) * uPixelRatio * (3.4 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }
`

export const dotsFragment = /* glsl */ `
  uniform vec3 uBase;
  uniform vec3 uHot;
  varying float vFacing;
  varying float vHeat;
  void main() {
    vec2 c = gl_PointCoord - 0.5;
    if (length(c) > 0.5) discard;
    float front = smoothstep(-0.2, 0.35, vFacing);
    float rim = 1.0 - abs(vFacing);
    vec3 col = mix(uBase, uHot, clamp(vHeat, 0.0, 1.0));
    float a = (0.16 + 0.55 * vHeat + 0.18 * rim) * mix(0.1, 1.0, front);
    gl_FragColor = vec4(col, a);
  }
`

export const shellVertex = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vView;
  void main() {
    vec4 world = modelMatrix * vec4(position, 1.0);
    vNormal = normalize(mat3(modelMatrix) * normal);
    vView = normalize(cameraPosition - world.xyz);
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`

export const shellFragment = /* glsl */ `
  uniform vec3 uColor;
  uniform vec3 uRim;
  uniform float uOpacity;
  varying vec3 vNormal;
  varying vec3 vView;
  void main() {
    float f = 1.0 - max(dot(vNormal, vView), 0.0);
    float rim = pow(f, 4.0);
    vec3 col = mix(uColor, uRim, rim);
    gl_FragColor = vec4(col, uOpacity + rim * 0.35);
  }
`

// Moving light particles along arcs. Positions are written on the CPU.
export const particleVertex = /* glsl */ `
  attribute float size;
  attribute vec4 rgba;
  uniform float uPixelRatio;
  varying vec4 vRgba;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    gl_PointSize = size * uPixelRatio * (5.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
    vRgba = rgba;
  }
`

export const particleFragment = /* glsl */ `
  varying vec4 vRgba;
  void main() {
    vec2 c = gl_PointCoord - 0.5;
    float d = length(c);
    if (d > 0.5) discard;
    float a = pow(smoothstep(0.5, 0.0, d), 1.8);
    gl_FragColor = vec4(vRgba.rgb * (0.7 + a), a * vRgba.a);
  }
`

export const starVertex = /* glsl */ `
  attribute float size;
  attribute float phase;
  uniform float uTime;
  uniform float uPixelRatio;
  varying float vTw;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    vTw = 0.55 + 0.45 * sin(uTime * 0.7 + phase);
    gl_PointSize = size * uPixelRatio;
    gl_Position = projectionMatrix * mv;
  }
`

export const starFragment = /* glsl */ `
  varying float vTw;
  void main() {
    vec2 c = gl_PointCoord - 0.5;
    float d = length(c);
    if (d > 0.5) discard;
    gl_FragColor = vec4(vec3(0.62, 0.72, 1.0), smoothstep(0.5, 0.0, d) * 0.5 * vTw);
  }
`
