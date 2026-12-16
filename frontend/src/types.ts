export type Article = {
  id: string;
  doi: string;
  title: string;
  authors: string[];
  year: number | null;
  abstract: string;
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
