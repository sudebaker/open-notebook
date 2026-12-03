import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { integrationsApi } from '@/lib/api/integrations'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { McpIntegrationUpdate } from '@/lib/types/api'

/** Configuration state of the web-research MCP orchestrator. */
export function useMcpIntegration() {
  return useQuery({
    queryKey: QUERY_KEYS.mcpIntegration,
    queryFn: () => integrationsApi.getMcp(),
  })
}

/** Save the orchestrator URL and/or key. Omitted fields are unchanged. */
export function useUpdateMcpIntegration() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: (data: McpIntegrationUpdate) => integrationsApi.updateMcp(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.mcpIntegration })
      toast({
        title: t('common.success'),
        description: t('common.saveSuccess'),
      })
    },
    onError: (error: unknown) => {
      toast({
        title: t('common.error'),
        description: getApiErrorMessage(error, (key) => t(key), 'common.error'),
        variant: 'destructive',
      })
    },
  })
}

/**
 * Run the MCP initialize handshake. The result is returned to the caller
 * instead of toasted: the settings section renders it inline.
 */
export function useTestMcpConnection() {
  return useMutation({
    mutationFn: () => integrationsApi.testMcp(),
  })
}
