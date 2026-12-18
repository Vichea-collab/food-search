import { useEffect, useId, useRef, useState } from "react";
import { Icon } from "../Icon";
import { useI18n } from "../../i18n/I18nContext";
import { useMediaQuery } from "../../lib/useMediaQuery";
import { PetSprite } from "./PetSprite";
import { PET_CHARACTERS } from "./petCharacters";
import { usePetConfig } from "./petConfig";
import "./headerPet.css";
import "./petPicker.css";

/** A paw button in the header that opens a small panel: a switch for the pets and one tile per character. */
export function PetPicker() {
  const { t } = useI18n();
  const wide = useMediaQuery("(min-width: 720px)");   // the pets only walk on wide screens, so only then is there anything to pick
  const { enabled, characters, toggleEnabled, toggleCharacter } = usePetConfig();
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();

  // close on a click outside or Escape (and hand the focus back to the button)
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => { if (!rootRef.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); buttonRef.current?.focus(); } };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);

  if (!wide) return null;
  return (
    <div className="pet-picker" ref={rootRef}>
      <button
        ref={buttonRef}
        type="button"
        className="icon-btn"
        aria-label={t("petTitle")}
        title={t("petTitle")}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
      >
        <Icon name="paw" />
      </button>

      {open && (
        <div className="pet-picker-panel" id={panelId} role="dialog" aria-label={t("petTitle")}>
          <div className="pet-picker-head">
            <p className="pet-picker-title">{t("petTitle")}</p>
            <button type="button" className="pet-switch" role="switch" aria-checked={enabled} onClick={toggleEnabled}>
              <span>{t("petShow")}</span>
              <span className="pet-switch-track" aria-hidden="true"><span className="pet-switch-knob" /></span>
            </button>
          </div>
          <p className="pet-picker-hint">{t("petHint")}</p>
          <div className="pet-picker-grid">
            {PET_CHARACTERS.map((c) => {
              const on = characters.includes(c.id);
              return (
                <button key={c.id} type="button" className="pet-tile" aria-pressed={on} onClick={() => toggleCharacter(c.id)}>
                  {/* the preview reuses the pets' own CSS (the header-pet class); it only walks while picked */}
                  <span className="header-pet pet-preview" aria-hidden="true">
                    <span className={on ? "is-walk" : ""}>
                      <span className="pet-rig"><span className="pet-sway"><span className="pet-bob"><PetSprite character={c.id} /></span></span></span>
                    </span>
                  </span>
                  <span className="pet-tile-name">{c.label}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
