import { useCallback, useEffect, useState } from "react";
import Sidebar from "./components/Sidebar";
import ChatView from "./components/ChatView";
import { useChatStream } from "./hooks/useChatStream";
import * as api from "./lib/api";
import type {
  BatchUploadResponse,
  ChatMessage,
  ConversationSummary,
  DocumentRecord,
} from "./types/api";

function newConversationId(): string {
  return crypto.randomUUID();
}

export default function App() {
  const [darkMode, setDarkMode] = useState<boolean>(() => {
    return localStorage.getItem("doctrace-theme") === "dark";
  });

  // Lifted state shared between Sidebar and ChatView. Plain useState + props
  // is enough here — a handful of shallow values with exactly two consumers
  // doesn't justify a context/store dependency.
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string>(newConversationId());
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [docScope, setDocScope] = useState<string[] | null>(null);
  const [highlightedSourceKey, setHighlightedSourceKey] = useState<string | null>(null);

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
    refreshDocuments();
    refreshConversations();
  }, [refreshDocuments, refreshConversations]);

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
  };

  const handleSelectConversation = (conversationId: string) => {
    api.getConversation(conversationId).then((detail) => {
      setActiveConversationId(conversationId);
      setMessages(detail.messages);
      setHighlightedSourceKey(null);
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
      />
      <main className="flex-1">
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
  );
}
