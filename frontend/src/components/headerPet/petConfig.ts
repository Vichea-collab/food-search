import { useSyncExternalStore } from "react";
import { storage } from "../../lib/storage";
import {
  DEFAULT_PET_CHARACTERS, PET_CHARACTERS_KEY, PET_ENABLED_KEY, parsePetCharacters, type PetCharacterId,
} from "./petCharacters";

/** The pet settings (on/off and who walks), kept in localStorage. A tiny shared store, so the picker and the pet
 *  in the same header always agree without passing props around. */
export interface PetConfig {
  enabled: boolean;
  characters: PetCharacterId[];
}

let cache: PetConfig | null = null;
const listeners = new Set<() => void>();

const read = (): PetConfig => ({
  enabled: storage.get(PET_ENABLED_KEY) !== "false",
  characters: parsePetCharacters(storage.get(PET_CHARACTERS_KEY)),
});

const getSnapshot = (): PetConfig => (cache ??= read());
const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
};

function update(next: PetConfig) {
  cache = next;
  storage.set(PET_ENABLED_KEY, String(next.enabled));
  storage.set(PET_CHARACTERS_KEY, next.characters.join(","));
  listeners.forEach((fn) => fn());
}

/** Actions read the store itself (not the last render), so two quick clicks never overwrite each other. */
function toggleEnabled() {
  const { enabled: wasEnabled, characters } = getSnapshot();
  const enabled = !wasEnabled;
  // switching on with nobody picked would show nothing, so bring back the default pet
  update({ enabled, characters: enabled && characters.length === 0 ? [...DEFAULT_PET_CHARACTERS] : characters });
}

function toggleCharacter(id: PetCharacterId) {
  const { enabled, characters } = getSnapshot();
  update({ enabled, characters: characters.includes(id) ? characters.filter((c) => c !== id) : [...characters, id] });
}

export function usePetConfig() {
  const config = useSyncExternalStore(subscribe, getSnapshot);
  return { ...config, toggleEnabled, toggleCharacter };
}
