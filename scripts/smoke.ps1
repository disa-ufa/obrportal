$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Push-Location $RepoRoot

try {
    Write-Host "`n=== SMOKE AUTH/RBAC/ADMIN/ORG ===" -ForegroundColor Cyan

    # Smoke пока запускаем с хоста, потому что он проверяет и backend, и frontend через опубликованные localhost-порты.
    # Остальные проверки уже идут внутри Docker-контейнеров.
    function Invoke-SmokeCheck {
        param(
            [Parameter(Mandatory = $true)]
            [string]$Path
        )

        & python $Path

        if ($LASTEXITCODE -ne 0) {
            throw "Smoke failed: $Path"
        }
    }

    Invoke-SmokeCheck ".\scripts\smoke_auth_rbac.py"
    Invoke-SmokeCheck ".\scripts\smoke_org_cabinet_utils.py"
    Invoke-SmokeCheck ".\scripts\smoke_org_cabinet_page.py"
    Invoke-SmokeCheck ".\scripts\smoke_org_cabinet_route.py"
    Invoke-SmokeCheck ".\scripts\smoke_documents_page.py"
    Invoke-SmokeCheck ".\scripts\smoke_account_page.py"
    Invoke-SmokeCheck ".\scripts\smoke_public_pages.py"
    Invoke-SmokeCheck ".\scripts\smoke_auth_pages.py"
    Invoke-SmokeCheck ".\scripts\smoke_admin_renderer.py"
    Invoke-SmokeCheck ".\scripts\smoke_admin_hooks.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_core.py"
    Invoke-SmokeCheck ".\scripts\smoke_shared_components.py"
    Invoke-SmokeCheck ".\scripts\smoke_admin_components.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_utils_routes.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_hooks_layout.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_api_client.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_admin_pages.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_admin_detail_components.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_document_account_flows.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_ui_primitives.py"
    Invoke-SmokeCheck ".\scripts\smoke_frontend_static_public_files.py"
    Invoke-SmokeCheck ".\scripts\check_frontend_smoke_coverage.py"
    Invoke-SmokeCheck ".\scripts\check_backend_smoke_coverage.py"
    Invoke-SmokeCheck ".\scripts\check_no_todo_markers.py"

    Write-Host "`nSmoke passed." -ForegroundColor Green
}
finally {
    Pop-Location
}
