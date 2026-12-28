import { Space, Typography } from 'antd';
import React from 'react';
import ContentText from '@/components/ContentText';
import type {
  SourceKind,
  TopicResearchSource,
} from '@/services/socialhub/research';
import { KindTag } from './shared';

const VALUE_LABEL: Record<SourceKind, string> = {
  web_search: 'Keyword',
  rss: 'Feed',
  instagram_hashtag: 'Hashtag',
  instagram_account: 'Account',
};

export const sourceDisplayValue = (source: TopicResearchSource) => {
  if (source.kind === 'instagram_hashtag') return `#${source.value.replace(/^#/, '')}`;
  if (source.kind === 'instagram_account') return `@${source.value.replace(/^@/, '')}`;
  return source.value;
};

const SourceProvenance: React.FC<{
  source: TopicResearchSource;
  showKindTag?: boolean;
}> = ({ source, showKindTag = true }) => {
  const value = sourceDisplayValue(source);
  const label = source.label.trim();
  const labelMatchesValue =
    label.toLocaleLowerCase() === value.toLocaleLowerCase();

  return (
    <Space orientation="vertical" size={0} style={{ alignItems: 'flex-start' }}>
      <Space size={4} wrap>
        {showKindTag ? <KindTag kind={source.kind} /> : null}
        {!labelMatchesValue && label ? (
          <Typography.Text strong>
            Source: <ContentText>{label}</ContentText>
          </Typography.Text>
        ) : null}
      </Space>
      <Typography.Text type="secondary">
        {VALUE_LABEL[source.kind]}: <ContentText>{value}</ContentText>
      </Typography.Text>
    </Space>
  );
};

export default SourceProvenance;
