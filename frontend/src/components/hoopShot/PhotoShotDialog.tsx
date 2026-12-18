import { useEffect, useLayoutEffect, useRef, useState, type DragEvent } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../Icon";
import { useI18n } from "../../i18n/I18nContext";
import type { StringKey } from "../../i18n/strings";
import { showTelegramBack } from "../../lib/telegram";
import { useObjectUrl } from "../../lib/useObjectUrl";
import { ShotEngine, HOOP_W, RIM } from "./shotEngine";
import "./photoShot.css";

/* the net: a diamond mesh of strings that narrows towards the bottom, hanging from the rim */
const STRINGS = 7;
const NET_TOP = { y: RIM.cy + 4, left: RIM.cx - 44, right: RIM.cx + 44 };
const NET_BOTTOM = { y: RIM.cy + 68, left: RIM.cx - 22, right: RIM.cx + 22 };
const lerp = (a: number, b: number, i: number) => a + ((b - a) * i) / (STRINGS - 1);
const NET_PATH = Array.from({ length: STRINGS - 1 }, (_, i) => {
  const [t0, t1] = [lerp(NET_TOP.left, NET_TOP.right, i), lerp(NET_TOP.left, NET_TOP.right, i + 1)];
  const [b0, b1] = [lerp(NET_BOTTOM.left, NET_BOTTOM.right, i), lerp(NET_BOTTOM.left, NET_BOTTOM.right, i + 1)];
  return `M${t0} ${NET_TOP.y} L${b1} ${NET_BOTTOM.y} M${t1} ${NET_TOP.y} L${b0} ${NET_BOTTOM.y}`;
}).join(" ");

const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");

/** A centered dialog for choosing a photo the basketball way: drop it on the card, or pull the photo back and shoot it
 *  through the hoop. `onPick` gets the photo the moment it scores (or is dropped in), and the dialog closes itself. */
export function PhotoShotDialog({ open, onClose, onPick }: { open: boolean; onClose: () => void; onPick: (file: File) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;   // the back button must call the latest onClose without re-running the effect below

  // a native modal <dialog>: centered, dimmed backdrop, Esc closes, focus stays inside. Layout effect: the dialog must be
  // showing before the body's effects measure the stage.
  useLayoutEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal();
      d.querySelector<HTMLElement>("[data-autofocus]")?.focus();   // the browser would pick the close button
      const hideBack = showTelegramBack(() => closeRef.current());   // Telegram's own back button closes it too
      return () => {
        d.close();
        hideBack();
      };
    }
    if (!open && d.open) d.close();
  }, [open]);

  return createPortal(
    <dialog
      ref={dialog}
      className="shot-dialog"
      aria-labelledby="shot-title"
      onClose={onClose}
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}   // a click on the dimmed backdrop
    >
      {open && <ShotBody onPick={onPick} onClose={onClose} />}
    </dialog>,
    document.body,
  );
}

function ShotBody({ onPick, onClose }: { onPick: (file: File) => void; onClose: () => void }) {
  const { t } = useI18n();
  const [photo, setPhoto] = useState<File | null>(null);
  const photoUrl = useObjectUrl(photo);
  const [status, setStatus] = useState<StringKey>("shotStart");
  const [popKey, setPopKey] = useState(0);

  const stage = useRef<HTMLDivElement>(null);
  const ball = useRef<HTMLDivElement>(null);
  const caption = useRef<HTMLParagraphElement>(null);
  const hoop = useRef<HTMLDivElement>(null);
  const net = useRef<SVGPathElement>(null);
  const zone = useRef<HTMLDivElement>(null);
  const dots = useRef<HTMLDivElement>(null);
  const aim = useRef<SVGSVGElement>(null);
  const band = useRef<SVGLineElement>(null);
  const arrow = useRef<SVGLineElement>(null);
  const head = useRef<SVGPathElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const engine = useRef<ShotEngine | null>(null);
  const closeTimer = useRef(0);
  // the engine's callbacks outlive renders, so they read the latest values from here
  const latest = useRef({ photo, onPick, onClose });
  latest.current = { photo, onPick, onClose };

  useEffect(() => {
    const e = new ShotEngine(
      {
        stage: stage.current!, ball: ball.current!, caption: caption.current!, hoop: hoop.current!, net: net.current!,
        zone: zone.current!, dots: Array.from(dots.current!.children) as HTMLElement[],
        aim: aim.current!, band: band.current!, arrow: arrow.current!, head: head.current!,
      },
      {
        onScore: () => {
          setStatus("shotScore");
          setPopKey((n) => n + 1);
          if (latest.current.photo) latest.current.onPick(latest.current.photo);
        },
        onMiss: () => setStatus("shotMiss"),
        onSettled: () => latest.current.onClose(),
      },
    );
    engine.current = e;
    const ro = new ResizeObserver(() => e.layout());
    ro.observe(stage.current!);
    return () => { ro.disconnect(); e.destroy(); engine.current = null; window.clearTimeout(closeTimer.current); };
  }, []);

  // a different photo: the new one waits at the start, ready to shoot
  useEffect(() => {
    engine.current?.setReady(!!photo);
    engine.current?.reset();
  }, [photo]);

  const choose = (file?: File) => {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setStatus("shotNotPhoto");
      return;
    }
    setPhoto(file);
    setStatus("shotReady");
  };

  // a photo dropped on the dialog goes straight in (no need to shoot)
  const onDrop = (e: DragEvent) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    e.stopPropagation();                       // the page behind has its own drop handling
    zone.current?.classList.remove("hot");
    const file = Array.from(e.dataTransfer.files).find((f) => f.type.startsWith("image/"));
    if (!file) { setStatus("shotNotPhoto"); return; }
    setPhoto(file);
    engine.current?.swish();
    setStatus("shotDropped");
    setPopKey((n) => n + 1);
    onPick(file);
    closeTimer.current = window.setTimeout(onClose, 900);
  };
  const dragProps = {
    onDragEnter: (e: DragEvent) => { if (hasFiles(e)) { e.preventDefault(); e.stopPropagation(); } },
    onDragOver: (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault(); e.stopPropagation();
      e.dataTransfer.dropEffect = "copy";
      zone.current?.classList.add("hot");
    },
    onDragLeave: (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.stopPropagation();
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) zone.current?.classList.remove("hot");
    },
    onDrop,
  };

  const browse = () => input.current?.click();

  return (
    <div className="shot-body" {...dragProps}>
      <header className="shot-head">
        <div>
          <h2 id="shot-title" className="shot-title">{t("shotTitle")}</h2>
          <p className="shot-sub">{t("shotSub")}</p>
        </div>
        <button type="button" className="icon-btn ghost" aria-label={t("close")} title={t("close")} onClick={onClose}>
          <Icon name="close" />
        </button>
      </header>

      <div className="shot-actions">
        <button type="button" className="shot-btn" data-autofocus onClick={browse}>{t("shotBrowse")}</button>
        <button type="button" className="shot-btn ghost" disabled={!photo} onClick={() => engine.current?.autoShot()}>
          {t("shotAuto")}
        </button>
        <input ref={input} type="file" accept="image/*" hidden
               onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ""; }} />
      </div>

      {/* the court: the hoop at the top, the photo waiting at the lower left */}
      <div className="shot-stage" ref={stage}>
        <div className="shot-hoop" ref={hoop} style={{ width: HOOP_W }}>
          <div className="shot-zone" ref={zone}>
            <Icon name="camera" />
            <p className="shot-zone-title">{t("shotDropTitle")}</p>
            <p className="shot-zone-sub">{t("shotDropSub")}</p>
          </div>
          <svg className="shot-hoop-svg" viewBox={`0 0 ${HOOP_W} 210`} aria-hidden="true">
            <rect className="shot-board" x="110" y="76" width="100" height="48" rx="2" />
            <path ref={net} className="shot-net" d={NET_PATH} />
            <rect className="shot-bracket" x={RIM.cx - 9} y={RIM.cy - 6} width="18" height="8" rx="1.5" />
            <ellipse className="shot-rim" cx={RIM.cx} cy={RIM.cy} rx={RIM.half} ry="6" />
          </svg>
          <span className="shot-pop" key={popKey} data-on={popKey > 0 ? "" : undefined} aria-hidden="true">
            {status === "shotDropped" ? "+1" : "Swish!"}
          </span>
        </div>

        <div className="shot-dots" ref={dots} aria-hidden="true">
          {Array.from({ length: 22 }, (_, i) => <i key={i} hidden />)}
        </div>
        <svg className="shot-aim" ref={aim} aria-hidden="true" style={{ display: "none" }}>
          <line className="shot-band" ref={band} x1="0" y1="0" x2="0" y2="0" />
          <line className="shot-arrow" ref={arrow} x1="0" y1="0" x2="0" y2="0" />
          <path ref={head} d="" />
        </svg>

        <div
          className="shot-ball idle"
          ref={ball}
          role="button"
          tabIndex={0}
          aria-label={photo ? t("shotAuto") : t("shotNeed")}
          onClick={() => { if (!photo) browse(); }}
          onKeyDown={(e) => {
            if (e.key !== "Enter" && e.key !== " ") return;
            e.preventDefault();
            if (photo) engine.current?.autoShot(); else browse();
          }}
        >
          <div className="shot-ball-in">
            {photoUrl ? <img src={photoUrl} alt="" draggable={false} /> : <span className="shot-ball-empty"><Icon name="camera" /></span>}
          </div>
        </div>
        <p className="shot-caption" ref={caption}>{photo ? photo.name : t("shotNeed")}</p>
      </div>

      <p className="shot-status" aria-live="polite">{t(status)}</p>
    </div>
  );
}
