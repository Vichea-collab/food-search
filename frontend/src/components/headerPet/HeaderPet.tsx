import { Fragment, useEffect, useReducer, useRef } from "react";
import { useI18n } from "../../i18n/I18nContext";
import { PetSprite } from "./PetSprite";
import { usePetConfig } from "./petConfig";
import { PetEngine } from "./petEngine";
import "./headerPet.css";

/**
 * Little mascots that walk along the header, stop to look around and now and then do a trick (ported from the PMS
 * app). Click one and it spins and pops an emoji; two that walk into each other say hello.
 *
 * Put it inside the header (a positioned box): it lays itself over the whole header, so the pets walk its full width along
 * the bottom line, in front of the logo and the buttons. CSS hides it on narrow screens and for reduced motion.
 *
 * Who walks, and whether anyone does, is chosen in <PetPicker /> and kept in localStorage (petConfig.ts); the keys
 * are the same as the PMS app's.
 */
export function HeaderPet() {
  const { t } = useI18n();
  const hostRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<PetEngine | null>(null);
  const { enabled, characters } = usePetConfig();
  const [, rerender] = useReducer((n: number) => n + 1, 0);

  useEffect(() => {
    const engine = new PetEngine(hostRef.current!, rerender);
    engineRef.current = engine;
    return () => { engine.destroy(); engineRef.current = null; };
  }, []);

  // who walks, then whether anyone may (in this order: a newly picked pet is placed once the loop runs)
  useEffect(() => { engineRef.current?.setRoster(characters); }, [characters]);
  useEffect(() => { engineRef.current?.setAllowed(enabled); }, [enabled]);

  const engine = engineRef.current;
  return (
    <div className="header-pet-lane" aria-hidden="true" hidden={!enabled || characters.length === 0}>
      <div className="header-pet" ref={hostRef}>
        {engine?.pets.map((pet) => (
          <Fragment key={pet.key}>
            {/* one roaming sprite per chosen character; the layer itself never eats clicks, only each sprite does */}
            <div className="pet-root" ref={(el) => engine.linkSprite(pet, el)} onClick={() => engine.trick(pet)} title={t("petTip")}>
              {/* web line plus body pivot together about a point above the bar, so a swing arcs on its thread */}
              <span className="pet-rig">
                {pet.web && <span className="pet-web" />}
                <span className="pet-sway">
                  <span className="pet-bob"><PetSprite character={pet.character} /></span>
                  {pet.web && <span className="pet-thwip" />}
                  {pet.flash && <span className="pet-flash" />}
                  {pet.arrow && <span className="pet-arrow" />}
                </span>
              </span>
              <span className="pet-trail" />
            </div>
            {/* reaction bubble: a sibling, so the sprite's mirror/flip never turns the emoji upside down */}
            <span className="pet-bubble" ref={(el) => engine.linkBubble(pet, el)}><i className="pet-bubble-emoji" /></span>
          </Fragment>
        ))}
      </div>
    </div>
  );
}
