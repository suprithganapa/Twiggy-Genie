/** The Genie sculpture: a fluted terracotta form, lit from the upper left, with no gloss.
 *  One WebGL context draws every orb on the page and is copied into each canvas, so opening views never leaks contexts. */
export type Rgb = [number, number, number];
export interface Clay { base: Rgb; light: Rgb; deep: Rgb; turn: number; twist: number; depth: number; wobble: number; level: number; time: number; flutes: number }

const VERTEX = `#version 300 es
in vec2 at; out vec2 p; void main() { p = at; gl_Position = vec4(at, 0., 1.); }`;
const FRAGMENT = `#version 300 es
precision highp float;
in vec2 p; out vec4 colour;
uniform vec3 base, light, deep; uniform float turn, twist, depth, wobble, level, time, flutes, radius;
float hash(vec2 q) { q = fract(q * vec2(123.34, 456.21)); q += dot(q, q + 45.32); return fract(q.x * q.y); }
float noise(vec2 q) { vec2 i = floor(q), f = fract(q); f = f * f * (3. - 2. * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y); }
void main() {
  float a = atan(p.y, p.x);
  float edge = radius * (1. + wobble * (.022 * sin(a * 3. + time * .7) + .016 * sin(a * 2. - time * .5)) + level * .035 * sin(a * 9. + time * 8.));
  vec2 q = p / edge; float d = length(q), soft = fwidth(d) * 1.2, cover = 1. - smoothstep(1. - soft, 1., d);
  if (cover <= 0.) { colour = vec4(0); return; }
  vec3 n = vec3(q, sqrt(max(0., 1. - d * d)));
  // Flutes run pole to pole and lean with the twist, as if the clay had been turned by hand.
  float tilt = .28; vec3 m = vec3(n.x, n.y * cos(tilt) - n.z * sin(tilt), n.y * sin(tilt) + n.z * cos(tilt));
  float lon = atan(m.x, m.z) + twist * m.y + turn, ring = sqrt(max(0., 1. - m.y * m.y)), fade = smoothstep(.05, .75, ring);
  float phase = lon * flutes, h = cos(phase) * .5 + .5, slope = -sin(phase);
  vec3 across = normalize(vec3(m.z, 0., -m.x) + 1e-4);
  across = vec3(across.x, across.y * cos(tilt) + across.z * sin(tilt), -across.y * sin(tilt) + across.z * cos(tilt));
  float grain = noise(p * 70.) * .6 + noise(p * 190.) * .4 - .5;
  vec3 s = normalize(n - across * slope * depth * fade + grain * .05);
  float lit = dot(s, normalize(vec3(-.5, .68, .62))) * .5 + .5;
  lit = lit * lit * (1. - .3 * fade * (1. - h) * depth) + grain * .035;
  float bounce = max(0., -n.y) * .10 * (1. - n.z);
  vec3 c = lit < .5 ? mix(deep, base, smoothstep(.02, .5, lit)) : mix(base, light, smoothstep(.5, 1.05, lit));
  c += base * bounce;
  colour = vec4(c, 1.) * cover;
}`;

let shared: { gl: WebGL2RenderingContext; canvas: HTMLCanvasElement; at: Record<string, WebGLUniformLocation | null> } | null | undefined;
function renderer() {
  if (shared !== undefined && !shared?.gl.isContextLost()) return shared;
  const canvas = document.createElement("canvas"), gl = canvas.getContext("webgl2", { premultipliedAlpha: true, antialias: false });
  if (!gl) return (shared = null);
  const program = gl.createProgram()!;
  for (const [kind, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]] as const) { const sh = gl.createShader(kind)!; gl.shaderSource(sh, source); gl.compileShader(sh); gl.attachShader(program, sh); }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return (shared = null);
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const at = gl.getAttribLocation(program, "at"); gl.enableVertexAttribArray(at); gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
  return (shared = { gl, canvas, at: Object.fromEntries(["base", "light", "deep", "turn", "twist", "depth", "wobble", "level", "time", "flutes", "radius"].map((k) => [k, gl.getUniformLocation(program, k)])) });
}

/** Draws the form centred in `g`, `R` pixels in radius. Falls back to a plain shaded sphere where WebGL is unavailable. */
export function sculpt(g: CanvasRenderingContext2D, c: number, R: number, clay: Clay) {
  const css = (v: Rgb) => `rgb(${v.map(Math.round).join(",")})`, r = renderer();
  if (!r) {
    const body = g.createRadialGradient(c - R * 0.4, c - R * 0.5, R * 0.1, c, c, R * 1.05);
    body.addColorStop(0, css(clay.light)); body.addColorStop(0.5, css(clay.base)); body.addColorStop(1, css(clay.deep));
    g.fillStyle = body; g.beginPath(); g.arc(c, c, R, 0, 7); g.fill();
    return;
  }
  const { gl, canvas, at } = r, side = Math.ceil(c * 2);
  if (canvas.width !== side) canvas.width = canvas.height = side;
  gl.viewport(0, 0, side, side);
  for (const k of ["base", "light", "deep"] as const) gl.uniform3f(at[k], clay[k][0] / 255, clay[k][1] / 255, clay[k][2] / 255);
  for (const k of ["turn", "twist", "depth", "wobble", "level", "time", "flutes"] as const) gl.uniform1f(at[k], clay[k]);
  gl.uniform1f(at.radius, R / c);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  g.drawImage(canvas, 0, 0);
}

/** Reads a colour token. The canvas follows the theme because it draws with the same tokens as the page. */
export function token(name: string): Rgb {
  let hex = getComputedStyle(document.documentElement).getPropertyValue(name).trim().slice(1);
  if (hex.length === 3) hex = [...hex].map((x) => x + x).join("");
  return [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16)) as Rgb;
}
export const blend = (a: Rgb, b: Rgb, t: number) => a.map((v, i) => v + (b[i] - v) * t) as Rgb;
