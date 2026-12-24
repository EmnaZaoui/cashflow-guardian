import { BarChart3, Lock, ScanLine, ShieldCheck } from 'lucide-react';
import { Brand } from '../components/Brand';

function MiniForecast() {
  return (
    <svg viewBox="0 0 420 170" width="100%" role="img" aria-label="Courbe de trésorerie prévisionnelle">
      <defs>
        <linearGradient id="authArea" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#F5B83D" stopOpacity=".35" />
          <stop offset="100%" stopColor="#F5B83D" stopOpacity="0" />
        </linearGradient>
      </defs>
      {[30, 70, 110, 150].map((y) => <line key={y} x1="0" x2="420" y1={y} y2={y} stroke="rgba(255,255,255,.1)" />)}
      <path d="M0 120 C30 110 50 70 90 80 S150 130 190 105 S260 40 310 55 S385 30 420 22 L420 170 L0 170 Z" fill="url(#authArea)" />
      <path className="draw" d="M0 120 C30 110 50 70 90 80 S150 130 190 105 S260 40 310 55 S385 30 420 22" fill="none" stroke="#F5B83D" strokeWidth="3" strokeLinecap="round" />
      <g className="fadein">
        <circle cx="150" cy="116" r="6" fill="#1E3A5F" stroke="#F28C28" strokeWidth="3" />
        <circle cx="420" cy="22" r="5" fill="#F28C28" />
        <rect x="108" y="82" width="86" height="22" rx="6" fill="rgba(255,255,255,.14)" />
        <text x="151" y="97" fill="#fff" fontSize="11" textAnchor="middle" fontWeight="600">Point bas J+9</text>
      </g>
    </svg>
  );
}

export default function AuthShell({ title, subtitle, children, footer }) {
  return (
    <div className="auth">
      <aside className="auth-art">
        <Brand light tile="rgba(255,255,255,.1)" />
        <div>
          <h1>Anticipez chaque tension de <em>trésorerie</em> avant qu'elle n'arrive.</h1>
          <p className="lead">Importez vos factures, laissez la plateforme extraire, contrôler et projeter vos flux, puis décidez avec des recommandations chiffrées.</p>
        </div>
        <div className="glass">
          <div className="glass-head">
            <div><span>Solde prévisionnel à 30 jours</span><b>128 450,000 TND</b></div>
            <span className="pill">Prévision</span>
          </div>
          <MiniForecast />
          <div className="glass-stats">
            <div><span>Encaissements</span><b>74 200 TND</b></div>
            <div><span>Décaissements</span><b>61 900 TND</b></div>
            <div><span>Risques actifs</span><b>2</b></div>
          </div>
        </div>
        <div>
          <ul className="features">
            <li><ScanLine size={19} /> Extraction automatique des factures, reçus et relevés</li>
            <li><BarChart3 size={19} /> Prévisions à 7, 30, 60 et 90 jours avec scénarios</li>
            <li><ShieldCheck size={19} /> Alertes expliquées et recommandations testées</li>
          </ul>
          <p className="auth-note" style={{ marginTop: 22 }}><Lock size={14} /> Vos données restent hébergées sur votre propre serveur.</p>
        </div>
      </aside>
      <main className="auth-panel">
        <div className="auth-box">
          <div className="auth-mobile-brand"><Brand /></div>
          <h2>{title}</h2>
          <p className="auth-sub">{subtitle}</p>
          {children}
          <div className="auth-foot">{footer}</div>
        </div>
      </main>
    </div>
  );
}