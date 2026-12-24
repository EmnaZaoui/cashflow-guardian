import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Building2, Check, Eye, EyeOff, FileText, Lock, Mail, User } from 'lucide-react';
import AuthShell from './AuthShell';
import { Alert, Button, Field } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { passwordChecks } from '../lib/format';

export default function Register() {
  const { register } = useAuth();
  const nav = useNavigate();
  const [step, setStep] = useState(1);
  const [f, setF] = useState({ company_name: '', tax_id: '', first_name: '', last_name: '', email: '', password: '' });
  const [show, setShow] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));

  const checks = passwordChecks(f.password);
  const score = checks.filter((c) => c.ok).length;
  const strong = score === 4;

  const next = (e) => {
    e.preventDefault();
    if (f.company_name.trim().length < 2) return setError("Le nom de l'entreprise doit contenir au moins 2 caractères.");
    setError('');
    setStep(2);
  };

  const submit = async (e) => {
    e.preventDefault();
    if (!strong) return setError('Le mot de passe ne respecte pas toutes les règles.');
    setError('');
    setBusy(true);
    try {
      await register({
        company_name: f.company_name.trim(),
        ...(f.tax_id.trim() ? { tax_id: f.tax_id.trim() } : {}),
        first_name: f.first_name.trim(),
        last_name: f.last_name.trim(),
        email: f.email.trim(),
        password: f.password,
      });
      nav('/dashboard', { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell
      title="Créer votre espace"
      subtitle="Votre entreprise et votre compte administrateur en deux étapes."
      footer={<>Déjà inscrit ? <Link to="/login"><b>Se connecter</b></Link></>}
    >
      <div className="steps">
        <div className={`step ${step === 1 ? 'on' : 'done'}`}><i>{step > 1 ? <Check size={14} /> : 1}</i> Entreprise</div>
        <div className={`step ${step === 2 ? 'on' : ''}`}><i>2</i> Compte</div>
      </div>
      {error && <div style={{ marginBottom: 16 }}><Alert tone="danger">{error}</Alert></div>}

      {step === 1 ? (
        <form className="form-stack" onSubmit={next}>
          <Field label="Raison sociale">
            <div className="input-icon"><Building2 size={17} /><input className="input" required autoFocus placeholder="ABC Informatique" value={f.company_name} onChange={set('company_name')} maxLength={150} /></div>
          </Field>
          <Field label="Matricule fiscal (facultatif)" hint="Utilisé pour distinguer vos factures émises de vos factures reçues.">
            <div className="input-icon"><FileText size={17} /><input className="input" placeholder="1234567/A" value={f.tax_id} onChange={set('tax_id')} maxLength={50} /></div>
          </Field>
          <Button type="submit" className="btn-block" icon={ArrowRight}>Continuer</Button>
        </form>
      ) : (
        <form className="form-stack" onSubmit={submit}>
          <div className="g-form">
            <Field label="Prénom"><div className="input-icon"><User size={17} /><input className="input" required autoFocus value={f.first_name} onChange={set('first_name')} maxLength={80} /></div></Field>
            <Field label="Nom"><input className="input" required value={f.last_name} onChange={set('last_name')} maxLength={80} /></Field>
          </div>
          <Field label="Adresse e-mail">
            <div className="input-icon"><Mail size={17} /><input className="input" type="email" required autoComplete="email" placeholder="prenom.nom@entreprise.tn" value={f.email} onChange={set('email')} /></div>
          </Field>
          <Field label="Mot de passe">
            <div className="input-icon">
              <Lock size={17} />
              <input className="input" type={show ? 'text' : 'password'} required autoComplete="new-password" value={f.password} onChange={set('password')} maxLength={128} />
              <button type="button" className="icon-btn eye" onClick={() => setShow((v) => !v)} aria-label={show ? 'Masquer' : 'Afficher'}>{show ? <EyeOff size={17} /> : <Eye size={17} />}</button>
            </div>
            <div className="meter">{[1, 2, 3, 4].map((i) => <i key={i} className={score >= i ? `on-${score}` : ''} />)}</div>
            <div className="rules">{checks.map((c) => <span key={c.label} className={c.ok ? 'ok' : ''}><Check size={13} /> {c.label}</span>)}</div>
          </Field>
          <div className="row">
            <Button variant="secondary" icon={ArrowLeft} onClick={() => { setError(''); setStep(1); }}>Retour</Button>
            <Button type="submit" className="grow" loading={busy}>Créer mon compte</Button>
          </div>
        </form>
      )}
    </AuthShell>
  );
}