"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";

import {
  getChatAvailability,
  getConversation,
  getConversations,
  getDataSources,
  getMetrics,
  getRobots,
  runRobot,
  saveAnalysisTurn,
  streamChat,
} from "@/lib/api";
import type {
  AnalysisResult,
  ChatAvailability,
  ChartBlock,
  ChatTurn,
  ClarificationRequest,
  ConversationSummary,
  DataSource,
  MessageBlock,
  MetricVersion,
  ReportDocument,
  Robot,
  RobotRun,
  TextBlock,
} from "@/lib/types";

import { Icon } from "./icons";
import { PageHeader } from "./page-header";
import { ResultCanvas } from "./result-canvas";

const EXAMPLES = [
  { label: "渠道净收入", question: "按渠道查看上周净收入" },
  { label: "城市毛利率", question: "按城市查看上周毛利率" },
  { label: "营销 GMV", question: "按活动类型查看上周营销GMV" },
  { label: "骑手规模", question: "按城市查看上周骑手数" },
  { label: "库存周转", question: "按品类查看上周库存周转天数" },
  { label: "配送时效", question: "按城市查看上周配送准时率" },
  { label: "净收入口径", question: "净收入口径是什么" },
  { label: "变化归因", question: "为什么上周净收入变化" },
  { label: "经营简报", question: "生成上周净收入简报" },
];

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
};

export function AnalysisWorkspace() {
  const [metrics, setMetrics] = useState<MetricVersion[]>([]);
  const [dataSources, setDataSources] = useState<DataSource[]>([]);
  const [availability, setAvailability] = useState<ChatAvailability>();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [currentTurn, setCurrentTurn] = useState<ChatTurn>();
  const [pendingClarification, setPendingClarification] =
    useState<ClarificationRequest>();
  const [liveBlocks, setLiveBlocks] = useState<MessageBlock[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();
  const [savingAnalysis, setSavingAnalysis] = useState(false);
  const [savedRobot, setSavedRobot] = useState<Robot>();
  const [publishToDashboard, setPublishToDashboard] = useState(true);
  const [savedAnalyses, setSavedAnalyses] = useState<Robot[]>([]);
  const [runningSavedId, setRunningSavedId] = useState<string>();
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [loadingConversationId, setLoadingConversationId] =
    useState<string>();
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    Promise.all([
      getMetrics(),
      getDataSources(),
      getChatAvailability(),
      getRobots(),
      getConversations(),
    ])
      .then(
        ([
          metricItems,
          sourceItems,
          availabilityStatus,
          robotItems,
          conversationItems,
        ]) => {
          setMetrics(metricItems);
          setDataSources(sourceItems);
          setAvailability(availabilityStatus);
          setSavedAnalyses(robotItems.filter(isSavedAnalysis));
          setConversations(conversationItems);
        },
      )
      .catch((cause: unknown) => {
        setError(cause instanceof Error ? cause.message : "数据 Agent 初始化失败");
      });
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingText]);

  useEffect(() => {
    setSavedRobot(undefined);
    setPublishToDashboard(true);
    setNotice(undefined);
  }, [currentTurn?.turn_id]);

  const displayedBlocks = currentTurn?.blocks ?? liveBlocks;
  const resultTitle = findChart(displayedBlocks)?.chart.title ?? "分析结果";
  const analysisReady = availability?.available === true;
  const canSaveAnalysis = Boolean(
    currentTurn?.turn_id &&
      (currentTurn.query_spec ||
        currentTurn.comparison_request ||
        currentTurn.blocks.some(
          (block) =>
            block.block_type === "analysis" || block.block_type === "report",
        )),
  );

  async function refreshConversationList() {
    try {
      setConversations(await getConversations());
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "历史会话列表刷新失败",
      );
    }
  }

  function startNewConversation() {
    if (loading || loadingConversationId) return;
    setConversationId(undefined);
    setCurrentTurn(undefined);
    setPendingClarification(undefined);
    setMessages([]);
    setLiveBlocks([]);
    setStreamingText("");
    setQuestion("");
    setError(undefined);
    setNotice(undefined);
  }

  async function openConversation(conversation: ConversationSummary) {
    if (loading || loadingConversationId) return;

    setLoadingConversationId(conversation.conversation_id);
    setError(undefined);
    setNotice(undefined);
    try {
      const detail = await getConversation(conversation.conversation_id);
      const restoredMessages = detail.turns.flatMap<ChatMessage>((turn) => [
        {
          id: `${turn.turn_id}:user`,
          role: "user",
          content: turn.user_text,
        },
        {
          id: `${turn.turn_id}:assistant`,
          role: "assistant",
          content: conversationAssistantContent(turn),
        },
      ]);
      const latestTurn = detail.turns.at(-1);
      setConversationId(detail.conversation_id);
      setMessages(restoredMessages);
      setCurrentTurn(latestTurn);
      setPendingClarification(
        latestTurn?.status === "clarification_required"
          ? latestTurn.clarification ?? undefined
          : undefined,
      );
      setLiveBlocks([]);
      setStreamingText("");
      setQuestion("");
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "历史会话加载失败",
      );
    } finally {
      setLoadingConversationId(undefined);
    }
  }

  async function submitQuestion(
    event?: FormEvent,
    preset?: string,
    answerValue?: string,
  ) {
    event?.preventDefault();
    const text = (preset ?? question).trim();
    if (!text || loading || !analysisReady) return;

    setQuestion("");
    setError(undefined);
    setLoading(true);
    setStreamingText("");
    setLiveBlocks([]);
    setMessages((items) => [
      ...items,
      { id: crypto.randomUUID(), role: "user", content: text },
    ]);

    let blocks: MessageBlock[] = [];
    let completed = false;
    const clarification = pendingClarification;
    try {
      await streamChat(
        {
          message: text,
          conversation_id: conversationId,
          conversation_action: clarification ? "answer" : "auto",
          question_id:
            clarification?.question_id ?? clarification?.clarification_id,
          answers: clarification
            ? { [clarification.slot]: answerValue ?? text }
            : undefined,
          state_revision: clarification?.state_revision,
        },
        (streamEvent) => {
          if (streamEvent.conversation_id) setConversationId(streamEvent.conversation_id);
          if (streamEvent.event === "block.started" && streamEvent.block) {
            const incoming: MessageBlock =
              streamEvent.block.block_type === "text"
                ? { ...streamEvent.block, content: "" }
                : streamEvent.block;
            blocks = [
              ...blocks.filter((item) => item.block_id !== incoming.block_id),
              incoming,
            ];
            setLiveBlocks(blocks);
          } else if (streamEvent.event === "block.delta" && streamEvent.delta) {
            const textIndex = blocks.findLastIndex((item) => item.block_type === "text");
            if (textIndex >= 0) {
              const block = blocks[textIndex] as TextBlock;
              blocks[textIndex] = { ...block, content: block.content + streamEvent.delta };
              setLiveBlocks([...blocks]);
            }
            setStreamingText((value) => value + streamEvent.delta);
          } else if (streamEvent.event === "block.completed" && streamEvent.block) {
            blocks = [
              ...blocks.filter((item) => item.block_id !== streamEvent.block?.block_id),
              streamEvent.block,
            ];
            setLiveBlocks(blocks);
          } else if (streamEvent.event === "turn.completed" && streamEvent.response) {
            const response = streamEvent.response;
            completed = true;
            setCurrentTurn(response);
            setPendingClarification(
              response.status === "clarification_required"
                ? response.clarification ?? undefined
                : undefined,
            );
            setLiveBlocks([]);
            const summary = response.blocks.find(
              (item): item is TextBlock => item.block_type === "text",
            );
            setMessages((items) => [
              ...items,
              {
                id: response.turn_id,
                role: "assistant",
                content: summary?.content ?? "分析已完成，结果已更新到右侧。",
              },
            ]);
          } else if (
            streamEvent.event === "clarification.requested" &&
            streamEvent.clarification
          ) {
            setPendingClarification(streamEvent.clarification);
          } else if (streamEvent.event === "turn.failed") {
            setPendingClarification(undefined);
            setError(streamEvent.error_message ?? "分析请求失败");
          }
        },
      );
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "分析请求失败");
    } finally {
      setLoading(false);
      setStreamingText("");
      if (completed) void refreshConversationList();
    }
  }

  async function saveAnalysisResult() {
    if (!currentTurn || savingAnalysis) return;
    setSavingAnalysis(true);
    setError(undefined);
    setNotice(undefined);
    try {
      const robot = await saveAnalysisTurn(
        currentTurn.turn_id,
        publishToDashboard,
      );
      setSavedRobot(robot);
      setSavedAnalyses((items) => [
        robot,
        ...items.filter((item) => item.robot_id !== robot.robot_id),
      ]);
      setNotice(
        publishToDashboard
          ? `分析结果已保存，并发布到数据大盘，包含 ${robot.definition.sql_snapshots?.length ?? 0} 条 SQL 快照`
          : `分析结果已保存，当前不在数据大盘展示，包含 ${robot.definition.sql_snapshots?.length ?? 0} 条 SQL 快照`,
      );
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "保存为数字 Agent 失败",
      );
    } finally {
      setSavingAnalysis(false);
    }
  }

  async function runSavedAnalysis(robot: Robot) {
    setRunningSavedId(robot.robot_id);
    setError(undefined);
    setNotice(undefined);
    try {
      const run = await runRobot(robot.robot_id);
      if (run.status === "failed") {
        throw new Error(run.error ?? "保存的分析运行失败");
      }
      const turn = turnFromRobotRun(robot, run);
      setCurrentTurn(turn);
      setLiveBlocks([]);
      setMessages((items) => [
        ...items,
        {
          id: `${run.run_id}:question`,
          role: "user",
          content: robot.definition.question ?? robot.definition.name,
        },
        {
          id: run.run_id,
          role: "assistant",
          content: "已运行保存的分析查询，结果已更新到右侧。",
        },
      ]);
      setNotice("保存的分析已重新运行");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "运行保存的分析失败");
    } finally {
      setRunningSavedId(undefined);
    }
  }

  return (
    <div className="page-stack">
      <PageHeader
        description="通过自然语言问数、分析与归因，并将结果发布为数据大盘中的固定分析看板。"
        eyebrow="DATA AGENT"
        title="数据 Agent"
        actions={
          <div className="status-strip">
            <span className={analysisReady ? "" : "offline"}>
              <i className="status-dot" />
              {analysisReady
                ? "LLM 已配置"
                : availability
                  ? "LLM 未配置"
                  : "检查 LLM 配置"}
            </span>
            <span>{metrics.length} 个指标</span>
            <span>{dataSources[0]?.snapshot_version ? `目录快照 v${dataSources[0].snapshot_version}` : "目录同步中"}</span>
          </div>
        }
      />

      {error ? (
        <div className="error-banner" role="alert">
          {error}
        </div>
      ) : null}
      {notice ? (
        <div className="success-banner">
          <Icon name="check" size={16} />
          {notice}
          {savedRobot ? (
            <Link href="/dashboards">查看数据大盘</Link>
          ) : null}
        </div>
      ) : null}

      <section className="surface-card analysis-library-card">
        <div className="card-heading compact-heading">
          <div>
            <span className="section-kicker">SAVED ANALYSES</span>
            <h2>保存的分析结果</h2>
            <p>点击条目会直接重新执行保存的 SQL，不再调用 LLM。</p>
          </div>
          <span className="count-badge">{savedAnalyses.length} 条</span>
        </div>
        {savedAnalyses.length ? (
          <div className="analysis-library-grid">
            {savedAnalyses.map((robot) => (
              <article key={robot.robot_id}>
                <div>
                  <strong>
                    {robot.definition.question || robot.definition.name}
                  </strong>
                  <small>
                    {capabilityLabel(robot.definition.capability)} ·{" "}
                    {robot.definition.sql_snapshots?.length ?? 0} 条 SQL ·{" "}
                    {robot.definition.visible_on_dashboard === false
                      ? "仅保存"
                      : "数据大盘可见"}
                  </small>
                </div>
                <button
                  className="button button-secondary"
                  disabled={runningSavedId === robot.robot_id}
                  onClick={() => void runSavedAnalysis(robot)}
                  type="button"
                >
                  <Icon name="play" size={14} />
                  {runningSavedId === robot.robot_id ? "运行中" : "运行 SQL"}
                </button>
              </article>
            ))}
          </div>
        ) : (
          <p className="muted-copy">
            完成一次问数或分析后，点击下方“保存分析结果”即可在这里再次运行。
          </p>
        )}
      </section>

      <section className="analysis-layout">
        <aside className="analysis-sessions-card" aria-label="历史会话">
          <div className="session-panel-heading">
            <div>
              <span className="section-kicker">HISTORY</span>
              <h2>历史会话</h2>
            </div>
            <button
              className="session-new-button"
              disabled={loading || Boolean(loadingConversationId)}
              onClick={startNewConversation}
              type="button"
            >
              <span aria-hidden="true">+</span>
              新会话
            </button>
          </div>

          <div className="session-list" aria-live="polite">
            {conversations.length ? (
              conversations.map((conversation) => {
                const active =
                  conversation.conversation_id === conversationId;
                const opening =
                  conversation.conversation_id === loadingConversationId;
                return (
                  <button
                    aria-current={active ? "true" : undefined}
                    className={`session-item${active ? " active" : ""}`}
                    disabled={loading || Boolean(loadingConversationId)}
                    key={conversation.conversation_id}
                    onClick={() => void openConversation(conversation)}
                    type="button"
                  >
                    <strong>{conversation.title}</strong>
                    <p>
                      {opening
                        ? "正在载入会话..."
                        : conversation.preview || "暂无回复摘要"}
                    </p>
                    <span>
                      <small>{conversation.turn_count} 轮对话</small>
                      <time dateTime={conversation.updated_at}>
                        {formatConversationTime(conversation.updated_at)}
                      </time>
                    </span>
                  </button>
                );
              })
            ) : (
              <div className="session-empty">
                <Icon name="clock" size={20} />
                <strong>还没有历史会话</strong>
                <p>完成第一次提问后，会话会自动保存在这里。</p>
              </div>
            )}
          </div>
        </aside>

        <aside className="analysis-chat-card">
          <div className="chat-heading">
            <span className="assistant-avatar">
              <Icon name="analysis" size={18} />
            </span>
            <div>
              <strong>数据 Agent</strong>
              <small>
                {loading
                  ? "正在理解问题并查询语义层"
                  : analysisReady
                    ? "智能模型已配置"
                    : availability
                      ? "LLM 未配置"
                      : "正在检查 LLM 配置"}
              </small>
            </div>
            <span
              className={
                loading
                  ? "chat-state thinking"
                  : analysisReady
                    ? "chat-state"
                    : "chat-state offline"
              }
            >
              <i />
              {loading ? "思考中" : analysisReady ? "已配置" : "未配置"}
            </span>
          </div>

          <div className="chat-messages" aria-live="polite">
            {messages.length === 0 ? (
              <div className="chat-welcome">
                <p>
                  {analysisReady
                    ? "你可以直接提问，也可以选择上方的推荐问题。"
                    : availability?.message ?? "正在检查 LLM 配置。"}
                </p>
                {analysisReady ? (
                  <div>
                    <span>支持多轮追问</span>
                    <span>支持归因与报告</span>
                    <span>结果可发布到数据大盘</span>
                  </div>
                ) : null}
              </div>
            ) : null}
            {messages.map((message) => (
              <div className={`chat-message ${message.role}`} key={message.id}>
                <span>{message.role === "user" ? "我" : "AI"}</span>
                <p>{message.content}</p>
              </div>
            ))}
            {loading && streamingText ? (
              <div className="chat-message assistant streaming">
                <span>AI</span>
                <p>{streamingText}</p>
              </div>
            ) : null}
            {loading && !streamingText ? (
              <div className="chat-typing">
                <i />
                <i />
                <i />
              </div>
            ) : null}
            <div ref={messagesEndRef} />
          </div>

          <div className="chat-suggestions">
            {pendingClarification?.options?.length
              ? pendingClarification.options.map((option) => (
                  <button
                    disabled={loading || !analysisReady}
                    key={option.option_id}
                    onClick={() =>
                      void submitQuestion(
                        undefined,
                        option.label,
                        option.option_id,
                      )
                    }
                    title={option.description || undefined}
                    type="button"
                  >
                    {option.label}
                  </button>
                ))
              : EXAMPLES.slice(0, 4).map((example) => (
                  <button
                    disabled={loading || !analysisReady}
                    key={example.label}
                    onClick={() =>
                      void submitQuestion(undefined, example.question)
                    }
                    type="button"
                  >
                    {example.label}
                  </button>
                ))}
          </div>

          <form className="chat-composer" onSubmit={(event) => void submitQuestion(event)}>
            <textarea
              disabled={loading || !analysisReady}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void submitQuestion();
                }
              }}
              placeholder={
                analysisReady
                  ? "输入业务问题，例如：按渠道查看上周净收入"
                  : "请先配置并启用 LLM"
              }
              rows={2}
              value={question}
            />
            <button
              disabled={loading || !analysisReady || !question.trim()}
              type="submit"
            >
              <Icon name="arrow" size={17} />
            </button>
          </form>
        </aside>

        <div className="analysis-canvas-card">
          <div className="card-heading">
            <div>
              <span className="section-kicker">RESULT CANVAS</span>
              <h2>{resultTitle}</h2>
            </div>
            {currentTurn?.result ? (
              <span className="run-meta">
                {currentTurn.result.execution_time_ms} ms · {currentTurn.result.metric_versions[0]?.citation}
              </span>
            ) : currentTurn ? (
              <span className="run-meta">已完成</span>
            ) : (
              <span className="run-meta">等待问题</span>
            )}
          </div>

          {displayedBlocks.length ? (
            <ResultCanvas blocks={displayedBlocks} turn={currentTurn} />
          ) : (
            <div className="analysis-empty">
              <div className="analysis-empty-visual">
                <span className="visual-ring ring-one" />
                <span className="visual-ring ring-two" />
                <span className="visual-core">
                  <Icon name="analysis" size={25} />
                </span>
              </div>
              <span className="section-kicker">START WITH A QUESTION</span>
              <h2>
                {availability && !availability.available
                  ? "数据 Agent 暂不可用"
                  : "从一个业务问题开始"}
              </h2>
              <p>
                {availability && !availability.available
                  ? availability.message
                  : "所有回答都由 LLM 生成结构化查询，再经过已发布指标、语义模型和权限策略校验。"}
              </p>
              {availability && !availability.available ? (
                <div className="analysis-unavailable" role="status">
                  <strong>需要管理员启用 LLM</strong>
                  <span>问数、知识咨询、归因分析和报告生成将保持停用。</span>
                </div>
              ) : (
                <div className="example-grid">
                  {EXAMPLES.map((example) => (
                    <button
                      disabled={loading || !analysisReady}
                      key={example.question}
                      onClick={() => void submitQuestion(undefined, example.question)}
                      type="button"
                    >
                      <span>{example.label}</span>
                      <strong>{example.question}</strong>
                      <Icon name="arrow" size={15} />
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {canSaveAnalysis ? (
            <section className="analysis-save-panel">
              <div>
                <span className="section-kicker">REUSABLE AGENT</span>
                <h3>保存分析结果</h3>
                <p>
                  保存当前问题、语义映射和 SQL 快照。勾选后同时出现在数据大盘，
                  取消勾选后仍保留在上方保存清单中。
                </p>
              </div>
              <div className="analysis-save-actions">
                <label className="publish-toggle">
                  <input
                    checked={publishToDashboard}
                    disabled={Boolean(savedRobot)}
                    onChange={(event) =>
                      setPublishToDashboard(event.target.checked)
                    }
                    type="checkbox"
                  />
                  <span>发布到数据大盘</span>
                </label>
                <button
                  className="button button-primary"
                  disabled={savingAnalysis || Boolean(savedRobot)}
                  onClick={() => void saveAnalysisResult()}
                  type="button"
                >
                  <Icon name={savedRobot ? "check" : "data"} size={16} />
                  {savedRobot
                    ? "已保存分析结果"
                    : savingAnalysis
                      ? "正在保存..."
                      : "保存分析结果"}
                </button>
              </div>
            </section>
          ) : null}
        </div>
      </section>
    </div>
  );
}

function findChart(blocks: MessageBlock[]): ChartBlock | undefined {
  return blocks.find((item): item is ChartBlock => item.block_type === "chart");
}

function conversationAssistantContent(turn: ChatTurn): string {
  const textBlock = turn.blocks.find(
    (block): block is TextBlock => block.block_type === "text",
  );
  return textBlock?.content ?? "分析已完成，结果已更新到右侧。";
}

function formatConversationTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

function isSavedAnalysis(robot: Robot): boolean {
  return Boolean(
    robot.definition.question && (robot.definition.sql_snapshots?.length ?? 0) > 0,
  );
}

function capabilityLabel(capability: Robot["definition"]["capability"]): string {
  return {
    query: "数据查询",
    analysis: "归因分析",
    report: "经营报告",
    knowledge: "知识问答",
  }[capability];
}

function turnFromRobotRun(robot: Robot, run: RobotRun): ChatTurn {
  const result = run.result ?? {};
  if (robot.definition.capability === "query") {
    const savedTurn = result as unknown as Partial<ChatTurn>;
    if (savedTurn.blocks) {
      return {
        ...(savedTurn as ChatTurn),
        turn_id: "",
        conversation_id: run.run_id,
      };
    }
  }
  if (robot.definition.capability === "analysis") {
    const analysis = result as unknown as AnalysisResult;
    return {
      turn_id: "",
      conversation_id: run.run_id,
      user_text: robot.definition.question ?? robot.definition.name,
      blocks: [
        {
          block_id: `${run.run_id}:text`,
          schema_version: "1.0",
          block_type: "text",
          content: analysis.findings[0]?.statement ?? "分析已完成",
        },
        {
          block_id: `${run.run_id}:analysis`,
          schema_version: "1.0",
          block_type: "analysis",
          analysis,
        },
      ],
      created_at: run.completed_at,
    };
  }
  if (robot.definition.capability === "report") {
    const report = result as unknown as ReportDocument;
    const summary = report.sections[0]?.content ?? report.title;
    return {
      turn_id: "",
      conversation_id: run.run_id,
      user_text: robot.definition.question ?? robot.definition.name,
      blocks: [
        {
          block_id: `${run.run_id}:text`,
          schema_version: "1.0",
          block_type: "text",
          content: `已重新生成分析简报：${report.title}。`,
        },
        {
          block_id: `${run.run_id}:report`,
          schema_version: "1.0",
          block_type: "report",
          report_id: report.report_id,
          title: report.title,
          summary,
        },
      ],
      created_at: run.completed_at,
    };
  }
  const answer = result as unknown as { answer?: string };
  return {
    turn_id: "",
    conversation_id: run.run_id,
    user_text: robot.definition.question ?? robot.definition.name,
    blocks: [
      {
        block_id: `${run.run_id}:text`,
        schema_version: "1.0",
        block_type: "text",
        content: answer.answer ?? "保存的分析已运行完成",
      },
    ],
    created_at: run.completed_at,
  };
}
