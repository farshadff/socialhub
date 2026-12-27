import { ProCard } from '@ant-design/pro-components';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Alert, Button, Flex, Skeleton, Tag, Typography } from 'antd';
import PageError from '@/components/PageError';
import { SOURCE_REASONS } from '@/pages/research/SearchSettings';
import {
  type Account,
  connectInstagram,
  getAccountConnection,
} from '@/services/socialhub/accounts';
import { getSearchSources } from '@/services/socialhub/researchSearch';
import { accountQueryKey, useIsAdmin } from '@/utils/accountRequest';

const CONNECT_ERRORS: Record<string, string> = {
  oauth_denied: 'The Meta sign-in was cancelled.',
  oauth_state_invalid:
    'The sign-in session expired. Start it again from this page.',
  oauth_exchange_failed:
    'Meta sign-in could not be completed. Try connecting again.',
  account_mismatch:
    'Select the professional Instagram account that matches this account’s handle.',
  not_professional:
    'Meta hashtag search requires an Instagram professional account.',
  permission_missing:
    'Meta did not grant the required permission. Review the options when you reconnect.',
};

export default function ConnectionTab({
  account,
  outcome,
  code,
}: {
  account: Account;
  outcome: string | null;
  code: string | null;
}) {
  const admin = useIsAdmin();
  const connection = useQuery({
    queryKey: accountQueryKey(account.id, 'account-connection'),
    queryFn: () => getAccountConnection(account.id),
  });
  const source = useQuery({
    queryKey: accountQueryKey(account.id, 'topic-search-sources'),
    queryFn: () => getSearchSources(account.id),
  });
  const connect = useMutation({
    mutationFn: () => connectInstagram(account.id),
    onSuccess: ({ authorize_url }) => window.location.assign(authorize_url),
  });

  const instagram = source.data?.instagram_hashtag;
  const linked =
    connection.data?.provider === 'graph_api' && connection.data.username;
  const canConnect =
    admin &&
    account.status !== 'archived' &&
    connection.data?.allowed_providers.includes('graph_api') &&
    instagram &&
    !['feature_disabled', 'provider_not_configured'].includes(
      instagram.reason ?? '',
    );

  return (
    <ProCard title="Instagram hashtag search">
      {connection.isError ? (
        <PageError
          error={connection.error}
          onRetry={() => connection.refetch()}
        />
      ) : null}
      {source.isError ? (
        <PageError error={source.error} onRetry={() => source.refetch()} />
      ) : null}
      {connection.isPending || source.isPending ? (
        <Skeleton active paragraph={{ rows: 2 }} />
      ) : null}
      {connection.data && instagram ? (
        <Flex vertical gap="middle" align="start">
          {outcome === 'success' ? (
            <Alert type="success" showIcon title="Instagram connected" />
          ) : null}
          {outcome === 'error' ? (
            <Alert
              type="error"
              showIcon
              title={
                CONNECT_ERRORS[code ?? ''] ?? 'Could not connect to Instagram.'
              }
            />
          ) : null}
          <Flex gap="small" align="center" wrap>
            <Tag color={instagram.available ? 'success' : 'default'}>
              {instagram.available
                ? 'Ready for research'
                : 'Research unavailable'}
            </Tag>
            {linked ? <Typography.Text>@{linked}</Typography.Text> : null}
          </Flex>
          <Typography.Text type="secondary">
            {instagram.available
              ? 'Research can find public posts tagged with the hashtags you search.'
              : (SOURCE_REASONS[instagram.reason ?? ''] ??
                'Instagram search is unavailable.')}
          </Typography.Text>
          {canConnect ? (
            <Button
              type="primary"
              loading={connect.isPending}
              onClick={() => connect.mutate()}
            >
              {linked ? 'Reconnect with Meta' : 'Connect with Meta'}
            </Button>
          ) : null}
        </Flex>
      ) : null}
    </ProCard>
  );
}
