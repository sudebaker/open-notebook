'use client'

import { useEffect, useState } from 'react'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { LoaderIcon, PlugZap } from 'lucide-react'
import {
  useMcpIntegration,
  useTestMcpConnection,
  useUpdateMcpIntegration,
} from '@/lib/hooks/use-integrations'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { McpConnectionTestResult } from '@/lib/types/api'

/**
 * Settings → Integrations. The web-research MCP orchestrator is the first
 * integration: its URL is a plain setting and its bearer key an encrypted,
 * write-only credential. Both fall back to the MCP_ORCHESTRATOR_* environment
 * variables, so the fields can stay empty on a deployment configured that way.
 */
export function IntegrationsSection() {
  const { t } = useTranslation()
  const { data: status, isLoading } = useMcpIntegration()
  const updateIntegration = useUpdateMcpIntegration()
  const testConnection = useTestMcpConnection()

  const [url, setUrl] = useState('')
  const [key, setKey] = useState('')
  const [testResult, setTestResult] = useState<McpConnectionTestResult | null>(null)

  // Seed the URL field from the stored setting once (the input stays editable).
  useEffect(() => {
    if (status) setUrl(status.url ?? '')
  }, [status?.url])

  const handleSave = async () => {
    setTestResult(null)
    await updateIntegration.mutateAsync({
      url: url.trim(),
      ...(key.trim() ? { api_key: key.trim() } : {}),
    })
    setKey('')
  }

  const handleRemoveKey = async () => {
    setTestResult(null)
    await updateIntegration.mutateAsync({ api_key: '' })
  }

  const handleTest = async () => {
    setTestResult(null)
    try {
      setTestResult(await testConnection.mutateAsync())
    } catch (error) {
      // Transport/500 failures reject; typed failures come back as ok:false.
      setTestResult({ ok: false, error: getApiErrorMessage(error, (key) => t(key), 'common.error') })
    }
  }

  const keyFromDatabase = status?.key_source === 'database'
  const keyFromEnvironment = status?.key_source === 'environment'
  const urlFromEnvironment = status?.url_source === 'environment'
  const saving = updateIntegration.isPending
  const testing = testConnection.isPending

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('settings.integrationsTitle')}</CardTitle>
        <CardDescription>{t('settings.integrationsDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="space-y-1">
          <h3 className="flex items-center gap-2 text-sm font-medium">
            <PlugZap className="h-4 w-4 text-teal" aria-hidden />
            {t('settings.mcpTitle')}
          </h3>
          <p className="text-sm text-muted-foreground">
            {t('settings.mcpDesc')}
          </p>
          {!isLoading && (
            <p className="text-xs text-muted-foreground" role="status">
              {status?.ready ? t('settings.mcpReady') : t('settings.mcpNotReady')}
            </p>
          )}
        </div>

        <div className="space-y-2">
          <Label htmlFor="mcp_orchestrator_url">{t('settings.mcpUrlLabel')}</Label>
          <Input
            id="mcp_orchestrator_url"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            placeholder={t('settings.mcpUrlPlaceholder')}
            disabled={isLoading || saving}
            autoComplete="off"
            spellCheck={false}
          />
          <p className="text-sm text-muted-foreground">
            {urlFromEnvironment
              ? t('settings.mcpUrlFromEnvironment')
              : t('settings.mcpUrlHelp')}
          </p>
        </div>

        <div className="space-y-2">
          <Label htmlFor="mcp_orchestrator_key">{t('settings.mcpKeyLabel')}</Label>
          <Input
            id="mcp_orchestrator_key"
            type="password"
            value={key}
            onChange={(event) => setKey(event.target.value)}
            placeholder={
              keyFromDatabase
                ? t('settings.mcpKeyPlaceholderConfigured')
                : t('settings.mcpKeyPlaceholder')
            }
            disabled={isLoading || saving}
            autoComplete="new-password"
          />
          <p className="text-sm text-muted-foreground">
            {keyFromEnvironment
              ? t('settings.mcpKeyFromEnvironment')
              : t('settings.mcpKeyHelp')}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" onClick={handleSave} disabled={isLoading || saving}>
            {saving && <LoaderIcon className="mr-2 h-4 w-4 animate-spin" aria-hidden />}
            {t('common.save')}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={handleRemoveKey}
            disabled={isLoading || saving || !keyFromDatabase}
          >
            {t('settings.mcpRemoveKey')}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={handleTest}
            disabled={isLoading || testing || !status?.ready}
          >
            {testing && <LoaderIcon className="mr-2 h-4 w-4 animate-spin" aria-hidden />}
            {testing ? t('settings.mcpTesting') : t('settings.mcpTest')}
          </Button>
        </div>

        {testResult?.ok && (
          <Alert className="border-fern/30 bg-fern-tint">
            <AlertTitle className="text-fern">{t('settings.mcpTestOk')}</AlertTitle>
            <AlertDescription>
              {[testResult.server_name, testResult.server_version]
                .filter(Boolean)
                .join(' ')}
            </AlertDescription>
          </Alert>
        )}

        {testResult && !testResult.ok && (
          <Alert variant="destructive">
            <AlertTitle>{t('settings.mcpTestFailed')}</AlertTitle>
            <AlertDescription className="break-words">
              {testResult.error}
            </AlertDescription>
          </Alert>
        )}
      </CardContent>
    </Card>
  )
}
