export type Article = {
  id: string;
  doi: string;
  title: string;
  authors: string[];
  year: number | null;
  abstract: string | null;
  source: string;
  provider: string;
  url: string;
  pdf_url?: string | null;
  is_open_access: boolean;
  cited_by_count?: number;
  type?: string;
  language?: "en" | "fr";
};

export type SearchResponse = {
  query: string;
  domain: string;
  source: string;
  total: number;
  results: Article[];
};

export type SummaryResponse = {
  mode: string;
  lang?: "en" | "fr";
  basis: string;
  text: string;
  references: Array<{ index?: number; title?: string; url?: string; doi?: string }>;
};

export type TranslateResponse = {
  source: "en" | "fr";
  target: "en" | "fr";
  texts: string[];
};

export type OutlookResponse = {
  query: string;
  lang?: "en" | "fr";
  basis: string;
  summary: string;
  recent_articles: number;
  directions: Array<{
    title: string;
    keywords: string;
    description: string;
    evidence: Array<{ title: string; year: number | null; url: string }>;
  }>;
  warning: string;
};
