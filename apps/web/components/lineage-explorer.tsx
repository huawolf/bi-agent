"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import type { LineageEdge, LineageGraph, LineageNode } from "@/lib/types";

import { Icon, type IconName } from "./icons";

const NODE_TYPE_ORDER: Array<LineageNode["node_type"]> = [
  "datasource",
  "table",
  "field",
  "transformation",
  "semantic_model",
  "metric",
  "chart",
  "dashboard",
  "report",
  "data_product",
  "robot",
];

const NODE_TYPE_LABELS: Record<LineageNode["node_type"], string> = {
  datasource: "数据源",
  table: "数据表",
  field: "字段",
  transformation: "转换模型",
  semantic_model: "语义模型",
  metric: "指标",
  chart: "图表",
  dashboard: "看板",
  report: "报告",
  data_product: "数据产品",
  robot: "数字 Agent",
};

const NODE_TYPE_ICONS: Record<LineageNode["node_type"], IconName> = {
  datasource: "database",
  table: "table",
  field: "catalog",
  transformation: "refresh",
  semantic_model: "product",
  metric: "metrics",
  chart: "chart",
  dashboard: "dashboard",
  report: "report",
  data_product: "product",
  robot: "robot",
};

const EVIDENCE_LABELS: Record<LineageEdge["evidence_type"], string> = {
  declared: "定义声明",
  sql_parsed: "SQL 解析",
  runtime: "运行时记录",
  inferred: "推断关系",
};

const EVIDENCE_COLORS: Record<LineageEdge["evidence_type"], string> = {
  declared: "#7f8da5",
  sql_parsed: "#d97706",
  runtime: "#16a36a",
  inferred: "#7a5af8",
};

const GRAPH_NODE_WIDTH = 148;
const GRAPH_NODE_HEIGHT = 60;
const GRAPH_COLUMN_GAP = 38;
const GRAPH_ROW_GAP = 12;
const GRAPH_PADDING = 20;
const GRAPH_HEADER_HEIGHT = 28;
const DEFAULT_VISIBLE_NODES_PER_COLUMN = 6;

type RelationMode = "same_layer" | "full_chain";
type DepthMode = "1" | "2" | "3" | "all";

type PositionedNode = {
  column: number;
  node: LineageNode;
  x: number;
  y: number;
};

type PositionedEdge = {
  active: boolean;
  edge: LineageEdge;
  path: string;
};

type GraphLayout = {
  columns: number[];
  edges: PositionedEdge[];
  height: number;
  hiddenCount: number;
  neighborhoodCount: number;
  nodes: PositionedNode[];
  width: number;
};

type ScalarMetadataEntry = {
  label: string;
  value: string;
};

export function LineageExplorer({ graph }: { graph: LineageGraph }) {
  const [selectedId, setSelectedId] = useState<string>();
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [relationMode, setRelationMode] = useState<RelationMode>("same_layer");
  const [sameLayerDepth, setSameLayerDepth] = useState<DepthMode>("1");
  const [fullChainDepth, setFullChainDepth] = useState<DepthMode>("2");
  const [showAllNodes, setShowAllNodes] = useState(false);
  const [tableFieldsOpen, setTableFieldsOpen] = useState(false);
  const [tableFieldQuery, setTableFieldQuery] = useState("");
  const canvasRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!graph.nodes.length) {
      setSelectedId(undefined);
      setTableFieldsOpen(false);
      return;
    }
    if (selectedId && graph.nodes.some((node) => node.node_id === selectedId)) {
      return;
    }
    const preferred =
      graph.nodes.find((node) => node.node_id === "table:sales_fact") ??
      graph.nodes.find((node) => node.node_type === "table") ??
      graph.nodes[0];
    setSelectedId(preferred.node_id);
    setTableFieldsOpen(false);
  }, [graph.nodes, selectedId]);

  const sortedNodes = useMemo(
    () =>
      [...graph.nodes].sort(
        (left, right) =>
          NODE_TYPE_ORDER.indexOf(left.node_type) -
            NODE_TYPE_ORDER.indexOf(right.node_type) ||
          left.name.localeCompare(right.name, "zh-CN"),
      ),
    [graph.nodes],
  );
  const availableTypes = useMemo(
    () =>
      NODE_TYPE_ORDER.filter((type) =>
        graph.nodes.some((node) => node.node_type === type),
      ),
    [graph.nodes],
  );
  const filteredNodes = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase("zh-CN");
    return sortedNodes.filter((node) => {
      const matchesType = typeFilter === "all" || node.node_type === typeFilter;
      const matchesQuery =
        !normalizedQuery ||
        node.name.toLocaleLowerCase("zh-CN").includes(normalizedQuery) ||
        node.node_id.toLocaleLowerCase("zh-CN").includes(normalizedQuery);
      return matchesType && matchesQuery;
    });
  }, [query, sortedNodes, typeFilter]);

  const nodeIndex = useMemo(
    () => new Map(graph.nodes.map((node) => [node.node_id, node])),
    [graph.nodes],
  );
  const selectedNode = selectedId ? nodeIndex.get(selectedId) : undefined;
  const contextTable = useMemo(() => {
    if (!selectedNode) return undefined;
    if (selectedNode.node_type === "table") return selectedNode;
    if (selectedNode.node_type !== "field") return undefined;
    const tableName = selectedNode.metadata.table_name;
    if (typeof tableName !== "string") return undefined;
    return graph.nodes.find(
      (node) => node.node_type === "table" && node.name === tableName,
    );
  }, [graph.nodes, selectedNode]);
  const contextTableFields = useMemo(() => {
    if (!contextTable) return [];
    return graph.nodes
      .filter(
        (node) =>
          node.node_type === "field" &&
          node.metadata.physical === true &&
          node.metadata.table_name === contextTable.name,
      )
      .sort(
        (left, right) =>
          Number(left.metadata.ordinal_position ?? 0) -
            Number(right.metadata.ordinal_position ?? 0) ||
          left.name.localeCompare(right.name, "zh-CN"),
      );
  }, [contextTable, graph.nodes]);
  const visibleTableFields = useMemo(() => {
    const normalized = tableFieldQuery.trim().toLocaleLowerCase("zh-CN");
    if (!normalized) return contextTableFields;
    return contextTableFields.filter((node) => {
      const columnName =
        typeof node.metadata.column_name === "string"
          ? node.metadata.column_name
          : node.name;
      return (
        columnName.toLocaleLowerCase("zh-CN").includes(normalized) ||
        node.node_id.toLocaleLowerCase("zh-CN").includes(normalized)
      );
    });
  }, [contextTableFields, tableFieldQuery]);
  const sameLayerGraph = useMemo(
    () => buildSameLayerGraph(graph, selectedNode),
    [graph, selectedNode],
  );
  const displayGraph =
    relationMode === "same_layer" ? sameLayerGraph : graph;
  const distances = useMemo(
    () => buildDirectionalDistances(displayGraph, selectedNode),
    [displayGraph, selectedNode],
  );
  const directUpstream = useMemo(
    () =>
      selectedNode
        ? displayGraph.edges.filter(
            (edge) => edge.target_id === selectedNode.node_id,
          )
        : [],
    [displayGraph.edges, selectedNode],
  );
  const directDownstream = useMemo(
    () =>
      selectedNode
        ? displayGraph.edges.filter(
            (edge) => edge.source_id === selectedNode.node_id,
          )
        : [],
    [displayGraph.edges, selectedNode],
  );
  const depthMode =
    relationMode === "same_layer" ? sameLayerDepth : fullChainDepth;
  const depth =
    depthMode === "all"
      ? Math.max(displayGraph.nodes.length, 1)
      : Number(depthMode);
  const visibleNodeLimit =
    showAllNodes || (relationMode === "same_layer" && depthMode === "1")
      ? Math.max(displayGraph.nodes.length, 1)
      : DEFAULT_VISIBLE_NODES_PER_COLUMN;
  const layout = useMemo(
    () =>
      buildNeighborhoodLayout({
        depth,
        downstreamDistances: distances.downstream,
        graph: displayGraph,
        selectedNode,
        upstreamDistances: distances.upstream,
        visibleNodeLimit,
      }),
    [depth, displayGraph, distances, selectedNode, visibleNodeLimit],
  );

  useEffect(() => {
    const container = canvasRef.current;
    const current = layout.nodes.find(
      (item) => item.node.node_id === selectedId,
    );
    if (!container || !current) return;
    const frame = requestAnimationFrame(() => {
      const targetLeft =
        current.x + GRAPH_NODE_WIDTH / 2 - container.clientWidth / 2;
      const targetTop =
        current.y + GRAPH_NODE_HEIGHT / 2 - container.clientHeight / 2;
      container.scrollLeft = Math.max(
        0,
        Math.min(targetLeft, container.scrollWidth - container.clientWidth),
      );
      container.scrollTop = Math.max(
        0,
        Math.min(targetTop, container.scrollHeight - container.clientHeight),
      );
    });
    return () => cancelAnimationFrame(frame);
  }, [depthMode, layout, relationMode, selectedId]);

  if (!graph.nodes.length) {
    return (
      <section className="lineage-panel">
        <div className="lineage-empty">
          <Icon name="lineage" size={28} />
          <strong>暂无可展示的血缘关系</strong>
          <p>同步目录或发布语义资产后，这里会生成有向依赖图。</p>
        </div>
      </section>
    );
  }

  if (!selectedNode) return null;

  const relationNoun = sameLayerRelationNoun(
    selectedNode.node_type,
    relationMode,
  );
  const upstreamLabel =
    relationMode === "same_layer"
      ? `1 级上游${relationNoun}`
      : "直接上游";
  const downstreamLabel =
    relationMode === "same_layer"
      ? `1 级下游${relationNoun}`
      : "直接下游";
  const showImpactList = depthMode !== "1";
  const isDirectBoard = relationMode === "same_layer" && depthMode === "1";

  const impactNodes = Array.from(distances.downstream.entries())
    .filter(([nodeId]) => nodeId !== selectedNode.node_id)
    .map(([nodeId, distance]) => ({ distance, node: nodeIndex.get(nodeId) }))
    .filter(
      (item): item is { distance: number; node: LineageNode } =>
        item.node !== undefined,
    )
    .sort(
      (left, right) =>
        left.distance - right.distance ||
        NODE_TYPE_ORDER.indexOf(left.node.node_type) -
          NODE_TYPE_ORDER.indexOf(right.node.node_type) ||
        left.node.name.localeCompare(right.node.name, "zh-CN"),
    );

  function focusNode(nodeId: string) {
    const node = nodeIndex.get(nodeId);
    setSelectedId(nodeId);
    setShowAllNodes(false);
    setTableFieldsOpen(node?.node_type === "field");
    setTableFieldQuery("");
  }

  function changeRelationMode(mode: RelationMode) {
    setRelationMode(mode);
    setShowAllNodes(false);
  }

  return (
    <section className="lineage-panel">
      <div className="card-heading compact-heading lineage-heading">
        <div>
          <span className="section-kicker">END-TO-END LINEAGE</span>
          <h2>资产血缘探索</h2>
        </div>
        <div className="lineage-heading-summary">
          <span>{graph.nodes.length} 个资产</span>
          <span>{graph.edges.length} 条有向关系</span>
        </div>
      </div>

      <div className="lineage-explorer-layout">
        <aside className="lineage-asset-browser">
          <div className="lineage-browser-heading">
            <div>
              <span className="section-kicker">ASSET FINDER</span>
              <strong>查找资产</strong>
            </div>
            <small>
              {filteredNodes.length}/{graph.nodes.length}
            </small>
          </div>
          <label className="lineage-search-field">
            <Icon name="search" size={15} />
            <input
              aria-label="搜索血缘资产"
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索名称或资产标识"
              type="search"
              value={query}
            />
          </label>
          <select
            aria-label="按资产类型筛选"
            className="lineage-type-filter"
            onChange={(event) => setTypeFilter(event.target.value)}
            value={typeFilter}
          >
            <option value="all">全部资产类型</option>
            {availableTypes.map((type) => (
              <option key={type} value={type}>
                {NODE_TYPE_LABELS[type]}
              </option>
            ))}
          </select>
          {contextTable ? (
            <section
              aria-label={`${contextTable.name} 的查看范围`}
              className="lineage-table-scope"
            >
              <div className="lineage-table-scope-heading">
                <div>
                  <span className="section-kicker">TABLE SCOPE</span>
                  <strong>{contextTable.name}</strong>
                </div>
                <small>{contextTableFields.length} 字段</small>
              </div>
              <div
                aria-label="数据表查看范围"
                className="lineage-scope-toggle"
                role="group"
              >
                <button
                  aria-pressed={!tableFieldsOpen}
                  className={!tableFieldsOpen ? "active" : ""}
                  onClick={() => focusNode(contextTable.node_id)}
                  type="button"
                >
                  <Icon name="table" size={13} />
                  整表
                </button>
                <button
                  aria-pressed={tableFieldsOpen}
                  className={tableFieldsOpen ? "active" : ""}
                  disabled={!contextTableFields.length}
                  onClick={() => setTableFieldsOpen(true)}
                  type="button"
                >
                  <Icon name="catalog" size={13} />
                  表内字段
                </button>
              </div>
              {tableFieldsOpen ? (
                <div className="lineage-table-fields">
                  <label className="lineage-field-search">
                    <Icon name="search" size={13} />
                    <input
                      aria-label={`在 ${contextTable.name} 中搜索字段`}
                      onChange={(event) =>
                        setTableFieldQuery(event.target.value)
                      }
                      placeholder="在表内搜索字段"
                      type="search"
                      value={tableFieldQuery}
                    />
                  </label>
                  <div className="lineage-table-field-list">
                    {visibleTableFields.map((node) => {
                      const columnName =
                        typeof node.metadata.column_name === "string"
                          ? node.metadata.column_name
                          : node.name;
                      const dataType =
                        typeof node.metadata.data_type === "string"
                          ? node.metadata.data_type
                          : "字段";
                      return (
                        <button
                          aria-current={
                            node.node_id === selectedNode.node_id
                              ? "true"
                              : undefined
                          }
                          className={
                            node.node_id === selectedNode.node_id ? "active" : ""
                          }
                          key={node.node_id}
                          onClick={() => focusNode(node.node_id)}
                          title={node.node_id}
                          type="button"
                        >
                          <span
                            className={"lineage-node-icon " + node.node_type}
                          >
                            <Icon
                              name={NODE_TYPE_ICONS[node.node_type]}
                              size={13}
                            />
                          </span>
                          <span>
                            <strong>{columnName}</strong>
                            <small>{dataType}</small>
                          </span>
                        </button>
                      );
                    })}
                    {!visibleTableFields.length ? (
                      <p>表内没有匹配字段</p>
                    ) : null}
                  </div>
                </div>
              ) : (
                <p className="lineage-table-scope-hint">
                  可查看整张数据表，也可直接展开并选择表内字段。
                </p>
              )}
            </section>
          ) : null}
          <div className="lineage-asset-list">
            {filteredNodes.map((node) => (
              <button
                aria-current={
                  node.node_id === selectedNode.node_id ? "true" : undefined
                }
                className={node.node_id === selectedNode.node_id ? "active" : ""}
                key={node.node_id}
                onClick={() => focusNode(node.node_id)}
                type="button"
              >
                <span className={"lineage-node-icon " + node.node_type}>
                  <Icon name={NODE_TYPE_ICONS[node.node_type]} size={15} />
                </span>
                <span>
                  <strong>{node.name}</strong>
                  <small>
                    {NODE_TYPE_LABELS[node.node_type]} · {node.node_id}
                  </small>
                </span>
              </button>
            ))}
            {!filteredNodes.length ? (
              <div className="lineage-browser-empty">
                没有匹配的资产，请调整搜索词或资产类型。
              </div>
            ) : null}
          </div>
        </aside>

        <div className="lineage-workbench">
          <div className="lineage-graph-card">
            <div className="lineage-graph-toolbar">
              <div>
                <span className="section-kicker">DEPENDENCY GRAPH</span>
                <strong>{selectedNode.name}</strong>
                <small>
                  {relationMode === "same_layer"
                    ? "仅展示同一资产层的上下游关系"
                    : "展示表、指标与业务应用之间的跨层传播"}
                </small>
              </div>
              <div className="lineage-graph-actions">
                <div
                  aria-label="血缘视图"
                  className="lineage-mode-toggle"
                  role="group"
                >
                  <button
                    className={relationMode === "same_layer" ? "active" : ""}
                    onClick={() => changeRelationMode("same_layer")}
                    type="button"
                  >
                    同层血缘
                  </button>
                  <button
                    className={relationMode === "full_chain" ? "active" : ""}
                    onClick={() => changeRelationMode("full_chain")}
                    type="button"
                  >
                    跨层影响
                  </button>
                </div>
                <label>
                  {relationMode === "same_layer" ? "关系层级" : "传播层级"}
                  <select
                    aria-label="血缘展开层级"
                    onChange={(event) => {
                      const nextDepth = event.target.value as DepthMode;
                      if (relationMode === "same_layer") {
                        setSameLayerDepth(nextDepth);
                      } else {
                        setFullChainDepth(nextDepth);
                      }
                      setShowAllNodes(false);
                    }}
                    value={depthMode}
                  >
                    <option value="1">
                      {relationMode === "same_layer"
                        ? "直接关系（1 级）"
                        : "直接影响"}
                    </option>
                    <option value="2">
                      {relationMode === "same_layer" ? "2 级关系" : "2 级影响"}
                    </option>
                    <option value="3">
                      {relationMode === "same_layer" ? "3 级关系" : "3 级影响"}
                    </option>
                    <option value="all">
                      {relationMode === "same_layer" ? "全部同层链路" : "全部影响链路"}
                    </option>
                  </select>
                </label>
                {layout.hiddenCount > 0 ? (
                  <button
                    className="button button-secondary"
                    onClick={() => setShowAllNodes(true)}
                    type="button"
                  >
                    展开全部节点
                  </button>
                ) : showAllNodes &&
                  layout.neighborhoodCount > DEFAULT_VISIBLE_NODES_PER_COLUMN ? (
                  <button
                    className="button button-secondary"
                    onClick={() => setShowAllNodes(false)}
                    type="button"
                  >
                    恢复精简视图
                  </button>
                ) : null}
              </div>
            </div>

            {isDirectBoard ? (
              <DirectLineageBoard
                downstream={directDownstream}
                nodeIndex={nodeIndex}
                onFocus={focusNode}
                relationNoun={relationNoun}
                selectedNode={selectedNode}
                upstream={directUpstream}
              />
            ) : (
              <>
                <div aria-hidden="true" className="lineage-direction-bar">
              <span>
                ← {relationMode === "same_layer" ? "上游" + relationNoun : "上游依赖"}
              </span>
              <i />
              <strong>
                {relationMode === "same_layer" ? "当前" + relationNoun : "当前资产"}
              </strong>
              <i />
              <span>
                {relationMode === "same_layer" ? "下游" + relationNoun : "下游影响"} →
              </span>
                </div>

                <div className="lineage-canvas-scroll" ref={canvasRef}>
                  <div
                    className="lineage-canvas"
                    style={{ height: layout.height, width: layout.width }}
                  >
                <svg
                  aria-hidden="true"
                  className="lineage-edge-layer"
                  height={layout.height}
                  viewBox={"0 0 " + layout.width + " " + layout.height}
                  width={layout.width}
                >
                  <defs>
                    {(Object.keys(EVIDENCE_COLORS) as Array<
                      LineageEdge["evidence_type"]
                    >).map((type) => (
                      <marker
                        id={"lineage-arrow-" + type}
                        key={type}
                        markerHeight="8"
                        markerWidth="8"
                        orient="auto"
                        refX="8"
                        refY="4"
                        viewBox="0 0 8 8"
                      >
                        <path d="M0 0 8 4 0 8Z" fill={EVIDENCE_COLORS[type]} />
                      </marker>
                    ))}
                  </defs>
                  {layout.edges.map((item, index) => (
                    <path
                      className={item.active ? "active" : ""}
                      d={item.path}
                      key={
                        item.edge.source_id +
                        "-" +
                        item.edge.target_id +
                        "-" +
                        item.edge.evidence_type +
                        "-" +
                        index
                      }
                      markerEnd={
                        "url(#lineage-arrow-" + item.edge.evidence_type + ")"
                      }
                      style={{ stroke: EVIDENCE_COLORS[item.edge.evidence_type] }}
                    />
                  ))}
                </svg>
                {layout.columns.map((column) => {
                  const left =
                    GRAPH_PADDING +
                    (column - Math.min(...layout.columns)) *
                      (GRAPH_NODE_WIDTH + GRAPH_COLUMN_GAP);
                  const label =
                    column === 0
                      ? relationMode === "same_layer"
                        ? "当前" + relationNoun
                        : "当前资产"
                      : column < 0
                        ? (relationMode === "same_layer"
                            ? "上游" + relationNoun + " "
                            : "上游 ") +
                          Math.abs(column) +
                          " 层"
                        : (relationMode === "same_layer"
                            ? "下游" + relationNoun + " "
                            : "下游 ") +
                          column +
                          " 层";
                  return (
                    <span
                      className={
                        "lineage-column-label" +
                        (column === 0 ? " current" : "")
                      }
                      key={column}
                      style={{ left, width: GRAPH_NODE_WIDTH }}
                    >
                      {label}
                    </span>
                  );
                })}
                {layout.nodes.map((item) => (
                  <button
                    aria-label={
                      NODE_TYPE_LABELS[item.node.node_type] +
                      " " +
                      item.node.name
                    }
                    aria-current={
                      item.node.node_id === selectedNode.node_id
                        ? "true"
                        : undefined
                    }
                    className={
                      "lineage-graph-node " +
                      item.node.node_type +
                      (item.node.node_id === selectedNode.node_id
                        ? " selected"
                        : "")
                    }
                    key={item.node.node_id}
                    onClick={() => focusNode(item.node.node_id)}
                    style={{
                      height: GRAPH_NODE_HEIGHT,
                      left: item.x,
                      top: item.y,
                      width: GRAPH_NODE_WIDTH,
                    }}
                    title={item.node.name + "\n" + item.node.node_id}
                    type="button"
                  >
                    <span className={"lineage-node-icon " + item.node.node_type}>
                      <Icon name={NODE_TYPE_ICONS[item.node.node_type]} size={16} />
                    </span>
                    <span>
                      <strong>{item.node.name}</strong>
                      <small>{NODE_TYPE_LABELS[item.node.node_type]}</small>
                    </span>
                  </button>
                ))}
                  </div>
                </div>
              </>
            )}

            <div className="lineage-graph-footer">
              <div className="lineage-evidence-legend">
                {(Object.keys(EVIDENCE_LABELS) as Array<
                  LineageEdge["evidence_type"]
                >).map((type) => (
                  <span key={type}>
                    <i style={{ background: EVIDENCE_COLORS[type] }} />
                    {EVIDENCE_LABELS[type]}
                  </span>
                ))}
              </div>
              {layout.hiddenCount > 0 ? (
                <small>
                  当前每列最多显示 {DEFAULT_VISIBLE_NODES_PER_COLUMN} 个，另有{" "}
                  {layout.hiddenCount} 个节点
                </small>
              ) : relationMode === "same_layer" &&
                layout.edges.length === 0 ? (
                <small>
                  当前没有已登记的同层上下游，可切换“跨层影响”查看业务依赖
                </small>
              ) : null}
            </div>
          </div>

          <aside className="lineage-inspector">
            <section className="lineage-node-inspector">
              <div className="lineage-inspector-heading">
                <span className={"lineage-node-icon " + selectedNode.node_type}>
                  <Icon name={NODE_TYPE_ICONS[selectedNode.node_type]} size={18} />
                </span>
                <div>
                  <span className="section-kicker">SELECTED ASSET</span>
                  <h3>{selectedNode.name}</h3>
                  <code>{selectedNode.node_id}</code>
                </div>
              </div>
              <div className="lineage-node-stats">
                <span>
                  <strong>{directUpstream.length}</strong>
                  直接上游
                </span>
                <span>
                  <strong>{directDownstream.length}</strong>
                  直接下游
                </span>
                <span>
                  <strong>
                    {relationMode === "same_layer"
                      ? directUpstream.length + directDownstream.length
                      : impactNodes.length}
                  </strong>
                  {relationMode === "same_layer" ? "一级关系" : "跨层影响"}
                </span>
              </div>
              <div className="lineage-node-badges">
                <span>{NODE_TYPE_LABELS[selectedNode.node_type]}</span>
                {metadataEntries(selectedNode).map((item) => (
                  <span key={item.label}>
                    {item.label}：{item.value}
                  </span>
                ))}
              </div>
            </section>

            {!isDirectBoard ? (
              <>
                <LineageRelationList
                  direction="upstream"
                  emptyText={
                    relationMode === "same_layer" &&
                    selectedNode.node_type === "table"
                      ? "未登记 1 级上游数据表。"
                      : relationMode === "same_layer" &&
                          selectedNode.node_type === "field"
                        ? "未登记 1 级上游字段。"
                        : relationMode === "same_layer"
                          ? `未登记 1 级上游${relationNoun}。`
                          : "没有已登记的直接上游资产。"
                  }
                  edges={directUpstream}
                  nodeIndex={nodeIndex}
                  onFocus={focusNode}
                  title={upstreamLabel}
                />
                <LineageRelationList
                  direction="downstream"
                  emptyText={
                    relationMode === "same_layer" &&
                    selectedNode.node_type === "table"
                      ? "未登记 1 级下游数据表。"
                      : relationMode === "same_layer" &&
                          selectedNode.node_type === "field"
                        ? "未登记 1 级下游字段。"
                        : relationMode === "same_layer"
                          ? `未登记 1 级下游${relationNoun}。`
                          : "没有已登记的直接下游资产。"
                  }
                  edges={directDownstream}
                  nodeIndex={nodeIndex}
                  onFocus={focusNode}
                  title={downstreamLabel}
                />
              </>
            ) : null}

            {showImpactList && impactNodes.length > 0 ? (
              <details className="lineage-impact-list">
                <summary>
                  <span>
                    {relationMode === "same_layer"
                      ? "同层传递影响"
                      : "完整跨层影响"}
                  </span>
                  <strong>{impactNodes.length}</strong>
                </summary>
                <div>
                  {impactNodes.map((item) => (
                    <button
                      key={item.node.node_id}
                      onClick={() => focusNode(item.node.node_id)}
                      type="button"
                    >
                      <span>{item.distance}</span>
                      <div>
                        <strong>{item.node.name}</strong>
                        <small>{NODE_TYPE_LABELS[item.node.node_type]}</small>
                      </div>
                    </button>
                  ))}
                </div>
              </details>
            ) : null}
          </aside>
        </div>
      </div>
    </section>
  );
}

type LineageRelationItem = {
  edge: LineageEdge;
  node: LineageNode;
};

function DirectLineageBoard({
  downstream,
  nodeIndex,
  onFocus,
  relationNoun,
  selectedNode,
  upstream,
}: {
  downstream: LineageEdge[];
  nodeIndex: Map<string, LineageNode>;
  onFocus: (nodeId: string) => void;
  relationNoun: string;
  selectedNode: LineageNode;
  upstream: LineageEdge[];
}) {
  const upstreamItems = relationItems("upstream", upstream, nodeIndex);
  const downstreamItems = relationItems("downstream", downstream, nodeIndex);
  return (
    <div className="direct-lineage-board">
      <div aria-hidden="true" className="direct-lineage-flow">
        <span>上游{relationNoun}</span>
        <b>→</b>
        <strong>当前{relationNoun}</strong>
        <b>→</b>
        <span>下游{relationNoun}</span>
      </div>
      <DirectLineageLane
        direction="upstream"
        items={upstreamItems}
        onFocus={onFocus}
        title={`1 级上游${relationNoun}`}
      />
      <div className="direct-lineage-current">
        <span className="direct-lineage-current-label">
          当前{relationNoun}
        </span>
        <span className={"lineage-node-icon " + selectedNode.node_type}>
          <Icon name={NODE_TYPE_ICONS[selectedNode.node_type]} size={18} />
        </span>
        <strong>{selectedNode.name}</strong>
        <code>{selectedNode.node_id}</code>
      </div>
      <DirectLineageLane
        direction="downstream"
        items={downstreamItems}
        onFocus={onFocus}
        title={`1 级下游${relationNoun}`}
      />
    </div>
  );
}

function DirectLineageLane({
  direction,
  items,
  onFocus,
  title,
}: {
  direction: "upstream" | "downstream";
  items: LineageRelationItem[];
  onFocus: (nodeId: string) => void;
  title: string;
}) {
  return (
    <section className={"direct-lineage-lane " + direction}>
      <div className="direct-lineage-lane-heading">
        <strong>{title}</strong>
        <span>{items.length}</span>
      </div>
      <div className="direct-lineage-list">
        {items.map((item) => (
          <button
            aria-label={
              (direction === "upstream" ? "上游 " : "下游 ") +
              item.node.name +
              "，" +
              EVIDENCE_LABELS[item.edge.evidence_type] +
              (item.edge.evidence ? "，" + item.edge.evidence : "")
            }
            key={
              item.node.node_id +
              "-" +
              item.edge.evidence_type +
              "-" +
              item.edge.evidence
            }
            onClick={() => onFocus(item.node.node_id)}
            title={item.edge.evidence}
            type="button"
          >
            <span className={"lineage-node-icon " + item.node.node_type}>
              <Icon name={NODE_TYPE_ICONS[item.node.node_type]} size={14} />
            </span>
            <span>
              <strong>{item.node.name}</strong>
              <small>
                {NODE_TYPE_LABELS[item.node.node_type]} ·{" "}
                {EVIDENCE_LABELS[item.edge.evidence_type]}
              </small>
            </span>
          </button>
        ))}
        {!items.length ? (
          <p>
            {direction === "upstream"
              ? "没有已登记的一级上游"
              : "没有已登记的一级下游"}
          </p>
        ) : null}
      </div>
    </section>
  );
}

function LineageRelationList({
  direction,
  edges,
  emptyText,
  nodeIndex,
  onFocus,
  title,
}: {
  direction: "upstream" | "downstream";
  edges: LineageEdge[];
  emptyText: string;
  nodeIndex: Map<string, LineageNode>;
  onFocus: (nodeId: string) => void;
  title: string;
}) {
  const relationNodes = relationItems(direction, edges, nodeIndex);

  return (
    <section className="lineage-relation-section">
      <div className="lineage-relation-heading">
        <strong>{title}</strong>
        <span>{relationNodes.length}</span>
      </div>
      <div className="lineage-relation-list">
        {relationNodes.map((item) => (
          <button
            key={
              item.edge.source_id +
              "-" +
              item.edge.target_id +
              "-" +
              item.edge.evidence_type
            }
            onClick={() => onFocus(item.node.node_id)}
            type="button"
          >
            <span className={"lineage-node-icon " + item.node.node_type}>
              <Icon name={NODE_TYPE_ICONS[item.node.node_type]} size={14} />
            </span>
            <span>
              <strong>{item.node.name}</strong>
              <small>
                {EVIDENCE_LABELS[item.edge.evidence_type]}
                {item.edge.evidence ? " · " + item.edge.evidence : ""}
              </small>
            </span>
          </button>
        ))}
        {!relationNodes.length ? <p>{emptyText}</p> : null}
      </div>
    </section>
  );
}

function relationItems(
  direction: "upstream" | "downstream",
  edges: LineageEdge[],
  nodeIndex: Map<string, LineageNode>,
): LineageRelationItem[] {
  return edges.flatMap((edge) => {
    const node = nodeIndex.get(
      direction === "upstream" ? edge.source_id : edge.target_id,
    );
    return node ? [{ edge, node }] : [];
  });
}

function sameLayerRelationNoun(
  nodeType: LineageNode["node_type"],
  relationMode: RelationMode,
): string {
  if (relationMode === "full_chain") return "";
  switch (nodeType) {
    case "datasource":
      return "物理资产";
    case "table":
      return "数据表";
    case "field":
      return "字段";
    case "semantic_model":
      return "语义模型";
    case "metric":
      return "指标";
    case "transformation":
      return "转换模型";
    case "chart":
      return "图表";
    case "dashboard":
      return "看板";
    case "report":
      return "报告";
    case "data_product":
      return "数据产品";
    case "robot":
      return "数字 Agent";
  }
}

function buildSameLayerGraph(
  graph: LineageGraph,
  selectedNode: LineageNode | undefined,
): LineageGraph {
  if (!selectedNode) return graph;
  if (selectedNode.node_type === "datasource") {
    const allowedTypes = new Set<LineageNode["node_type"]>([
      "datasource",
      "table",
    ]);
    return {
      nodes: graph.nodes.filter((node) => allowedTypes.has(node.node_type)),
      edges: graph.edges.filter((edge) => {
        const source = graph.nodes.find(
          (node) => node.node_id === edge.source_id,
        );
        const target = graph.nodes.find(
          (node) => node.node_id === edge.target_id,
        );
        return Boolean(
          source &&
            target &&
            allowedTypes.has(source.node_type) &&
            allowedTypes.has(target.node_type),
        );
      }),
    };
  }

  const sameTypeNodes = graph.nodes.filter(
    (node) => node.node_type === selectedNode.node_type,
  );
  const sameTypeIds = new Set(sameTypeNodes.map((node) => node.node_id));
  if (selectedNode.node_type !== "table") {
    return {
      nodes: sameTypeNodes,
      edges: graph.edges.filter(
        (edge) =>
          sameTypeIds.has(edge.source_id) && sameTypeIds.has(edge.target_id),
      ),
    };
  }

  const edges = new Map<string, LineageEdge>();
  const addEdge = (edge: LineageEdge) => {
    const key = `${edge.source_id}-${edge.target_id}-${edge.evidence_type}`;
    if (!edges.has(key)) edges.set(key, edge);
  };
  for (const edge of graph.edges) {
    if (sameTypeIds.has(edge.source_id) && sameTypeIds.has(edge.target_id)) {
      addEdge(edge);
    }
  }
  for (const transformation of graph.nodes.filter(
    (node) => node.node_type === "transformation",
  )) {
    const inputs = graph.edges.filter(
      (edge) =>
        edge.target_id === transformation.node_id &&
        sameTypeIds.has(edge.source_id),
    );
    const outputs = graph.edges.filter(
      (edge) =>
        edge.source_id === transformation.node_id &&
        sameTypeIds.has(edge.target_id),
    );
    for (const input of inputs) {
      for (const output of outputs) {
        addEdge({
          source_id: input.source_id,
          target_id: output.target_id,
          evidence_type: input.evidence_type,
          evidence: input.evidence || output.evidence,
        });
      }
    }
  }
  return { nodes: sameTypeNodes, edges: Array.from(edges.values()) };
}

function buildDirectionalDistances(
  graph: LineageGraph,
  selectedNode: LineageNode | undefined,
): {
  downstream: Map<string, number>;
  upstream: Map<string, number>;
} {
  if (!selectedNode) {
    return {
      downstream: new Map(),
      upstream: new Map(),
    };
  }
  const downstream = new Map<string, string[]>();
  const upstream = new Map<string, string[]>();
  for (const edge of graph.edges) {
    downstream.set(edge.source_id, [
      ...(downstream.get(edge.source_id) ?? []),
      edge.target_id,
    ]);
    upstream.set(edge.target_id, [
      ...(upstream.get(edge.target_id) ?? []),
      edge.source_id,
    ]);
  }
  return {
    downstream: collectDistances(
      selectedNode.node_id,
      downstream,
      graph.nodes.length,
    ),
    upstream: collectDistances(
      selectedNode.node_id,
      upstream,
      graph.nodes.length,
    ),
  };
}

function collectDistances(
  startId: string,
  adjacency: Map<string, string[]>,
  maxDepth: number,
): Map<string, number> {
  const distances = new Map([[startId, 0]]);
  const queue: string[] = [startId];
  let head = 0;
  while (head < queue.length) {
    const currentId = queue[head];
    head += 1;
    const currentDistance = distances.get(currentId) ?? 0;
    if (currentDistance >= maxDepth) continue;
    for (const neighborId of adjacency.get(currentId) ?? []) {
      if (distances.has(neighborId)) continue;
      distances.set(neighborId, currentDistance + 1);
      queue.push(neighborId);
    }
  }
  return distances;
}

function buildNeighborhoodLayout({
  depth,
  downstreamDistances,
  graph,
  selectedNode,
  upstreamDistances,
  visibleNodeLimit,
}: {
  depth: number;
  downstreamDistances: Map<string, number>;
  graph: LineageGraph;
  selectedNode: LineageNode | undefined;
  upstreamDistances: Map<string, number>;
  visibleNodeLimit: number;
}): GraphLayout {
  if (!selectedNode) {
    return {
      columns: [],
      edges: [],
      height: 0,
      hiddenCount: 0,
      neighborhoodCount: 0,
      nodes: [],
      width: 0,
    };
  }

  const candidates = new Map<string, { column: number; node: LineageNode }>();
  candidates.set(selectedNode.node_id, { column: 0, node: selectedNode });
  for (const node of graph.nodes) {
    if (node.node_id === selectedNode.node_id) continue;
    const upstreamDepth = upstreamDistances.get(node.node_id);
    const downstreamDepth = downstreamDistances.get(node.node_id);
    let column: number | undefined;
    if (upstreamDepth !== undefined && downstreamDepth !== undefined) {
      column =
        upstreamDepth <= downstreamDepth ? -upstreamDepth : downstreamDepth;
    } else if (upstreamDepth !== undefined) {
      column = -upstreamDepth;
    } else if (downstreamDepth !== undefined) {
      column = downstreamDepth;
    }
    if (column === undefined || Math.abs(column) > depth) continue;
    candidates.set(node.node_id, { column, node });
  }

  const groups = new Map<number, Array<{ column: number; node: LineageNode }>>();
  for (const candidate of candidates.values()) {
    groups.set(candidate.column, [
      ...(groups.get(candidate.column) ?? []),
      candidate,
    ]);
  }
  for (const group of groups.values()) {
    group.sort(
      (left, right) =>
        Number(right.node.node_id === selectedNode.node_id) -
          Number(left.node.node_id === selectedNode.node_id) ||
        NODE_TYPE_ORDER.indexOf(left.node.node_type) -
          NODE_TYPE_ORDER.indexOf(right.node.node_type) ||
        left.node.name.localeCompare(right.node.name, "zh-CN"),
    );
  }

  let hiddenCount = 0;
  const visibleGroups = new Map<
    number,
    Array<{ column: number; node: LineageNode }>
  >();
  for (const [column, group] of groups) {
    const visible = group.slice(0, visibleNodeLimit);
    hiddenCount += group.length - visible.length;
    visibleGroups.set(column, visible);
  }
  const columns = [...visibleGroups.keys()].sort((left, right) => left - right);
  const minColumn = Math.min(...columns);
  const maxRows = Math.max(
    ...Array.from(visibleGroups.values(), (group) => group.length),
  );
  const positionedNodes: PositionedNode[] = [];
  for (const column of columns) {
    const group = visibleGroups.get(column) ?? [];
    const verticalOffset =
      ((maxRows - group.length) * (GRAPH_NODE_HEIGHT + GRAPH_ROW_GAP)) / 2;
    group.forEach((item, row) => {
      positionedNodes.push({
        column,
        node: item.node,
        x:
          GRAPH_PADDING +
          (column - minColumn) * (GRAPH_NODE_WIDTH + GRAPH_COLUMN_GAP),
        y:
          GRAPH_PADDING +
          GRAPH_HEADER_HEIGHT +
          verticalOffset +
          row * (GRAPH_NODE_HEIGHT + GRAPH_ROW_GAP),
      });
    });
  }
  const positionedIndex = new Map(
    positionedNodes.map((item) => [item.node.node_id, item]),
  );
  const edges: PositionedEdge[] = graph.edges.flatMap((edge) => {
    const source = positionedIndex.get(edge.source_id);
    const target = positionedIndex.get(edge.target_id);
    if (!source || !target) return [];
    return [
      {
        active:
          edge.source_id === selectedNode.node_id ||
          edge.target_id === selectedNode.node_id,
        edge,
        path: buildEdgePath(source, target),
      },
    ];
  });
  const width =
    columns.length * GRAPH_NODE_WIDTH +
    Math.max(columns.length - 1, 0) * GRAPH_COLUMN_GAP +
    GRAPH_PADDING * 2;
  const height =
    maxRows * GRAPH_NODE_HEIGHT +
    Math.max(maxRows - 1, 0) * GRAPH_ROW_GAP +
    GRAPH_PADDING * 2 +
    GRAPH_HEADER_HEIGHT;

  return {
    columns,
    edges,
    height,
    hiddenCount,
    neighborhoodCount: candidates.size,
    nodes: positionedNodes,
    width,
  };
}

function buildEdgePath(source: PositionedNode, target: PositionedNode): string {
  if (target.column > source.column) {
    const startX = source.x + GRAPH_NODE_WIDTH;
    const startY = source.y + GRAPH_NODE_HEIGHT / 2;
    const endX = target.x;
    const endY = target.y + GRAPH_NODE_HEIGHT / 2;
    const curve = Math.max(28, (endX - startX) * 0.48);
    return (
      "M " +
      startX +
      " " +
      startY +
      " C " +
      (startX + curve) +
      " " +
      startY +
      ", " +
      (endX - curve) +
      " " +
      endY +
      ", " +
      endX +
      " " +
      endY
    );
  }
  if (target.column < source.column) {
    const startX = source.x;
    const startY = source.y + GRAPH_NODE_HEIGHT / 2;
    const endX = target.x + GRAPH_NODE_WIDTH;
    const endY = target.y + GRAPH_NODE_HEIGHT / 2;
    const curve = Math.max(28, (startX - endX) * 0.48);
    return (
      "M " +
      startX +
      " " +
      startY +
      " C " +
      (startX - curve) +
      " " +
      startY +
      ", " +
      (endX + curve) +
      " " +
      endY +
      ", " +
      endX +
      " " +
      endY
    );
  }
  const curveDirection = source.column < 0 ? -1 : 1;
  const side = curveDirection > 0 ? source.x + GRAPH_NODE_WIDTH : source.x;
  const startY = source.y + GRAPH_NODE_HEIGHT / 2;
  const endY = target.y + GRAPH_NODE_HEIGHT / 2;
  const bulge = 34 * curveDirection;
  return (
    "M " +
    side +
    " " +
    startY +
    " C " +
    (side + bulge) +
    " " +
    startY +
    ", " +
    (side + bulge) +
    " " +
    endY +
    ", " +
    side +
    " " +
    endY
  );
}

function metadataEntries(node: LineageNode): ScalarMetadataEntry[] {
  return Object.entries(node.metadata)
    .filter(([, value]) => ["string", "number", "boolean"].includes(typeof value))
    .slice(0, 3)
    .map(([label, value]) => ({ label, value: String(value) }));
}
