import { useCallback, useEffect, useRef, useState, type PointerEvent } from "react";
import { useI18n } from "../i18n/I18nContext";
import { showTelegramBack } from "../lib/telegram";
import { Icon } from "./Icon";
import "./photoViewer.css";

const MIN = 1;          // 1 = the whole photo, fitted to the screen
const MAX = 5;
const STEP = 1.5;       // one press of + or -
const DOUBLE = 2.5;     // double-click / double-tap

type View = { s: number; x: number; y: number };
const FITTED: View = { s: 1, x: 0, y: 0 };

/** A thumbnail that opens the photo full screen, with zoom and drag. A native <dialog>: Escape closes it and keyboard
 *  focus stays inside while it is open. */
export function ZoomablePhoto({ src, className }: { src: string; className?: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="photo-open" aria-label={t("viewPhoto")} title={t("viewPhoto")}
              onClick={() => setOpen(true)}>
        <img className={className} src={src} alt="" />
      </button>
      {open && <Viewer src={src} onClose={() => setOpen(false)} />}
    </>
  );
}

function Viewer({ src, onClose }: { src: string; onClose: () => void }) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const img = useRef<HTMLImageElement>(null);
  const fingers = useRef(new Map<number, { x: number; y: number }>());
  const [view, setView] = useState<View>(FITTED);
  const close = useRef(onClose);
  close.current = onClose;

  /** Keeps the zoom in range and the photo on screen: it can only be moved as far as its edges. */
  const clamp = useCallback(({ s, x, y }: View): View => {
    const box = stage.current, pic = img.current;
    const scale = Math.min(MAX, Math.max(MIN, s));
    if (!box || !pic?.naturalWidth) return { s: scale, x: 0, y: 0 };
    const fit = Math.min(box.clientWidth / pic.naturalWidth, box.clientHeight / pic.naturalHeight);
    const mx = Math.max(0, (pic.naturalWidth * fit * scale - box.clientWidth) / 2);
    const my = Math.max(0, (pic.naturalHeight * fit * scale - box.clientHeight) / 2);
    return { s: scale, x: Math.min(mx, Math.max(-mx, x)), y: Math.min(my, Math.max(-my, y)) };
  }, []);

  /** A point on the screen, measured from the middle of the stage. */
  const fromMiddle = (clientX: number, clientY: number) => {
    const r = stage.current!.getBoundingClientRect();
    return { x: clientX - r.left - r.width / 2, y: clientY - r.top - r.height / 2 };
  };

  /** Zooms by `factor`, keeping the point `at` (measured from the middle) where it is. */
  const zoom = useCallback((factor: number, at = { x: 0, y: 0 }) => {
    setView((v) => {
      const s = Math.min(MAX, Math.max(MIN, v.s * factor));
      const k = s / v.s;
      return clamp({ s, x: at.x - (at.x - v.x) * k, y: at.y - (at.y - v.y) * k });
    });
  }, [clamp]);

  useEffect(() => {
    const d = dialog.current!, box = stage.current!;
    d.showModal();
    const hideBack = showTelegramBack(() => close.current());
    // not onWheel: React's listener cannot stop the page (or the browser, on a trackpad pinch) from zooming itself
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      zoom(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.002)), fromMiddle(e.clientX, e.clientY));
    };
    const keys = (e: KeyboardEvent) => {
      if (e.key === "+" || e.key === "=") zoom(STEP);
      else if (e.key === "-") zoom(1 / STEP);
      else if (e.key === "0") setView(FITTED);
    };
    const resized = () => setView(clamp);
    box.addEventListener("wheel", wheel, { passive: false });
    d.addEventListener("keydown", keys);
    window.addEventListener("resize", resized);
    return () => {
      box.removeEventListener("wheel", wheel);
      d.removeEventListener("keydown", keys);
      window.removeEventListener("resize", resized);
      hideBack();
      d.close();
    };
  }, [clamp, zoom]);

  const down = (e: PointerEvent) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    fingers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
  };

  /** One finger or the mouse drags the photo; two fingers pinch to zoom. */
  const move = (e: PointerEvent) => {
    const before = fingers.current.get(e.pointerId);
    if (!before) return;
    const now = { x: e.clientX, y: e.clientY };
    const other = [...fingers.current].find(([id]) => id !== e.pointerId)?.[1];
    fingers.current.set(e.pointerId, now);
    if (!other) {
      setView((v) => clamp({ s: v.s, x: v.x + now.x - before.x, y: v.y + now.y - before.y }));
      return;
    }
    const was = Math.hypot(before.x - other.x, before.y - other.y);
    const is = Math.hypot(now.x - other.x, now.y - other.y);
    if (was) zoom(is / was, fromMiddle((now.x + other.x) / 2, (now.y + other.y) / 2));
  };

  const up = (e: PointerEvent) => fingers.current.delete(e.pointerId);

  return (
    <dialog ref={dialog} className="photo-viewer" aria-label={t("viewPhoto")}
            onCancel={(e) => { e.preventDefault(); onClose(); /* Escape */ }}>
      <div ref={stage} className={view.s > MIN ? "pv-stage zoomed" : "pv-stage"}
           onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
           onDoubleClick={(e) => (view.s > MIN ? setView(FITTED) : zoom(DOUBLE, fromMiddle(e.clientX, e.clientY)))}>
        <img ref={img} src={src} alt="" draggable={false}
             style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.s})` }} />
      </div>
      <button type="button" className="pv-btn pv-close" aria-label={t("close")} title={t("close")} onClick={onClose}>
        <Icon name="close" />
      </button>
      <div className="pv-bar">
        <button type="button" className="pv-btn" aria-label={t("zoomOut")} title={t("zoomOut")}
                disabled={view.s <= MIN} onClick={() => zoom(1 / STEP)}>
          <Icon name="minus" />
        </button>
        <button type="button" className="pv-btn pv-level" title={t("zoomReset")} onClick={() => setView(FITTED)}>
          {Math.round(view.s * 100)}%
        </button>
        <button type="button" className="pv-btn" aria-label={t("zoomIn")} title={t("zoomIn")}
                disabled={view.s >= MAX} onClick={() => zoom(STEP)}>
          <Icon name="plus" />
        </button>
      </div>
    </dialog>
  );
}
