import React from "react";

import "../styles/personal-interview.css";
import { Sidebar } from "../components/Sidebar";
import InterviewSessionScreen from "@/components/interview-session/InterviewSessionScreen";

export const PersonalInterview: React.FC = () => (
  <>
    <div className="app personal-app">
      <Sidebar />
      <div id="personal-interview-root">
        <InterviewSessionScreen />
      </div>
    </div>
  </>
);
