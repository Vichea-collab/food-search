import { Activity, Component, lazy, Suspense, useState, type ComponentType, type ReactNode } from "react";
import { BrowserRouter, Navigate, useMatch } from "react-router-dom";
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

function Pages() {
  const isChat = !!useMatch("/");
  const isDemo = !!useMatch("/demo");
  const [visitedChat, setVisitedChat] = useState(isChat);
  const [visitedDemo, setVisitedDemo] = useState(isDemo);
  if (isChat && !visitedChat) setVisitedChat(true);
  if (isDemo && !visitedDemo) setVisitedDemo(true);
  // Keep each visited page's conversation in memory and pause its effects while it is hidden.
  return (
    <>
      {!isChat && !isDemo && <Navigate to="/" replace />}
      {visitedChat && (
        <Suspense fallback={null}>
          <Activity mode={isChat ? "visible" : "hidden"}><ChatPage /></Activity>
        </Suspense>
      )}
      {visitedDemo && (
        <Suspense fallback={null}>
          <Activity mode={isDemo ? "visible" : "hidden"}><DemoPage /></Activity>
        </Suspense>
      )}
    </>
  );
}

export function App() {
  return (
    <AppErrorBoundary>
      <ThemeProvider>
        <I18nProvider>
          <BrowserRouter>
            <Pages />
          </BrowserRouter>
        </I18nProvider>
      </ThemeProvider>
    </AppErrorBoundary>
  );
}
