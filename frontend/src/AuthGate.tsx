import { useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowRight, BookOpen, LoaderCircle, LockKeyhole, Mail, Sparkles } from 'lucide-react';

type AuthGateProps = {
  onAuthenticated: (token: string) => void;
};

type TokenResponse = {
  access_token: string;
  token_type: string;
  expires_in: number;
};

export default function AuthGate({ onAuthenticated }: AuthGateProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      const response = await fetch(mode === 'login' ? '/api/auth/login' : '/api/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim(), password }),
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(typeof payload.detail === 'string' ? payload.detail : 'La connexion a échoué. Réessayez.');
      }
      if (typeof payload.access_token !== 'string') throw new Error('Le serveur n’a pas renvoyé de jeton de connexion.');
      const result = payload as TokenResponse;
      onAuthenticated(result.access_token);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Impossible de joindre le service d’authentification.');
    } finally {
      setBusy(false);
    }
  }

  const registering = mode === 'register';

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="auth-title">
        <div className="auth-brand"><div className="auth-brand-mark"><BookOpen size={20} /></div><span>SciLens<span className="auth-brand-period">.</span></span></div>
        <div className="auth-eyebrow"><Sparkles size={13} /> RECHERCHE SCIENTIFIQUE</div>
        <h1 id="auth-title">{registering ? 'Créer votre espace.' : 'Ravi de vous revoir.'}</h1>
        <p className="auth-intro">{registering ? 'Créez un compte pour explorer les publications et retrouver votre espace SciLens.' : 'Connectez-vous pour accéder à votre espace de recherche documentaire.'}</p>

        <form className="auth-form" onSubmit={submit}>
          <label htmlFor="auth-email">Adresse e-mail</label>
          <div className="auth-input-wrap"><Mail size={17} /><input id="auth-email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="vous@exemple.fr" required /></div>
          <label htmlFor="auth-password">Mot de passe</label>
          <div className="auth-input-wrap"><LockKeyhole size={17} /><input id="auth-password" type="password" autoComplete={registering ? 'new-password' : 'current-password'} value={password} onChange={(event) => setPassword(event.target.value)} placeholder={registering ? '12 caractères minimum' : 'Votre mot de passe'} minLength={registering ? 12 : 12} maxLength={128} required /></div>
          {registering && <p className="auth-hint">Utilisez au moins 12 caractères. Votre mot de passe est stocké sous forme hachée.</p>}
          {error && <div className="auth-error" role="alert">{error}</div>}
          <button className="auth-submit" type="submit" disabled={busy}>{busy ? <><LoaderCircle size={17} className="spin" /> Vérification…</> : <>{registering ? 'Créer mon compte' : 'Se connecter'} <ArrowRight size={16} /></>}</button>
        </form>

        <div className="auth-switch">{registering ? 'Vous avez déjà un compte ?' : 'Pas encore de compte ?'} <button type="button" onClick={() => { setMode(registering ? 'login' : 'register'); setError(''); }}>{registering ? 'Se connecter' : 'Créer un compte'}</button></div>
        <div className="auth-security"><LockKeyhole size={13} /><span>Connexion sécurisée par jeton JWT · session sur cet appareil</span></div>
      </section>
    </main>
  );
}
