"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { FormEvent, ReactNode, useEffect, useState } from "react";

import {
  getCurrentPrincipal,
  login as authenticate,
  setAccessToken,
} from "@/lib/api";
import type { Principal } from "@/lib/types";

import { AnalysisWorkspace } from "./analysis-workspace";
import { Icon, type IconName } from "./icons";

const AUTH_TOKEN_KEY = "bi-agent-access-token";

const NAVIGATION: Array<{
  href: string;
  label: string;
  description: string;
  icon: IconName;
}> = [
  {
    href: "/dashboards",
    label: "数据大盘",
    description: "业务总览与应用",
    icon: "dashboard",
  },
  {
    href: "/custom-dashboards",
    label: "定制看板",
    description: "组装与发布",
    icon: "dashboard",
  },
  {
    href: "/analysis",
    label: "数据 Agent",
    description: "问数、分析与发布",
    icon: "analysis",
  },
  {
    href: "/metrics",
    label: "指标中心",
    description: "统一指标口径",
    icon: "metrics",
  },
  {
    href: "/catalog",
    label: "数据目录",
    description: "资产与血缘",
    icon: "catalog",
  },
];

export function PortalShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [authReady, setAuthReady] = useState(false);
  const [principal, setPrincipal] = useState<Principal>();
  const [userId, setUserId] = useState("portal@bi-agent.local");
  const [password, setPassword] = useState("");
  const [loginLoading, setLoginLoading] = useState(false);
  const [error, setError] = useState<string>();
  const [accountOpen, setAccountOpen] = useState(false);
  const analysisActive = pathname === "/analysis";
  const [analysisMounted, setAnalysisMounted] = useState(analysisActive);

  useEffect(() => {
    async function restoreSession() {
      const storedToken = window.localStorage.getItem(AUTH_TOKEN_KEY);
      if (!storedToken) {
        setAuthReady(true);
        return;
      }
      setAccessToken(storedToken);
      try {
        setPrincipal(await getCurrentPrincipal());
      } catch (cause) {
        setAccessToken(null);
        window.localStorage.removeItem(AUTH_TOKEN_KEY);
        setError(cause instanceof Error ? cause.message : "登录状态已失效");
      } finally {
        setAuthReady(true);
      }
    }
    void restoreSession();
  }, []);

  useEffect(() => {
    setAccountOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (analysisActive) setAnalysisMounted(true);
  }, [analysisActive]);

  async function submitLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!userId.trim() || !password || loginLoading) return;
    setLoginLoading(true);
    setError(undefined);
    try {
      const session = await authenticate({
        user_id: userId.trim(),
        password,
      });
      setAccessToken(session.access_token);
      window.localStorage.setItem(AUTH_TOKEN_KEY, session.access_token);
      setPrincipal(session.principal);
      setPassword("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "登录失败");
    } finally {
      setLoginLoading(false);
    }
  }

  function logout() {
    setAccessToken(null);
    window.localStorage.removeItem(AUTH_TOKEN_KEY);
    window.location.reload();
  }

  if (!authReady) {
    return (
      <div className="session-loading">
        <span className="loading-spinner" />
        <strong>正在进入分析空间</strong>
        <small>恢复用户身份与权限上下文</small>
      </div>
    );
  }

  if (!principal) {
    return (
      <main className="login-screen">
        <div className="login-decoration decoration-one" />
        <div className="login-decoration decoration-two" />
        <section className="login-card">
          <div className="login-brand">
            <span className="brand-symbol">
              <Icon name="metrics" size={20} />
            </span>
            <div>
              <strong>bi-agent</strong>
              <small>AI Native Business Intelligence</small>
            </div>
          </div>
          <div className="login-heading">
            <span>企业级智能分析平台</span>
            <h1>登录数据工作空间</h1>
            <p>统一指标口径、可信数据访问和智能分析，从同一套语义资产出发。</p>
          </div>
          {error ? (
            <div className="error-banner" role="alert">
              {error}
            </div>
          ) : null}
          <form className="login-form" onSubmit={(event) => void submitLogin(event)}>
            <label>
              用户账号
              <input
                value={userId}
                onChange={(event) => setUserId(event.target.value)}
                autoComplete="username"
                placeholder="请输入用户账号"
              />
            </label>
            <label>
              登录密码
              <input
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="current-password"
                placeholder="请输入登录密码"
              />
            </label>
            <button type="submit" disabled={loginLoading || !password}>
              {loginLoading ? "正在验证..." : "进入工作空间"}
              <Icon name="arrow" size={16} />
            </button>
          </form>
          <div className="demo-account">
            <span>演示账号</span>
            <div className="demo-account-list">
              <code>portal@bi-agent.local</code>
              <code>ops-east@bi-agent.local</code>
              <code>marketing@bi-agent.local</code>
              <code>logistics@bi-agent.local</code>
              <code>supply@bi-agent.local</code>
              <code>regional-viewer@bi-agent.local</code>
            </div>
            <span>统一密码</span>
            <code>bi-agent-demo</code>
          </div>
        </section>
      </main>
    );
  }

  return (
    <div className="portal-app">
      <header className="top-header">
        <div className="header-inner">
          <Link className="header-brand" href="/dashboards">
            <span className="brand-symbol">
              <Icon name="metrics" size={19} />
            </span>
            <span>
              <strong>bi-agent</strong>
              <small>智能分析平台</small>
            </span>
          </Link>

          <nav className="primary-navigation" aria-label="主导航">
            {NAVIGATION.map((item) => {
              const active = pathname === item.href;
              return (
                <Link
                  aria-current={active ? "page" : undefined}
                  className={`navigation-item${active ? " active" : ""}`}
                  href={item.href}
                  key={item.href}
                >
                  <Icon name={item.icon} size={17} />
                  <span>
                    <strong>{item.label}</strong>
                    <small>{item.description}</small>
                  </span>
                </Link>
              );
            })}
          </nav>

          <div className="header-actions">
            <span className="environment-status">
              <i />
              语义层在线
            </span>
            <div className="account">
              <button
                aria-expanded={accountOpen}
                className="account-trigger"
                onClick={() => setAccountOpen((value) => !value)}
                type="button"
              >
                <span className="avatar">
                  {principal.user_id.slice(0, 1).toUpperCase()}
                </span>
                <span className="account-copy">
                  <strong>{principal.user_id.split("@")[0]}</strong>
                  <small>{principal.roles[0] ?? "analyst"}</small>
                </span>
                <Icon name="chevron" size={15} />
              </button>
              {accountOpen ? (
                <div className="account-menu">
                  <div>
                    <strong>{principal.user_id}</strong>
                    <small>
                      租户 {principal.tenant_id} · {principal.roles.join(" / ")}
                    </small>
                  </div>
                  {principal.roles.some((role) => ["admin", "data_steward"].includes(role)) ? (
                    <>
                      {principal.roles.includes("admin") ? <Link href="/admin/settings">模型与平台设置</Link> : null}
                      <Link href="/admin/access">用户与数据权限</Link>
                    </>
                  ) : null}
                  <button onClick={logout} type="button">
                    <Icon name="logout" size={16} />
                    退出登录
                  </button>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </header>
      <main className="page-container">
        {analysisMounted || analysisActive ? (
          <div hidden={!analysisActive}>
            <AnalysisWorkspace />
          </div>
        ) : null}
        {children}
      </main>
    </div>
  );
}
