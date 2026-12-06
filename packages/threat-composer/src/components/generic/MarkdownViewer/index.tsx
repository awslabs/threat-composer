/** *******************************************************************************************************************
  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.

  Licensed under the Apache License, Version 2.0 (the "License").
  You may not use this file except in compliance with the License.
  You may obtain a copy of the License at

      http://www.apache.org/licenses/LICENSE-2.0

  Unless required by applicable law or agreed to in writing, software
  distributed under the License is distributed on an "AS IS" BASIS,
  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
  See the License for the specific language governing permissions and
  limitations under the License.
 ******************************************************************************************************************** */
/** @jsxImportSource @emotion/react */
import Icon from '@cloudscape-design/components/icon';
import TextContent from '@cloudscape-design/components/text-content';
import * as awsui from '@cloudscape-design/design-tokens';
import { css } from '@emotion/react';
import { FC } from 'react';
import ReactMarkdown, { defaultUrlTransform, UrlTransform } from 'react-markdown';
import rehypeRaw from 'rehype-raw';
import rehypeSanitize, { defaultSchema, Options as SanitizeSchema } from 'rehype-sanitize';
import frontmatter from 'remark-frontmatter';
import gfm from 'remark-gfm';

const externalPattern = /^((https?):\/\/)/;

const dataImagePattern = /^data:image\/[a-z0-9.+-]+;base64,/i;

/**
 * The anchors convertToMarkdown writes for threats, assumptions and mitigations,
 * such as `<a name="T-0001">`.
 */
const reportAnchorPattern = /^[TAM]-[\w.+-]+$/;

/**
 * The elements and attributes raw HTML may contain when `allowHtml` is set.
 * Anything else is dropped, so text in a threat model cannot add other markup
 * to the page.
 *
 * Starts from the default schema, with two changes the report needs:
 * - `name` is kept on links only, and only for the report's own anchors. The
 *   in-page links point at them, so they are not prefixed.
 * - `data:` is allowed in `src`. `urlTransform` then narrows it to base64 images.
 */
const sanitizeSchema: SanitizeSchema = {
  ...defaultSchema,
  clobber: (defaultSchema.clobber || []).filter(name => name !== 'name'),
  attributes: {
    ...defaultSchema.attributes,
    '*': (defaultSchema.attributes?.['*'] || []).filter(attribute => attribute !== 'name'),
    'a': [...(defaultSchema.attributes?.a || []), ['name', reportAnchorPattern]],
  },
  protocols: {
    ...defaultSchema.protocols,
    src: [...(defaultSchema.protocols?.src || []), 'data'],
  },
};

/**
 * Keeps base64 images, which diagrams are stored as. Other URLs use the default filter.
 */
const urlTransform: UrlTransform = (url, key, node) => {
  if (key === 'src' && node.tagName === 'img' && dataImagePattern.test(url)) {
    return url;
  }
  return defaultUrlTransform(url);
};

export interface MarkdownViewerProps {
  children: string;
  allowHtml?: boolean;
}

const styles = css({
  '@media print': {
    color: 'black !important',
  },

  '& img': {
    maxWidth: '1024px',
    width: '100%',
  },

  '& h1': {
    marginTop: `${awsui.spaceScaledS} !important`,
    marginBottom: `${awsui.spaceScaledS} !important`,
  },

  '& h2': {
    marginTop: `${awsui.spaceScaledL} !important`,
    marginBottom: `${awsui.spaceScaledS} !important`,
  },

  '& h3': {
    marginTop: `${awsui.spaceScaledS} !important`,
    marginBottom: `${awsui.spaceScaledS} !important`,
  },

  '& h4': {
    marginTop: `${awsui.spaceScaledS} !important`,
    marginBottom: `${awsui.spaceScaledS} !important`,
  },

  '& table': {
    borderCollapse: 'collapse',
  },

  '& tr': {
    borderTop: `1px solid ${awsui.colorChartsLineGrid}`,
  },

  '& th': {
    padding: '6px 13px',
    border: `1px solid ${awsui.colorChartsLineGrid}`,
  },

  '& td': {
    padding: '6px 13px',
    border: `1px solid ${awsui.colorChartsLineGrid}`,
  },

  'table tr:nth-of-type(2n)': {
    background: awsui.colorBackgroundCellShaded,
  },
});

const components = {
  a: (props: any) => {
    if (props.href) {
      const isExternal = externalPattern.test(props.href);

      if (isExternal) {
        return <a href={props.href} target='_blank' rel="noreferrer noopener">{props.children}{' '}<Icon name="external"/></a>;
      }

      return <a href={props.href}>{props.children}</a>;
    }

    if (props.name) {
      // @ts-ignore
      return <a name={props.name}>{props.children}</a>;
    }

    return <>{props.children}</>;
  },
};

/**
 * MarkdownViewer renders content with Markdown format.
 */
const MarkdownViewer: FC<MarkdownViewerProps> = ({
  allowHtml = false,
  children,
  ...props
}) => {
  return (
    <div css={styles}>
      <TextContent {...props}>
        <ReactMarkdown
          remarkPlugins={[gfm, frontmatter]}
          rehypePlugins={allowHtml ? [rehypeRaw, [rehypeSanitize, sanitizeSchema]] : []}
          components={components}
          urlTransform={urlTransform}
          children={children}
        />
      </TextContent>
    </div>
  );
};

export default MarkdownViewer;
