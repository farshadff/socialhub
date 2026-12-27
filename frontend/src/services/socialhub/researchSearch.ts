import { withAccount } from '@/utils/accountRequest';
import { api } from './http';
import type { Job, JobStarted } from './jobs';
import type {
  Format,
  RunStatus,
  SignalMetrics,
  SourceResult,
} from './research';

export type SearchSource = 'web_search' | 'instagram_hashtag';
export type SourceConfiguration = Record<
  SearchSource,
  { available: boolean; reason: string | null }
>;

export type SearchResult = {
  kind: SearchSource;
  title: string;
  url: string;
  excerpt: string;
  author: string;
  published_at: string | null;
  metrics: SignalMetrics;
};

export type Scenario = { title: string; format: Format; direction: string };
export type ContentDraft = {
  script: string;
  caption: string;
  hashtags: string[];
  scenario_title: string;
};

export type TopicSearch = {
  id: number;
  query: string;
  hashtag: string;
  status: RunStatus;
  job: Job | null;
  results: SearchResult[];
  by_source: Partial<Record<SearchSource, SourceResult>>;
  scenario_job: Job | null;
  content_job: Job | null;
  scenarios: (Job & { result: { scenarios: Scenario[] } }) | null;
  content:
    | (Job & { result: ContentDraft & { scenario_job_id: string } })
    | null;
};

const base = '/research/search/';

export const getSearchSources = (account: number) =>
  api.get<SourceConfiguration>(`${base}sources/`, withAccount({ account }));

export const getLatestSearch = async (account: number) =>
  (
    await api.get<{ search: TopicSearch | null }>(
      base,
      withAccount({ account }),
    )
  ).search;

export const searchTopic = (account: number, query: string) =>
  api.post<JobStarted>(base, withAccount({ account, query }));

export const generateScenarios = (account: number, id: number, brief: string) =>
  api.post<JobStarted>(
    `${base}${id}/scenarios/`,
    withAccount({ account, brief }),
  );

export const generateContentDraft = (
  account: number,
  id: number,
  body: { scenario_job_id: string; scenario: Scenario; notes: string },
) =>
  api.post<JobStarted>(
    `${base}${id}/content/`,
    withAccount({ account, ...body }),
  );
