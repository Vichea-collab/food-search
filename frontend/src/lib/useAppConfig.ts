import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
import type { AppConfig } from "./types";

const CHECK_EVERY_MS = 15_000;

/** One request loads the app settings and checks whether the server is reachable. */
export function useAppConfig() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [up, setUp] = useState(true);

  useEffect(() => {
    let alive = true;
    const check = () => {
      api
        .config()
        .then((value) => {
          if (!alive) return;
          setConfig(value);
          setUp(true);
        })
        // A rate limit still indicates that the server is up. Keep the last usable config.
        .catch((e) => alive && setUp(e instanceof ApiError && e.kind === "client"));
    };
    const goOffline = () => setUp(false);
    const onVisible = () => document.visibilityState === "visible" && check();
    const timer = window.setInterval(check, CHECK_EVERY_MS);
    window.addEventListener("online", check);
    window.addEventListener("offline", goOffline);
    document.addEventListener("visibilitychange", onVisible);
    check();
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener("online", check);
      window.removeEventListener("offline", goOffline);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  return { config, up };
}
