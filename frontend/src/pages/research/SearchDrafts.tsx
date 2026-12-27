import { BulbOutlined, EditOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { useMutation } from '@tanstack/react-query';
import { Button, Flex, Form, Input, Segmented, Select, Typography } from 'antd';
import { useState } from 'react';
import ContentText from '@/components/ContentText';
import JobProgress from '@/components/JobProgress';
import type { Account } from '@/services/socialhub/accounts';
import { isActive, type Job } from '@/services/socialhub/jobs';
import {
  type ContentDraft,
  generateContentDraft,
  generateScenarios,
  type Scenario,
  type TopicSearch,
} from '@/services/socialhub/researchSearch';
import { FORMAT_LABEL } from './constants';

function DraftProgress({ job, title }: { job: Job | null; title: string }) {
  return job && job.status !== 'succeeded' ? (
    <JobProgress job={job} title={title} />
  ) : null;
}

function DraftOutput({ draft }: { draft: ContentDraft }) {
  const caption = [draft.caption, draft.hashtags.join(' ')]
    .filter(Boolean)
    .join('\n\n');
  return (
    <ProCard
      title={
        <span>
          Content draft for <ContentText>{draft.scenario_title}</ContentText>
        </span>
      }
    >
      <Typography.Title level={5}>Script and on-screen copy</Typography.Title>
      <Typography.Paragraph
        copyable={{ text: draft.script }}
        style={{ whiteSpace: 'pre-wrap' }}
      >
        <ContentText>{draft.script}</ContentText>
      </Typography.Paragraph>
      <Typography.Title level={5}>Caption and hashtags</Typography.Title>
      <Typography.Paragraph
        copyable={{ text: caption }}
        style={{ whiteSpace: 'pre-wrap' }}
      >
        <ContentText>{caption}</ContentText>
      </Typography.Paragraph>
    </ProCard>
  );
}

function ScenarioEditor({
  account,
  search,
  draft,
  disabled,
  refresh,
}: {
  account: number;
  search: TopicSearch;
  draft: NonNullable<TopicSearch['scenarios']>;
  disabled: boolean;
  refresh: () => Promise<void>;
}) {
  const [form] = Form.useForm<Scenario & { notes: string }>();
  const [selected, setSelected] = useState(0);
  const [edits, setEdits] = useState<Record<number, Scenario>>({});
  const scenarios = draft.result.scenarios;
  const start = useMutation({
    mutationFn: ({ notes, ...scenario }: Scenario & { notes: string }) =>
      generateContentDraft(account, search.id, {
        scenario_job_id: draft.id,
        scenario,
        notes: notes ?? '',
      }),
    onSuccess: refresh,
  });
  const generating = start.isPending || isActive(search.content_job?.status);

  return (
    <ProCard title="Edit a scenario">
      <Flex vertical gap="middle">
        <Segmented
          aria-label="Scenario option"
          value={selected}
          options={scenarios.map((_, index) => ({
            value: index,
            label: `Option ${index + 1}`,
          }))}
          onChange={(index) => {
            setSelected(index);
            form.setFieldsValue(edits[index] ?? scenarios[index]);
          }}
        />
        <Form
          form={form}
          layout="vertical"
          initialValues={scenarios[0]}
          disabled={disabled || generating}
          onValuesChange={(_, { notes: _notes, ...scenario }) => {
            setEdits((previous) => ({ ...previous, [selected]: scenario }));
          }}
          onFinish={start.mutate}
        >
          <Flex gap="middle" wrap>
            <Form.Item
              name="title"
              label="Title"
              rules={[{ required: true, whitespace: true }]}
              style={{ flex: '2 1 220px' }}
            >
              <Input maxLength={120} dir="auto" />
            </Form.Item>
            <Form.Item
              name="format"
              label="Format"
              rules={[{ required: true }]}
              style={{ flex: '1 1 140px' }}
            >
              <Select
                options={Object.entries(FORMAT_LABEL).map(([value, label]) => ({
                  value,
                  label,
                }))}
              />
            </Form.Item>
          </Flex>
          <Form.Item
            name="direction"
            label="Scenario"
            rules={[{ required: true, whitespace: true }]}
          >
            <Input.TextArea
              autoSize={{ minRows: 4, maxRows: 9 }}
              maxLength={1200}
              dir="auto"
            />
          </Form.Item>
          <Form.Item name="notes" label="Additional notes (optional)">
            <Input.TextArea
              rows={2}
              maxLength={1200}
              placeholder="Add a product detail, a call to action, or a tone preference."
              dir="auto"
            />
          </Form.Item>
          <Button
            type="primary"
            htmlType="submit"
            icon={<EditOutlined />}
            loading={generating}
          >
            Generate content draft
          </Button>
        </Form>
        <DraftProgress job={search.content_job} title="Content generation" />
      </Flex>
    </ProCard>
  );
}

export default function SearchDrafts({
  account,
  search,
  refresh,
}: {
  account: Account;
  search: TopicSearch;
  refresh: () => Promise<void>;
}) {
  const [brief, setBrief] = useState('');
  const start = useMutation({
    mutationFn: () => generateScenarios(account.id, search.id, brief.trim()),
    onSuccess: refresh,
  });
  const scenario = search.scenarios;
  const content = search.content?.result;
  const generating = start.isPending || isActive(search.scenario_job?.status);
  const readOnly = account.status === 'archived';

  return (
    <>
      <ProCard title="Develop scenarios">
        <Form
          layout="vertical"
          onFinish={() => start.mutate()}
          disabled={
            readOnly || generating || isActive(search.content_job?.status)
          }
        >
          <Form.Item
            label="Creative brief (optional)"
            htmlFor="research-creative-brief"
          >
            <Input.TextArea
              id="research-creative-brief"
              value={brief}
              onChange={(event) => setBrief(event.target.value)}
              placeholder="What should the post achieve? Add an audience, angle, or constraint."
              maxLength={1500}
              rows={2}
              dir="auto"
            />
          </Form.Item>
          <Button
            type={scenario ? 'default' : 'primary'}
            htmlType="submit"
            loading={generating}
            icon={<BulbOutlined />}
          >
            {scenario ? 'Generate new scenarios' : 'Generate scenarios'}
          </Button>
        </Form>
        {search.scenario_job && search.scenario_job.status !== 'succeeded' ? (
          <div style={{ marginTop: 16 }}>
            <DraftProgress
              job={search.scenario_job}
              title="Scenario generation"
            />
          </div>
        ) : null}
      </ProCard>
      {scenario ? (
        <ScenarioEditor
          key={scenario.id}
          account={account.id}
          search={search}
          draft={scenario}
          refresh={refresh}
          disabled={readOnly || generating}
        />
      ) : null}
      {content && content.scenario_job_id === scenario?.id ? (
        <DraftOutput draft={content} />
      ) : null}
    </>
  );
}
