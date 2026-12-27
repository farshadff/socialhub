import { SearchOutlined, SettingOutlined } from '@ant-design/icons';
import { PageContainer, ProCard } from '@ant-design/pro-components';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Flex, Form, Input, Skeleton, Typography } from 'antd';
import { useState } from 'react';
import JobProgress from '@/components/JobProgress';
import PageError from '@/components/PageError';
import type { Account } from '@/services/socialhub/accounts';
import { isApiError } from '@/services/socialhub/http';
import { isActive } from '@/services/socialhub/jobs';
import {
  getLatestSearch,
  getSearchSources,
  searchTopic,
} from '@/services/socialhub/researchSearch';
import { accountQueryKey } from '@/utils/accountRequest';
import { applyFieldErrors } from '@/utils/applyFieldErrors';
import { jobErrorText, notifyError } from '@/utils/errorText';
import SearchDrafts from './SearchDrafts';
import SearchResults from './SearchResults';
import SearchSettings, {
  SEARCH_SOURCES,
  SOURCE_LABELS,
  SourceTags,
} from './SearchSettings';

export default function TopicSearchWorkspace({
  account,
}: {
  account: Account;
}) {
  const [form] = Form.useForm<{ query: string }>();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const client = useQueryClient();
  const latestKey = accountQueryKey(account.id, 'topic-search');
  const latest = useQuery({
    queryKey: latestKey,
    queryFn: () => getLatestSearch(account.id),
    refetchInterval: ({ state: { data } }) =>
      data?.status === 'running' ||
      isActive(data?.scenario_job?.status) ||
      isActive(data?.content_job?.status)
        ? 2000
        : false,
  });
  const sources = useQuery({
    queryKey: accountQueryKey(account.id, 'topic-search-sources'),
    queryFn: () => getSearchSources(account.id),
  });
  const refresh = () => client.invalidateQueries({ queryKey: latestKey });
  const start = useMutation({
    mutationFn: (query: string) => searchTopic(account.id, query),
    onSuccess: refresh,
    onError: (error) => {
      if (isApiError(error) && error.code === 'validation_error') {
        const unmatched = applyFieldErrors(form, error);
        if (!unmatched.length) return;
      }
      if (isApiError(error) && error.code === 'job_in_progress') void refresh();
      notifyError(error);
    },
  });

  const search = latest.data;
  const readOnly = account.status === 'archived';
  const searching = search?.status === 'running' || start.isPending;
  const drafting =
    isActive(search?.scenario_job?.status) ||
    isActive(search?.content_job?.status);
  const hasSources =
    !!sources.data &&
    Object.values(sources.data).some(({ available }) => available);
  const activeSources = SEARCH_SOURCES.filter(
    (source) => sources.data?.[source].available,
  ).map((source) => SOURCE_LABELS[source]);

  return (
    <PageContainer
      title="Research"
      extra={[
        <Button
          key="settings"
          icon={<SettingOutlined />}
          onClick={() => setSettingsOpen(true)}
        >
          Source settings
        </Button>,
      ]}
    >
      <Flex vertical gap="middle">
        <ProCard title="Find trends">
          <Form
            form={form}
            layout="vertical"
            onFinish={({ query }) => start.mutate(query.trim())}
          >
            <Flex gap="small" align="end" wrap>
              <Form.Item
                name="query"
                label="Topic or hashtag"
                rules={[
                  {
                    required: true,
                    whitespace: true,
                    message: 'Enter a topic or hashtag.',
                  },
                ]}
                style={{ flex: '1 1 260px', marginBottom: 0 }}
              >
                <Input
                  size="large"
                  maxLength={200}
                  dir="auto"
                  placeholder="e.g. #streetfood or summer recipes"
                  disabled={readOnly || searching}
                />
              </Form.Item>
              <Button
                size="large"
                type="primary"
                htmlType="submit"
                icon={<SearchOutlined />}
                loading={searching}
                disabled={
                  readOnly || drafting || !hasSources || latest.isPending
                }
              >
                Search trends
              </Button>
            </Flex>
          </Form>
          <Flex gap="small" align="center" wrap style={{ marginTop: 12 }}>
            <SourceTags configuration={sources.data} />
            {activeSources?.length ? (
              <Typography.Text type="secondary">
                Searching {activeSources.join(' and ')} for recent posts and
                articles.
              </Typography.Text>
            ) : null}
          </Flex>
          {sources.isError ? (
            <PageError
              error={sources.error}
              onRetry={() => sources.refetch()}
            />
          ) : null}
          {sources.isSuccess && !hasSources ? (
            <Alert
              style={{ marginTop: 12 }}
              type="warning"
              showIcon
              title="Set up a search source to continue."
            />
          ) : null}
        </ProCard>

        {latest.isError ? (
          <PageError error={latest.error} onRetry={() => latest.refetch()} />
        ) : null}
        {latest.isPending ? (
          <ProCard>
            <Skeleton active paragraph={{ rows: 3 }} />
          </ProCard>
        ) : null}
        {search && search.status !== 'completed' && search.job ? (
          <JobProgress
            job={search.job}
            title={<span dir="auto">{search.query}</span>}
            failureText={(job) =>
              job.error_code === 'all_sources_failed'
                ? 'The search sources could not return results.'
                : jobErrorText(job)
            }
          />
        ) : null}
        {search &&
        search.status !== 'running' &&
        (search.results.length > 0 ||
          Object.keys(search.by_source).length > 0) ? (
          <SearchResults key={`results-${search.id}`} search={search} />
        ) : null}
        {search?.status === 'completed' && search.results.length > 0 ? (
          <SearchDrafts
            key={`drafts-${search.id}`}
            account={account}
            search={search}
            refresh={refresh}
          />
        ) : null}
      </Flex>
      <SearchSettings
        account={account}
        configuration={sources.data}
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
      />
    </PageContainer>
  );
}
