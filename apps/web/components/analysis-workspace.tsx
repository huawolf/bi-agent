"use client";

import { FormEvent, useEffect, useRef, useState } from "react";

import {
  getDataSources,
  getMetrics,
  saveView,
  streamChat,
} from "@/lib/api";
import type {
  ActionBlock,
  ChartBlock,
  ChatTurn,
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
  { label: "准时履约", question: "按品类查看上周准时率" },
  { label: "优惠效率", question: "按活动类型查看上周综合优惠率" },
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
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [currentTurn, setCurrentTurn] = useState<ChatTurn>();
  const [liveBlocks, setLiveBlocks] = useState<MessageBlock[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    Promise.all([getMetrics(), getDataSources()])
      .then(([metricItems, sourceItems]) => {
        setMetrics(metricItems);
        setDataSources(sourceItems);
      })
      .catch((cause: unknown) => {
        setError(cause instanceof Error ? cause.message : "分析工作台初始化失败");
      });
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingText]);

  const displayedBlocks = currentTurn?.blocks ?? liveBlocks;
  const resultTitle = findChart(displayedBlocks)?.chart.title ?? "分析结果";

  async function submitQuestion(event?: FormEvent, preset?: string) {
    event?.preventDefault();
    const text = (preset ?? question).trim();
    if (!text || loading) return;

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
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存数据失败");
    }
  }

  return (
    <div className="page-stack">
      <PageHeader
        description="用自然语言查询数据、确认口径、分析变化并生成可追溯报告。"
        eyebrow="INTELLIGENT ANALYSIS"
        title="分析工作台"
        actions={
          <div className="status-strip">
            <span>
              <i className="status-dot" />
              语义模型在线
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
              <h2>从一个业务问题开始</h2>
              <p>所有回答都由已发布指标、语义模型和权限策略实时计算。</p>
              <div className="example-grid">
                {EXAMPLES.map((example) => (
                  <button
                    disabled={loading}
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
            </div>
          )}
        </div>

        <aside className="analysis-chat-card">
          <div className="chat-heading">
            <span className="assistant-avatar">
              <Icon name="analysis" size={18} />
            </span>
            <div>
              <strong>智能分析助手</strong>
              <small>{loading ? "正在理解问题并查询语义层" : "已连接 commerce 语义模型"}</small>
            </div>
            <span className={loading ? "chat-state thinking" : "chat-state"}>
              <i />
              {loading ? "思考中" : "在线"}
            </span>
          </div>

          <div className="chat-messages" aria-live="polite">
            {messages.length === 0 ? (
              <div className="chat-welcome">
                <p>你可以直接提问，也可以选择上方的推荐问题。</p>
                <div>
                  <span>支持多轮追问</span>
                  <span>支持归因与报告</span>
                  <span>结果可保存</span>
                </div>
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
                disabled={loading}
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
              disabled={loading}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void submitQuestion();
                }
              }}
              placeholder="输入业务问题，例如：按渠道查看上周净收入"
              rows={2}
              value={question}
            />
            <button disabled={loading || !question.trim()} type="submit">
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
