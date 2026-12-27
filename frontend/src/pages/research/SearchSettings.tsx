import { Link } from '@umijs/max';
import { Button, Flex, Modal, Skeleton, Tag, Typography } from 'antd';
import type { Account } from '@/services/socialhub/accounts';
import type {
  SearchSource,
  SourceConfiguration,
} from '@/services/socialhub/researchSearch';
import { useIsAdmin } from '@/utils/accountRequest';

export const SEARCH_SOURCES: SearchSource[] = [
  'web_search',
  'instagram_hashtag',
];
export const SOURCE_LABELS: Record<SearchSource, string> = {
  web_search: 'Web',
  instagram_hashtag: 'Instagram',
};

export const SOURCE_REASONS: Record<string, string> = {
  feature_disabled: 'Instagram research is disabled on this server.',
  provider_not_configured: 'The provider needs server setup.',
  not_connected:
    'Connect a professional Instagram account in account settings.',
  permission_missing:
    'Instagram hashtag access is missing. Check the Meta connection permissions.',
  token_invalid: 'The Instagram connection expired. Reconnect the account.',
  hashtag_limit_reached:
    'The connected account has reached its weekly Instagram hashtag limit.',
  not_found: 'Instagram could not find this hashtag.',
  rate_limited: 'The provider limited requests. Try again later.',
  provider_error: 'The provider could not complete the search.',
  refused: 'The web search provider declined this query.',
};

export function SourceTags({
  configuration,
}: {
  configuration?: SourceConfiguration;
}) {
  if (!configuration) return null;
  return SEARCH_SOURCES.map((source) => (
    <Tag
      key={source}
      color={configuration[source].available ? 'success' : 'default'}
    >
      {SOURCE_LABELS[source]}
      {configuration[source].available ? '' : ' unavailable'}
    </Tag>
  ));
}

export default function SearchSettings({
  account,
  configuration,
  open,
  onClose,
}: {
  account: Account;
  configuration?: SourceConfiguration;
  open: boolean;
  onClose: () => void;
}) {
  const admin = useIsAdmin();
  return (
    <Modal title="Search sources" open={open} onCancel={onClose} footer={null}>
      {!configuration ? (
        <Skeleton active paragraph={{ rows: 2 }} />
      ) : (
        <Flex vertical gap="large">
          {SEARCH_SOURCES.map((source) => {
            const { available, reason } = configuration[source];
            const web = source === 'web_search';
            const href = web
              ? '/settings/system'
              : `/settings/accounts/${account.id}?tab=connection`;
            return (
              <Flex key={source} vertical gap="small" align="start">
                <Flex gap="small" align="center">
                  <Typography.Text strong>
                    {SOURCE_LABELS[source]}
                  </Typography.Text>
                  <Tag color={available ? 'success' : 'default'}>
                    {available ? 'Ready' : 'Unavailable'}
                  </Tag>
                </Flex>
                <Typography.Text type="secondary">
                  {available
                    ? web
                      ? 'Find cited articles and pages related to your topic.'
                      : 'Find public posts for a hashtag through Meta.'
                    : (SOURCE_REASONS[reason ?? ''] ??
                      'This source is unavailable.')}
                </Typography.Text>
                {admin && (
                  <Link to={href}>
                    <Button size="small">
                      {web ? 'System settings' : 'Instagram connection'}
                    </Button>
                  </Link>
                )}
              </Flex>
            );
          })}
        </Flex>
      )}
    </Modal>
  );
}
