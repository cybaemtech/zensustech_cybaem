export const LIVE_API_BASE = '/api/v1';

const TENANT_SESSION_KEYS = [
  'azure_tenant_id',
  'azure_client_id',
  'azure_client_secret',
  'azure_org_details',
  'azure_users',
  'azure_groups',
  'azure_devices',
  'azure_applications',
  'azure_audit_feed',
  'zensustech_active_customer_id',
  'graph_token',
  'mgmt_token',
];

export function clearTenantSessionCache(): void {
  if (typeof window === 'undefined') return;
  for (const key of TENANT_SESSION_KEYS) {
    sessionStorage.removeItem(key);
  }
}

export function getLiveApiHeaders(): Headers {
  const headers = new Headers();
  const managementToken = sessionStorage.getItem('mgmt_token');
  const graphToken = sessionStorage.getItem('graph_token');
  const tenantId = sessionStorage.getItem('azure_tenant_id');
  const userEmail = sessionStorage.getItem('auth_email');

  if (managementToken) headers.set('Authorization', `Bearer ${managementToken}`);
  if (graphToken) headers.set('X-Graph-Token', graphToken);
  if (tenantId) headers.set('X-Tenant-Id', tenantId);
  if (userEmail) headers.set('X-User-Email', userEmail);

  return headers;
}

export async function ensureLiveApiTokens(): Promise<{ graphToken: string | null; mgmtToken: string | null }> {
  const graphToken = sessionStorage.getItem('graph_token');
  const mgmtToken = sessionStorage.getItem('mgmt_token');
  return { graphToken, mgmtToken };
}
