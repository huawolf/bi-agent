import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "bi-agent 分析门户",
  description: "面向业务分析的 AI 原生 BI 工作台",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
