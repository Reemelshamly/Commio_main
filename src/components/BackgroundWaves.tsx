import React from "react";

export const BackgroundWaves: React.FC = () => {
  return (
    <div className="background-waves" aria-hidden="true">
      <svg viewBox="0 0 2880 320" preserveAspectRatio="none">
        <g className="wave-track">
          <path
            className="wave-back"
            d="M0 210 C240 155 480 270 720 210 S1200 155 1440 210 S1920 270 2160 210 S2640 155 2880 210 L2880 320 L0 320 Z"
          />
        </g>

        <g className="wave-track wave-mid">
          <path
            className="wave-mid"
            d="M0 250 C240 195 480 300 720 250 S1200 195 1440 250 S1920 300 2160 250 S2640 195 2880 250 L2880 320 L0 320 Z"
          />
        </g>

        <g className="wave-track wave-front">
          <path
            className="wave-front"
            d="M0 280 C240 225 480 315 720 280 S1200 225 1440 280 S1920 315 2160 280 S2640 225 2880 280 L2880 320 L0 320 Z"
          />
        </g>
      </svg>
    </div>
  );
};
