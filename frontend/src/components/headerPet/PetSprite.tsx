import type { PetCharacterId } from "./petCharacters";

/* Generated from the PMS header-pet sprite template: one SVG per character on a shared skeleton
   (arms pivot at 9.5,17.4 / 16.5,17.4, legs at 11,24.6 / 15,24.6, head at 13,8.6) so the animations in headerPet.css fit all. */

const webHero = (
  <>
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#17419f" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#17419f" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#e01b24" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#17419f" strokeWidth="0.7" opacity="0.85" d="M13 18.4 v3.8 M11.3 19.2 l3.4 2.2 M14.7 19.2 l-3.4 2.2" />
  <ellipse className="pet-head" fill="#e01b24" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path className="pet-stroke" stroke="#7d0f14" strokeWidth="0.5" opacity="0.55" d="M13 1.4 V15.6 M5.8 5.8 Q13 4.2 20.2 5.8 M5.5 10.4 Q13 12.6 20.5 10.4" />
  <ellipse className="pet-eye" cx="8.9" cy="8.8" rx="3.7" ry="2.7" transform="rotate(-18 8.9 8.8)" />
  <ellipse className="pet-eye" cx="17.1" cy="8.8" rx="3.7" ry="2.7" transform="rotate(18 17.1 8.8)" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#1c4fd8" d="M15 24.6 L15.8 33.4" />
  <path className="pet-limb pet-joint pet-arm pet-arm--front" stroke="#1c4fd8" d="M16.5 17.4 L19.6 25.2" />
  </>
);

const webHeroine = (
  <>
  <path className="pet-hair" fill="#f2cf6d" d="M5.9 5.6 q-4.1 1.9 -3.4 5.7 q0.9 2.8 3.6 1.7 q-1.5 -3.6 -0.2 -7.4 z" />
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#0f9c9c" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#0f9c9c" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#2b3040" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#e5449b" strokeWidth="1.4" strokeLinecap="round" d="M9 17.6 q4 2.2 8 0" />
  <ellipse className="pet-head" fill="#f5f7fb" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path className="pet-stroke" stroke="#e5449b" strokeWidth="1.5" strokeLinecap="round" d="M5.6 6.6 Q13 0.6 20.4 6.6" />
  <path className="pet-stroke" stroke="#c9cfdb" strokeWidth="0.5" opacity="0.8" d="M13 8 V15.4 M6.5 10.4 Q13 12.4 19.5 10.4" />
  <ellipse className="pet-eye" cx="8.8" cy="9.2" rx="3.8" ry="2.8" transform="rotate(-15 8.8 9.2)" />
  <ellipse className="pet-eye" cx="17.2" cy="9.2" rx="3.8" ry="2.8" transform="rotate(15 17.2 9.2)" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#19c3c3" d="M15 24.6 L15.8 33.4" />
  <path className="pet-limb pet-joint pet-arm pet-arm--front" stroke="#19c3c3" d="M16.5 17.4 L19.6 25.2" />
  </>
);

const ninja = (
  <>
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#c85f12" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#1f3f85" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#f47b20" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#2e5cb8" strokeWidth="1.3" strokeLinecap="round" d="M9.4 17.4 q3.6 2.4 7.2 0" />
  <ellipse className="pet-head" fill="#f8cfa4" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path className="pet-hair-tuft" fill="#f5c542" d="M5.6 7 L7.1 2.2 L8.9 5.4 L10.6 1.2 L12.5 5 L14.3 1.1 L16.1 5.2 L17.9 2.2 L19.4 6.4 L19.6 8.2 L5.5 8.4 Z" />
  <path fill="#2e5cb8" d="M5.6 7.4 q7.4 2.3 14.8 0 l0 2.1 q-7.4 2.3 -14.8 0 z" />
  <rect fill="#cfd6e3" x="11.4" y="7.4" width="3.2" height="2.3" rx="0.5" />
  <ellipse className="pet-eye-white" cx="9.8" cy="11.6" rx="2.5" ry="2.6" />
  <ellipse className="pet-eye-white" cx="16.2" cy="11.6" rx="2.5" ry="2.6" />
  <circle className="pet-pupil" cx="10.1" cy="11.9" r="1.4" />
  <circle className="pet-pupil" cx="15.9" cy="11.9" r="1.4" />
  <circle className="pet-glint" cx="9.4" cy="11.1" r="0.55" />
  <circle className="pet-glint" cx="15.2" cy="11.1" r="0.55" />
  <ellipse className="pet-blush" cx="8.6" cy="14.2" rx="1.5" ry="1" />
  <ellipse className="pet-blush" cx="17.4" cy="14.2" rx="1.5" ry="1" />
  <path className="pet-stroke" stroke="#a9643a" strokeWidth="0.6" d="M11.9 15 q1.1 1 2.2 0" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#2e5cb8" d="M15 24.6 L15.8 33.4" />
  <path className="pet-limb pet-joint pet-arm pet-arm--front" stroke="#f47b20" d="M16.5 17.4 L19.6 25.2" />
  </>
);

const blueCat = (
  <>
  <path className="pet-tail" stroke="#2b8fc4" strokeWidth="2.1" d="M7.8 23.2 q-6.2 2 -5.4 -5" />
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#2b8fc4" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#2b8fc4" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#3aa7e0" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <ellipse fill="#c8e9fb" cx="13" cy="21.4" rx="3.6" ry="3.4" />
  <path fill="#3aa7e0" d="M7.4 4.4 L5.6 0.4 L10.6 2.2 Z M18.6 4.4 L20.4 0.4 L15.4 2.2 Z" />
  <ellipse className="pet-head" fill="#3aa7e0" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <ellipse fill="#eaf7ff" cx="13" cy="12.4" rx="5" ry="3.4" />
  <ellipse className="pet-eye-white" cx="9.9" cy="8.6" rx="2.9" ry="3.1" />
  <ellipse className="pet-eye-white" cx="16.1" cy="8.6" rx="2.9" ry="3.1" />
  <circle className="pet-pupil" cx="10.2" cy="9" r="1.6" />
  <circle className="pet-pupil" cx="15.8" cy="9" r="1.6" />
  <circle className="pet-glint" cx="9.5" cy="8.2" r="0.7" />
  <circle className="pet-glint" cx="15.1" cy="8.2" r="0.7" />
  <ellipse fill="#e06a8a" cx="13" cy="11.5" rx="1.2" ry="0.9" />
  <path className="pet-stroke" stroke="#8a5a3a" strokeWidth="0.5" strokeLinecap="round" d="M13 12.4 v0.8 M13 13.2 q-1.1 1 -2 0 M13 13.2 q1.1 1 2 0" />
  <path className="pet-stroke" stroke="#2b8fc4" strokeWidth="0.45" d="M3.6 11.2 l3.4 0.6 M3.6 13.4 l3.4 -0.4 M22.4 11.2 l-3.4 0.6 M22.4 13.4 l-3.4 -0.4" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#3aa7e0" d="M15 24.6 L15.8 33.4" />
  <path className="pet-limb pet-joint pet-arm pet-arm--front" stroke="#3aa7e0" d="M16.5 17.4 L19.6 25.2" />
  </>
);

const mouse = (
  <>
  <path className="pet-tail" stroke="#b07a45" strokeWidth="1.3" d="M7.8 23.6 q-7 1.4 -6 -5.6" />
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#b07a45" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#b07a45" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#c68d52" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <ellipse fill="#f6e4c8" cx="13" cy="21.6" rx="3.7" ry="3.4" />
  <circle fill="#c68d52" cx="6.4" cy="3.4" r="3.6" />
  <circle fill="#c68d52" cx="19.6" cy="3.4" r="3.6" />
  <circle fill="#eba9b8" cx="6.6" cy="3.6" r="2.1" />
  <circle fill="#eba9b8" cx="19.4" cy="3.6" r="2.1" />
  <ellipse className="pet-head" fill="#c68d52" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <ellipse fill="#f8ead4" cx="13" cy="12.4" rx="4.6" ry="3.3" />
  <ellipse className="pet-eye-white" cx="10" cy="8.4" rx="2.8" ry="3" />
  <ellipse className="pet-eye-white" cx="16" cy="8.4" rx="2.8" ry="3" />
  <circle className="pet-pupil" cx="10.4" cy="8.8" r="1.6" />
  <circle className="pet-pupil" cx="15.6" cy="8.8" r="1.6" />
  <circle className="pet-glint" cx="9.7" cy="7.9" r="0.7" />
  <circle className="pet-glint" cx="14.9" cy="7.9" r="0.7" />
  <ellipse fill="#d9536f" cx="13" cy="11.5" rx="1.1" ry="0.9" />
  <path className="pet-stroke" stroke="#a9713f" strokeWidth="0.5" strokeLinecap="round" d="M13 12.4 v0.7 M13 13.1 q-1 0.9 -1.9 0 M13 13.1 q1 0.9 1.9 0" />
  <path className="pet-stroke" stroke="#a9713f" strokeWidth="0.4" d="M4.2 11.4 l3.8 0.6 M4.2 13.4 l3.8 -0.4 M21.8 11.4 l-3.8 0.6 M21.8 13.4 l-3.8 -0.4" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#c68d52" d="M15 24.6 L15.8 33.4" />
  <path className="pet-limb pet-joint pet-arm pet-arm--front" stroke="#c68d52" d="M16.5 17.4 L19.6 25.2" />
  </>
);

const swordNinja = (
  <>
  <path className="pet-scarf" fill="#c0392b" d="M11.4 15.2 q-8.2 3 -9.6 8.8 q4.8 1.4 7.8 -1.6 q1.4 -3.4 1.8 -7.2 z" />
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#20252d" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#20252d" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#2f3640" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#c0392b" strokeWidth="1.6" d="M9 18.8 q4 2 8 0" />
  <ellipse className="pet-head" fill="#2f3640" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path fill="#f8cfa4" d="M6.2 8.4 q6.8 2.4 13.6 0 l0 2.5 q-6.8 2.4 -13.6 0 z" />
  <path className="pet-stroke" stroke="#c0392b" strokeWidth="1.5" d="M5.9 6.2 Q13 3.9 20.1 6.2" />
  <circle className="pet-pupil" cx="9.8" cy="10" r="1.5" />
  <circle className="pet-pupil" cx="16.2" cy="10" r="1.5" />
  <circle className="pet-glint" cx="9.2" cy="9.4" r="0.55" />
  <circle className="pet-glint" cx="15.6" cy="9.4" r="0.55" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#2f3640" d="M15 24.6 L15.8 33.4" />
  <g className="pet-joint pet-arm--front">
      <path className="pet-slash-arc" stroke="#cfe8ff" strokeWidth="1.7" fill="none" d="M22.6 14 A8.6 8.6 0 0 1 25 22.8" />
      <path className="pet-limb" stroke="#2f3640" d="M16.5 17.4 L19.6 25.2" />
      <path className="pet-stroke" stroke="#6b4226" strokeWidth="1.7" d="M19.1 26.2 L20.3 23.8" />
      <circle fill="#9a7b4f" cx="20.6" cy="23.2" r="1" />
      <path className="pet-sword" stroke="#dbe3ec" strokeWidth="1.5" fill="none" d="M21.1 22.4 L25.4 14.8" />
  </g>
  </>
);

const capeHero = (
  <>
  <path className="pet-cape" fill="#d02f2f" d="M10 15.2 q-7.8 4.4 -7.2 12.2 q5.6 1.8 9.8 -1.8 q-1.8 -5.2 -0.6 -10.4 z" />
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#1741a8" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#1741a8" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#1c56d6" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path fill="#f2c230" d="M13 17 L16.2 19.1 L13 23.4 L9.8 19.1 Z" />
  <path className="pet-stroke" stroke="#d02f2f" strokeWidth="1.7" d="M9 24 q4 1.8 8 0" />
  <ellipse className="pet-head" fill="#f8cfa4" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path fill="#1f2430" d="M5.5 7.8 q1.1 -6.8 7.5 -6.8 q6.4 0 7.5 6.8 q-3.2 -3.1 -7.5 -3.1 q-4.3 0 -7.5 3.1 z" />
  <path className="pet-stroke" stroke="#1f2430" strokeWidth="1.2" d="M12.1 4.6 q1.8 1.4 0.3 3.2" />
  <ellipse className="pet-eye-white" cx="9.8" cy="9.8" rx="2.6" ry="2.7" />
  <ellipse className="pet-eye-white" cx="16.2" cy="9.8" rx="2.6" ry="2.7" />
  <circle className="pet-pupil" cx="10.2" cy="10" r="1.4" />
  <circle className="pet-pupil" cx="15.8" cy="10" r="1.4" />
  <circle className="pet-glint" cx="9.5" cy="9.2" r="0.55" />
  <circle className="pet-glint" cx="15.1" cy="9.2" r="0.55" />
  <path className="pet-stroke" stroke="#a9643a" strokeWidth="0.6" d="M11.9 13.4 q1.1 1 2.2 0" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#1c56d6" d="M15 24.6 L15.8 33.4" />
  <path className="pet-limb pet-joint pet-arm pet-arm--front" stroke="#1c56d6" d="M16.5 17.4 L19.6 25.2" />
  </>
);

const morphKid = (
  <>
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#1f7a3a" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#2b3a55" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#f0f3f7" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#2fa84f" strokeWidth="2.3" d="M11.2 15.4 V25" />
  <ellipse className="pet-head" fill="#f8cfa4" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path fill="#6b4226" d="M5.6 7.6 q1.3 -6.6 7.4 -6.6 q6.1 0 7.4 6.6 q-1.9 -1.7 -3.9 -0.5 q-1.6 -2.4 -3.5 -0.7 q-1.9 -1.7 -3.5 0.7 q-2 -1.2 -3.9 0.5 z" />
  <ellipse className="pet-eye-white" cx="9.9" cy="10" rx="2.6" ry="2.8" />
  <ellipse className="pet-eye-white" cx="16.1" cy="10" rx="2.6" ry="2.8" />
  <circle className="pet-pupil" cx="10.2" cy="10.3" r="1.5" />
  <circle className="pet-pupil" cx="15.8" cy="10.3" r="1.5" />
  <circle className="pet-glint" cx="9.5" cy="9.5" r="0.6" />
  <circle className="pet-glint" cx="15.1" cy="9.5" r="0.6" />
  <ellipse className="pet-blush" cx="7.2" cy="12.6" rx="1.5" ry="1" />
  <ellipse className="pet-blush" cx="18.8" cy="12.6" rx="1.5" ry="1" />
  <path className="pet-stroke" stroke="#a9643a" strokeWidth="0.6" d="M11.9 13.6 q1.1 1 2.2 0" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#2b3a55" d="M15 24.6 L15.8 33.4" />
  <g className="pet-joint pet-arm--front">
      <path className="pet-limb" stroke="#1f7a3a" d="M16.5 17.4 L19.6 25.2" />
      <circle fill="#12203a" cx="20" cy="25.8" r="2.5" />
      <circle className="pet-watch-dial" fill="#4ce06a" cx="20" cy="25.8" r="1.5" />
      <path className="pet-stroke" stroke="#12203a" strokeWidth="0.6" d="M20 24.6 v2.4" />
  </g>
  </>
);

const ironHero = (
  <>
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#f2b705" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#f2b705" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#c81e2c" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#f2b705" strokeWidth="1.1" d="M9.6 16.4 h6.8 M9.6 23.4 h6.8" />
  <circle className="pet-arc-reactor" fill="#aef0ff" cx="13" cy="19.4" r="1.35" />
  <ellipse className="pet-head" fill="#c81e2c" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path fill="#f2b705" d="M5.3 7.6 q1 -7.4 7.7 -7.4 q6.7 0 7.7 7.4 q-2.6 -2.2 -7.7 -2.2 q-5.1 0 -7.7 2.2 z" />
  <path className="pet-stroke" stroke="#f2b705" strokeWidth="0.6" opacity="0.85" d="M13 2 V15.6" />
  <ellipse className="pet-eye-white" cx="9.8" cy="9.6" rx="2.6" ry="2.6" />
  <ellipse className="pet-eye-white" cx="16.2" cy="9.6" rx="2.6" ry="2.6" />
  <circle className="pet-pupil" cx="10.1" cy="9.8" r="1.4" />
  <circle className="pet-pupil" cx="15.9" cy="9.8" r="1.4" />
  <circle className="pet-glint" cx="9.4" cy="9.1" r="0.55" />
  <circle className="pet-glint" cx="15" cy="9.1" r="0.55" />
  <path className="pet-stroke" stroke="#7a1119" strokeWidth="0.6" d="M11.6 13.6 q1.4 1 2.8 0" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#f2b705" d="M15 24.6 L15.8 33.4" />
  <circle className="pet-thruster" fill="#ffb347" cx="10.2" cy="34.4" r="1.1" />
  <circle className="pet-thruster" fill="#ffb347" cx="15.8" cy="34.4" r="1.1" />
  <g className="pet-joint pet-arm--front">
      <path className="pet-limb" stroke="#f2b705" d="M16.5 17.4 L19.6 25.2" />
      <path className="pet-blast-beam" stroke="#ffe37a" strokeWidth="2" strokeLinecap="round" d="M19.6 25.2 L23.4 34.4" />
      <circle className="pet-blast-beam" fill="#fff3c4" cx="23.7" cy="35.1" r="1.4" />
      <circle className="pet-blast-ring" fill="none" stroke="#ffe37a" strokeWidth="0.9" cx="23.7" cy="35.1" r="1.6" />
  </g>
  </>
);

const thunderHero = (
  <>
  <path className="pet-cape" fill="#7a1620" d="M10 15.2 q-7.8 4.4 -7.2 12.2 q5.6 1.8 9.8 -1.8 q-1.8 -5.2 -0.6 -10.4 z" />
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#8a93a6" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#3a5f9e" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#c7cbd6" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#3a5f9e" strokeWidth="1.6" d="M9 18.8 q4 2.2 8 0" />
  <path fill="#f2c230" d="M13 17.4 L15.4 19.2 L13 22.6 L10.6 19.2 Z" />
  <ellipse className="pet-head" fill="#f8cfa4" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path fill="#f5cf5c" d="M5.5 7.4 q1.2 -6.8 7.5 -6.8 q6.3 0 7.5 6.8 q-3.3 -2.4 -7.5 -2.4 q-4.2 0 -7.5 2.4 z" />
  <ellipse className="pet-eye-white" cx="9.8" cy="9.8" rx="2.6" ry="2.7" />
  <ellipse className="pet-eye-white" cx="16.2" cy="9.8" rx="2.6" ry="2.7" />
  <circle className="pet-pupil" cx="10.2" cy="10" r="1.4" />
  <circle className="pet-pupil" cx="15.8" cy="10" r="1.4" />
  <circle className="pet-glint" cx="9.5" cy="9.2" r="0.55" />
  <circle className="pet-glint" cx="15.1" cy="9.2" r="0.55" />
  <path className="pet-stroke" stroke="#a9643a" strokeWidth="0.6" d="M11.9 13.4 q1.1 1 2.2 0" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#3a5f9e" d="M15 24.6 L15.8 33.4" />
  <g className="pet-joint pet-arm--front">
      <path className="pet-limb" stroke="#8a93a6" d="M16.5 17.4 L19.6 25.2" />
      <path className="pet-stroke" stroke="#6b4226" strokeWidth="1.3" d="M19.6 25.2 L20.7 21.6" />
      <rect fill="#8a8f9c" x="19.5" y="19" width="3.6" height="2.6" rx="0.5" transform="rotate(24 21.3 20.3)" />
      <path className="pet-thunder-bolt" stroke="#ffe066" strokeWidth="1.3" fill="none" strokeLinecap="round" strokeLinejoin="round" d="M21.6 13.6 L19.6 18 L21.8 18 L19.4 23.2" />
  </g>
  </>
);

const arrowHero = (
  <>
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#2b2b35" d="M9.5 17.4 L6.4 25.2" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#2b2b35" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#5b2e91" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#2b2b35" strokeWidth="1.3" d="M9.4 17.6 q3.6 2.2 7.2 0" />
  <path fill="#2b2b35" d="M8.8 21.2 L11 20.4 L11 23.6 L8.8 24.4 Z M17.2 21.2 L15 20.4 L15 23.6 L17.2 24.4 Z" />
  <ellipse className="pet-head" fill="#f8cfa4" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path fill="#3a2a1e" d="M5.6 7.4 q1.3 -6.8 7.4 -6.8 q6.1 0 7.4 6.8 q-2 -1.7 -3.9 -0.6 q-1.6 -2.3 -3.5 -0.6 q-1.9 -1.7 -3.5 0.6 q-1.9 -1.1 -3.9 0.6 z" />
  <path fill="#2b2b35" d="M6.8 8.2 q6.2 2 12.4 0 l0 1.7 q-6.2 2 -12.4 0 z" />
  <ellipse className="pet-eye-white" cx="9.8" cy="10.4" rx="2.5" ry="2.5" />
  <ellipse className="pet-eye-white" cx="16.2" cy="10.4" rx="2.5" ry="2.5" />
  <circle className="pet-pupil" cx="10.1" cy="10.6" r="1.3" />
  <circle className="pet-pupil" cx="15.9" cy="10.6" r="1.3" />
  <circle className="pet-glint" cx="9.4" cy="9.9" r="0.5" />
  <circle className="pet-glint" cx="15" cy="9.9" r="0.5" />
  <path className="pet-stroke" stroke="#a9643a" strokeWidth="0.55" d="M11.9 13.8 q1.1 0.9 2.2 0" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#2b2b35" d="M15 24.6 L15.8 33.4" />
  <g className="pet-joint pet-arm--front">
      <path className="pet-limb" stroke="#5b2e91" d="M16.5 17.4 L19.6 25.2" />
      <path className="pet-stroke" stroke="#c8ccd6" strokeWidth="1" fill="none" d="M19.6 20.6 Q23.4 23 19.6 29.8" />
  </g>
  </>
);

const smashHero = (
  <>
  <path className="pet-limb pet-joint pet-arm pet-arm--back" stroke="#2f6b2f" d="M9.5 17.4 L6.4 25.2" />
  <circle fill="#2f6b2f" cx="6.4" cy="25.2" r="1.7" />
  <path className="pet-limb pet-joint pet-leg pet-leg--back" stroke="#274e27" d="M11 24.6 L10.2 33.4" />
  <path className="pet-torso" fill="#4caf50" d="M9.2 15 h7.6 a2.6 2.6 0 0 1 2.6 2.6 v5.2 a2.6 2.6 0 0 1 -2.6 2.6 h-7.6 a2.6 2.6 0 0 1 -2.6 -2.6 v-5.2 a2.6 2.6 0 0 1 2.6 -2.6 z" />
  <path className="pet-stroke" stroke="#2f6b2f" strokeWidth="1.3" opacity="0.7" d="M13 16.2 v6.6 M10.4 18 q2.6 1 5.2 0 M10.4 20.6 q2.6 1 5.2 0" />
  <ellipse className="pet-head" fill="#5cc264" cx="13" cy="8.6" rx="7.8" ry="7.4" />
  <path fill="#2f6b2f" d="M5.9 6.6 q7.1 -2.6 14.2 0 l-0.6 2 q-6.5 -2.2 -13 0 z" />
  <ellipse className="pet-eye-white" cx="9.9" cy="10.2" rx="2.3" ry="1.7" />
  <ellipse className="pet-eye-white" cx="16.1" cy="10.2" rx="2.3" ry="1.7" />
  <circle className="pet-pupil" cx="10.2" cy="10.4" r="1.1" />
  <circle className="pet-pupil" cx="15.8" cy="10.4" r="1.1" />
  <circle className="pet-glint" cx="9.3" cy="9.7" r="0.5" />
  <circle className="pet-glint" cx="14.9" cy="9.7" r="0.5" />
  <path className="pet-stroke" stroke="#1f4d21" strokeWidth="1.2" strokeLinecap="round" d="M7.1 7.6 L10.6 9 M18.9 7.6 L15.4 9" />
  <path className="pet-stroke" stroke="#1f4d21" strokeWidth="0.45" d="M12.3 7.8 L12.7 8.8 M13.7 7.8 L13.3 8.8" />
  <ellipse className="pet-blush" cx="8" cy="12.6" rx="1.3" ry="0.9" />
  <ellipse className="pet-blush" cx="18" cy="12.6" rx="1.3" ry="0.9" />
  <path className="pet-stroke" stroke="#1f4d21" strokeWidth="0.9" d="M10.8 14 q2.2 1.2 4.4 0" />
  <rect fill="#eafbea" stroke="#1f4d21" strokeWidth="0.3" x="11.3" y="13.9" width="3.4" height="1.4" rx="0.2" />
  <path className="pet-stroke" stroke="#1f4d21" strokeWidth="0.35" d="M13 13.9 v1.4 M12.13 13.9 v1.4 M13.87 13.9 v1.4" />
  <path className="pet-limb pet-joint pet-leg pet-leg--front" stroke="#274e27" d="M15 24.6 L15.8 33.4" />
  <path className="pet-limb pet-joint pet-arm pet-arm--front" stroke="#2f6b2f" d="M16.5 17.4 L19.6 25.2" />
  <circle fill="#2f6b2f" cx="19.6" cy="25.2" r="1.7" />
  <path className="pet-smash-burst" stroke="#8a8f9c" strokeWidth="1.1" strokeLinecap="round" fill="none" d="M6 34.6 L4 33 M13 35.4 L13 33.2 M20 34.6 L22 33" />
  <circle className="pet-smash-burst" fill="#c9b896" cx="3.4" cy="34.6" r="1" />
  <circle className="pet-smash-burst" fill="#c9b896" cx="22.6" cy="34.6" r="1" />
  <circle className="pet-smash-burst" fill="#c9b896" cx="13" cy="36.2" r="0.9" />
  </>
);

const ART: Record<PetCharacterId, React.ReactNode> = {
  "web-hero": webHero,
  "web-heroine": webHeroine,
  "ninja": ninja,
  "blue-cat": blueCat,
  "mouse": mouse,
  "sword-ninja": swordNinja,
  "cape-hero": capeHero,
  "morph-kid": morphKid,
  "iron-hero": ironHero,
  "thunder-hero": thunderHero,
  "arrow-hero": arrowHero,
  "smash-hero": smashHero,
};

/** Pure artwork for one character. */
export function PetSprite({ character }: { character: PetCharacterId }) {
  return (
    <svg className="pet-svg" viewBox="0 0 26 36" aria-hidden="true">
      {ART[character]}
    </svg>
  );
}
