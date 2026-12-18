import { useCallback, useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n/I18nContext";
import { haptic } from "../../lib/telegram";
import { storage } from "../../lib/storage";
import { useAppConfig } from "../../lib/useAppConfig";
import { ChatHeader, type ShownStatus } from "./ChatHeader";
import { useImageDrop } from "../../lib/useImageDrop";
import { Icon } from "../../components/Icon";
import { Composer, type ComposerHandle } from "./Composer";
import { LocationSheet } from "./LocationSheet";
import { ProfilePanel, type VoiceGender } from "./ProfilePanel";
import { Thread } from "./Thread";
import { useChat, type LocationChoice, type VoiceReply } from "./useChat";
import "./chat.css";

/** The chat app (website and Telegram Mini App): profile, chat, and the location sheet. */
export function ChatPage() {
  const { config, up: serverUp } = useAppConfig();
  const [model, setModel] = useState<string | null>(() => storage.get("model"));
  const chosenModel = !config || model === config.no_llm || config.models.some((m) => m.id === model)
    ? model
    : config.default_model;
  const modelRef = useRef(chosenModel);
  const [voiceGender, setVoiceGender] = useState<VoiceGender>(() => (storage.get("voice-gender") === "male" ? "male" : "female"));
  const voiceRef = useRef<string>(voiceGender);
  const [voiceReply, setVoiceReply] = useState<VoiceReply>(() => {
    const saved = storage.get("voice-reply");
    return saved === "voice" || saved === "text" ? saved : "ask";
  });
  const voiceReplyRef = useRef<VoiceReply>(voiceReply);
  const [profileOpen, setProfileOpen] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  const sheetResolve = useRef<((choice: LocationChoice) => void) | null>(null);

  useEffect(() => {
    modelRef.current = chosenModel;
  }, [chosenModel]);

  const chooseVoiceGender = useCallback((g: VoiceGender) => {
    voiceRef.current = g;
    setVoiceGender(g);
    storage.set("voice-gender", g);
    haptic("select");
  }, []);

  const chooseVoiceReply = useCallback((mode: VoiceReply) => {
    voiceReplyRef.current = mode;
    setVoiceReply(mode);
    storage.set("voice-reply", mode);
    haptic("select");
  }, []);

  const chooseModel = useCallback((id: string) => {
    modelRef.current = id;
    setModel(id);
    storage.set("model", id);
    haptic("select");
  }, []);

  const askLocation = useCallback(
    () => new Promise<LocationChoice>((resolve) => {
      sheetResolve.current = resolve;
      setSheetOpen(true);
    }),
    [],
  );
  const onSheetDone = useCallback((choice: LocationChoice) => {
    setSheetOpen(false);
    sheetResolve.current?.(choice);
    sheetResolve.current = null;
  }, []);

  const { lang, t } = useI18n();
  const langRef = useRef<string>(lang);
  useEffect(() => {
    langRef.current = lang;
  }, [lang]);
  const chat = useChat({ askLocation, modelRef, langRef, voiceRef, voiceReplyRef });
  const composer = useRef<ComposerHandle>(null);
  const photoDrop = useImageDrop((f) => composer.current?.attach(f), !!config?.photo_search && !profileOpen);
  const status: ShownStatus = serverUp ? chat.status : "offline";

  const closeProfile = useCallback(() => {
    setProfileOpen(false);
    document.querySelector<HTMLButtonElement>(".who")?.focus({ preventScroll: true });
  }, []);

  return (
    <div className="app">
      <ProfilePanel
        open={profileOpen}
        onClose={closeProfile}
        status={status}
        config={config}
        model={chosenModel}
        onModel={chooseModel}
        voiceGender={voiceGender}
        onVoiceGender={chooseVoiceGender}
        voiceReply={voiceReply}
        onVoiceReply={chooseVoiceReply}
        location={chat.location}
        onLocationOff={() => chat.setLocation(null)}
        recent={chat.recent}
        onAsk={(q) => {
          setProfileOpen(false);
          chat.send(q);
        }}
        onNewChat={() => {
          setProfileOpen(false);
          chat.newChat();
        }}
      />
      <section className="chat" aria-label="Chat" {...photoDrop.bind}>
        <ChatHeader status={status} profileOpen={profileOpen} onOpenProfile={() => setProfileOpen(true)} />
        <Thread messages={chat.messages} busy={chat.busy} scroll={chat.scroll} onSuggestion={chat.send}
                onChooseVoice={chat.chooseVoice} onShown={chat.setShown} />
        <Composer
          ref={composer}
          busy={chat.busy}
          photoSearch={!!config?.photo_search}
          voiceOn={!!config?.voice}
          onSend={chat.send}
          onPhoto={chat.sendPhoto}
          onVoice={chat.sendVoice}
          models={config?.models ?? []}
          currentModel={chosenModel ?? ""}
          noAi={config?.no_llm}
          onModel={chooseModel}
          onNewChat={chat.newChat}
        />
        {photoDrop.dragging && (
          <div className="drop-overlay" aria-hidden="true">
            <Icon name="camera" />
            <p>{t("photoDrop")}</p>
          </div>
        )}
      </section>
      <LocationSheet open={sheetOpen} onLocated={chat.setLocation} onDone={onSheetDone} />
    </div>
  );
}
