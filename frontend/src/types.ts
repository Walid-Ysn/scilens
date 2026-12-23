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
  basis: string;
  text: string;
  references: Array<{ index?: number; title?: string; url?: string; doi?: string }>;
};

export type ForecastResponse = {
  query: string;
  model: string;
  basis: string;
  training: {
    query: string;
    source: string | null;
    year_min: number | null;
    year_max: number | null;
    observations: number | null;
    horizon: number;
  };
  forecast: Array<{ year: number; predicted_count: number }>;
  warning: string;
};
