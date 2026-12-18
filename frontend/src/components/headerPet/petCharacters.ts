/**
 * The header mascot roster (ported from the PMS app's header-pet).
 *
 * Every sprite is drawn on one shared skeleton (see PetSprite.tsx), so the walk and idle animations in
 * headerPet.css apply to all of them: a character only changes the artwork on top of it.
 */

export type PetCharacterId =
  | "web-hero" | "web-heroine" | "ninja" | "sword-ninja" | "cape-hero" | "morph-kid"
  | "iron-hero" | "thunder-hero" | "arrow-hero" | "smash-hero" | "blue-cat" | "mouse";

/**
 * What a character does instead of walking:
 *  swing   shoots a web up and swings across the bar      hang    dangles upside down on a web line
 *  dash    blurs across the bar at a sprint               slash   draws the sword and swings it
 *  fly     takes off, crossing the bar high and fast      morph   flashes and becomes another character
 *  dance   bops on the spot, arms up                      nibble  sits down with a snack
 *  blast   fires a glowing repulsor beam                  thunder raises its hammer and calls down lightning
 *  shoot   draws its bow and looses an arrow              smash   leaps up and slams both fists into the ground
 */
export type PetRest =
  | "swing" | "hang" | "dash" | "slash" | "fly" | "morph" | "dance" | "nibble"
  | "blast" | "thunder" | "shoot" | "smash";

/** Skills that need a web line drawn. */
export const restUsesWeb = (rest: PetRest): boolean => rest === "hang" || rest === "swing";

export interface PetCharacterMeta {
  id: PetCharacterId;
  /** Shown in the picker. */
  label: string;
  rest: PetRest;
  /** One of these pops over its head when clicked. */
  reactions: string[];
}

export const PET_CHARACTERS: PetCharacterMeta[] = [
  { id: "web-hero", label: "Web hero", rest: "swing", reactions: ["👋", "🕸️", "✨", "😄"] },
  { id: "web-heroine", label: "Web heroine", rest: "hang", reactions: ["👋", "💖", "🕸️", "✨"] },
  { id: "ninja", label: "Ninja", rest: "dash", reactions: ["👋", "⚡", "🍜", "😆"] },
  { id: "sword-ninja", label: "Sword ninja", rest: "slash", reactions: ["⚔️", "💨", "🔥", "😤"] },
  { id: "cape-hero", label: "Cape hero", rest: "fly", reactions: ["🦸", "💪", "⭐", "😎"] },
  { id: "morph-kid", label: "Morph kid", rest: "morph", reactions: ["⌚", "💚", "✨", "😲"] },
  { id: "iron-hero", label: "Iron hero", rest: "blast", reactions: ["🤖", "✨", "💥", "😎"] },
  { id: "thunder-hero", label: "Thunder hero", rest: "thunder", reactions: ["⚡", "🔨", "😤", "✨"] },
  { id: "arrow-hero", label: "Arrow hero", rest: "shoot", reactions: ["🎯", "🏹", "😏", "✨"] },
  { id: "smash-hero", label: "Smash hero", rest: "smash", reactions: ["💪", "💥", "😤", "🌟"] },
  { id: "blue-cat", label: "Blue cat", rest: "dance", reactions: ["😺", "🐾", "💤", "❤️"] },
  { id: "mouse", label: "Mouse", rest: "nibble", reactions: ["🧀", "🐭", "💕", "😊"] },
];

/** Who the shape-shifter may turn into: anyone but itself. */
export const morphTargets = (): PetCharacterId[] =>
  PET_CHARACTERS.filter((c) => c.rest !== "morph").map((c) => c.id);

/** Shown by both pets when two of them bump into each other on the bar. */
export const PET_MEET_REACTIONS = ["💞", "❤️", "😘", "💕"];

export const DEFAULT_PET_CHARACTERS: PetCharacterId[] = ["web-hero"];

/** localStorage keys, the same ones the PMS app uses. */
export const PET_ENABLED_KEY = "header-pet";
export const PET_CHARACTERS_KEY = "header-pet-characters";

export const isPetCharacterId = (value: string): value is PetCharacterId =>
  PET_CHARACTERS.some((c) => c.id === value);

export const petCharacterMeta = (id: PetCharacterId): PetCharacterMeta =>
  PET_CHARACTERS.find((c) => c.id === id) ?? PET_CHARACTERS[0];

/** Reads a stored comma-separated selection, dropping unknown names. Nothing stored means the default pet. */
export function parsePetCharacters(raw: string | null): PetCharacterId[] {
  if (raw === null) return [...DEFAULT_PET_CHARACTERS];
  const ids = raw.split(",").map((p) => p.trim()).filter(isPetCharacterId);
  return Array.from(new Set(ids)).slice(0, PET_CHARACTERS.length);
}
