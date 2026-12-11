import { useCallback, useEffect, useState } from "react";
import { Menu } from "lucide-react";
import AuthScreen from "./components/AuthScreen";
import Sidebar from "./components/Sidebar";
import ChatView from "./components/ChatView";
import { useChatStream } from "./hooks/useChatStream";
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

  useEffect(() => {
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
  const [highlightedSourceKey, setHighlightedSourceKey] = useState<string | null>(null);

  // Mobile slide-in drawer visibility, and the desktop-only icon-rail
  // collapse. Kept separate: collapsing on desktop never affects mobile,
  // since only a `md:`-visible button can ever flip `sidebarCollapsed`.
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("doctrace-theme", darkMode ? "dark" : "light");
  }, [darkMode]);

  const refreshDocuments = useCallback(() => {
    api.listDocuments().then((res) => setDocuments(res.documents));
  }, []);

  const refreshConversations = useCallback(() => {
    api.listConversations().then((res) => setConversations(res.conversations));
  }, []);

  useEffect(() => {
    if (!currentUser) return;
    refreshDocuments();
    refreshConversations();
  }, [currentUser, refreshDocuments, refreshConversations]);

  const { streamingText, isStreaming, send } = useChatStream({
    onDone: (result) => {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: result.answer,
          sources: result.verified_sources,
          standalone_query: result.standalone_query,
        },
      ]);
      refreshConversations();
    },
    onError: (message) => {
      setMessages((prev) => [...prev, { role: "assistant", content: message, sources: [] }]);
    },
  });

  const handleSend = (question: string) => {
    setMessages((prev) => [...prev, { role: "user", content: question }]);
    void send(question, activeConversationId, docScope);
  };

  const handleUpload = async (files: File[]): Promise<BatchUploadResponse> => {
    const result = await api.uploadDocuments(files);
    refreshDocuments();
    return result;
  };

  const handleDeleteDocument = (docId: string) => {
    void api.deleteDocument(docId).then(refreshDocuments);
  };

  const handleNewChat = () => {
    setActiveConversationId(newConversationId());
    setMessages([]);
    setHighlightedSourceKey(null);
    setMobileSidebarOpen(false);
  };

  const handleSelectConversation = (conversationId: string) => {
    api.getConversation(conversationId).then((detail) => {
      setActiveConversationId(conversationId);
      setMessages(detail.messages);
      setHighlightedSourceKey(null);
      setMobileSidebarOpen(false);
    });
  };

  const handleDeleteConversation = (conversationId: string) => {
    api.deleteConversation(conversationId).then(() => {
      refreshConversations();
      if (conversationId === activeConversationId) {
        handleNewChat();
      }
    });
  };

  const handleCiteClick = (key: string) => {
    setHighlightedSourceKey(key);
    const el = document.getElementById(`source-card-${key}`);
    el?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const handleLogout = () => {
    void api.logout().then(() => {
      setCurrentUser(null);
      setDocuments([]);
      setConversations([]);
      setMessages([]);
      setDocScope(null);
      setHighlightedSourceKey(null);
      setActiveConversationId(newConversationId());
    });
  };

  if (!authChecked) {
    return <div className="h-screen w-full bg-surface-light dark:bg-surface-dark" />;
  }

  if (!currentUser) {
    return <AuthScreen onAuthenticated={setCurrentUser} />;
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
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-border-light bg-card-light
          px-3 py-2.5 md:hidden dark:border-border-dark dark:bg-card-dark">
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
        <main className="min-h-0 flex-1">
          <ChatView
            messages={messages}
            streamingText={streamingText}
            isStreaming={isStreaming}
            hasDocuments={documents.length > 0}
            highlightedKey={highlightedSourceKey}
            onSend={handleSend}
            onCiteClick={handleCiteClick}
          />
        </main>
      </div>
    </div>
  );
}
