"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";

import {
  createDashboard,
  getChatAvailability,
  getDataSources,
  getMetrics,
  publishDashboard,
  saveView,
  streamChat,
} from "@/lib/api";
import type {
  ActionBlock,
  ChatAvailability,
  ChartBlock,
  ChatTurn,
  DashboardVersion,
  DataSource,
  MessageBlock,
  MetricVersion,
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
  const [liveBlocks, setLiveBlocks] = useState<MessageBlock[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();
  const [publishOpen, setPublishOpen] = useState(false);
  const [publishName, setPublishName] = useState("");
  const [publishVisibility, setPublishVisibility] = useState<"private" | "tenant">(
    "tenant",
  );
  const [publishing, setPublishing] = useState(false);
  const [publishedDashboard, setPublishedDashboard] = useState<DashboardVersion>();
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    Promise.all([getMetrics(), getDataSources(), getChatAvailability()])
      .then(([metricItems, sourceItems, availabilityStatus]) => {
        setMetrics(metricItems);
        setDataSources(sourceItems);
        setAvailability(availabilityStatus);
      })
      .catch((cause: unknown) => {
        setError(cause instanceof Error ? cause.message : "数据 Agent 初始化失败");
      });
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingText]);

  useEffect(() => {
    const chart = currentTurn ? findChart(currentTurn.blocks) : undefined;
    setPublishOpen(false);
    setPublishName(chart?.chart.title ?? "");
    setPublishedDashboard(undefined);
    setNotice(undefined);
  }, [currentTurn?.turn_id]);

  const displayedBlocks = currentTurn?.blocks ?? liveBlocks;
  const resultTitle = findChart(displayedBlocks)?.chart.title ?? "分析结果";
  const analysisReady = availability?.available === true;

  async function submitQuestion(event?: FormEvent, preset?: string) {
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
    try {
      await streamChat(
        { message: text, conversation_id: conversationId },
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
            setCurrentTurn(response);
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
          } else if (streamEvent.event === "turn.failed") {
            setError(streamEvent.error_message ?? "分析请求失败");
          }
        },
      );
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "分析请求失败");
    } finally {
      setLoading(false);
      setStreamingText("");
    }
  }

  async function saveTurn(action: ActionBlock, turn: ChatTurn) {
    const chartBlock = turn.blocks.find(
      (item): item is ChartBlock => item.block_type === "chart",
    );
    if (!turn.query_spec || !chartBlock) return;
    try {
      const saved = await saveView({
        name: action.suggested_name ?? chartBlock.chart.title,
        query_spec: turn.query_spec,
        chart_spec: chartBlock.chart,
        query_run_id: chartBlock.query_run_id,
      });
      setCurrentTurn({ ...turn, saved_view: saved });
      setNotice("分析结果已保存");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存数据失败");
    }
  }

  async function publishAnalysis() {
    const chartBlock = currentTurn
      ? findChart(currentTurn.blocks)
      : undefined;
    if (!currentTurn?.query_spec || !chartBlock || publishing) return;
    setPublishing(true);
    setError(undefined);
    setNotice(undefined);
    try {
      let savedView = currentTurn.saved_view;
      if (!savedView) {
        savedView = await saveView({
          name: publishName.trim() || chartBlock.chart.title,
          description: "由数据 Agent 发布的固定分析查询",
          query_spec: currentTurn.query_spec,
          chart_spec: chartBlock.chart,
          query_run_id: chartBlock.query_run_id,
        });
        setCurrentTurn({ ...currentTurn, saved_view: savedView });
      }
      const draft = await createDashboard({
        name: publishName.trim() || chartBlock.chart.title,
        description:
          "由数据 Agent 发布，使用固定查询定义和图表配置直接执行，不调用 NL2SQL。",
        folder: "数据 Agent 发布",
        visibility: publishVisibility,
        audiences: [],
        widgets: [
          {
            view_id: savedView.view_id,
            title: savedView.name,
            column: 0,
            row: 0,
            width: 12,
            height: 6,
          },
        ],
      });
      const published = await publishDashboard(
        draft.dashboard_id,
        "通过数据 Agent 发布",
      );
      setPublishedDashboard(published);
      setPublishOpen(false);
      setNotice("分析看板已发布，可在数据大盘查看");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "分析看板发布失败");
    } finally {
      setPublishing(false);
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
          {publishedDashboard ? (
            <Link href="/dashboards">查看数据大盘</Link>
          ) : null}
        </div>
      ) : null}

      <section className="analysis-layout">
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
            <ResultCanvas blocks={displayedBlocks} onSave={saveTurn} turn={currentTurn} />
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

          {currentTurn?.query_spec && findChart(currentTurn.blocks) ? (
            <section className="analysis-publish-panel">
              <div>
                <span className="section-kicker">PUBLISH SETTINGS</span>
                <h3>发布到数据大盘</h3>
                <p>使用当前固定的查询定义和图表配置直接执行，不调用 NL2SQL。</p>
              </div>
              <label className="publish-toggle">
                <input
                  checked={publishOpen}
                  disabled={Boolean(publishedDashboard)}
                  onChange={(event) => setPublishOpen(event.target.checked)}
                  type="checkbox"
                />
                <span>{publishedDashboard ? "已发布" : "启用发布"}</span>
              </label>
              {publishOpen ? (
                <div className="analysis-publish-form">
                  <label>
                    看板名称
                    <input
                      onChange={(event) => setPublishName(event.target.value)}
                      value={publishName}
                    />
                  </label>
                  <label>
                    可见范围
                    <select
                      onChange={(event) =>
                        setPublishVisibility(
                          event.target.value as "private" | "tenant",
                        )
                      }
                      value={publishVisibility}
                    >
                      <option value="tenant">租户内符合权限的用户</option>
                      <option value="private">仅自己</option>
                    </select>
                  </label>
                  <button
                    className="button button-primary"
                    disabled={publishing || !publishName.trim()}
                    onClick={() => void publishAnalysis()}
                    type="button"
                  >
                    <Icon name="dashboard" size={16} />
                    {publishing ? "正在发布..." : "发布看板"}
                  </button>
                </div>
              ) : null}
            </section>
          ) : null}
        </div>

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
                    ? "已连接智能模型"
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
              {loading ? "思考中" : analysisReady ? "在线" : "离线"}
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
            {EXAMPLES.slice(0, 4).map((example) => (
              <button
                disabled={loading || !analysisReady}
                key={example.label}
                onClick={() => void submitQuestion(undefined, example.question)}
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
      </section>
    </div>
  );
}

function findChart(blocks: MessageBlock[]): ChartBlock | undefined {
  return blocks.find((item): item is ChartBlock => item.block_type === "chart");
}
