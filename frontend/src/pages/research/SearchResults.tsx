import { ExportOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { Alert, Empty, Flex, Tabs, Typography } from 'antd';
import ContentText from '@/components/ContentText';
import DateTime from '@/components/DateTime';
import type {
  SearchResult,
  TopicSearch,
} from '@/services/socialhub/researchSearch';
import {
  SEARCH_SOURCES,
  SOURCE_LABELS,
  SOURCE_REASONS,
} from './SearchSettings';

function ResultCard({ result }: { result: SearchResult }) {
  const { likes, comments } = result.metrics;
  return (
    <article>
      <ProCard variant="outlined" size="small">
        <Flex vertical gap="small">
          <Typography.Text strong>
            <ContentText>{result.title}</ContentText>
          </Typography.Text>
          <Flex gap="small" wrap>
            {result.author ? (
              <Typography.Text type="secondary">
                <ContentText>{result.author}</ContentText>
              </Typography.Text>
            ) : null}
            {result.published_at ? (
              <DateTime value={result.published_at} />
            ) : null}
            {likes !== undefined ? (
              <Typography.Text type="secondary">
                {likes.toLocaleString()} likes
              </Typography.Text>
            ) : null}
            {comments !== undefined ? (
              <Typography.Text type="secondary">
                {comments.toLocaleString()} comments
              </Typography.Text>
            ) : null}
          </Flex>
          {result.excerpt && result.excerpt !== result.title ? (
            <ContentText>{result.excerpt}</ContentText>
          ) : null}
          {result.url ? (
            <Typography.Link
              href={result.url}
              target="_blank"
              rel="noopener noreferrer"
            >
              Open source <ExportOutlined />
            </Typography.Link>
          ) : null}
        </Flex>
      </ProCard>
    </article>
  );
}

export default function SearchResults({ search }: { search: TopicSearch }) {
  const items = SEARCH_SOURCES.map((source) => {
    const results = search.results.filter((result) => result.kind === source);
    const errorCode =
      search.by_source[source]?.status?.match(/^error:(.*)$/)?.[1];
    const hashtag = source === 'instagram_hashtag';
    return {
      key: source,
      label: `${SOURCE_LABELS[source]} (${results.length})`,
      children: (
        <Flex vertical gap="small">
          {hashtag && search.hashtag ? (
            <Typography.Text type="secondary">
              #{search.hashtag}
            </Typography.Text>
          ) : null}
          {errorCode ? (
            <Alert
              type="warning"
              showIcon
              title={
                SOURCE_REASONS[errorCode] ??
                'This source could not complete the search.'
              }
            />
          ) : null}
          {results.map((result) => (
            <ResultCard key={result.url || result.title} result={result} />
          ))}
          {!results.length && !errorCode ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                hashtag && !search.hashtag
                  ? 'Enter an Instagram hashtag with up to 30 letters, numbers, or underscores.'
                  : 'No recent matches found.'
              }
            />
          ) : null}
        </Flex>
      ),
    };
  });

  return (
    <ProCard
      title={
        <span>
          Search results for <ContentText>{search.query}</ContentText>
        </span>
      }
    >
      <Tabs
        defaultActiveKey={search.results[0]?.kind ?? 'web_search'}
        items={items}
      />
    </ProCard>
  );
}
