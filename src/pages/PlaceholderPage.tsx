import React from "react";
import { Sidebar } from "../components/Sidebar";
import { BackgroundWaves } from "../components/BackgroundWaves";

interface PlaceholderPageProps {
  title: string;
  subtitle: string;
  badge?: string;
}

export const PlaceholderPage: React.FC<PlaceholderPageProps> = ({
  title,
  subtitle,
  badge = "MODULE CONVERTED TO TSX",
}) => {
  return (
    <div className="app">
      <BackgroundWaves />
      <Sidebar />

      <main className="main">
        <div className="content">
          <header className="header">
            <div>
              <span
                style={{
                  fontSize: "12px",
                  fontWeight: 700,
                  letterSpacing: "0.08em",
                  color: "#0bb796",
                  textTransform: "uppercase",
                  display: "inline-block",
                  marginBottom: "8px",
                }}
              >
                {badge}
              </span>
              <h1>{title}</h1>
              <p>{subtitle}</p>
            </div>
          </header>

          <section className="section">
            <div
              className="card"
              style={{
                padding: "36px",
                borderRadius: "16px",
                background: "rgba(255, 255, 255, 0.75)",
                backdropFilter: "blur(12px)",
                border: "1px solid rgba(17, 199, 150, 0.15)",
                boxShadow: "0 10px 30px rgba(16, 45, 61, 0.05)",
              }}
            >
              <h3 style={{ marginBottom: "12px", color: "#102d3d" }}>
                Ready for full conversion or backend integration
              </h3>
              <p style={{ color: "#456170", maxWidth: "680px", lineHeight: 1.6 }}>
                This route is mapped in the React Single-Page Application with the exact Commio
                shell, theme, navigation, and sidebar. The original HTML source is preserved intact in{" "}
                <code>Commio-frontend/</code> and can be converted into this component anytime.
              </p>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
};
