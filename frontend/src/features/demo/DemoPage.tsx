import { useEffect, useRef, type KeyboardEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Avatar } from "../../components/Avatar";
import { HeaderPet } from "../../components/headerPet/HeaderPet";
import { PetPicker } from "../../components/headerPet/PetPicker";
import { Icon, type IconName } from "../../components/Icon";
import { showTelegramBack } from "../../lib/telegram";
import { useAppConfig } from "../../lib/useAppConfig";
import { useMediaQuery } from "../../lib/useMediaQuery";
import { useTheme } from "../../theme/ThemeContext";
import { StatusLine } from "../chat/ChatHeader";
import { AskTab } from "./AskTab";
import { CompareTab } from "./CompareTab";
import { DataTab } from "./DataTab";
import { PhotoTab } from "./PhotoTab";
import "./demo.css";

const TABS = [
  {
    id: "ask", label: "Ask (RAG)", icon: "send", title: "How the answers are made",
    description: "Ask about food in Phnom Penh and see which places the search finds, how it ranks them, and what the AI uses to answer.",
  },
  {
    id: "photo", label: "Photo (ML)", icon: "camera", title: "Identify a dish from a photo",
    description: "See the top predictions from an EfficientNet-B0 classifier trained on Food-101 and Khmer dishes.",
  },
  {
    id: "compare", label: "Compare retrieval", icon: "chart", title: "Compare retrieval methods",
    description: "Run the same query through TF-IDF, cosine similarity, BM25, embeddings, and hybrid search, or try Boolean search.",
  },
  {
    id: "data", label: "Data", icon: "list", title: "Explore the place data",
    description: "See where the Phnom Penh data comes from and how much of it includes dish names and opening hours.",
  },
] as const satisfies readonly { id: string; label: string; icon: IconName; title: string; description: string }[];
type TabId = (typeof TABS)[number]["id"];

/** "How it works": the same pipeline as the chat, with every step exposed (for presentations and the report). */
export function DemoPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { id: tab, title, description } = TABS.find((t) => t.id === params.get("tab")) ?? TABS[0];
  const { config, up: serverUp } = useAppConfig();
  const { pref, cycle } = useTheme();
  const verticalTabs = useMediaQuery("(min-width: 1024px)");
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    document.title = "Klean Nham – how it works";
    return () => { document.title = "Klean Nham – Phnom Penh food guide"; };
  }, []);

  // inside Telegram, its back button returns to the chat (the page is paused, and so is this, while the chat shows)
  useEffect(() => showTelegramBack(() => navigate("/")), [navigate]);

  const select = (id: TabId) => {
    if (id !== tab) window.scrollTo(0, 0);
    setParams(id === "ask" ? {} : { tab: id }, { replace: true });
  };

  const onTabKey = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    const last = TABS.length - 1;
    let next: number;
    switch (e.key) {
      case verticalTabs ? "ArrowDown" : "ArrowRight":
        next = i === last ? 0 : i + 1;
        break;
      case verticalTabs ? "ArrowUp" : "ArrowLeft":
        next = i === 0 ? last : i - 1;
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = last;
        break;
      default:
        return;
    }
    e.preventDefault();
    select(TABS[next].id);
    tabRefs.current[next]?.focus({ preventScroll: true });
  };

  const themeIcon: IconName = pref === "light" ? "sun" : pref === "dark" ? "moon" : "auto";
  return (
    <div className="demo-layout">
      <header className="demo-bar">
        <div className="demo-bar-inner">
          <Avatar size="md" />
          <div className="demo-bar-text">
            <p className="demo-name">Klean Nham (ឃ្លានញ៉ាំ)</p>
            <StatusLine status={serverUp ? "online" : "offline"} />
          </div>
          <div className="demo-head-actions">
            <PetPicker />
            <button type="button" className="icon-btn" aria-label={`Theme: ${pref}. Change theme`} title={pref} onClick={cycle}>
              <Icon name={themeIcon} />
            </button>
          </div>
        </div>
        <HeaderPet />
      </header>

      <aside className="demo-sidebar" aria-label="How it works">
        <div className="demo-sidebar-heading">
          <Avatar size="md" />
          <p>How it works</p>
        </div>
        <nav className="demo-sidebar-nav" aria-label="Demo navigation">
          <Link to="/" className="demo-chat-link">
            <Icon name="chat" />
            Chat
          </Link>
          <div className="demo-tabs" role="tablist" aria-label="Demo sections" aria-orientation={verticalTabs ? "vertical" : "horizontal"}>
            {TABS.map((t, i) => (
              <button
                key={t.id}
                ref={(el) => { tabRefs.current[i] = el; }}
                id={`tab-${t.id}`}
                type="button"
                role="tab"
                aria-selected={tab === t.id}
                aria-controls={`panel-${t.id}`}
                tabIndex={tab === t.id ? 0 : -1}
                onClick={() => select(t.id)}
                onKeyDown={(e) => onTabKey(e, i)}
              >
                <Icon name={t.icon} />
                {t.label}
              </button>
            ))}
          </div>
        </nav>
      </aside>

      <main className="demo">
        <div className="demo-intro">
          <h1>{title}</h1>
          <p className="demo-lead">{description}</p>
        </div>

        {/* Keep each panel mounted so switching tabs preserves its state. */}
        {TABS.map((t) => (
          <section key={t.id} id={`panel-${t.id}`} role="tabpanel" aria-labelledby={`tab-${t.id}`} className="demo-panel"
                   hidden={tab !== t.id}>
            {t.id === "ask" && <AskTab config={config} />}
            {t.id === "photo" && <PhotoTab />}
            {t.id === "compare" && <CompareTab config={config} />}
            {t.id === "data" && <DataTab />}
          </section>
        ))}
      </main>
    </div>
  );
}
