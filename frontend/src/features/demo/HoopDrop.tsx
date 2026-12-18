import { Icon } from "../../components/Icon";
import "./hoop.css";

/* The net: a diamond mesh of strings that narrow towards the bottom, hanging from the rim. */
const STRINGS = 9;
const TOP = { left: 14, right: 106, y: 12 };
const BOTTOM = { left: 36, right: 84, y: 66 };
const at = (a: number, b: number, i: number) => a + ((b - a) * i) / (STRINGS - 1);
const NET = Array.from({ length: STRINGS - 1 }, (_, i) => {
  const [t0, t1] = [at(TOP.left, TOP.right, i), at(TOP.left, TOP.right, i + 1)];
  const [b0, b1] = [at(BOTTOM.left, BOTTOM.right, i), at(BOTTOM.left, BOTTOM.right, i + 1)];
  return `M${t0} ${TOP.y} L${b1} ${BOTTOM.y} M${t1} ${TOP.y} L${b0} ${BOTTOM.y}`;
}).join(" ");
const RINGS = [0.33, 0.66].map((f) => {
  const y = TOP.y + (BOTTOM.y - TOP.y) * f;
  const l = TOP.left + (BOTTOM.left - TOP.left) * f;
  const r = TOP.right + (BOTTOM.right - TOP.right) * f;
  return `M${l} ${y} Q60 ${y + 5} ${r} ${y}`;
}).join(" ");

/** The empty state of the photo drop zone: a card with a basketball hoop under it. While a file is held over the page
 *  the hoop lights up ("release to shoot"); when a photo arrives, it flies in an arc and drops through the net. */
export function HoopDrop({
  drag,
  shot,
  thumb,
}: {
  /** a file is being dragged over the page */
  drag: boolean;
  /** `0` = no shot in flight; each new photo gets a new number, which restarts the animation */
  shot: number;
  /** the photo that is being shot (its object URL) */
  thumb: string | null;
}) {
  return (
    <div className={`hoop${drag ? " drag" : ""}`}>
      <div className="hoop-card">
        <span className="hoop-icon"><Icon name="camera" /></span>
        <p className="hoop-title">{drag ? "Release to shoot it!" : "Drop a food photo here"}</p>
        <p className="hoop-sub">or choose one. It is classified, then deleted (never stored).</p>
        {/* the square on the backboard, like the one a real shot is aimed at */}
        <span className="hoop-square" aria-hidden="true" />
      </div>

      <div className="hoop-rig" aria-hidden="true">
        {/* back half of the rim: the photo drops in front of it */}
        <svg className="hoop-svg hoop-back" viewBox="0 0 120 80">
          <path d="M16 12 A44 7 0 0 1 104 12" />
        </svg>

        {shot > 0 && (
          <span className="hoop-fly-x" key={shot}>
            <span className="hoop-fly-y">
              {thumb ? <img src={thumb} alt="" /> : <i />}
            </span>
          </span>
        )}

        {/* front half of the rim, and the net that swishes as the photo goes through it */}
        <svg className="hoop-svg hoop-front" viewBox="0 0 120 80">
          <path className={`hoop-net${shot > 0 ? " swish" : ""}`} key={`net-${shot}`} d={`${NET} ${RINGS}`} />
          <path className="hoop-rim" d="M16 12 A44 7 0 0 0 104 12" />
          <path className="hoop-rim hoop-rim-back" d="M16 12 A44 7 0 0 1 104 12" />
        </svg>
      </div>
    </div>
  );
}
