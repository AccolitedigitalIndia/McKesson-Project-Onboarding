import { createRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import { useValidation } from "../../hooks/onboarding/useValidation";
import { useRequirementsConfig } from "../../hooks/onboarding/useRequirementsConfig";
import { useSaveDraft } from "../../hooks/onboarding/useSaveDraft";
import { useSubmitOnboarding } from "../../hooks/onboarding/useSubmitOnboarding";
import { ApiError } from "../../services/onboardingApi";
import { useOnboardingDraft } from "../../store/onboardingDraft";
import { buildChatScript, buildChatGreeting, type ChatTopic } from "../../utils/chatScript";
import { AgentBubble } from "../../components/onboarding/chat/AgentBubble";
import { UserBubble } from "../../components/onboarding/chat/UserBubble";
import { ChatTopicChecklist } from "../../components/onboarding/chat/ChatTopicChecklist";
import { ChatInput } from "../../components/onboarding/chat/ChatInput";
import { ChatBottomNav } from "../../components/onboarding/chat/ChatBottomNav";
import { ChatProgressHeader } from "../../components/onboarding/chat/ChatProgressHeader";
import { SparkleIcon } from "../../components/icons/SparkleIcon";

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/chat",
  component: ChatPage,
});

type AgentMessage = {
  id: string;
  role: "agent";
  text: string;
  ctaOptions?: { label: string; responseText: string }[];
  ctaDisabled: boolean;
};
type UserMessage = { id: string; role: "user"; text: string };
type LoadingMessage = { id: string; role: "loading" };
type ChatMessage = AgentMessage | UserMessage | LoadingMessage;

function ChatPage() {
  const { customer, customerId } = useOnboardingNav();
  const navigate = useNavigate();
  const { dispatch, state } = useOnboardingDraft();

  const { data: validationData } = useValidation(customerId);
  const validationRecords = validationData?.records ?? [];
  const { data: requirements = [] } = useRequirementsConfig(customer?.archetype ?? "other");
  const saveDraft = useSaveDraft();
  const submitOnboarding = useSubmitOnboarding();

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [topicIndex, setTopicIndex] = useState(-1);
  const [allComplete, setAllComplete] = useState(false);
  const [chatScript, setChatScript] = useState<ChatTopic[]>([]);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const startedRef = useRef(false);
  // Keep chatScript in a ref so setTimeout callbacks always see the latest value
  const chatScriptRef = useRef<ChatTopic[]>([]);

  function scrollToBottom() {
    requestAnimationFrame(() => {
      if (scrollRef.current) {
        scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
      }
    });
  }

  function appendMsg(msg: ChatMessage) {
    setMessages((prev) => [...prev, msg]);
    scrollToBottom();
  }

  function replaceMsg(id: string, msg: ChatMessage) {
    setMessages((prev) => prev.map((m) => (m.id === id ? msg : m)));
    scrollToBottom();
  }

  function showTopic(script: ChatTopic[], idx: number) {
    const loadId = `loading-topic-${idx}`;
    appendMsg({ id: loadId, role: "loading" });
    setTimeout(() => {
      const topic = script[idx];
      replaceMsg(loadId, {
        id: `agent-topic-${idx}`,
        role: "agent",
        text: topic.agentMessage,
        ctaOptions: topic.ctaOptions,
        ctaDisabled: false,
      });
      setTopicIndex(idx);
    }, 700);
  }

  // Build chat script once customer data is ready
  useEffect(() => {
    if (!customer) return;
    const script = buildChatScript(customer, validationRecords, requirements);
    setChatScript(script);
    chatScriptRef.current = script;
  }, [customer, validationRecords, requirements]);

  // Fire the greeting once the script is built (runs exactly once)
  useEffect(() => {
    if (chatScript.length === 0 || startedRef.current) return;
    startedRef.current = true;

    const firstName = customer?.contacts.find((c) => c.role === "primary")?.firstName ?? "there";
    const greeting = buildChatGreeting(firstName);

    const greetingLoadId = "loading-greeting";
    appendMsg({ id: greetingLoadId, role: "loading" });

    setTimeout(() => {
      replaceMsg(greetingLoadId, {
        id: "agent-greeting",
        role: "agent",
        text: greeting,
        ctaOptions: undefined,
        ctaDisabled: false,
      });
      setTimeout(() => {
        showTopic(chatScriptRef.current, 0);
      }, 1000);
    }, 800);
  }, [chatScript, customer]);

  function handleCta(topicIdx: number, responseText: string) {
    // Disable CTAs on the answered message
    setMessages((prev) =>
      prev.map((m) =>
        m.id === `agent-topic-${topicIdx}` && m.role === "agent" ? { ...m, ctaDisabled: true } : m,
      ),
    );

    const userMsgId = crypto.randomUUID();
    appendMsg({ id: userMsgId, role: "user", text: responseText });

    dispatch({ type: "CHAT_CONFIRM", payload: { topicIndex: topicIdx, responseText } });

    const script = chatScriptRef.current;
    if (topicIdx < script.length - 1) {
      setTimeout(() => {
        showTopic(script, topicIdx + 1);
      }, 400);
    } else {
      setAllComplete(true);
    }
  }

  async function handleContinue() {
    setSubmitError(null);
    try {
      try {
        await saveDraft.mutateAsync({
          customerId,
          step: "verify",
          data: state.chatConfirmations as Record<string, unknown>,
        });
      } catch (err) {
        // 409 means the session is already submitted — /submit is idempotent so proceed
        if (!(err instanceof ApiError && err.status === 409)) throw err;
      }
      const result = await submitOnboarding.mutateAsync({ customerId });
      void navigate({
        to: "/onboarding/upload",
        search: { customerId, submissionId: result.submissionId },
      });
    } catch {
      setSubmitError("Something went wrong submitting your application. Please try again.");
    }
  }

  const primaryContact = customer?.contacts.find((c) => c.role === "primary");
  const contactName = primaryContact
    ? `${primaryContact.firstName} ${primaryContact.lastName}`
    : "Your Rep";

  const activeTopicForChecklist = Math.max(0, topicIndex);
  const percentComplete = allComplete
    ? 100
    : Math.round((Math.max(0, topicIndex) / (chatScript.length || 6)) * 100);
  const estimatedMinutes = Math.max(1, 35 - Math.max(0, topicIndex) * 5);
  const isBusy = saveDraft.isPending || submitOnboarding.isPending;

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <ChatProgressHeader
        practiceName={customer?.businessInfo.legalName ?? ""}
        percentComplete={percentComplete}
        estimatedMinutes={estimatedMinutes}
        contactName={contactName}
      />

      <div className="flex flex-1 overflow-hidden">
        {/* Left sidebar */}
        <aside className="bg-sidebar-gradient hidden w-[505px] shrink-0 flex-col gap-6 overflow-y-auto px-10 py-10 lg:flex">
          <div className="bg-mack-badge-bg border-cta rounded-badge flex w-fit items-center gap-1.5 border px-3 py-1.5">
            <SparkleIcon />
            <span className="text-sidebar-text text-xs font-medium">Powered by Mack AI</span>
          </div>

          {chatScript.length > 0 && (
            <ChatTopicChecklist topics={chatScript} currentTopicIndex={activeTopicForChecklist} />
          )}
        </aside>

        {/* Chat main area */}
        <div className="flex flex-1 flex-col overflow-hidden bg-white">
          <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto px-12 py-8">
            {messages.map((msg) => {
              if (msg.role === "loading") {
                return <AgentBubble key={msg.id} isLoading />;
              }
              if (msg.role === "agent") {
                const topicNum = parseInt(msg.id.replace("agent-topic-", ""), 10);
                return (
                  <AgentBubble
                    key={msg.id}
                    text={msg.text}
                    ctaOptions={msg.ctaOptions}
                    ctaDisabled={msg.ctaDisabled}
                    onCta={
                      !isNaN(topicNum)
                        ? (responseText) => handleCta(topicNum, responseText)
                        : undefined
                    }
                  />
                );
              }
              return <UserBubble key={msg.id} text={msg.text} />;
            })}
          </div>

          <div className="shrink-0 px-12 pb-4 pt-2">
            <ChatInput disabled />
          </div>
        </div>
      </div>

      {submitError && (
        <p role="alert" className="shrink-0 bg-red-50 px-8 py-2 text-center text-sm text-red-700">
          {submitError}
        </p>
      )}
      <ChatBottomNav
        onSaveExit={() => void navigate({ to: "/onboarding/welcome", search: { customerId } })}
        continueEnabled={allComplete && !isBusy}
        onContinue={() => {
          void handleContinue();
        }}
      />
    </div>
  );
}
