export type ArtifactLang = 'artifact-html' | 'artifact-svg';

export interface MarkdownSegment {
  type: 'markdown';
  content: string;
}

export interface ArtifactSegment {
  type: 'artifact';
  index: number;
  lang: ArtifactLang;
  title: string;
  code: string;
  isStreaming: boolean;
}

export type ContentSegment = MarkdownSegment | ArtifactSegment;

const ARTIFACT_OPEN_RE = /^ {0,3}```(artifact-(?:html|svg))[ \t]*$/i;
const REGULAR_FENCE_OPEN_RE = /^ {0,3}(`{3,}|~{3,})/;
const FENCE_CLOSE_RE = /^ {0,3}```[ \t]*$/;
const META_COMMENT_RE = /^[ \t]*<!--[ \t]*(\{[^\n]*\})[ \t]*-->(?:\r?\n)?/;

function extractArtifactMeta(
  rawCode: string,
  defaultLang: ArtifactLang,
  index: number,
): { lang: ArtifactLang; title: string; code: string } {
  let lang: ArtifactLang = defaultLang;
  let title = defaultLang === 'artifact-svg' ? `SVG 图形 ${index + 1}` : `交互组件 ${index + 1}`;
  let code = rawCode;

  const metaMatch = META_COMMENT_RE.exec(rawCode);
  if (metaMatch?.[1]) {
    try {
      const parsed = JSON.parse(metaMatch[1]) as { title?: unknown; type?: unknown };
      if (typeof parsed.title === 'string' && parsed.title.trim()) {
        title = parsed.title.trim();
      }
      if (parsed.type === 'svg') {
        lang = 'artifact-svg';
      } else if (parsed.type === 'html') {
        lang = 'artifact-html';
      }
    } catch {
      // Ignore malformed metadata JSON
    }
    code = rawCode.slice(metaMatch[0].length);
  }

  return { lang, title, code };
}

/**
 * Splits assistant Markdown content into ordered markdown and interactive artifact segments.
 * Handles both closed ```artifact-html / ```artifact-svg fences and still-streaming unclosed fences.
 */
export function parseArtifactSegments(content: string): ContentSegment[] {
  if (!content) {
    return [];
  }

  if (!/```artifact-(?:html|svg)/i.test(content)) {
    return [{ type: 'markdown', content }];
  }

  const normalized = content.replace(/\r\n/g, '\n');
  const lines = normalized.split('\n');

  const segments: ContentSegment[] = [];
  let mdLines: string[] = [];
  let inRegularFence: { char: string; length: number } | null = null;
  let inArtifact: { lang: ArtifactLang; lines: string[] } | null = null;
  let artifactIndex = 0;

  const flushMarkdown = () => {
    if (mdLines.length === 0) return;
    const text = mdLines.join('\n');
    mdLines = [];
    if (text.trim().length > 0) {
      segments.push({ type: 'markdown', content: text });
    }
  };

  for (const line of lines) {
    if (inArtifact) {
      if (FENCE_CLOSE_RE.test(line)) {
        const rawCode = inArtifact.lines.join('\n');
        const meta = extractArtifactMeta(rawCode, inArtifact.lang, artifactIndex);
        segments.push({
          type: 'artifact',
          index: artifactIndex,
          lang: meta.lang,
          title: meta.title,
          code: meta.code,
          isStreaming: false,
        });
        artifactIndex += 1;
        inArtifact = null;
      } else {
        inArtifact.lines.push(line);
      }
      continue;
    }

    if (inRegularFence) {
      mdLines.push(line);
      const closeRe = new RegExp(`^ {0,3}${inRegularFence.char}{${inRegularFence.length},}[ \\t]*$`);
      if (closeRe.test(line)) {
        inRegularFence = null;
      }
      continue;
    }

    const artifactOpen = ARTIFACT_OPEN_RE.exec(line);
    if (artifactOpen?.[1]) {
      flushMarkdown();
      inArtifact = {
        lang: artifactOpen[1].toLowerCase() as ArtifactLang,
        lines: [],
      };
      continue;
    }

    const regularFence = REGULAR_FENCE_OPEN_RE.exec(line);
    if (regularFence?.[1]) {
      inRegularFence = {
        char: regularFence[1][0],
        length: regularFence[1].length,
      };
    }

    mdLines.push(line);
  }

  if (inArtifact) {
    const rawCode = inArtifact.lines.join('\n');
    const meta = extractArtifactMeta(rawCode, inArtifact.lang, artifactIndex);
    segments.push({
      type: 'artifact',
      index: artifactIndex,
      lang: meta.lang,
      title: meta.title,
      code: meta.code,
      isStreaming: true,
    });
  } else {
    flushMarkdown();
  }

  return segments.length > 0 ? segments : [{ type: 'markdown', content }];
}
