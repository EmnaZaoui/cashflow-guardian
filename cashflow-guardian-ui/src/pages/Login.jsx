import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { ArrowRight, Eye, EyeOff, Lock, Mail } from 'lucide-react';
import AuthShell from './AuthShell';
import { Alert, Button, Field } from '../components/ui';
import { useAuth } from '../context/AuthContext';

export default function Login() {
  const { login } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await login(email.trim(), password);
      nav(loc.state?.from || '/dashboard', { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell
      title="Connexion"
      subtitle="Accédez à votre espace de pilotage financier."
      footer={<>Pas encore de compte ? <Link to="/register"><b>Créer mon entreprise</b></Link></>}
    >
      <form className="form-stack" onSubmit={submit}>
        {error && <Alert tone="danger">{error}</Alert>}
        <Field label="Adresse e-mail">
          <div className="input-icon">
            <Mail size={17} />
            <input className="input" type="email" required autoFocus autoComplete="email" placeholder="prenom.nom@entreprise.tn" value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
        </Field>
        <Field label="Mot de passe">
          <div className="input-icon">
            <Lock size={17} />
            <input className="input" type={show ? 'text' : 'password'} required autoComplete="current-password" placeholder="Votre mot de passe" value={password} onChange={(e) => setPassword(e.target.value)} />
            <button type="button" className="icon-btn eye" onClick={() => setShow((v) => !v)} aria-label={show ? 'Masquer' : 'Afficher'}>{show ? <EyeOff size={17} /> : <Eye size={17} />}</button>
          </div>
        </Field>
        <Button type="submit" className="btn-block" loading={busy} icon={ArrowRight}>Se connecter</Button>
      </form>
    </AuthShell>
  );
}