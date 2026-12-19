import { describe, expect, it } from 'vitest';
import { parseArtifactSegments } from '../utils/artifactParser';

describe('parseArtifactSegments', () => {
  it('returns single markdown segment when no artifact fences are present', () => {
    const md = '# Hello\n\nHere is a regular code block:\n```ts\nconst x = 1;\n```';
    const result = parseArtifactSegments(md);
    expect(result).toEqual([{ type: 'markdown', content: md }]);
  });

  it('parses mixed markdown, artifact-html, and artifact-svg with JSON metadata comments', () => {
    const input = [
      '下面为你生成一个房贷计算器和一张 SVG 图表：',
      '',
      '```artifact-html',
      '<!-- {"title": "房贷计算器", "type": "html"} -->',
      '<div id="calc"><input id="amount" value="100" /></div>',
      '```',
      '',
      '接着是一个 SVG 架构图：',
      '',
      '```artifact-svg',
      '<!-- {"title": "系统架构图", "type": "svg"} -->',
      '<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" /></svg>',
      '```',
      '',
      '以上组件均支持交互。',
    ].join('\n');

    const segments = parseArtifactSegments(input);
    expect(segments).toHaveLength(5);

    expect(segments[0]).toEqual({
      type: 'markdown',
      content: '下面为你生成一个房贷计算器和一张 SVG 图表：\n',
    });

    expect(segments[1]).toEqual({
      type: 'artifact',
      index: 0,
      lang: 'artifact-html',
      title: '房贷计算器',
      code: '<div id="calc"><input id="amount" value="100" /></div>',
      isStreaming: false,
    });

    expect(segments[2]).toEqual({
      type: 'markdown',
      content: '\n接着是一个 SVG 架构图：\n',
    });

    expect(segments[3]).toEqual({
      type: 'artifact',
      index: 1,
      lang: 'artifact-svg',
      title: '系统架构图',
      code: '<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" /></svg>',
      isStreaming: false,
    });

    expect(segments[4]).toEqual({
      type: 'markdown',
      content: '\n以上组件均支持交互。',
    });
  });

  it('handles unclosed streaming artifact fences gracefully', () => {
    const partial = [
      '正在构建交互组件：',
      '```artifact-html',
      '<!-- {"title": "复利计算器", "type": "html"} -->',
      '<div><p>loading...',
    ].join('\n');

    const segments = parseArtifactSegments(partial);
    expect(segments).toHaveLength(2);
    expect(segments[0]).toEqual({
      type: 'markdown',
      content: '正在构建交互组件：',
    });
    expect(segments[1]).toEqual({
      type: 'artifact',
      index: 0,
      lang: 'artifact-html',
      title: '复利计算器',
      code: '<div><p>loading...',
      isStreaming: true,
    });
  });

  it('falls back to default title when metadata comment is absent or malformed', () => {
    const input = [
      '```artifact-html',
      '<!-- {invalid-json} -->',
      '<p>Hello</p>',
      '```',
      '```artifact-svg',
      '<svg></svg>',
      '```',
    ].join('\n');

    const segments = parseArtifactSegments(input);
    expect(segments).toHaveLength(2);
    expect(segments[0]).toMatchObject({
      type: 'artifact',
      index: 0,
      lang: 'artifact-html',
      title: '交互组件 1',
      code: '<p>Hello</p>',
      isStreaming: false,
    });
    expect(segments[1]).toMatchObject({
      type: 'artifact',
      index: 1,
      lang: 'artifact-svg',
      title: 'SVG 图形 2',
      code: '<svg></svg>',
      isStreaming: false,
    });
  });
});
