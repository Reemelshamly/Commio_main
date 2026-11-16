import React from "react";
import { Sidebar } from "./Sidebar";
import { BackgroundWaves } from "./BackgroundWaves";

interface WorkspacePageLayoutProps {
  eyebrow: string;
  title: string;
  description: string;
  children: React.ReactNode;
  headerAlign?: "left" | "center";
}

export const WorkspacePageLayout: React.FC<WorkspacePageLayoutProps> = ({
  eyebrow,
  title,
  description,
  children,
  headerAlign = "left",
}) => (
  <div className="app">
    <BackgroundWaves />
    <Sidebar />
    <main className="main">
      <div className="content workspace-content">
        <header className="header" style={{ justifyContent: headerAlign === "left" ? "flex-start" : "center", textAlign: headerAlign }}>
          <div style={{ textAlign: headerAlign }}>
            <span className="workspace-eyebrow">{eyebrow}</span>
            <h1>{title}</h1>
            <p>{description}</p>
          </div>
        </header>
        {children}
      </div>
    </main>
  </div>
);
