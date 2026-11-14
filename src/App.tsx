import React, { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { ThemeProvider } from "./context/ThemeContext";
import { LandingPage } from "./pages/LandingPage";
import { Pricing } from "./pages/Pricing";
import { Dashboard } from "./pages/Dashboard";
import { SignIn } from "./pages/SignIn";
import { PersonalRegister } from "./pages/PersonalRegister";
import { OrgRegister } from "./pages/OrgRegister";
import { PersonalInterview } from "./pages/PersonalInterview";
import { PlaceholderPage } from "./pages/PlaceholderPage";
import { LearningPlan } from "./pages/LearningPlan";
import { Exercises } from "./pages/Exercises";
import { Progress } from "./pages/Progress";
import { Coaching } from "./pages/Coaching";
import { Settings } from "./pages/Settings";
import { AnalysisDeepDive } from "./pages/AnalysisDeepDive";
import { OrganizationPortal } from "./pages/OrganizationPortal";
import { ApplicationThankYouPage, PublicJobApplication } from "./pages/OrganizationPortal";
import "./styles/global.css";

const LiveSession = lazy(() =>
  import("./pages/LiveSession").then((module) => ({ default: module.LiveSession })),
);
const FreeRolePlay = lazy(() =>
  import("./pages/FreeRolePlay").then((module) => ({ default: module.FreeRolePlay })),
);

export const App: React.FC = () => {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <Routes>
          {/* Public Marketing Routes */}
          <Route path="/" element={<LandingPage />} />
          <Route path="/pricing" element={<Pricing />} />

          {/* Main App Routes */}
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/personal-interview" element={<PersonalInterview />} />
          <Route
            path="/free-role-play"
            element={
              <Suspense fallback={<div role="status">Loading Free Role Play…</div>}>
                <FreeRolePlay />
              </Suspense>
            }
          />
          <Route
            path="/live-session"
            element={
              <Suspense fallback={<div role="status">Loading interview room…</div>}>
                <LiveSession />
              </Suspense>
            }
          />

          {/* Auth Routes */}
          <Route path="/signin" element={<SignIn />} />
          <Route path="/personal-register" element={<PersonalRegister />} />
          <Route path="/register-org" element={<OrgRegister />} />

          {/* Learning and development routes */}
          <Route path="/plan" element={<LearningPlan />} />
          <Route path="/exercises" element={<Exercises />} />
          <Route path="/progress" element={<Progress />} />
          <Route path="/coaching" element={<Coaching />} />
          <Route
            path="/profile"
            element={
              <PlaceholderPage
                title="Personal Profile"
                subtitle="Manage your personal preferences, account details and acoustic calibration."
              />
            }
          />
          <Route path="/settings" element={<Settings />} />
          <Route
            path="/org-dashboard"
            element={<Navigate to="/org/dashboard" replace />}
          />
          <Route path="/org/*" element={<OrganizationPortal />} />
          <Route path="/join/:jobId/thank-you" element={<ApplicationThankYouPage />} />
          <Route path="/join/:jobId" element={<PublicJobApplication />} />

          {/* Analysis Pages */}
          <Route path="/voice-analysis" element={<AnalysisDeepDive kind="voice-analysis" />} />
          <Route path="/body-language-analysis" element={<AnalysisDeepDive kind="body-language-analysis" />} />
          <Route path="/face-analysis" element={<AnalysisDeepDive kind="face-analysis" />} />
          <Route path="/speech-analysis" element={<AnalysisDeepDive kind="speech-analysis" />} />
          <Route path="/content-analysis" element={<AnalysisDeepDive kind="content-analysis" />} />

          {/* Catch-all */}
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </BrowserRouter>
    </ThemeProvider>
  );
};

export default App;
