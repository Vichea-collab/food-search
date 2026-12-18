/* The basketball "slingshot" for the photo dialog: the photo waits at the lower left, you pull it back, let go, and it
   flies in an arc towards the hoop. Through the rim = it is uploaded. Written for this app; the idea (pull back, aim
   dots, rim and net) follows the "Basketball Style File Upload" snippet from aduok-code-snippets.

   The loop moves the elements directly (transform), so React never re-renders while the photo flies. */

/** Where the rim sits inside the hoop block (px, the block is HOOP_W wide; the CSS and the SVG use the same numbers). */
export const HOOP_W = 320;
export const RIM = { cx: 160, cy: 130, half: 46 };

const G = 1100;          // gravity, px/s²
const BALL_R = 14;       // the photo bounces as if it were a 28 px disc
const POST_R = 4;        // the two ends of the rim
const DOTS = 22;

const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));

export interface ShotParts {
  stage: HTMLElement;
  ball: HTMLElement;
  caption: HTMLElement;
  hoop: HTMLElement;
  net: SVGElement;
  zone: HTMLElement;
  dots: HTMLElement[];
  aim: SVGSVGElement;
  band: SVGLineElement;
  arrow: SVGLineElement;
  head: SVGPathElement;
}

export interface ShotEvents {
  /** the photo went through the rim */
  onScore: () => void;
  /** the photo missed and is on its way back */
  onMiss: () => void;
  /** the photo has dropped through the net and faded: nothing more to show */
  onSettled: () => void;
}

type Mode = "idle" | "drag" | "flying" | "returning";

export class ShotEngine {
  private mode: Mode = "idle";
  private x = 0; private y = 0; private vx = 0; private vy = 0;
  private rot = 0; private spin = 0; private t = 0;
  private scored = false; private guided = false; private onFloor = false; private fading = false;
  private fromX = 0; private fromY = 0; private fromRot = 0; private back = 0;

  private w = 0; private h = 0;
  private homeX = 0; private homeY = 0;
  private cx = 0; private rimY = 0; private restY = 0;
  private maxPull = 130; private k = 7;

  private ready = false;
  private pointerId: number | null = null;
  private raf = 0; private last = 0;
  private timers = new Set<number>();
  private readonly reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  constructor(private p: ShotParts, private ev: ShotEvents) {
    const b = p.ball;
    b.addEventListener("pointerdown", this.onDown);
    b.addEventListener("pointermove", this.onMove);
    b.addEventListener("pointerup", this.onUp);
    b.addEventListener("pointercancel", this.onUp);
    this.layout();
    this.raf = requestAnimationFrame(this.frame);
  }

  destroy() {
    cancelAnimationFrame(this.raf);
    this.timers.forEach((id) => clearTimeout(id));
    this.timers.clear();
    const b = this.p.ball;
    b.removeEventListener("pointerdown", this.onDown);
    b.removeEventListener("pointermove", this.onMove);
    b.removeEventListener("pointerup", this.onUp);
    b.removeEventListener("pointercancel", this.onUp);
  }

  /** Only a photo that has been chosen can be shot. */
  setReady(ready: boolean) { this.ready = ready; }

  /** Measures the stage and the hoop, and works out how hard a good shot has to be pulled. Call on every resize. */
  layout() {
    const s = this.p.stage.getBoundingClientRect();
    const hr = this.p.hoop.getBoundingClientRect();
    if (s.width < 50 || s.height < 50) return;   // not shown yet (the dialog is still opening)
    this.w = s.width; this.h = s.height;
    this.cx = hr.left - s.left + RIM.cx;
    this.rimY = hr.top - s.top + RIM.cy;
    this.restY = this.rimY + 62;
    this.maxPull = clamp(this.h * 0.27, 100, 130);
    this.homeX = clamp(this.w * 0.2, 54, this.w * 0.32);
    // leave room below the start to pull back by almost the full distance (a good shot is pulled mostly downwards)
    this.homeY = Math.max(this.rimY + 40, this.h - 24 - this.maxPull * 0.95);

    // an ideal shot from home climbs 80 px above the rim; a pull of about three quarters of the maximum should do it
    const apex = this.rimY - 80;
    const vy = Math.sqrt(2 * G * (this.homeY - apex));
    const air = vy / G + Math.sqrt((2 * (this.rimY - apex)) / G);
    const vx = (this.cx - this.homeX) / air;
    this.k = (Math.hypot(vx, vy) * 1.3) / this.maxPull;

    this.p.caption.style.left = `${this.homeX}px`;
    this.p.caption.style.top = `${this.homeY + 40}px`;
    if (this.mode === "idle") this.goHome(false);
  }

  /** Puts the photo back at the start (a different photo was chosen). */
  reset() { if (this.mode !== "flying" || !this.scored) this.goHome(true); }

  /** "Take the shot for me": a clean arc into the middle of the hoop. */
  autoShot() {
    if (!this.ready || this.mode !== "idle") return;
    const apex = this.rimY - 76;
    const vy = -Math.sqrt(2 * G * (this.y - apex));
    const air = -vy / G + Math.sqrt((2 * (this.rimY - apex)) / G);
    this.launch((this.cx - this.x) / air, vy, true);
  }

  /** The net swishes and the card lights up (also used when a photo is simply dropped onto the dialog). */
  swish() {
    const net = this.p.net;
    net.classList.remove("swish");
    void net.getBoundingClientRect();
    net.classList.add("swish");
    this.p.zone.classList.add("hot");
    this.later(() => this.p.zone.classList.remove("hot"), 700);
  }

  // ---------------------------------------------------------------------------

  private later(fn: () => void, ms: number) {
    const id = window.setTimeout(() => { this.timers.delete(id); fn(); }, ms);
    this.timers.add(id);
  }

  private render() {
    this.p.ball.style.transform = `translate(${this.x}px, ${this.y}px) rotate(${this.rot}deg)`;
  }

  private goHome(enter: boolean) {
    const b = this.p.ball;
    this.mode = "idle";
    this.x = this.homeX; this.y = this.homeY;
    this.vx = this.vy = 0; this.rot = 0; this.spin = 0;
    this.scored = false; this.fading = false;
    b.classList.remove("gone", "grab", "in-net", "enter");
    b.classList.add("idle");
    if (enter) { void b.offsetWidth; b.classList.add("enter"); }
    this.p.caption.style.opacity = "1";
    this.hideAim();
    this.render();
  }

  // ---- pulling back and letting go

  private onDown = (e: PointerEvent) => {
    if (!this.ready || this.mode !== "idle") return;
    e.preventDefault();
    try { this.p.ball.setPointerCapture(e.pointerId); } catch { /* still tracked on the element */ }
    this.pointerId = e.pointerId;
    this.mode = "drag";
    this.p.ball.classList.remove("idle", "enter");
    this.p.ball.classList.add("grab");
    this.p.caption.style.opacity = "0";
  };

  private onMove = (e: PointerEvent) => {
    if (this.pointerId !== e.pointerId) return;
    const r = this.p.stage.getBoundingClientRect();
    let dx = e.clientX - r.left - this.homeX;
    let dy = e.clientY - r.top - this.homeY;
    const d = Math.hypot(dx, dy);
    if (d > this.maxPull) { dx *= this.maxPull / d; dy *= this.maxPull / d; }
    dy = Math.min(dy, this.h - 24 - this.homeY);   // not below the floor
    this.x = this.homeX + dx; this.y = this.homeY + dy;
    this.rot = clamp(dx * 0.15, -20, 20);
    this.render();
    this.preview(-dx * this.k, -dy * this.k);
  };

  private onUp = (e: PointerEvent) => {
    if (this.pointerId !== e.pointerId) return;
    this.pointerId = null;
    this.hideAim();
    const dx = this.x - this.homeX, dy = this.y - this.homeY;
    if (Math.hypot(dx, dy) < 16) { this.goHome(false); return; }   // a tap, not a pull
    this.launch(-dx * this.k, -dy * this.k, false);
  };

  // ---- the flight

  /** While the photo falls towards the rim, a soft pull nudges it to the middle (the shot is forgiving). */
  private pullToHoop(x: number, y: number, vy: number) {
    if (vy > 0 && y > this.rimY - 54 && y < this.rimY + 6) {
      const dx = this.cx - x;
      if (Math.abs(dx) < 72) return dx * 6;
    }
    return 0;
  }

  private launch(vx: number, vy: number, guided: boolean) {
    this.mode = "flying";
    this.guided = guided;
    this.vx = vx; this.vy = vy; this.t = 0;
    this.scored = false; this.onFloor = false; this.fading = false;
    this.spin = this.reduceMotion ? 0 : (vx >= 0 ? 1 : -1) * (120 + Math.abs(vx) * 0.2);
    this.p.ball.classList.remove("idle", "enter", "grab");
    this.p.caption.style.opacity = "0";
    this.hideAim();
  }

  private bounceOff(px: number, py: number) {
    const dx = this.x - px, dy = this.y - py, d = Math.hypot(dx, dy), m = BALL_R + POST_R;
    if (d >= m || d < 0.001) return;
    const nx = dx / d, ny = dy / d;
    this.x += nx * (m - d); this.y += ny * (m - d);
    const into = this.vx * nx + this.vy * ny;
    if (into < 0) { this.vx -= 1.55 * into * nx; this.vy -= 1.55 * into * ny; this.spin *= -0.6; }
  }

  private score() {
    this.scored = true;
    this.vx *= 0.2;
    this.vy = Math.max(this.vy * 0.55, 120);
    this.p.ball.classList.add("in-net");   // from now on it drops behind the net, not in front of it
    this.swish();
    this.ev.onScore();
  }

  private miss() {
    this.p.zone.classList.remove("hot");
    this.mode = "returning";
    this.back = 0;
    this.fromX = this.x; this.fromY = this.y;
    this.rot = ((this.rot + 180) % 360 + 360) % 360 - 180;
    this.fromRot = this.rot;
    this.ev.onMiss();
  }

  private update(dt: number) {
    if (this.mode === "flying") {
      this.t += dt;
      if (!this.scored) {
        const prevY = this.y;
        if (!this.guided) this.vx += this.pullToHoop(this.x, this.y, this.vy) * dt;
        this.vy += G * dt;
        this.x += this.vx * dt; this.y += this.vy * dt;
        this.rot += this.spin * dt;
        if (!this.guided) {
          this.bounceOff(this.cx - RIM.half, this.rimY);
          this.bounceOff(this.cx + RIM.half, this.rimY);
        }
        if (prevY < this.rimY && this.y >= this.rimY && this.vy > 0 && Math.abs(this.x - this.cx) <= RIM.half - 5) this.score();
        if (!this.scored) {
          if (this.x < BALL_R + 6) { this.x = BALL_R + 6; this.vx = Math.abs(this.vx) * 0.5; }
          if (this.x > this.w - BALL_R - 6) { this.x = this.w - BALL_R - 6; this.vx = -Math.abs(this.vx) * 0.5; }
          const floor = this.h - BALL_R - 8;
          if (this.y > floor) {
            this.y = floor; this.vy = -this.vy * 0.45; this.vx *= 0.78; this.spin *= 0.7;
            if (Math.abs(this.vy) < 90) { this.vy = 0; this.onFloor = true; }
          }
          if (this.onFloor) this.vx *= 0.97;
          if ((this.onFloor && this.t > 0.4) || this.t > 3.5) this.miss();
        }
      } else {
        // through the net: slow, drift to the middle, settle, fade
        this.vy = Math.min(this.vy + 700 * dt, 260); this.vx = 0;
        this.x += (this.cx - this.x) * Math.min(1, 5 * dt);
        this.y += this.vy * dt;
        this.rot += (0 - this.rot) * Math.min(1, 4 * dt);
        if (this.y >= this.restY) {
          this.y = this.restY; this.vy = 0;
          if (!this.fading) {
            this.fading = true;
            this.p.ball.classList.add("gone");
            this.later(() => this.ev.onSettled(), 520);
          }
        }
      }
      this.render();
    } else if (this.mode === "returning") {
      this.back += dt / 0.5;
      const p = Math.min(1, this.back), e = 1 - Math.pow(1 - p, 3);
      this.x = this.fromX + (this.homeX - this.fromX) * e;
      this.y = this.fromY + (this.homeY - this.fromY) * e;
      this.rot = this.fromRot * (1 - e);
      this.render();
      if (p >= 1) this.goHome(false);
    }
  }

  private frame = (ts: number) => {
    const dt = Math.min(0.033, (ts - this.last) / 1000 || 0.016);
    this.last = ts;
    this.update(dt);
    this.raf = requestAnimationFrame(this.frame);
  };

  // ---- the aim preview: dots along the path, a dashed band back to the start, and an arrow

  private hideAim() {
    this.p.aim.style.display = "none";
    this.p.dots.forEach((d) => { d.hidden = true; });
  }

  private preview(vx: number, vy: number) {
    if (Math.hypot(vx, vy) / this.k < 12) { this.hideAim(); return; }
    let x = this.x, y = this.y, u = vx, v = vy, used = 0, onTarget = false;
    for (let n = 0; n < 300; n++) {
      u += this.pullToHoop(x, y, v) * (1 / 60); v += G / 60;
      const prev = y;
      x += u / 60; y += v / 60;
      if (prev < this.rimY && y >= this.rimY && Math.abs(x - this.cx) <= RIM.half - 5) onTarget = true;
      if (n % 5 === 4 && used < DOTS) {
        const d = this.p.dots[used++];
        d.hidden = false;
        d.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
        d.style.opacity = (0.95 - used * 0.03).toFixed(2);
      }
      if (v > 0 && y > this.rimY + 50) break;
      if (x < 0 || x > this.w) break;
    }
    for (let i = used; i < this.p.dots.length; i++) this.p.dots[i].hidden = true;

    const len = Math.hypot(vx, vy), ux = vx / len, uy = vy / len;
    const x0 = this.x + ux * 40, y0 = this.y + uy * 40;
    const x1 = x0 + ux * (40 + (len / this.k) * 0.6), y1 = y0 + uy * (40 + (len / this.k) * 0.6);
    const bx = x1 - ux * 16, by = y1 - uy * 16, qx = -uy * 9, qy = ux * 9;
    const { band, arrow, head, aim } = this.p;
    band.setAttribute("x1", String(this.homeX)); band.setAttribute("y1", String(this.homeY));
    band.setAttribute("x2", this.x.toFixed(1)); band.setAttribute("y2", this.y.toFixed(1));
    arrow.setAttribute("x1", x0.toFixed(1)); arrow.setAttribute("y1", y0.toFixed(1));
    arrow.setAttribute("x2", bx.toFixed(1)); arrow.setAttribute("y2", by.toFixed(1));
    head.setAttribute("d", `M${x1.toFixed(1)} ${y1.toFixed(1)} L${(bx + qx).toFixed(1)} ${(by + qy).toFixed(1)} L${(bx - qx).toFixed(1)} ${(by - qy).toFixed(1)} Z`);
    aim.classList.toggle("on", onTarget);
    aim.style.display = "";
  }
}
