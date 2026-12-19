import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Menu } from "lucide-react";
import AuthScreen from "./components/AuthScreen";
import Sidebar from "./components/Sidebar";
import LivelyBackground from "./components/LivelyBackground";
import ChatView from "./components/ChatView";
import { useChatStream, type PendingTurn } from "./hooks/useChatStream";
import * as api from "./lib/api";
import type {
  BatchUploadResponse,
  ChatMessage,
  ConversationSummary,
  DocumentRecord,
  UserPublic,
} from "./types/api";

function newConversationId(): string {
  return crypto.randomUUID();
}

export default function App() {
  const [darkMode, setDarkMode] = useState<boolean>(() => {
    return localStorage.getItem("doctrace-theme") === "dark";
  });

  // Auth gate: `authChecked` flips once the initial `/api/auth/me` call
  // resolves (success or 401), so we never flash the login screen while
  // that's still in flight. `currentUser` null + checked means "show login".
  const [currentUser, setCurrentUser] = useState<UserPublic | null>(null);
  const [authChecked, setAuthChecked] = useState(false);

  const [demoMode, setDemoMode] = useState(false);
  const [authNotice, setAuthNotice] = useState<string | null>(null);

  useEffect(() => {
    api
      .getHealth()
      .then((health) => setDemoMode(health.demo_mode))
      .catch(() => {}); // Only decides whether demo extras appear
    api
      .getCurrentUser()
      .then(setCurrentUser)
      .catch(() => setCurrentUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  // Lifted state shared between Sidebar and ChatView. Plain useState + props
  // is enough here — a handful of shallow values with exactly two consumers
  // doesn't justify a context/store dependency.
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string>(newConversationId());
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [docScope, setDocScope] = useState<string[] | null>(null);

  // Read by stream callbacks, which outlive the render they were created in.
  const activeConversationIdRef = useRef(activeConversationId);
  activeConversationIdRef.current = activeConversationId;

  // Mobile slide-in drawer visibility, and the desktop-only icon-rail
  // collapse. Kept separate: collapsing on desktop never affects mobile,
  // since only a `md:`-visible button can ever flip `sidebarCollapsed`.
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(
    () => localStorage.getItem("doctrace-sidebar") === "collapsed"
  );

  useEffect(() => {
    localStorage.setItem("doctrace-sidebar", sidebarCollapsed ? "collapsed" : "expanded");
  }, [sidebarCollapsed]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("doctrace-theme", darkMode ? "dark" : "light");
  }, [darkMode]);

  const refreshDocuments = useCallback(
    () => api.listDocuments().then((res) => setDocuments(res.documents)),
    []
  );

  const refreshConversations = useCallback(() => {
    api.listConversations().then((res) => setConversations(res.conversations));
  }, []);

  useEffect(() => {
    if (!currentUser) return;
    void refreshDocuments().catch(() => {});
    refreshConversations();
  }, [currentUser, refreshDocuments, refreshConversations]);

  // The user may have switched chats since asking. The server saves finished turns, so
  // one that belongs to another conversation is simply loaded when it's next opened.
  const appendTurn = (turn: PendingTurn, reply: ChatMessage) => {
    if (turn.conversationId !== activeConversationIdRef.current) return;
    setMessages((prev) => [...prev, { role: "user", content: turn.question }, reply]);
  };

  const { streamingText, pendingTurn, send, cancel } = useChatStream({
    onDone: (result, turn) => {
      appendTurn(turn, {
        role: "assistant",
        content: result.answer,
        sources: result.verified_sources,
        standalone_query: result.standalone_query,
      });
      refreshConversations();
    },
    onError: (message, turn) => {
      appendTurn(turn, { role: "assistant", content: message, sources: [] });
    },
  });

  // The in-flight question isn't in `messages` until its answer completes, so leaving
  // the conversation and coming back still shows it.
  const isActiveStreaming = pendingTurn?.conversationId === activeConversationId;
  const visibleMessages = useMemo<ChatMessage[]>(
    () =>
      pendingTurn && isActiveStreaming
        ? [...messages, { role: "user", content: pendingTurn.question }]
        : messages,
    [messages, pendingTurn, isActiveStreaming]
  );

  const handleSend = (question: string) => {
    void send(question, activeConversationId, docScope);
  };

  const handleUpload = async (files: File[]): Promise<BatchUploadResponse> => {
    const result = await api.uploadDocuments(files);
    await refreshDocuments();
    return result;
  };

  const handleLoadSample = async () => {
    const { items } = await handleUpload([await api.fetchSampleDocument()]);
    const failed = items.find((item) => item.status === "error");
    if (failed) throw new Error(failed.error_message ?? "Could not load the sample document.");
  };

  const handleDeleteDocument = (docId: string) => {
    void api.deleteDocument(docId).then(() => {
      setDocScope((scope) => {
        const next = scope?.filter((id) => id !== docId);
        return next?.length ? next : null;
      });
      void refreshDocuments();
    });
  };

  const handleNewChat = () => {
    setActiveConversationId(newConversationId());
    setMessages([]);
    setMobileSidebarOpen(false);
  };

  const handleSelectConversation = (conversationId: string) => {
    api.getConversation(conversationId).then((detail) => {
      setActiveConversationId(conversationId);
      setMessages(detail.messages);
      setMobileSidebarOpen(false);
    });
  };

  const handleDeleteConversation = (conversationId: string) => {
    // Otherwise the finished answer would recreate the conversation on the server.
    if (pendingTurn?.conversationId === conversationId) cancel();
    api.deleteConversation(conversationId).then(() => {
      refreshConversations();
      if (conversationId === activeConversationId) {
        handleNewChat();
      }
    });
  };

  const resetToSignedOut = useCallback(() => {
    cancel();
    setCurrentUser(null);
    setDocuments([]);
    setConversations([]);
    setMessages([]);
    setDocScope(null);
    setActiveConversationId(newConversationId());
  }, [cancel]);

  const handleLogout = () => {
    cancel();
    void api.logout().then(resetToSignedOut);
  };

  // Only while signed in: a 401 from the first load or a wrong password isn't an expiry.
  useEffect(() => {
    if (!currentUser) return;
    const handleExpired = () => {
      setAuthNotice(
        demoMode
          ? "The demo restarted and its data was cleared. Please start again."
          : "Your session has ended. Please sign in again."
      );
      resetToSignedOut();
    };
    window.addEventListener(api.SESSION_EXPIRED_EVENT, handleExpired);
    return () => window.removeEventListener(api.SESSION_EXPIRED_EVENT, handleExpired);
  }, [currentUser, demoMode, resetToSignedOut]);

  const handleAuthenticated = (user: UserPublic) => {
    setAuthNotice(null);
    setCurrentUser(user);
  };

  if (!authChecked) {
    return <div className="h-screen w-full bg-surface-light dark:bg-surface-dark" />;
  }

  if (!currentUser) {
    return (
      <AuthScreen onAuthenticated={handleAuthenticated} demoMode={demoMode} notice={authNotice} />
    );
  }

  return (
    <div className="flex h-screen w-full overflow-hidden">
      <Sidebar
        darkMode={darkMode}
        onToggleDark={() => setDarkMode((v) => !v)}
        documents={documents}
        onUpload={handleUpload}
        onDeleteDocument={handleDeleteDocument}
        docScope={docScope}
        onDocScopeChange={setDocScope}
        conversations={conversations}
        activeConversationId={activeConversationId}
        onNewChat={handleNewChat}
        onSelectConversation={handleSelectConversation}
        onDeleteConversation={handleDeleteConversation}
        collapsed={sidebarCollapsed}
        onToggleCollapsed={() => setSidebarCollapsed((v) => !v)}
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        user={currentUser}
        onLogout={handleLogout}
      />
      <div className="relative isolate flex min-w-0 flex-1 flex-col">
        <LivelyBackground calm={visibleMessages.length > 0 || isActiveStreaming} />
        <header className="flex items-center gap-3 border-b border-border-light/70 bg-card-light/70
          px-3 py-2.5 backdrop-blur-xl md:hidden dark:border-border-dark/70 dark:bg-card-dark/70">
          <button
            type="button"
            onClick={() => setMobileSidebarOpen(true)}
            aria-label="Open menu"
            className="rounded-full p-2 text-slate-500 hover:bg-slate-100 active:scale-95
              dark:text-muted-dark dark:hover:bg-elevated-dark"
          >
            <Menu size={20} />
          </button>
          <img
            src={darkMode ? "/logo_dark.png" : "/logo_light.png"}
            alt="DocTrace"
            className="h-6"
          />
        </header>
        {demoMode && (
          <p
            role="note"
            className="flex items-center justify-center gap-2 border-b border-amber-200/60
              bg-amber-50/70 px-3 py-1.5 text-center text-xs text-amber-900 backdrop-blur-xl
              dark:border-amber-500/15 dark:bg-amber-950/30 dark:text-amber-200"
          >
            <span aria-hidden="true" className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
            Demo: accounts, chats, and files are erased regularly, and your documents' text is sent
            to Google Gemini. Please don't upload anything private.
          </p>
        )}
        <main className="min-h-0 flex-1">
          <ChatView
            key={activeConversationId}
            messages={visibleMessages}
            streamingText={isActiveStreaming ? streamingText : null}
            isStreaming={pendingTurn !== null}
            hasDocuments={documents.length > 0}
            onSend={handleSend}
            onLoadSample={handleLoadSample}
          />
        </main>
      </div>
    </div>
  );
}
