import { Component, lazy, Suspense, type ComponentType, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { I18nProvider } from "./i18n/I18nContext";
import { ThemeProvider } from "./theme/ThemeContext";

/** Retry a failed lazy chunk once by reloading (handles stale index.html after a frontend rebuild). */
function lazyWithRetry<T extends ComponentType<unknown>>(load: () => Promise<{ default: T }>) {
  return lazy(async () => {
    try {
      const mod = await load();
      sessionStorage.removeItem("kn-chunk-reload");
      return mod;
    } catch (err) {
      if (!sessionStorage.getItem("kn-chunk-reload")) {
        sessionStorage.setItem("kn-chunk-reload", "1");
        window.location.reload();
      }
      throw err;
    }
  });
}

class AppErrorBoundary extends Component<{ children: ReactNode }, { error: boolean }> {
  state = { error: false };
  static getDerivedStateFromError() { return { error: true }; }
  render() {
    if (this.state.error) {
      return (
        <div style={{ padding: "2rem", textAlign: "center", fontFamily: "system-ui" }}>
          <p>Something changed or failed to load.</p>
          <button type="button" onClick={() => window.location.reload()} style={{ padding: "8px 16px", cursor: "pointer" }}>
            Reload page
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

// Each page is its own download: the Telegram Mini App (chat) never loads the demo's code.
const ChatPage = lazyWithRetry(() => import("./features/chat/ChatPage").then((m) => ({ default: m.ChatPage })));
const DemoPage = lazyWithRetry(() => import("./features/demo/DemoPage").then((m) => ({ default: m.DemoPage })));

export function App() {
  return (
    <AppErrorBoundary>
      <ThemeProvider>
        <I18nProvider>
          <BrowserRouter>
            <Suspense fallback={null}>
              <Routes>
                <Route path="/" element={<ChatPage />} />
                <Route path="/demo" element={<DemoPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </BrowserRouter>
        </I18nProvider>
      </ThemeProvider>
    </AppErrorBoundary>
  );
}
