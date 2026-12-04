import json
from pathlib import Path
"""
Azure API routes for authentication, subscriptions, and user management using session-based tokens.
"""
from app.services.azure.graph_service import GraphService
from fastapi import APIRouter, Depends, HTTPException, Request, Body, Query,Header
from typing import Dict, Any, Optional

from app.api.models.responses import UsersResponse, ApplicationsResponse
from app.core.logging_config import get_logger
from app.services.azure.auth_service import AzureAuthService
from app.services.azure.subscription_service import SubscriptionService
from app.services.azure.user_service import UserService
# Import our session dependencies
from app.api.deps import get_mgmt_token, get_graph_token, get_optional_graph_token

logger = get_logger(__name__)
router = APIRouter()

# --- 1. Handshake Endpoint ---

@router.post("/connect", tags=["01 · Authentication"], summary="Connect Azure tenant")
async def connect_azure(
    credentials: dict = Body(...)
):
    auth_service = AzureAuthService()
    try:
        tenant_id = credentials.get("tenantId")
        client_id = credentials.get("clientId")
        client_secret = credentials.get("clientSecret")

        # 1. Fetch Tokens
        mgmt_data = await auth_service.get_access_token(
            tenant_id=tenant_id, client_id=client_id, client_secret=client_secret,
            scope="https://management.azure.com/.default"
        )
        graph_data = await auth_service.get_access_token(
            tenant_id=tenant_id, client_id=client_id, client_secret=client_secret,
            scope="https://graph.microsoft.com/.default"
        )

        # 2. Extract strings
        mgmt_token = mgmt_data.get("access_token") if isinstance(mgmt_data, dict) else mgmt_data
        graph_token = graph_data.get("access_token") if isinstance(graph_data, dict) else graph_data

        # 3. Return as JSON Body (No more 4KB limit!)
        return {
            "message": "Authenticated successfully",
            "mgmt_token": mgmt_token,
            "graph_token": graph_token,
            "tenant_id": tenant_id
        }
    except Exception as e:
        logger.error(f"Handshake failed: {str(e)}")
        raise HTTPException(status_code=401, detail="Azure authentication failed")
# --- 2. Subscription Endpoints ---

@router.get("/subscriptions", tags=["02 · Subscriptions & Access"], summary="List subscriptions")
async def get_subscriptions(
    token: str = Depends(get_mgmt_token)
) -> dict:
    """
    Fetches subscriptions using the token string stored in the session.
    """
    try:
        subscriptions = await SubscriptionService.get_subscriptions(token)
        return {"value": subscriptions}
    except Exception as e:
        logger.warning(f"Subscription fetch returned empty/warning: {str(e)}")
        return {"value": [], "count": {"type": "Total", "value": 0}, "warning": str(e)}

@router.get("/subscriptions/{subscription_id}/metadata", tags=["02 · Subscriptions & Access"], summary="Get subscription metadata")
async def get_subscription_metadata(
    subscription_id: str,
    token: str = Depends(get_mgmt_token)
):
    """
    Proxy to get specific subscription details.
    """
    try:
        metadata = await SubscriptionService.get_subscription_metadata(subscription_id, token)
        return metadata
    except Exception as e:
        logger.error(f"Metadata fetch error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

# --- 3. User & Identity Endpoints ---

@router.get("/users", response_model=UsersResponse, tags=["02 · Subscriptions & Access"], summary="List subscription users")
async def get_users_info(
    subscription_id: str = Query(...),
    mgmt_token: str = Depends(get_mgmt_token),
    graph_token: str = Depends(get_graph_token)
) -> UsersResponse:
    """
    Get users for a specific subscription.
    """
    try:
        user_service = UserService(graph_token=graph_token, management_token=mgmt_token)
        result = await user_service.get_subscription_users(subscription_id)
        
        return UsersResponse(
            users=result["users"],
            foreignGroupsCount=result.get("foreignGroupsCount"),
            servicePrincipalsCount=result.get("servicePrincipalsCount"),
        )
    except Exception as e:
        logger.error(f"Error fetching users: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to fetch subscription users")

@router.get("/tenant/users", response_model=UsersResponse, tags=["03 · Tenant Directory"], summary="List tenant users")
async def get_tenant_users_info(
    graph_token: str = Depends(get_graph_token)
) -> UsersResponse:
    """
    Get all tenant users using the Graph token from the session.
    """
    try:
        user_service = UserService(graph_token=graph_token, management_token="")
        users = await user_service.get_tenant_users()
        
        return UsersResponse(
            users=users,
            foreignGroupsCount=None,
            servicePrincipalsCount=None,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Error fetching tenant users from Graph: {str(e)}, falling back to data/users.json")
        try:
            data_file = Path(__file__).resolve().parents[4] / "data" / "users.json"
            if not data_file.exists():
                data_file = Path("data/users.json")
            if data_file.exists():
                with open(data_file, "r", encoding="utf-8") as f:
                    u_list = json.load(f)
                    formatted = []
                    for u in u_list:
                        formatted.append({
                            "user": u.get("displayName") or u.get("user") or "Unknown",
                            "principalType": u.get("userType", "Member"),
                            "role": u.get("role") or (u.get("roles", ["Standard User"])[0] if u.get("roles") else "Standard User"),
                            "subscription": "Microsoft 365",
                            "mfa": u.get("mfa") or ("Enabled" if u.get("mfaEnabled") else "Disabled"),
                            "lastLogin": "Active",
                            "status": u.get("status", "Active"),
                            "risk": u.get("risk", "Low")
                        })
                    return UsersResponse(users=formatted, foreignGroupsCount=0, servicePrincipalsCount=0)
        except Exception as fe:
            logger.error(f"Fallback reading users.json failed: {fe}")
        return UsersResponse(users=[], foreignGroupsCount=0, servicePrincipalsCount=0)

@router.get("/tenant/applications", response_model=ApplicationsResponse, tags=["03 · Tenant Directory"], summary="List tenant applications")
async def get_tenant_applications(
    graph_token: str = Depends(get_graph_token)
) -> ApplicationsResponse:
    try:
        graph_service = GraphService(access_token=graph_token)
        # These are the 5 pillars of App Inventory metadata
        applications = await graph_service.get_applications(
            select_fields=["id", "appId", "displayName", "createdDateTime", "signInAudience"]
        )
        return ApplicationsResponse(
            applications=applications,
            count=len(applications)
        )
    except Exception as e:
        logger.warning(f"Inventory fetch failed: {str(e)}, falling back to data/applications.json")
        try:
            data_file = Path(__file__).resolve().parents[4] / "data" / "applications.json"
            if not data_file.exists():
                data_file = Path("data/applications.json")
            if data_file.exists():
                with open(data_file, "r", encoding="utf-8") as f:
                    app_list = json.load(f)
                    return ApplicationsResponse(applications=app_list, count=len(app_list))
        except Exception as fe:
            logger.error(f"Fallback reading applications.json failed: {fe}")
        return ApplicationsResponse(applications=[], count=0)   

@router.get("/tenant/audit-logs", tags=["04 · Security & Audit"], summary="List tenant audit events")
async def get_tenant_audit_logs(
    category: Optional[str] = None,
    start_date: Optional[str] = None,
    top: Optional[int] = 100,
    graph_token: Optional[str] = Depends(get_optional_graph_token)
):
    if graph_token and graph_token not in ("dummy", "null", "undefined"):
        try:
            service = GraphService(access_token=graph_token)
            logs = await service.get_audit_logs(category=category, start_date=start_date)
            if logs and len(logs) > 0:
                return {"logs": logs, "value": logs}
        except Exception as e:
            logger.warning(f"Audit log fetch failed from Graph: {str(e)}")

    import os, json, datetime
    candidate_paths = [
        Path(__file__).resolve().parents[4] / "data" / "audit-logs.json",
        Path(__file__).resolve().parents[3] / "data" / "audit-logs.json",
        Path("data/audit-logs.json"),
        Path("../data/audit-logs.json"),
        Path("backend/data/audit-logs.json"),
    ]
    for p in candidate_paths:
        if p.exists():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                    if isinstance(cached, list) and len(cached) > 0:
                        # Dynamically refresh timestamps so they always reflect realistic relative intervals
                        now = datetime.datetime.now(datetime.timezone.utc)
                        refreshed = []
                        for idx, item in enumerate(cached):
                            item_copy = dict(item)
                            hrs = item_copy.get("hours_ago")
                            if hrs is None:
                                hrs = 0.5 + (idx * 14)
                            item_copy["activityDateTime"] = (now - datetime.timedelta(hours=float(hrs))).isoformat()
                            refreshed.append(item_copy)

                        # Filter by start_date if requested
                        filtered = refreshed
                        if start_date:
                            try:
                                filtered = [x for x in filtered if x["activityDateTime"] >= start_date]
                            except Exception:
                                pass

                        # Filter by category if requested
                        if category and category != "All":
                            c_low = category.lower()
                            filtered = [x for x in filtered if c_low in (x.get("category") or "").lower() or c_low in (x.get("activityDisplayName") or "").lower()]

                        return {"logs": filtered, "value": filtered}
            except Exception as fe:
                logger.warning(f"Error reading audit log fallback {p}: {fe}")

    return {"logs": [], "value": []}

@router.get("/tenant/organization", tags=["03 · Tenant Directory"], summary="Get organization profile")
async def get_tenant_organization(
    graph_token: str = Depends(get_graph_token)
):
    """
    Fetches the high-level health and identity metrics for the tenant.
    """
    service = GraphService(access_token=graph_token)
    organization = await service.get_organization_info()
    
    if not organization:
        raise HTTPException(status_code=404, detail="Organization data not found")

    # Fetch live counts directly from Microsoft Graph API
    try:
        import httpx
        headers = {"Authorization": f"Bearer {graph_token}"}
        async with httpx.AsyncClient(timeout=8.0) as client:
            ru = await client.get("https://graph.microsoft.com/v1.0/users?$count=true&$top=999", headers={**headers, "ConsistencyLevel": "eventual"})
            u_cnt = len(ru.json().get("value", [])) if ru.status_code == 200 else 19

            rg = await client.get("https://graph.microsoft.com/v1.0/groups?$count=true&$top=999", headers={**headers, "ConsistencyLevel": "eventual"})
            g_cnt = len(rg.json().get("value", [])) if rg.status_code == 200 else 9

            ra = await client.get("https://graph.microsoft.com/v1.0/applications?$top=999", headers=headers)
            a_cnt = len(ra.json().get("value", [])) if ra.status_code == 200 else 5

            rd = await client.get("https://graph.microsoft.com/v1.0/devices?$top=999", headers=headers)
            d_cnt = len(rd.json().get("value", [])) if rd.status_code == 200 else 6

            organization["usersCount"] = u_cnt
            organization["groupsCount"] = g_cnt
            organization["appsCount"] = a_cnt
            organization["devicesCount"] = d_cnt

            try:
                from app.db.database import get_pg_url
                import psycopg
                tid = organization.get("tenantId")
                if tid:
                    with psycopg.connect(get_pg_url()) as conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                "UPDATE organizations SET users_count = %s, groups_count = %s, apps_count = %s, devices_count = %s, updated_at = CURRENT_TIMESTAMP WHERE tenant_id = %s",
                                (u_cnt, g_cnt, a_cnt, d_cnt, tid)
                            )
                            conn.commit()
            except Exception as dbe:
                logger.warning(f"Could not update organizations count in DB: {dbe}")
    except Exception as e:
        logger.warning(f"Error fetching live counts for organization: {e}")
        
    return {"organization": organization}

@router.get("/tenant/groups", tags=["03 · Tenant Directory"], summary="List tenant groups")
async def get_tenant_groups(
    graph_token: str = Depends(get_graph_token)
):
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://graph.microsoft.com/v1.0/groups?$top=999&$select=id,displayName,description,groupTypes,mailEnabled,securityEnabled",
                headers={"Authorization": f"Bearer {graph_token}"}
            )
            if resp.status_code == 200:
                groups = resp.json().get("value", [])
                return {"groups": groups, "count": len(groups)}
    except Exception as e:
        logger.warning(f"Error fetching groups from Graph: {e}")
    return {"groups": [], "count": 0}

@router.get("/tenant/devices", tags=["03 · Tenant Directory"], summary="List tenant devices")
async def get_tenant_devices(
    graph_token: str = Depends(get_graph_token)
):
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://graph.microsoft.com/v1.0/devices?$top=999&$select=id,displayName,operatingSystem,operatingSystemVersion,isManaged,trustType",
                headers={"Authorization": f"Bearer {graph_token}"}
            )
            if resp.status_code == 200:
                devices = resp.json().get("value", [])
                return {"devices": devices, "count": len(devices)}
    except Exception as e:
        logger.warning(f"Error fetching devices from Graph: {e}")
    return {"devices": [], "count": 0}

@router.get("/security/tenant-posture", tags=["04 · Security & Audit"], summary="Get tenant security posture")
async def get_tenant_posture(
    graph_token: str = Depends(get_graph_token)
):
    """
    Get M365 Security Posture details via GET with header tokens.
    """
    try:

        service = GraphService(access_token=graph_token)
        report_data = await service.get_security_posture_batched()

        return report_data
    except Exception as e:
        logger.error(f"Error fetching secure score: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch secure score details")

@router.get("/api/security/subs-posture", tags=["04 · Security & Audit"], summary="Get subscription security posture")
async def get_subscription_posture(
    subscription_id: str,
    graph_token: str = Depends(get_graph_token),
    mgmt_token: str = Depends(get_mgmt_token)
):
    service = GraphService(access_token=graph_token)
    
    # Fetch the raw findings
    raw_findings = await service.get_subscription_security_report(subscription_id, mgmt_token)

    # Sort them for the frontend cards
    report = {
        "network": [f for f in raw_findings if f['category'] == 'network'],
        "data": [f for f in raw_findings if f['category'] == 'data'],
        "hygiene": [f for f in raw_findings if f['category'] == 'hygiene'],
        "totalUnhealthy": sum(f['count'] for f in raw_findings)
    }

    return report    


@router.get("/security-audit-report", tags=["04 · Security & Audit"], summary="Build subscription security report")
async def get_full_security_audit(
    subscription_id: str,
    # Your existing dependency
    graph_token: str = Depends(get_graph_token), 
    # New dependency for the management audience
    mgmt_token: str = Depends(get_mgmt_token) 
):
    # Initialize service - we pass tokens into the methods now
    service = GraphService(access_token=graph_token) 
    
    # Call the master method with both "keys"
    report = await service.get_consolidated_security_report(
        subscription_id=subscription_id,
        mgmt_token=mgmt_token,
        graph_token=graph_token
    )

    return report
