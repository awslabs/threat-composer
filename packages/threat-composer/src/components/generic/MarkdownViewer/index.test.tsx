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
import { render, cleanup } from '@testing-library/react';
import MarkdownViewer from '.';
import { DataExchangeFormat } from '../../../customTypes';
import convertToMarkdown from '../../../utils/convertToMarkdown';

const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
const SVG = 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciLz4=';

const imgSrc = (markdown: string, allowHtml = false) => {
  const { container } = render(<MarkdownViewer allowHtml={allowHtml}>{markdown}</MarkdownViewer>);
  return container.querySelector('img')?.getAttribute('src');
};

const linkHref = (markdown: string) => {
  const { container } = render(<MarkdownViewer>{markdown}</MarkdownViewer>);
  return container.querySelector('a')?.getAttribute('href');
};

describe('MarkdownViewer', () => {
  afterEach(cleanup);

  it.each([
    ['PNG', PNG],
    ['SVG', SVG],
  ])('keeps a base64 %s image in markdown', (_, src) => {
    expect(imgSrc(`![Architecture Diagram](${src})`)).toBe(src);
  });

  it('keeps a base64 image in an HTML img tag when HTML is allowed', () => {
    expect(imgSrc(`<img src="${PNG}" alt="Diagram" />`, true)).toBe(PNG);
  });

  it('keeps an https image', () => {
    expect(imgSrc('![Diagram](https://example.com/diagram.png)')).toBe('https://example.com/diagram.png');
  });

  it('drops a data URL that is not an image', () => {
    expect(imgSrc('![x](data:text/html;base64,PHNjcmlwdD4=)')).toBeFalsy();
  });

  it.each([
    ['a javascript URL', 'javascript:alert(1)'],
    ['a data image URL', PNG],
  ])('drops %s in a link', (_, href) => {
    expect(linkHref(`[click](${href})`)).toBeFalsy();
  });
});

/**
 * Invariant "No HTML": no user-supplied string is rendered as HTML.
 *
 * With `allowHtml`, raw HTML is rendered against an allowlist. The report uses
 * this for the anchors and line breaks it writes itself.
 */
describe('No HTML: allowed HTML is rendered against an allowlist', () => {
  afterEach(() => {
    cleanup();
    document.head.querySelectorAll('meta, base').forEach(el => el.remove());
  });

  const renderHtml = (html: string) => render(<MarkdownViewer allowHtml>{html}</MarkdownViewer>);

  it.each([
    ['meta', '<meta name="description" content="text">'],
    ['base', '<base href="https://example.com/">'],
    ['form', '<form action="https://example.com"><input name="q"></form>'],
    ['iframe', '<iframe src="https://example.com"></iframe>'],
    ['script', '<script>window.x = 1</script>'],
    // Emotion adds its own style elements, marked with data-emotion.
    ['style:not([data-emotion])', '<style>body { display: none }</style>'],
    ['object', '<object data="https://example.com"></object>'],
    ['u', '<u>text</u>'],
  ])('drops %s', (selector, html) => {
    renderHtml(`before ${html} after`);
    expect(document.querySelector(selector)).toBeNull();
  });

  it('keeps the text of an element it drops', () => {
    const { container } = renderHtml('before <u>text</u> after');
    expect(container.textContent).toContain('before text after');
  });

  it('drops event handler and style attributes', () => {
    const { container } = renderHtml('<b onclick="x()" style="position:fixed">text</b>');
    expect(container.querySelector('b')?.textContent).toBe('text');
    expect(container.querySelector('[onclick]')).toBeNull();
    expect(container.querySelector('[style]')).toBeNull();
  });

  it('prefixes an id so it cannot match one the page uses', () => {
    const { container } = renderHtml('<b id="root">text</b>');
    expect(container.querySelector('#root')).toBeNull();
  });

  it('keeps a name on a link only for the anchors the report writes', () => {
    const { container } = renderHtml('<a name="T-0001"></a><a name="location">x</a>');
    expect(container.querySelector('a[name="T-0001"]')).not.toBeNull();
    expect(container.querySelector('[name="location"]')).toBeNull();
  });

  it('keeps an https image and drops its event handler', () => {
    const { container } = renderHtml('<img src="https://example.com/x.png" alt="Diagram" onerror="x()">');
    const img = container.querySelector('img');
    expect(img?.getAttribute('src')).toBe('https://example.com/x.png');
    expect(img?.hasAttribute('onerror')).toBe(false);
  });

  it('keeps a base64 image', () => {
    const { container } = renderHtml(`<img src="${PNG}" alt="Diagram">`);
    expect(container.querySelector('img')?.getAttribute('src')).toBe(PNG);
  });

  it('drops the source of an image that is a data URL but not an image', () => {
    const { container } = renderHtml('<img src="data:text/html;base64,PHNjcmlwdD4=" alt="Diagram">');
    expect(container.querySelector('img')?.getAttribute('src')).toBeFalsy();
  });

  it('keeps line breaks and tables', () => {
    const { container } = renderHtml('| A | B |\n| --- | --- |\n| one<br/>two | three |');
    expect(container.querySelector('table')).not.toBeNull();
    expect(container.querySelector('br')).not.toBeNull();
  });
});

describe('MarkdownViewer renders the report', () => {
  afterEach(cleanup);

  const data = {
    schema: 1,
    threats: [{
      id: 'aaaaaaaa-0001-4001-8001-000000000001',
      numericId: 1,
      statement: 'A threat',
      metadata: [{ key: 'Comments', value: 'A **reviewed** threat' }],
    }],
    mitigations: [{
      id: 'bbbbbbbb-0001-4001-8001-000000000001',
      numericId: 1,
      content: 'A mitigation',
    }],
    assumptions: [{
      id: 'cccccccc-0001-4001-8001-000000000001',
      numericId: 1,
      content: 'An assumption',
    }],
    mitigationLinks: [{
      mitigationId: 'bbbbbbbb-0001-4001-8001-000000000001',
      linkedId: 'aaaaaaaa-0001-4001-8001-000000000001',
    }],
  } as DataExchangeFormat;

  it('keeps the anchors, in-page links, tables and formatting the report writes', async () => {
    const markdown = await convertToMarkdown(data);
    const { container } = render(<MarkdownViewer allowHtml>{markdown}</MarkdownViewer>);

    expect(container.querySelector('a[name="T-0001"]')).not.toBeNull();
    expect(container.querySelector('a[name="M-0001"]')).not.toBeNull();
    expect(container.querySelector('a[name="A-0001"]')).not.toBeNull();
    expect(container.querySelector('a[href="#M-0001"]')).not.toBeNull();
    expect(container.querySelectorAll('table').length).toBeGreaterThan(0);
    const bold = [...container.querySelectorAll('strong')].map(el => el.textContent);
    expect(bold).toContain('reviewed');
  });
});
