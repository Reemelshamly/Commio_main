import React from "react";
import { Sidebar } from "./Sidebar";
import { BackgroundWaves } from "./BackgroundWaves";

interface WorkspacePageLayoutProps {
  eyebrow: string;
  title: string;
  description: string;
  children: React.ReactNode;
}

export const WorkspacePageLayout: React.FC<WorkspacePageLayoutProps> = ({
  eyebrow,
  title,
  description,
  children,
}) => (
  <div className="app">
    <BackgroundWaves />
    <Sidebar />
    <main className="main">
      <div className="content workspace-content">
        <header className="header">
          <div>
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
