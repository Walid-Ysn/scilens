import { useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowDownUp, ArrowRight, ArrowUpRight, BookOpen, Check, CheckCircle2, Clock3, ExternalLink, FileText, Filter, History, Library, LoaderCircle, LogOut, Search, Sparkles, X } from 'lucide-react';
import AuthGate from './AuthGate';
import type { Article, SearchResponse, SummaryResponse } from './types';

type SavedSearch = { id: string; query: string; domain: string; yearMin: number; yearMax: number; count: number; savedAt: string; articles: Article[] };
type AuthUser = { id: string; email: string };
const HISTORY_KEY = 'scilens-search-history-v1';
const TOKEN_KEY = 'scilens-access-token-v1';
const DOMAIN_NAMES: Record<string, string> = { ai: 'Intelligence artificielle', medicine: 'Médecine', computer_science: 'Informatique', biology: 'Biologie', engineering: 'Ingénierie', social_sciences: 'Sciences sociales', other: 'Toutes disciplines' };
const DEFAULT_FILTERS = { domain: 'ai', yearMin: 2018, yearMax: 2026, source: 'openalex' };

function loadHistory(): SavedSearch[] {
  try { return JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]'); } catch { return []; }
}
function initials(authors: string[]) { return authors.slice(0, 2).map((author) => author.split(' ').filter(Boolean).map((part) => part[0]).join('').slice(0, 2)).join(' · '); }
function formatDate(date: string) { return new Intl.DateTimeFormat('fr-FR', { day: '2-digit', month: 'short' }).format(new Date(date)); }

export default function App() {
  const [query, setQuery] = useState('');
  const [domain, setDomain] = useState(DEFAULT_FILTERS.domain);
  const [yearMin, setYearMin] = useState(DEFAULT_FILTERS.yearMin);
  const [yearMax, setYearMax] = useState(DEFAULT_FILTERS.yearMax);
  const [source, setSource] = useState(DEFAULT_FILTERS.source);
  const [limit, setLimit] = useState(10);
  const [results, setResults] = useState<Article[]>([]);
  const [activeQuery, setActiveQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [history, setHistory] = useState<SavedSearch[]>(loadHistory);
  const [selected, setSelected] = useState<string[]>([]);
  const [summary, setSummary] = useState<SummaryResponse | null>(null);
  const [summaryTitle, setSummaryTitle] = useState('');
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [summaryError, setSummaryError] = useState('');
  const [activeNav, setActiveNav] = useState('search');
  const [sort, setSort] = useState('relevance');
  const [toast, setToast] = useState('');
  const [authToken, setAuthToken] = useState<string | null>(() => sessionStorage.getItem(TOKEN_KEY));
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [authChecking, setAuthChecking] = useState(true);

  useEffect(() => { localStorage.setItem(HISTORY_KEY, JSON.stringify(history.slice(0, 12))); }, [history]);
  useEffect(() => { if (!toast) return; const timer = window.setTimeout(() => setToast(''), 2600); return () => window.clearTimeout(timer); }, [toast]);
  useEffect(() => {
    let active = true;
    if (!authToken) {
      setAuthUser(null);
      setAuthChecking(false);
      return () => { active = false; };
    }
    setAuthChecking(true);
    fetch('/api/auth/me', { headers: { Authorization: `Bearer ${authToken}` } })
      .then(async (response) => {
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Session invalide.');
        return payload as AuthUser;
      })
      .then((user) => { if (active) setAuthUser(user); })
      .catch(() => {
        if (!active) return;
        sessionStorage.removeItem(TOKEN_KEY);
        setAuthToken(null);
        setAuthUser(null);
      })
      .finally(() => { if (active) setAuthChecking(false); });
    return () => { active = false; };
  }, [authToken]);

  const sortedResults = useMemo(() => {
    const copy = [...results];
    if (sort === 'year') copy.sort((a, b) => (b.year || 0) - (a.year || 0));
    if (sort === 'citations') copy.sort((a, b) => (b.cited_by_count || 0) - (a.cited_by_count || 0));
    return copy;
  }, [results, sort]);

  async function runSearch(event?: FormEvent, override?: string) {
    event?.preventDefault();
    const q = (override ?? query).trim();
    if (q.length < 2) { setError('Saisissez au moins deux caractères pour lancer la recherche.'); return; }
    if (Number(yearMin) > Number(yearMax)) { setError('L’année minimale doit être inférieure ou égale à l’année maximale.'); return; }
    setQuery(q); setActiveQuery(q); setActiveNav('search'); setLoading(true); setError(''); setSelected([]); setResults([]);
    try {
      const params = new URLSearchParams({ q, domain, year_min: String(yearMin), year_max: String(yearMax), source, limit: String(limit) });
      const response = await fetch(`/api/search?${params.toString()}`, { headers: { Authorization: `Bearer ${authToken}` } });
      const payload = await response.json();
      if (!response.ok) {
        if (response.status === 401) logout();
        throw new Error(payload.detail || 'La recherche a échoué.');
      }
      const data = payload as SearchResponse;
      setResults(data.results);
      const saved: SavedSearch = { id: crypto.randomUUID(), query: q, domain, yearMin: Number(yearMin), yearMax: Number(yearMax), count: data.total, savedAt: new Date().toISOString(), articles: data.results };
      setHistory((items) => [saved, ...items.filter((item) => !(item.query.toLowerCase() === q.toLowerCase() && item.domain === domain && item.yearMin === Number(yearMin) && item.yearMax === Number(yearMax)))].slice(0, 12));
    } catch (err) { setError(err instanceof Error ? err.message : 'Erreur inattendue. Réessayez.'); }
    finally { setLoading(false); }
  }

  function restoreSearch(item: SavedSearch) {
    setQuery(item.query); setDomain(item.domain); setYearMin(item.yearMin); setYearMax(item.yearMax); setResults(item.articles); setActiveQuery(item.query); setActiveNav('search'); setSelected([]); setError('');
    setToast('Recherche restaurée depuis cet appareil.');
  }

  function toggleSelected(id: string) { setSelected((current) => current.includes(id) ? current.filter((value) => value !== id) : [...current, id]); }

  async function runSummary(articles: Article[], mode: 'individual' | 'synthesis' | 'trends') {
    if (!articles.length) return;
    setSummaryLoading(true); setSummaryError(''); setSummary(null);
    setSummaryTitle(mode === 'individual' ? articles[0].title : mode === 'trends' ? `Tendances estimées sur ${articles.length} articles` : `Synthèse de ${articles.length} articles`);
    try {
      const response = await fetch('/api/summarize', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${authToken}` }, body: JSON.stringify({ articles, mode }) });
      const payload = await response.json();
      if (!response.ok) {
        if (response.status === 401) logout();
        throw new Error(payload.detail || 'Impossible de générer la synthèse.');
      }
      setSummary(payload as SummaryResponse);
    } catch (err) { setSummaryError(err instanceof Error ? err.message : 'Une erreur est survenue.'); }
    finally { setSummaryLoading(false); }
  }

  function clearHistory() { setHistory([]); localStorage.removeItem(HISTORY_KEY); setToast('Historique effacé de cet appareil.'); }

  function acceptToken(token: string) {
    sessionStorage.setItem(TOKEN_KEY, token);
    setAuthToken(token);
  }

  function logout() {
    sessionStorage.removeItem(TOKEN_KEY);
    setAuthToken(null);
    setAuthUser(null);
  }

  if (authChecking) return <main className="auth-loading"><div className="auth-brand-mark"><BookOpen size={20} /></div><span>Vérification de votre session…</span></main>;
  if (!authUser || !authToken) return <AuthGate onAuthenticated={acceptToken} />;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Library size={19} strokeWidth={2.2} /></div><span>SciLens</span><span className="brand-period">.</span></div>
        <div className="workspace-label">ESPACE PERSONNEL</div>
        <nav className="side-nav" aria-label="Navigation principale">
          <button className={`nav-item ${activeNav === 'search' ? 'active' : ''}`} onClick={() => setActiveNav('search')}><Search size={17} /><span>Recherche</span><span className="nav-shortcut">⌘ K</span></button>
          <button className={`nav-item ${activeNav === 'history' ? 'active' : ''}`} onClick={() => setActiveNav('history')}><History size={17} /><span>Historique</span>{history.length > 0 && <span className="nav-count">{history.length}</span>}</button>
        </nav>
        <div className="sidebar-bottom"><div className="plan-card"><div className="plan-icon"><Sparkles size={15} /></div><div><strong>Prototype de recherche</strong><p>OpenAlex · Crossref</p></div></div><div className="profile-row"><div className="avatar">{authUser.email.slice(0, 1).toUpperCase()}</div><div className="profile-copy"><strong title={authUser.email}>{authUser.email}</strong><span>Compte connecté</span></div><button className="logout-button" onClick={logout} title="Se déconnecter" aria-label="Se déconnecter"><LogOut size={15} /></button></div></div>
      </aside>

      <main className="main-area">
        <header className="topbar"><div className="breadcrumbs"><span>Bibliothèque</span><span className="crumb-divider">/</span><strong>{activeNav === 'history' ? 'Historique' : 'Explorer'}</strong></div><div className="topbar-right"><div className="api-status"><span className="status-dot" /> Sources publiques actives</div><div className="topbar-divider" /><button className="icon-button" title="Aide" onClick={() => setToast('Choisissez une source, un sujet et une période pour explorer les publications.')}><span className="help-mark">?</span></button><div className="avatar avatar-small">{authUser.email.slice(0, 1).toUpperCase()}</div></div></header>

        <div className="content-wrap">
          {activeNav === 'history' ? (
            <section className="history-page">
              <div className="page-eyebrow"><Clock3 size={14} /> VOTRE ACTIVITÉ</div>
              <div className="history-heading"><div><h1>Historique de recherche</h1><p>Retrouvez les requêtes récentes enregistrées sur cet appareil.</p></div>{history.length > 0 && <button className="text-button" onClick={clearHistory}>Effacer l’historique</button>}</div>
              {history.length === 0 ? <div className="empty-card"><div className="empty-icon"><History size={23} /></div><h2>Pas encore de recherche</h2><p>Vos recherches apparaîtront ici après votre première exploration.</p><button className="primary-button small" onClick={() => setActiveNav('search')}>Lancer une recherche <ArrowRight size={15} /></button></div> : <div className="history-list">{history.map((item) => <button className="history-entry" key={item.id} onClick={() => restoreSearch(item)}><div className="history-entry-icon"><Search size={17} /></div><div className="history-entry-copy"><strong>{item.query}</strong><span>{DOMAIN_NAMES[item.domain] || item.domain} · {item.yearMin}–{item.yearMax} · {item.count} résultats</span></div><time>{formatDate(item.savedAt)}</time><ArrowUpRight size={16} className="history-arrow" /></button>)}</div>}
            </section>
          ) : (
            <>
              <section className="hero-section">
                <div className="hero-copy"><div className="page-eyebrow"><span className="eyebrow-line" /> EXPLORER LA RECHERCHE</div><h1>La recherche commence<br /><em>par une bonne question.</em></h1><p>Parcourez les publications scientifiques, explorez les idées et reliez les résultats aux sources.</p></div>
                <div className="hero-seal"><div className="seal-orbit orbit-one" /><div className="seal-orbit orbit-two" /><div className="seal-core"><BookOpen size={25} strokeWidth={1.5} /></div><span className="seal-dot dot-a" /><span className="seal-dot dot-b" /></div>
              </section>

              <section className="search-panel">
                <form onSubmit={(event) => runSearch(event)}>
                  <label className="search-label" htmlFor="search-input">QUESTION OU MOTS-CLÉS</label>
                  <div className="search-input-row"><Search size={20} className="search-input-icon" /><input id="search-input" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Ex. grands modèles de langage en médecine" /><button className="primary-button" type="submit" disabled={loading}>{loading ? <LoaderCircle size={16} className="spin" /> : <>Rechercher <ArrowRight size={16} /></>}</button></div>
                  <div className="filter-row">
                    <label className="filter-field domain-field"><span className="filter-label"><Library size={13} /> DOMAINE</span><select value={domain} onChange={(event) => setDomain(event.target.value)}><option value="ai">Intelligence artificielle</option><option value="medicine">Médecine</option><option value="computer_science">Informatique</option><option value="biology">Biologie</option><option value="engineering">Ingénierie</option><option value="social_sciences">Sciences sociales</option><option value="other">Toutes disciplines</option></select></label>
                    <div className="filter-field year-field"><span className="filter-label"><Clock3 size={13} /> PÉRIODE DE PUBLICATION</span><div className="year-inputs"><input aria-label="Année minimale" type="number" min="1900" max="2035" value={yearMin} onChange={(event) => setYearMin(Number(event.target.value))} /><span>à</span><input aria-label="Année maximale" type="number" min="1900" max="2035" value={yearMax} onChange={(event) => setYearMax(Number(event.target.value))} /></div></div>
                    <label className="filter-field source-field"><span className="filter-label"><Filter size={13} /> SOURCE</span><select value={source} onChange={(event) => setSource(event.target.value)}><option value="openalex">OpenAlex</option><option value="crossref">Crossref</option></select></label><label className="filter-field"><span className="filter-label"><Library size={13} /> NOMBRE MAX.</span><select value={limit} onChange={(event) => setLimit(Number(event.target.value))}><option value={5}>5 articles</option><option value={10}>10 articles</option><option value={20}>20 articles</option><option value={50}>50 articles</option></select></label>
                  </div>
                </form>
                {error && <div className="error-banner"><span>!</span>{error}</div>}
                <div className="suggestions"><span>ESSAYEZ</span>{['intelligence artificielle générative', 'climate change adaptation', 'machine learning healthcare'].map((suggestion) => <button key={suggestion} onClick={() => runSearch(undefined, suggestion)} disabled={loading}>{suggestion}<ArrowUpRight size={12} /></button>)}</div>
              </section>

              {activeQuery ? (
                <section className="results-section">
                  <div className="results-heading"><div><div className="section-kicker">RÉSULTATS DE RECHERCHE</div><h2>Publications <span>pour « {activeQuery} »</span></h2><p className="results-meta">{results.length} articles affichés · {DOMAIN_NAMES[domain]} · {yearMin}–{yearMax} · via {source === 'openalex' ? 'OpenAlex' : 'Crossref'}</p></div><div className="results-actions"><label className="sort-select"><ArrowDownUp size={14} /><select value={sort} onChange={(event) => setSort(event.target.value)}><option value="relevance">Meilleurs articles</option><option value="year">Plus récentes</option><option value="citations">Plus citées</option></select></label>{results.length > 0 && <><button className="outline-button" onClick={() => runSummary(results, 'synthesis')}><Sparkles size={15} /> Synthèse complète</button><button className="outline-button" onClick={() => runSummary(results.filter((item) => item.year), 'trends')}><ArrowDownUp size={15} /> Tendances futures</button></>}{selected.length > 0 && <button className="outline-button" onClick={() => runSummary(results.filter((item) => selected.includes(item.id)), 'synthesis')}><Sparkles size={15} /> Synthétiser la sélection ({selected.length})</button>}</div></div>
                  {loading ? <div className="loading-state"><LoaderCircle className="spin" size={23} /><span>Recherche dans les publications…</span></div> : results.length === 0 ? <div className="empty-card compact"><div className="empty-icon"><Search size={21} /></div><h2>Aucun résultat pour cette requête</h2><p>Essayez d’autres mots-clés, élargissez la période ou changez de source.</p></div> : <div className="article-list">{sortedResults.map((article, index) => <article className="article-card" key={article.id || article.doi || index}><div className="article-topline"><span className="article-type"><FileText size={13} /> {article.type?.replaceAll('-', ' ') || 'Publication'}</span><span className="article-source">{article.provider} <span>·</span> {article.source}</span></div><div className="article-main"><label className={`select-box ${selected.includes(article.id) ? 'checked' : ''}`} title="Sélectionner pour la synthèse"><input type="checkbox" checked={selected.includes(article.id)} onChange={() => toggleSelected(article.id)} /><span>{selected.includes(article.id) && <Check size={12} />}</span></label><div className="article-content"><h3>{article.title}</h3><div className="article-byline">{article.authors.length ? article.authors.slice(0, 4).join(', ') + (article.authors.length > 4 ? ' et al.' : '') : 'Auteurs non renseignés'}<span className="meta-dot">·</span><strong>{article.year || 'Année inconnue'}</strong>{article.cited_by_count ? <><span className="meta-dot">·</span>{article.cited_by_count.toLocaleString('fr-FR')} citations</> : null}</div>{article.abstract ? <p className="article-abstract">{article.abstract.length > 365 ? `${article.abstract.slice(0, 365).trim()}…` : article.abstract}</p> : <p className="article-abstract muted">Aucun résumé bibliographique fourni dans cette notice.</p>}<div className="article-footer"><div className="article-tags">{article.is_open_access && <span className="access-tag"><CheckCircle2 size={12} /> Accès ouvert</span>}{article.doi && <span className="doi-tag">DOI disponible</span>}</div><div className="article-buttons"><button className="text-action" disabled={!article.abstract} onClick={() => runSummary([article], 'individual')}><Sparkles size={14} /> Résumer</button>{article.url && <a className="link-action" href={article.url} target="_blank" rel="noreferrer">Voir l’article <ExternalLink size={13} /></a>}</div></div></div></div></article>)}</div>}
                  <div className="source-footnote"><span className="source-dot" /> Données bibliographiques fournies par {source === 'openalex' ? 'OpenAlex' : 'Crossref'}. Les résumés et liens restent ceux de la source d’origine.</div>
                </section>
              ) : (
                <section className="welcome-strip"><div className="welcome-icon"><Sparkles size={17} /></div><div><strong>Votre prochaine découverte est à portée de recherche.</strong><p>Commencez avec un sujet ci-dessus ou explorez une requête suggérée.</p></div><div className="welcome-arrow"><ArrowRight size={18} /></div></section>
              )}
              <footer className="page-footer"><span>SciLens <span className="footer-dot">·</span> Prototype de recherche documentaire</span><span>Les résumés de démonstration ne remplacent pas la lecture des articles.</span></footer>
            </>
          )}
        </div>
      </main>

      {selected.length > 0 && activeQuery && activeNav === 'search' && <div className="selection-bar"><div className="selection-count"><span className="selection-check"><Check size={13} /></span><strong>{selected.length}</strong> article{selected.length > 1 ? 's' : ''} sélectionné{selected.length > 1 ? 's' : ''}</div><span className="selection-hint">La synthèse utilise les résumés disponibles</span><button className="primary-button selection-submit" onClick={() => runSummary(results.filter((item) => selected.includes(item.id)), 'synthesis')}><Sparkles size={15} /> Synthétiser la sélection <ArrowRight size={15} /></button><button className="selection-clear" onClick={() => setSelected([])} aria-label="Vider la sélection"><X size={16} /></button></div>}

      {(summary || summaryLoading || summaryError) && <div className="modal-backdrop" onClick={() => { setSummary(null); setSummaryError(''); }}><section className="summary-modal" onClick={(event) => event.stopPropagation()}><button className="modal-close" onClick={() => { setSummary(null); setSummaryError(''); }} aria-label="Fermer"><X size={18} /></button><div className="modal-kicker"><span className="modal-spark"><Sparkles size={14} /></span> SYNTHÈSE DOCUMENTAIRE</div><h2>{summaryTitle}</h2><div className="summary-baseline"><span className="baseline-dot" /> Résumé extractif · basé sur le résumé bibliographique</div>{summaryLoading ? <div className="summary-loading"><LoaderCircle className="spin" size={23} /><span>Analyse des résumés disponibles…</span></div> : summaryError ? <div className="error-banner modal-error"><span>!</span>{summaryError}</div> : summary && <><div className="summary-copy">{summary.text.split('\n\n').map((paragraph, index) => <p key={index}>{paragraph}</p>)}</div><div className="summary-note"><span className="note-symbol">i</span><span>{summary.basis}</span></div><div className="summary-references"><div className="section-kicker">SOURCES UTILISÉES</div>{summary.references.map((reference, index) => <a key={`${reference.doi}-${index}`} href={reference.url || reference.doi || '#'} target="_blank" rel="noreferrer"><span className="reference-number">{reference.index || index + 1}</span><span>{reference.title || 'Publication scientifique'}</span><ExternalLink size={13} /></a>)}</div><div className="modal-footer"><span><CheckCircle2 size={14} /> Les références restent consultables</span><button className="primary-button small" onClick={() => { setSummary(null); setSummaryError(''); }}>Terminé <Check size={15} /></button></div></>}</section></div>}
      {toast && <div className="toast-message"><CheckCircle2 size={15} />{toast}</div>}
    </div>
  );
}
