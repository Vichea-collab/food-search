import {
  PET_MEET_REACTIONS, morphTargets, petCharacterMeta, restUsesWeb,
  type PetCharacterId, type PetRest,
} from "./petCharacters";

/* The animation loop of the header pets, ported from the PMS app's Angular component.
   It writes `transform` straight onto the elements every frame, so React never re-renders while they walk;
   React is only told (onChange) when a pet's artwork or props change (the shape-shifter morphing). */

export type PetState = "walk" | "idle" | "meet" | "trick" | PetRest;

const PET_STATES: PetState[] = [
  "walk", "idle", "meet", "trick",
  "swing", "hang", "dash", "slash", "fly", "morph", "dance", "nibble", "blast", "thunder", "shoot", "smash",
];

/** Skills big enough to deserve a full flash burst. */
const hasFlash = (rest: PetRest) => rest === "morph" || rest === "thunder" || rest === "smash";
/** The two web-slingers share one combined move pool. */
const isWebSlinger = (id: PetCharacterId) => id === "web-hero" || id === "web-heroine";

/** States that travel, and how fast relative to walking pace. Anything not listed happens on the spot. */
const MOVE_SPEED: Partial<Record<PetState, number>> = { walk: 1, swing: 1.9, dash: 3.6, fly: 2.3 };
/** How high above its walking line a skill sits. */
const LIFT: Partial<Record<PetState, number>> = { fly: 14, swing: 10, hang: 5 };
/** A skill that announces itself with an emoji as it starts. */
const SKILL_EMOJI: Partial<Record<PetState, string>> = {
  dance: "🎵", nibble: "🧀", blast: "💥", thunder: "⚡", shoot: "🎯", smash: "💥",
};

export interface Pet {
  key: string;
  /** Roster identity. Fixed: `character` is what it looks like right now, which the shape-shifter changes. */
  base: PetCharacterId;
  character: PetCharacterId;
  rest: PetRest;
  web: boolean;
  flash: boolean;
  arrow: boolean;
  reactions: string[];
  el: HTMLElement | null;
  bubble: HTMLElement | null;
  x: number; y: number; targetY: number;
  dir: 1 | -1;
  speed: number;
  state: PetState;
  stateUntil: number;
  meetUntil: number;
  holdUntil: number;
  placed: boolean;
  /** Its first move is always its skill, so you see what it does straight away. */
  debut: boolean;
}

const SPRITE_W = 22;
const SPRITE_H = 30;
/** The drawn legs stop this far above the bottom of the sprite box (36-unit drawing, feet at 33.4), so the feet land on the line. */
const FOOT_GAP = 2;
const LEFT_RESERVE = 6;
const BASE_SPEED = 34;   // px per second
const TRICK_MS = 800;

type Range = [number, number];
const WALK_MS: Range = [1800, 3600];
const IDLE_MS: Range = [1100, 2400];
const FIRST_WALK_MS: Range = [700, 1600];
const IDLE_CHANCE = 0.16;
const TRICK_CHANCE = 0.28;

const REST_MS: Record<PetRest, Range> = {
  swing: [2600, 4200], hang: [2400, 3800], dash: [1600, 2600], slash: [2600, 4200],
  fly: [2400, 4000], morph: [900, 900], dance: [2800, 4400], nibble: [2600, 4200],
  blast: [2400, 3800], thunder: [2600, 4200], shoot: [2600, 4000], smash: [3200, 4600],
};
const BUBBLE_MS = 1500;
const MEET_GAP = 26;
const MEET_MS = 2200;
const MEET_COOLDOWN_MS = 7000;
const MORPH_MS = 900;
const MORPH_SWAP_MS = 400;
const MORPH_HOLD_MS: Range = [6000, 11000];

const rand = (min: number, max: number) => min + Math.random() * (max - min);
const range = ([min, max]: Range) => rand(min, max);

export class PetEngine {
  pets: Pet[] = [];

  private wanted = false;       // allowed to run at all (set by the React side: enabled, wide screen, ...)
  private running = false;
  private frame: number | null = null;
  private maxX = 0;
  private lastTs = 0;
  private timers = new Set<number>();
  private resizeObserver: ResizeObserver | null = null;

  /** `host` is the lane the pets roam in. `onChange` fires when React must re-render the pets. */
  constructor(private host: HTMLElement, private onChange: () => void) {
    if (typeof ResizeObserver !== "undefined") {
      this.resizeObserver = new ResizeObserver(() => this.measure());
      this.resizeObserver.observe(host);
    }
    document.addEventListener("visibilitychange", this.sync);
    this.measure();
  }

  destroy() {
    this.stop();
    this.resizeObserver?.disconnect();
    document.removeEventListener("visibilitychange", this.sync);
    this.timers.forEach((id) => clearTimeout(id));
    this.timers.clear();
  }

  /** Turns the whole thing on or off (settings, screen size, reduced motion). */
  setAllowed(allowed: boolean) {
    this.wanted = allowed;
    this.sync();
  }

  /** Rebuilds the cast when the selection changes, keeping anyone who stays exactly where they stand. */
  setRoster(characters: PetCharacterId[]) {
    if (this.pets.map((p) => p.base).join(",") === characters.join(",")) return;
    const previous = new Map(this.pets.map((p) => [p.base, p]));
    this.pets = characters.map((c) => {
      const kept = previous.get(c);
      if (kept) return kept;
      return this.createPet(c);
    });
    this.onChange();
    this.measure();
    // someone added while the loop is already running needs a starting spot, or they would appear at the left edge
    if (this.running) this.pets.forEach((pet, i) => { if (!pet.placed) this.place(pet, i); });
  }

  /** React's ref callbacks hand the rendered elements back here. */
  linkSprite(pet: Pet, el: HTMLElement | null) {
    pet.el = el;
    if (el) this.applyStateClasses(pet);
  }
  linkBubble(pet: Pet, el: HTMLElement | null) { pet.bubble = el; }

  /** Click handler: a spin, a chirp and an emoji, then back to what it was doing. */
  trick(pet: Pet) {
    if (!this.running || pet.state === "trick") return;
    this.setState(pet, "trick", TRICK_MS);
    this.react(pet, pet.reactions[Math.floor(Math.random() * pet.reactions.length)]);
  }

  // ---------------------------------------------------------------------------

  private createPet(character: PetCharacterId): Pet {
    const meta = petCharacterMeta(character);
    return {
      key: character, base: character, character,
      rest: meta.rest,
      web: restUsesWeb(meta.rest),
      flash: hasFlash(meta.rest),
      arrow: meta.rest === "shoot",
      reactions: meta.reactions,
      el: null, bubble: null,
      x: 0, y: 0, targetY: 0, placed: false, debut: true,
      dir: Math.random() < 0.5 ? 1 : -1,
      speed: BASE_SPEED * (0.85 + Math.random() * 0.35),   // a little spread so a crowd does not march in lockstep
      state: "walk", stateUntil: 0, meetUntil: 0, holdUntil: 0,
    };
  }

  /** Starts or stops the loop from the current settings, visibility and size. */
  private sync = () => {
    const reduced = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
    const should = this.wanted && this.pets.length > 0 && !reduced && !document.hidden && this.maxX > LEFT_RESERVE + 20;
    if (should === this.running) return;
    if (should) this.start(); else this.stop();
  };

  private start() {
    this.running = true;
    this.host.style.visibility = "visible";
    this.pets.forEach((pet, i) => this.place(pet, i));
    this.lastTs = 0;
    this.frame = requestAnimationFrame(this.tick);
  }

  /** Gives a pet its starting spot (once) and sends it on its first walk. */
  private place(pet: Pet, index: number) {
    if (!pet.placed) { pet.x = this.startX(); pet.placed = true; }
    pet.x = Math.min(Math.max(pet.x, LEFT_RESERVE), this.maxX);
    this.setState(pet, "walk", range(FIRST_WALK_MS) + index * 350);
  }

  private stop() {
    this.running = false;
    if (this.frame !== null) { cancelAnimationFrame(this.frame); this.frame = null; }
    this.host.style.visibility = "hidden";
  }

  /** The strip the pets may roam. Too narrow a lane means no pets. */
  private measure() {
    this.maxX = Math.max(0, this.host.clientWidth - SPRITE_W);
    this.pets.forEach((pet) => {
      pet.targetY = this.restingY(pet);
      if (!pet.y) pet.y = pet.targetY;
      if (pet.x > this.maxX) pet.x = Math.max(LEFT_RESERVE, this.maxX);
    });
    this.sync();
  }

  private barHeight() { return this.host.clientHeight || 56; }

  private restingY(pet: Pet) {
    const baseline = Math.max(0, this.barHeight() - SPRITE_H + FOOT_GAP);   // feet on the bottom line of the lane
    return Math.max(0, baseline - (LIFT[pet.state] ?? 0));
  }

  private tick = (ts: number) => {
    if (!this.running) return;
    const dt = this.lastTs ? Math.min(64, ts - this.lastTs) / 1000 : 0;
    this.lastTs = ts;

    for (const pet of this.pets) {
      const factor = MOVE_SPEED[pet.state];
      if (factor) {
        pet.x += pet.dir * pet.speed * factor * dt;
        if (pet.x <= LEFT_RESERVE) { pet.x = LEFT_RESERVE; pet.dir = 1; }
        else if (pet.x >= this.maxX) { pet.x = this.maxX; pet.dir = -1; }
      }
      if (ts >= pet.stateUntil) this.nextState(pet);
      // ease towards the state's resting height instead of snapping
      pet.y += (pet.targetY - pet.y) * Math.min(1, dt * 6);
    }

    this.checkMeetings(ts);
    this.paint();
    this.frame = requestAnimationFrame(this.tick);
  };

  private paint() {
    for (const pet of this.pets) {
      if (pet.el) {
        const flipX = pet.dir === -1 ? -1 : 1;
        const flipY = pet.state === "hang" ? -1 : 1;
        pet.el.style.transform = `translate3d(${pet.x.toFixed(2)}px, ${pet.y.toFixed(2)}px, 0) scale(${flipX}, ${flipY})`;
      }
      // the bubble rides along above the sprite, unflipped
      if (pet.bubble) pet.bubble.style.transform = `translate3d(${pet.x.toFixed(2)}px, ${(pet.y - 13).toFixed(2)}px, 0)`;
    }
  }

  /** Two pets walking into each other stop, face each other and swap hearts (only pairs closing on each other). */
  private checkMeetings(ts: number) {
    for (let i = 0; i < this.pets.length; i++) {
      for (let j = i + 1; j < this.pets.length; j++) {
        const a = this.pets[i], b = this.pets[j];
        if (a.state !== "walk" || b.state !== "walk") continue;
        if (ts < a.meetUntil || ts < b.meetUntil) continue;
        const left = a.x <= b.x ? a : b;
        const right = a.x <= b.x ? b : a;
        if (right.x - left.x > MEET_GAP || left.dir !== 1 || right.dir !== -1) continue;
        this.greet(left, right, ts);
        return;   // one greeting at a time is plenty on a small bar
      }
    }
  }

  private greet(left: Pet, right: Pet, ts: number) {
    const emoji = PET_MEET_REACTIONS[Math.floor(Math.random() * PET_MEET_REACTIONS.length)];
    this.setState(left, "meet", MEET_MS);
    this.setState(right, "meet", MEET_MS);
    this.react(left, emoji);
    this.react(right, emoji);
    left.meetUntil = right.meetUntil = ts + MEET_MS + MEET_COOLDOWN_MS;
  }

  /** What a pet does next: mostly it just walks. */
  private nextState(pet: Pet) {
    if (pet.state === "meet") {
      pet.dir = pet.dir === 1 ? -1 : 1;   // say goodbye and head the other way, or they would just re-meet
      this.setState(pet, "walk", range(WALK_MS));
      return;
    }
    if (pet.state !== "walk") { this.setState(pet, "walk", range(WALK_MS)); return; }
    if (pet.debut) { pet.debut = false; this.doTrick(pet); return; }

    const roll = Math.random();
    if (roll < IDLE_CHANCE) this.setState(pet, "idle", range(IDLE_MS));
    else if (roll < IDLE_CHANCE + TRICK_CHANCE) this.doTrick(pet);
    else { pet.dir = Math.random() < 0.5 ? 1 : -1; this.setState(pet, "walk", range(WALK_MS)); }
  }

  /** Runs whatever this character does instead of walking. */
  private doTrick(pet: Pet) {
    const disguised = pet.character !== pet.base;
    // a shape-shifter in its own skin transforms; one whose borrowed time is up flashes back
    if (pet.rest === "morph" && (!disguised || performance.now() >= pet.holdUntil)) {
      this.setState(pet, "morph", MORPH_MS);
      this.later(() => this.swapForm(pet), MORPH_SWAP_MS);   // mid-flash is when it becomes the other character
      return;
    }
    // wearing someone else's shape means borrowing their trick; the two web-slingers share swing + hang
    const trick: PetRest = isWebSlinger(pet.character)
      ? (Math.random() < 0.5 ? "swing" : "hang")
      : disguised ? petCharacterMeta(pet.character).rest : pet.rest;
    this.setState(pet, trick, range(REST_MS[trick]));
  }

  /** Toggles the shape-shifter between its own form and a borrowed one. Artwork changes, so React must re-render. */
  private swapForm(pet: Pet) {
    if (!this.running || !this.pets.includes(pet)) return;
    const borrowing = pet.character === pet.base;
    const options = morphTargets().filter((id) => id !== pet.base);
    const next = borrowing ? (options[Math.floor(Math.random() * options.length)] ?? pet.base) : pet.base;
    pet.holdUntil = borrowing ? performance.now() + range(MORPH_HOLD_MS) : 0;
    pet.character = next;
    // borrowing a shape means borrowing the props too (web line, arrow); `flash` stays: the morph flash is its own
    const borrowedRest = petCharacterMeta(next).rest;
    pet.web = restUsesWeb(borrowedRest);
    pet.arrow = borrowedRest === "shoot";
    this.onChange();
  }

  private setState(pet: Pet, state: PetState, durationMs: number) {
    pet.state = state;
    pet.stateUntil = performance.now() + durationMs;
    pet.targetY = this.restingY(pet);
    this.applyStateClasses(pet);
    const emoji = SKILL_EMOJI[state];
    if (emoji) this.react(pet, emoji);
  }

  private applyStateClasses(pet: Pet) {
    const el = pet.el;
    if (!el) return;
    for (const s of PET_STATES) el.classList.toggle("is-" + s, pet.state === s);
  }

  /** Pops an emoji over the pet's head. */
  private react(pet: Pet, emoji: string) {
    const bubble = pet.bubble;
    const emojiEl = bubble?.firstElementChild as HTMLElement | null | undefined;
    if (!bubble || !emojiEl) return;
    emojiEl.textContent = emoji;
    bubble.classList.remove("is-popping");
    void bubble.offsetWidth;   // restart the animation even if one is already playing
    bubble.classList.add("is-popping");
    this.later(() => bubble.classList.remove("is-popping"), BUBBLE_MS);
  }

  private later(fn: () => void, ms: number) {
    const id = window.setTimeout(() => { this.timers.delete(id); fn(); }, ms);
    this.timers.add(id);
  }

  /** Where a pet first appears: two uniform draws added give a triangular spread, mostly mid-lane. */
  private startX() {
    const strip = Math.max(0, this.maxX - LEFT_RESERVE);
    const centre = LEFT_RESERVE + strip * 0.54;
    const offset = (Math.random() + Math.random() - 1) * strip * 0.46;
    return Math.min(Math.max(centre + offset, LEFT_RESERVE), this.maxX);
  }
}
