import apiClient from './client'
import {
  McpConnectionTestResult,
  McpIntegrationStatus,
  McpIntegrationUpdate,
} from '@/lib/types/api'

/**
 * Integrations settings, mirroring api/routers/integrations.py.
 *
 * The orchestrator URL is a setting and the key an encrypted credential; both
 * resolve database-first with the MCP_ORCHESTRATOR_* environment as fallback.
 * The key is write-only: the status only says where it comes from.
 */
export const integrationsApi = {
  getMcp: async () => {
    const response = await apiClient.get<McpIntegrationStatus>('/integrations/mcp')
    return response.data
  },

  updateMcp: async (data: McpIntegrationUpdate) => {
    const response = await apiClient.put<McpIntegrationStatus>(
      '/integrations/mcp',
      data
    )
    return response.data
  },

  testMcp: async () => {
    const response = await apiClient.post<McpConnectionTestResult>(
      '/integrations/mcp/test'
    )
    return response.data
  },
}
