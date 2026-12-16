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
import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import useImportExport from '.';

vi.mock('../../contexts', () => ({
  useWorkspacesContext: () => ({ currentWorkspace: null }),
}));
vi.mock('../../contexts/ApplicationContext/context', () => ({
  useApplicationInfoContext: () => ({ applicationInfo: {}, setApplicationInfo: vi.fn() }),
}));
vi.mock('../../contexts/ArchitectureContext/context', () => ({
  useArchitectureInfoContext: () => ({ architectureInfo: {}, setArchitectureInfo: vi.fn() }),
}));
vi.mock('../../contexts/AssumptionLinksContext/context', () => ({
  useAssumptionLinksContext: () => ({ assumptionLinkList: [], setAssumptionLinkList: vi.fn() }),
}));
vi.mock('../../contexts/AssumptionsContext/context', () => ({
  useAssumptionsContext: () => ({ assumptionList: [], setAssumptionList: vi.fn() }),
}));
vi.mock('../../contexts/BrainstormContext/context', () => ({
  useBrainstormContext: () => ({ brainstormData: {}, setBrainstormData: vi.fn() }),
}));
vi.mock('../../contexts/DataflowContext/context', () => ({
  useDataflowInfoContext: () => ({ dataflowInfo: {}, setDataflowInfo: vi.fn() }),
}));
vi.mock('../../contexts/GlobalSetupContext/context', () => ({
  useGlobalSetupContext: () => ({ composerMode: 'Full' }),
}));
vi.mock('../../contexts/MitigationLinksContext/context', () => ({
  useMitigationLinksContext: () => ({ mitigationLinkList: [], setMitigationLinkList: vi.fn() }),
}));
vi.mock('../../contexts/MitigationsContext/context', () => ({
  useMitigationsContext: () => ({ mitigationList: [], setMitigationList: vi.fn() }),
}));
vi.mock('../../contexts/ThreatsContext/context', () => ({
  useThreatsContext: () => ({ statementList: [], setStatementList: vi.fn() }),
}));

describe('useImportExport parseImportedData legacy arrays', () => {
  it('sanitises HTML in a legacy array import', () => {
    const { result } = renderHook(() => useImportExport());
    const parsed = result.current.parseImportedData([
      { id: '1', numericId: 1, statement: '<img src=x onerror=alert(1)>kept' },
    ]);
    expect(parsed.threats?.[0].statement).toBe('kept');
  });

  it('rejects a legacy array containing a non-object entry', () => {
    const { result } = renderHook(() => useImportExport());
    expect(() => result.current.parseImportedData([null])).toThrow();
  });

  it('still sanitises the current object format', () => {
    const { result } = renderHook(() => useImportExport());
    const parsed = result.current.parseImportedData({
      schema: 1,
      threats: [{ id: '1', numericId: 1, statement: '<img src=x onerror=alert(1)>kept' }],
    });
    expect(parsed.threats?.[0].statement).toBe('kept');
  });

  it('keeps fields that pre-schema exports used', () => {
    const { result } = renderHook(() => useImportExport());
    const parsed = result.current.parseImportedData([{
      id: '1',
      numericId: 1,
      mitigationList: [{ id: 'm1' }],
      assumptionList: [],
      displayedStatement: [{ type: 'b', props: { legacy: true }, content: 'text' }],
      metadata: [{ key: 'Priority', value: 'High' }],
    }]);
    expect(parsed.threats?.[0]).toMatchObject({
      mitigationList: [{ id: 'm1' }],
      displayedStatement: [{ type: 'b', props: { legacy: true }, content: 'text' }],
    });
  });

  it.each([
    ['tags', { id: '1', numericId: 1, tags: [{}] }],
    ['metadata', { id: '1', numericId: 1, metadata: [null] }],
    ['displayedStatement', { id: '1', numericId: 1, displayedStatement: [null] }],
    ['statement', { id: '1', numericId: 1, statement: { text: 'x' } }],
  ])('rejects a legacy entry with malformed %s', (_field, entry) => {
    const { result } = renderHook(() => useImportExport());
    expect(() => result.current.parseImportedData([entry])).toThrow();
  });
});
