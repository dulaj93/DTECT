import { ArrowRight } from "lucide-react";
import "./WelcomeScreen.css";

export default function WelcomeScreen({ onContinue }: { onContinue: () => void }) {
  return (
    <section className="startup-splash" aria-labelledby="welcome-title">
      <div className="startup-content">
        <div className="startup-brand">
          <img src="/noratel-logo.webp" width={1465} height={475} alt="Noratel, part of discoverIE" decoding="async" />
        </div>
        <div className="startup-track" aria-hidden="true">
          <div className="startup-motion">
            <div className="startup-runner">
              <span className="startup-streak" />
              <div className="startup-mascot">
                <span className="startup-foot" />
                <span className="startup-foot startup-foot-front" />
                <span className="startup-eye" />
              </div>
            </div>
          </div>
        </div>
        <h1 className="startup-title" id="welcome-title">D<span>-</span>TECT</h1>
        <p className="startup-subtitle">After Assembling Test Bench</p>
        <p className="startup-credit">Developed by Automation - Noratel NSL</p>
      </div>
      <button type="button" className="startup-continue" autoFocus onClick={onContinue}>
        <span className="startup-hint">Tap or click anywhere to continue <ArrowRight size={13} aria-hidden="true" /></span>
      </button>
    </section>
  );
}
